"""HVE orchestrator: hand a change package to HVE Core, follow its RPI work, and check closure.

HVE Assurance never implements anything (the HVE boundary). The orchestrator:

1. prepares the repository HVE Core works in (a git clone of the bundled sample, or the project's own repo);
2. writes the change package into it under ``.copilot-tracking/handoff/`` as the input for ``rpi-research``;
3. follows HVE Core's progress through the RPI artifacts that reference the change request;
4. after re-ingestion, checks the package's definition of done against deterministic evidence only.

It never approves and never clears stale evidence itself. Checks that need a person say so.
Everything here is deterministic: no LLM is involved.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

HANDOFF_DIR = ".copilot-tracking/handoff"
PHASES = ("research", "plan", "changes", "review")
PHASE_DIRS = {"research": ".copilot-tracking/research", "plan": ".copilot-tracking/plans",
              "changes": ".copilot-tracking/changes", "review": ".copilot-tracking/reviews/logs"}
AUTHOR = ("HVE Assurance", "hve-assurance@example.invalid")
FILE_LABELS = {"CodeArtifact", "Document", "File"}


def _git(repo: Path, *args: str, date: str | None = None) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": AUTHOR[0], "GIT_AUTHOR_EMAIL": AUTHOR[1],
           "GIT_COMMITTER_NAME": AUTHOR[0], "GIT_COMMITTER_EMAIL": AUTHOR[1]}
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    out = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env)
    return out.stdout.strip()


def is_git(repo: Path) -> bool:
    return (repo / ".git").exists()


def head(repo: Path) -> str | None:
    try:
        return _git(repo, "rev-parse", "HEAD") if is_git(repo) else None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def prepare_workspace(source: Path, workspace: Path) -> Path:
    """Create the workspace HVE Core works in, once. A git source is cloned (history kept); otherwise it is copied.

    The bundled sample repository is never modified: its seeded defects must stay in place."""
    if workspace.exists():
        return workspace
    workspace.parent.mkdir(parents=True, exist_ok=True)
    if is_git(source):
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(source), str(workspace)], check=True,
                       capture_output=True, text=True)
        _git(workspace, "config", "core.autocrlf", "false")
        results = source / "test-results"            # build output: not in git, but HVE Assurance reads it
        if results.exists():
            shutil.copytree(results, workspace / "test-results", dirs_exist_ok=True)
    else:
        shutil.copytree(source, workspace, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    return workspace


def cr_slug(cr_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", cr_id.lower()).strip("-") or "change"


def write_handoff(workspace: Path, cr_id: str, package: dict, markdown: str, day: str) -> list[str]:
    """Write the change package where HVE Core picks it up, and commit it when the workspace is a git repo."""
    base = f"{HANDOFF_DIR}/{day}/{cr_slug(cr_id)}"
    md_rel, json_rel = f"{base}-change-package.md", f"{base}-change-package.json"
    note = (f"\n## Handoff to HVE Core\n\nRun `rpi-research` with this file as the task description. Reference "
            f"`{cr_id}` in every research, plan, changes and review artifact so HVE Assurance can follow the work "
            f"and check closure. HVE Assurance re-ingests the repository and the JUnit results afterwards.\n")
    (workspace / md_rel).parent.mkdir(parents=True, exist_ok=True)
    (workspace / md_rel).write_text(markdown + note, encoding="utf-8")
    (workspace / json_rel).write_text(json.dumps(package, indent=2, ensure_ascii=False), encoding="utf-8")
    if is_git(workspace):
        _git(workspace, "add", "--", md_rel, json_rel)
        _git(workspace, "commit", "-q", "-m", f"HVE Assurance: change package for {cr_id} (handoff to rpi-research)")
    return [md_rel, json_rel]


def file_hash(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def snapshot(workspace: Path, rel_paths) -> dict[str, str | None]:
    return {rel: file_hash(workspace / rel) for rel in sorted(set(rel_paths))}


def rpi_progress(workspace: Path, cr_id: str) -> dict[str, list[str]]:
    """RPI artifacts per phase that reference the change request (word match on its ID)."""
    pattern = re.compile(rf"(?<![A-Za-z0-9-]){re.escape(cr_id)}(?![A-Za-z0-9])")
    out: dict[str, list[str]] = {p: [] for p in PHASES}
    for phase, rel_dir in PHASE_DIRS.items():
        root = workspace / rel_dir
        if not root.exists():
            continue
        for p in sorted(root.rglob("*.md")):
            if pattern.search(p.read_text(encoding="utf-8", errors="replace")):
                out[phase].append(p.relative_to(workspace).as_posix())
    return out


def stage(progress: dict[str, list[str]]) -> str:
    reached = [p for p in PHASES if progress.get(p)]
    return reached[-1] if reached else "handed-off"


# ------------------------------------------------------------------------------------------------ closure checks


@dataclass
class Check:
    id: str
    title: str
    status: str                      # pass | fail | human | warn
    blocking: bool = True
    details: list[str] = field(default_factory=list)
    action: str | None = None


@dataclass
class ImpactView:
    key: str
    label: str
    title: str
    status: str                      # proposed | confirmed | not-affected
    file: str | None = None          # repository file the item lives in, when it has one
    category: str = "possible"       # direct | indirect | possible


def _reasons(summary, prefix: str) -> list[str]:
    return [r.split(": ", 1)[1] for r in summary.reasons if r.split(": ", 1)[-1].startswith(prefix)]


def closure_checks(*, cr_id: str, requirement_id: str, version: int, progress: dict[str, list[str]], summary,
                   rows: list, items: list[ImpactView], before: dict[str, str | None],
                   after: dict[str, str | None], findings: list) -> tuple[list[Check], str]:
    """The change package's definition of done, checked against deterministic evidence after re-ingestion.

    ``summary``/``rows`` are the RTM summary and rows of the requirement's current version."""
    req = f"{requirement_id} v{version}"
    checks: list[Check] = []

    missing = [p for p in PHASES if not progress.get(p)]
    checks.append(Check(
        "rpi", "HVE Core finished research, plan, implementation and review", "fail" if missing else "pass",
        details=[f"{p}: {', '.join(progress[p])}" for p in PHASES if progress.get(p)] +
                [f"{p}: no artifact references {cr_id} yet" for p in missing],
        action=None if not missing else f"Waiting for HVE Core: the {', '.join(missing)} phase(s) must reference {cr_id}."))

    blocking_reviews = _reasons(summary, "unresolved review finding")
    checks.append(Check(
        "review", "No unresolved blocking review findings", "fail" if blocking_reviews else "pass",
        details=blocking_reviews, action="Route the finding back to rpi-implement." if blocking_reviews else None))

    bad = [f"{r.criterion_id}: {r.criterion_reasons or r.latest_result}" for r in rows
           if r.criterion_id != "-" and (r.latest_result != "passed" or r.criterion_status == "red"
                                         or "only proposed" in r.criterion_reasons)]
    checks.append(Check(
        "criteria", f"Every acceptance criterion of {req} has a passing, linked test", "fail" if bad else "pass",
        details=bad or [f"{r.criterion_id}: {r.test_cases} ({r.latest_result})" for r in rows if r.criterion_id != "-"],
        action="Tests must declare the criterion they verify and pass in the JUnit results; confirm proposed links "
               "in Link review." if bad else None))

    stale = _reasons(summary, "stale implementation link") + _reasons(summary, "stale test link")
    checks.append(Check(
        "stale", "No stale evidence", "fail" if stale else "pass", details=stale,
        action="A stale link clears when its evidence changes. If it no longer applies (for example a task that "
               "implemented the old version), reject it in Link review." if stale else None))

    contradictions = _reasons(summary, "unresolved contradiction")
    texts = {f.finding_id: f.message for f in findings}
    checks.append(Check(
        "contradictions", "No contradictions between requirement, configuration, contract and UI",
        "fail" if contradictions else "pass",
        details=[f"{c.removeprefix('unresolved contradiction ')}: {texts.get(c.removeprefix('unresolved contradiction '), '')}"
                 for c in contradictions]))

    # A file a person confirmed as affected, or a direct item nobody decided on, must have changed. Undecided
    # indirect/possible candidates that stayed the same are only flagged: they were candidates, not instructions.
    required, undecided = set(), set()
    for it in items:
        if it.status == "not-affected" or not it.file:
            continue
        if before.get(it.file) is None or before.get(it.file) != after.get(it.file):
            continue
        name = f"{it.file} ({it.title})" if it.title != it.file else it.file
        if it.status == "confirmed" or it.category == "direct":
            required.add(f"unchanged since handoff ({it.status}, {it.category}): {name}")
        else:
            undecided.add(f"undecided {it.category} candidate, unchanged: {name}")
    changed = {i.file for i in items if i.file and before.get(i.file) is not None and before.get(i.file) != after.get(i.file)}
    checks.append(Check(
        "files", "Every file confirmed as affected was changed", "fail" if required else "pass",
        details=sorted(required) or [f"{len(changed)} impacted file(s) changed since the handoff: {', '.join(sorted(changed)) or 'none'}"],
        action="Change the file in HVE Core, or mark the impact item not affected if the change does not need it."
        if required else None))
    checks.append(Check(
        "candidates", "Undecided impact candidates", "warn" if undecided else "pass", blocking=False,
        details=sorted(undecided),
        action="Mark each candidate affected or not affected on the change page." if undecided else None))

    approved = not _reasons(summary, "requirement not approved") and not _reasons(summary, "stale approval")
    checks.append(Check(
        "approval", f"{req} approved by a person (content-hash bound)", "pass" if approved else "human",
        details=_reasons(summary, "stale approval") or ([] if approved else [f"{req} is not approved yet"]),
        action=None if approved else f"The product owner reviews and approves {req}. HVE Assurance never approves."))

    outdated = [f.message for f in findings if f.kind == "source-outdated" and requirement_id in (f.artifact_ids or [])]
    checks.append(Check(
        "source", "Source document states the new wording", "warn" if outdated else "pass", blocking=False,
        details=outdated, action="Update the BRD so it no longer states the superseded wording." if outdated else None))

    failing = [c for c in checks if c.blocking and c.status != "pass"]
    if not failing:
        verdict = "closed"
    elif all(c.status == "human" for c in failing):
        verdict = "awaiting-human"
    else:
        verdict = "open"
    return checks, verdict


def checks_as_dicts(checks: list[Check]) -> list[dict]:
    return [asdict(c) for c in checks]
