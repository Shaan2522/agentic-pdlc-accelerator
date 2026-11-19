"""HVE Core RPI artifact parser (spec Feature 5; formats in docs/hve-format.md).

Reads ``.copilot-tracking`` research / plan / changes / review artifacts and aggregates them per
task slug into canonical ``HVETask``, ``PlanStep`` and ``ReviewFinding`` models.

Missing required fields are never invented: the value is stored as missing (None / empty) and a
``parse-warning`` finding is emitted so it can be corrected manually.
"""

from __future__ import annotations

import posixpath
import re

from dataclasses import dataclass, field
from pathlib import Path

from hve_assurance.hashing import file_hash
from hve_assurance.ids import EXPLICIT_REQ_ID, finding_id
from hve_assurance.models import Finding, HVETask, PlanStep, ReviewFinding, Severity

TRACKING_DIR = ".copilot-tracking"
_DATE = r"(\d{4}-\d{2}-\d{2})"
ARTIFACT_PATTERNS: dict[str, re.Pattern[str]] = {
    "research": re.compile(rf"{TRACKING_DIR}/research/{_DATE}/(.+)-research\.md$"),
    "plan": re.compile(rf"{TRACKING_DIR}/plans/{_DATE}/(.+)-plan\.md$"),
    "critique": re.compile(rf"{TRACKING_DIR}/reviews/plans/{_DATE}/(.+)-plan-critique(?:-\d+)?\.md$"),
    "changes": re.compile(rf"{TRACKING_DIR}/changes/{_DATE}/(.+)-changes\.md$"),
    "review": re.compile(rf"{TRACKING_DIR}/reviews/logs/{_DATE}/(.+)-review(?:-\d+)?\.md$"),
}

H2 = re.compile(r"^##\s+(.+?)\s*$", re.M)
BULLET_KV = re.compile(r"^\s*[*-]\s+([^:\n]+?):\s*(.*)$")
BULLET = re.compile(r"^\s*[*-]\s+(.*)$")
LABEL = re.compile(r"^([A-Z][A-Za-z ]+):\s*$")
MD_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
TASK_MARKER = re.compile(r"<!--\s*rpi:task\s+id=(P\d+-T\d+)\s*-->\s*\n#{3,5}\s*\[( |x|X)\]\s*\1:\s*(.+)")
REVIEW_MARKER = re.compile(r"<!--\s*rpi:review\s+id=(RV-\d+)\s*-->\s*\n###\s*\1\s*\[(\w+)\]:\s*(.+)")
STEP_REF = re.compile(r"\bP\d{2}(?:-T\d{2})?\b")
TEST_REF = re.compile(r"\btests/[\w/.-]+\.py(?:::\w+)?")
TABLE_ROW = re.compile(r"^\|\s*(D\d+)\s*\|\s*([^|]+?)\s*\|", re.M)


@dataclass
class RawArtifact:
    kind: str
    path: str          # repo-relative POSIX
    date: str
    slug: str
    text: str


@dataclass
class HVEParseResult:
    tasks: list[HVETask] = field(default_factory=list)
    steps: list[PlanStep] = field(default_factory=list)
    review_findings: list[ReviewFinding] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def task_by_slug(self, slug: str) -> HVETask | None:
        return next((t for t in self.tasks if t.task_slug == slug), None)


# ------------------------------------------------------------------------- helpers


def sections(text: str) -> dict[str, str]:
    """Level-2 heading -> body (until the next level-2 heading)."""
    out: dict[str, str] = {}
    matches = list(H2.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out[m.group(1).strip()] = text[m.end():end]
    return out


def bullet_values(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in body.splitlines():
        m = BULLET_KV.match(line)
        if m:
            out.setdefault(m.group(1).strip(), m.group(2).strip())
    return out


def bullets(body: str) -> list[str]:
    return [m.group(1).strip() for line in body.splitlines() if (m := BULLET.match(line))]


def labelled_fields(body: str) -> dict[str, list[str]]:
    """Plan task fields: a ``Label:`` line followed by bullets."""
    out: dict[str, list[str]] = {}
    current: str | None = None
    for line in body.splitlines():
        if (lm := LABEL.match(line.strip())) is not None:
            current = lm.group(1)
            out.setdefault(current, [])
        elif current and (bm := BULLET.match(line)) is not None:
            out[current].append(bm.group(1).strip())
    return out


def resolve_links(text: str, artifact_path: str) -> list[str]:
    base = posixpath.dirname(artifact_path)
    out = []
    for href in MD_LINK.findall(text):
        if re.match(r"^[a-z]+://", href) or href.startswith("#"):
            continue
        out.append(posixpath.normpath(posixpath.join(base, href.split("#")[0])))
    return list(dict.fromkeys(out))


def classify_path(rel_path: str) -> tuple[str, str, str] | None:
    for kind, pattern in ARTIFACT_PATTERNS.items():
        m = pattern.search(rel_path)
        if m:
            return kind, m.group(1), m.group(2)
    return None


def discover(repo: Path) -> list[RawArtifact]:
    root = repo / TRACKING_DIR
    if not root.exists():
        return []
    out = []
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(repo).as_posix()
        info = classify_path(rel)
        if info:
            out.append(RawArtifact(info[0], rel, info[1], info[2], p.read_text(encoding="utf-8")))
    return out


def _clean_value(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip().strip("`")
    return value or None


# ------------------------------------------------------------------------- per-kind parsing


class _TaskAccumulator:
    def __init__(self, slug: str):
        self.slug = slug
        self.task_ids: dict[str, str] = {}         # kind -> Task ID value
        self.dates: list[str] = []
        self.paths: dict[str, str] = {}
        self.hashes: list[str] = []
        self.title: str | None = None
        self.steps: dict[str, PlanStep] = {}
        self.decisions: list[str] = []
        self.assumptions: list[str] = []
        self.changed_files: list[str] = []
        self.tests: list[str] = []
        self.review_outcome: str | None = None
        self.follow_ups: list[str] = []
        self.reviews: list[tuple[str, ReviewFinding]] = []
        self.unmatched_changes: list[tuple[str, list[str]]] = []


def _title(text: str, prefix: str) -> str | None:
    m = re.search(rf"^#\s+{re.escape(prefix)}\s*(.+)$", text, re.M)
    return m.group(1).strip() if m else None


def _parse_research(acc: _TaskAccumulator, art: RawArtifact) -> None:
    secs = sections(art.text)
    acc.title = acc.title or _title(art.text, "Task Research:")
    for d_id, decision in TABLE_ROW.findall(secs.get("Decisions and Feedback", "")):
        acc.decisions.append(f"research {d_id}: {decision}")
    acc.assumptions += [b for b in bullets(secs.get("Assumptions", "")) if b.lower() != "none"]


def _parse_plan(acc: _TaskAccumulator, art: RawArtifact, warn) -> None:
    secs = sections(art.text)
    acc.title = _title(art.text, "RPI Plan:") or acc.title
    meta = bullet_values(secs.get("Task Metadata", ""))
    tid = _clean_value(meta.get("Task ID"))
    if tid:
        acc.task_ids["plan"] = tid
    else:
        warn("missing-field", art.path, "Plan has no 'Task ID:' metadata.")
    for d_id, decision in TABLE_ROW.findall(secs.get("User Decisions and Requirements", "")):
        acc.decisions.append(f"plan {d_id}: {decision}")
    acc.follow_ups += [b for b in bullets(secs.get("Follow-Up Items", "")) if b.lower().rstrip(".") != "none"]

    text = art.text
    markers = list(TASK_MARKER.finditer(text))
    if not markers:
        warn("missing-field", art.path, "Plan contains no '<!-- rpi:task id=... -->' tasks.")
    for i, m in enumerate(markers):
        step_id, done, title = m.group(1), m.group(2).lower() == "x", m.group(3).strip()
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        body = text[m.end():end]
        nxt = re.search(r"<!--\s*rpi:phase|^##\s", body, re.M)
        if nxt:
            body = body[:nxt.start()]
        f = labelled_fields(body)
        req_lines = f.get("Requirements", [])
        req_ids = [r for line in req_lines for r in EXPLICIT_REQ_ID.findall(line)]
        req_text = [line for line in req_lines if not EXPLICIT_REQ_ID.search(line) and line.lower() != "none"]
        refs = resolve_links("\n".join(f.get("References", [])), art.path)
        if "Requirements" not in f:
            warn("missing-field", art.path, f"{step_id} has no 'Requirements:' field.")
        if "References" not in f:
            warn("missing-field", art.path, f"{step_id} has no 'References:' field.")
        acc.steps[step_id] = PlanStep(
            id=step_id, task_id="", step_id=step_id, title=title, source=art.path,
            requirement_ids=list(dict.fromkeys(req_ids)), requirement_text=req_text,
            referenced_files=refs, goals=f.get("Goals", []), completed=done)


def _parse_changes(acc: _TaskAccumulator, art: RawArtifact, warn) -> None:
    secs = sections(art.text)
    meta = bullet_values(secs.get("Metadata", ""))
    tid = _clean_value(meta.get("Task ID"))
    if tid:
        acc.task_ids["changes"] = tid
    else:
        warn("missing-field", art.path, "Changes record has no 'Task ID:' metadata.")
    if not meta.get("Related plan"):
        warn("missing-field", art.path, "Changes record has no 'Related plan:' metadata.")

    completed = secs.get("Completed Work", "")
    entries = re.split(r"^###\s+", completed, flags=re.M)[1:]
    if not entries:
        warn("missing-field", art.path, "Changes record has no completed-work entries.")
    for entry in entries:
        heading, _, body = entry.partition("\n")
        kv = bullet_values(body)
        related = STEP_REF.findall(kv.get("Related phase or task", ""))
        files = resolve_links(kv.get("Files", ""), art.path)
        if not related:
            warn("missing-field", art.path, f"Entry '{heading.strip()}' has no 'Related phase or task:'.")
        if not files:
            warn("missing-field", art.path, f"Entry '{heading.strip()}' lists no files.")
        acc.changed_files += files
        acc.tests += TEST_REF.findall(kv.get("Validation", ""))
        for ref in related:
            acc.unmatched_changes.append((ref, files))
    acc.tests += TEST_REF.findall(secs.get("Validation Record", ""))
    acc.tests += re.findall(r"\b(tests/[\w/.-]+\.py)\b", secs.get("Validation Record", ""))
    acc.follow_ups += [b for b in bullets(secs.get("Follow-Up Items", "")) if b.lower().rstrip(".") != "none"]


def _parse_review(acc: _TaskAccumulator, art: RawArtifact, warn) -> None:
    secs = sections(art.text)
    summary = bullet_values(secs.get("Executive Summary", ""))
    outcome = _clean_value(summary.get("Assessed outcome"))
    if outcome:
        acc.review_outcome = outcome
    else:
        warn("missing-field", art.path, "Review has no 'Assessed outcome:'.")
    tid = _clean_value(bullet_values(art.text).get("Task ID"))   # inferred field, optional
    if tid:
        acc.task_ids["review"] = tid
    text = art.text
    markers = list(REVIEW_MARKER.finditer(text))
    for i, m in enumerate(markers):
        rv_id, sev, title = m.group(1), m.group(2).lower(), m.group(3).strip()
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        body = text[m.end():end]
        nxt = re.search(r"^##\s", body, re.M)
        if nxt:
            body = body[:nxt.start()]
        kv = bullet_values(body)
        scope = kv.get("Related scope", "")
        sev_value = sev if sev in {s.value for s in Severity} else "medium"
        acc.reviews.append((rv_id, ReviewFinding(
            id=rv_id, task_id="", finding_id=rv_id, title=title, severity=Severity(sev_value), source=art.path,
            requirement_ids=EXPLICIT_REQ_ID.findall(scope), step_ids=STEP_REF.findall(scope),
            details={k: v for k, v in kv.items()}, resolved=False)))


# ------------------------------------------------------------------------- entry point


def parse_hve_artifacts(repo: Path, project_id: str = "default") -> HVEParseResult:
    result = HVEParseResult()

    def warn(kind: str, path: str, message: str) -> None:
        result.findings.append(Finding(finding_id=finding_id("PARSE", path, message), kind="parse-warning",
                                       message=f"{path}: {message}", severity=Severity.LOW, artifact_ids=[path]))

    by_slug: dict[str, _TaskAccumulator] = {}
    for art in discover(repo):
        acc = by_slug.setdefault(art.slug, _TaskAccumulator(art.slug))
        acc.dates.append(art.date)
        acc.paths[art.kind] = art.path
        acc.hashes.append(file_hash(art.text.encode("utf-8")))
        if art.kind == "research":
            _parse_research(acc, art)
        elif art.kind == "plan":
            _parse_plan(acc, art, warn)
        elif art.kind == "changes":
            _parse_changes(acc, art, warn)
        elif art.kind == "review":
            _parse_review(acc, art, warn)

    for slug, acc in sorted(by_slug.items()):
        ids = set(acc.task_ids.values())
        if len(ids) > 1:
            warn("inconsistent", slug, f"Task ID differs across artifacts: {sorted(ids)}.")
        task_id = acc.task_ids.get("plan") or acc.task_ids.get("changes") or acc.task_ids.get("review")
        if not task_id:
            warn("missing-field", slug, "No Task ID in any artifact; task slug used as identity.")
            task_id = slug
        if "plan" not in acc.paths:
            warn("missing-artifact", slug, "No plan artifact found for task.")

        for ref, files in acc.unmatched_changes:
            targets = [s for sid, s in acc.steps.items() if sid == ref or sid.startswith(ref + "-")]
            if not targets:
                warn("unknown-step", acc.paths.get("changes", slug), f"Changes reference unknown plan step {ref}.")
            for s in targets:
                s.changed_files = list(dict.fromkeys(s.changed_files + files))

        steps = []
        for s in acc.steps.values():
            s.task_id = task_id
            s.id = f"{task_id}:{s.step_id}"
            s.project_id = project_id
            steps.append(s)
        result.steps += steps
        for rv_id, rf in acc.reviews:
            rf.task_id = task_id
            rf.id = f"{task_id}:{rv_id}"
            rf.project_id = project_id
            result.review_findings.append(rf)

        result.tasks.append(HVETask(
            id=task_id, project_id=project_id, title=acc.title or slug, task_slug=slug,
            task_date=min(acc.dates) if acc.dates else None, source=acc.paths.get("plan"),
            content_hash=file_hash("|".join(acc.hashes).encode("utf-8")),
            requirement_ids=list(dict.fromkeys(r for s in steps for r in s.requirement_ids)),
            decisions=acc.decisions, assumptions=acc.assumptions,
            planned_files=list(dict.fromkeys(f for s in steps for f in s.referenced_files)),
            changed_files=list(dict.fromkeys(acc.changed_files)),
            tests_executed=list(dict.fromkeys(acc.tests)), review_outcome=acc.review_outcome,
            follow_ups=acc.follow_ups, artifact_paths=dict(acc.paths)))
    return result
