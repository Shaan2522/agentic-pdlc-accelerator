"""Trace investigator agent: examines the open traceability items and proposes, never decides.

Open items, after linking:
* proposed links (rule or AI ``VERIFIES`` test -> criterion, ``ADDRESSED_BY`` requirement -> HVE task);
* source acceptance criteria that no test verifies;
* orphan tests that verify no criterion.

With read-only tools (test source, plan steps, repository search, criteria) the agent submits:
* an assessment of each proposed link (supports / contradicts / insufficient) with cited evidence;
* a draft test for each untested criterion;
* an assessment of each orphan test (a matching criterion, or none).

``review()`` then checks the submission deterministically: every cited passage must appear at the cited
lines, links / criteria / tests must exist, and draft tests must parse, declare their criterion and import
only resolvable modules. Nothing is applied: link status stays a human decision, draft tests are never
written to the repository (HVE Core implements code), and everything is stored as ``proposed``.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field

from hve_assurance.agents.runtime import Agent, AgentRun, LLMBrain, NoArgs, Policy, ScriptedBrain, Tool
from hve_assurance.ai.offline import tokens
from hve_assurance.assurance.coverage import ACTIVE, FAILURE_WORDS
from hve_assurance.graph import mapping as m
from hve_assurance.ingest.code_scanner import _is_test_file, _resolve_module, _tests_in
from hve_assurance.models import utcnow
from hve_assurance.textnorm import find_quote, normalize

SYSTEM = """You are the Trace Investigator agent in a requirements-assurance tool. Links, coverage and tests have
already been computed deterministically. You investigate ONE open traceability item at a time and propose;
a human decides. The item and the evidence already fetched for it are in the user message. Use the tools only
when you need more evidence, then call submit once, filling only the list that matches the item:

* Proposed link -> link_assessments: does the evidence support the link, contradict it, or is it insufficient?
  A test supports a criterion only if it exercises the behaviour the criterion describes (same outcome, same
  conditions). Explain why in one or two sentences.
* Untested criterion -> test_stubs: search the code (search_repo, scope "code"; read_file) for an implementation,
  then draft ONE pytest test that verifies the criterion. The docstring must start with
  "Verifies: <criterion ID>." Import only modules that exist in the repository (or stdlib / pytest) and only
  names you have seen in them. If no implementation exists, mark the test with pytest.mark.skip and say so -
  never invent APIs. Call check_test_stub and fix every failed check before submitting.
* Orphan test -> orphan_tests: name a criterion only if the test really verifies it; otherwise criterion_id null
  and say what the test covers.

Citations: {path, line_start, line_end, quote}. The quote must be copied verbatim from those lines (the evidence
shows line numbers as "  12| text"; do not include the number or the bar). Never cite text you have not read.
Your submission is a proposal: deterministic checks and a human review follow."""

ITEM_TOOLS = {
    "link": {"get_criterion", "get_requirement", "read_test", "read_plan_step", "read_file", "search_repo"},
    "criterion": {"get_criterion", "get_requirement", "read_file", "search_repo", "check_test_stub"},
    "orphan": {"read_test", "find_criteria", "get_criterion", "read_file", "search_repo"},
}
ITEM_MAX_STEPS = {"link": 6, "criterion": 10, "orphan": 6}
ITEM_MAX_TOOL_CALLS = 16

TEXT_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".yaml", ".yml", ".json", ".md", ".ini", ".toml", ".cfg",
                 ".txt", ".html"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".pytest_cache", ".venv", "test-results"}
MAX_FILE_BYTES = 300_000
TEST_VERIFIES = "test verifies criterion"
REQ_ADDRESSED = "requirement addressed by HVE task"
STEP_REF = re.compile(r"\b(P\d+-T\d+)\b")
LINE_PREFIX = re.compile(r"^\s*\d+\| ?")
NEGATIVE_ASSERT = re.compile(r"\bnot\b|!=|\b4\d\d\b|\braises\b")


@dataclass(frozen=True)
class LinkView:
    """One trace link as stored (machine status merged with any human decision)."""

    src_key: str
    dst_key: str
    rel_type: str
    status: str
    confidence: float = 1.0
    evidence: str | None = None

    @property
    def key(self) -> str:
        return link_key(self.src_key, self.rel_type, self.dst_key)


def link_key(src_key: str, rel_type: str, dst_key: str) -> str:
    return f"{src_key}|{rel_type}|{dst_key}"


def _versionless(key: str) -> str:
    return key.rsplit("@v", 1)[0]


# ----------------------------------------------------------------------------------------- tool arguments


class CriterionArgs(BaseModel):
    criterion_id: str = Field(description="Acceptance criterion ID, e.g. as listed by list_open_items")


class RequirementArgs(BaseModel):
    requirement_id: str = Field(description="Requirement ID")


class TestArgs(BaseModel):
    test_id: str = Field(description="Test ID: <file>::<function>")


class PlanStepArgs(BaseModel):
    task_id: str = Field(description="HVE task ID")
    step_id: str = Field(description="Plan step ID, e.g. P01-T02")


class FileArgs(BaseModel):
    path: str = Field(description="Repository-relative path (or the requirements document path)")
    start: int = Field(1, ge=1, validation_alias=AliasChoices("start", "line_start"), description="First line (1-based)")
    end: int | None = Field(None, validation_alias=AliasChoices("end", "line_end"),
                            description="Last line (inclusive); at most 150 lines are returned")


class SearchArgs(BaseModel):
    pattern: str = Field(description="Case-insensitive regular expression or plain text")
    scope: Literal["code", "tests", "hve", "requirements", "all"] = Field(
        "all", description="code = non-test source files; hve = HVE RPI artifacts; requirements = BRD documents")


class TextArgs(BaseModel):
    text: str = Field(description="Behaviour to look for, e.g. a test name and docstring")


class StubArgs(BaseModel):
    criterion_id: str
    code: str = Field(description="Complete pytest module source")
    file: str = Field("tests/test_draft.py", description="Suggested repository path for the test file")


# ----------------------------------------------------------------------------------------- submission


class Citation(BaseModel):
    path: str
    line_start: int
    line_end: int | None = None
    quote: str = Field(description="Verbatim text from the cited lines")


class LinkAssessment(BaseModel):
    link_ref: str = Field(description="The ref from list_open_items, e.g. L1")
    verdict: Literal["supports", "contradicts", "insufficient"]
    rationale: str
    evidence: list[Citation] = Field(min_length=1, description="At least one passage you read that supports the verdict")


class DraftTest(BaseModel):
    criterion_id: str
    file: str = Field(description="Suggested repository path for the test file")
    code: str = Field(description="Complete pytest module source that passed check_test_stub")
    rationale: str
    implementation_found: bool = Field(False, description="Whether code implementing the behaviour was found")


class OrphanAssessment(BaseModel):
    test_id: str
    criterion_id: str | None = Field(None, description="Criterion the test verifies, or null if none does")
    rationale: str
    evidence: list[Citation] = Field(min_length=1, description="At least one passage you read (e.g. the test's assertion)")


class InvestigatorOutput(BaseModel):
    link_assessments: list[LinkAssessment] = Field(default_factory=list)
    test_stubs: list[DraftTest] = Field(default_factory=list)
    orphan_tests: list[OrphanAssessment] = Field(default_factory=list)
    notes: str = ""


# ----------------------------------------------------------------------------------------- the agent


class TraceInvestigator(Agent):
    name = "trace-investigator"
    system_prompt = SYSTEM
    output_model = InvestigatorOutput
    max_steps = 40
    max_tool_calls = 80

    def __init__(self, repo: Path | None, documents: list, requirements: list, scan, executions: list, steps: list,
                 links: list[LinkView]):
        self.repo = repo
        self.scan = scan
        self.files = self._load_files(repo, documents)
        self.doc_paths = {doc.path for doc in documents}
        self.requirements = {r.id: r for r in requirements if getattr(r.review_status, "value", r.review_status)
                             not in ("rejected", "superseded")}
        self.criteria = {ac.id: (rv, ac) for rv in self.requirements.values() for ac in rv.acceptance_criteria}
        self.tests = {t.id: t for t in scan.tests}
        self.outcomes: dict[str, str] = {}
        for ex in sorted(executions, key=lambda e: e.executed_at or ""):
            self.outcomes[ex.test_id] = ex.outcome
        self.steps = {(s.task_id, s.step_id): s for s in steps}

        active = [ln for ln in links if ln.status in ACTIVE]
        self.verifying: dict[str, list[tuple[str, str]]] = {}
        for ln in active:
            if ln.rel_type == m.VERIFIES:
                self.verifying.setdefault(_versionless(ln.dst_key), []).append(
                    (ln.src_key.removeprefix("TEST:"), ln.status))
        open_links = sorted((ln for ln in links if ln.status == "proposed" and self._describable(ln)),
                            key=lambda ln: ln.key)
        self.open_links = {f"L{i}": ln for i, ln in enumerate(open_links, 1)}
        self.untested = sorted(ac_id for ac_id, (_, ac) in self.criteria.items()
                               if ac.origin == "source" and ac_id not in self.verifying)
        tested = {t for pairs in self.verifying.values() for t, _ in pairs}
        self.orphans = sorted(t for t in self.tests if t not in tested)

    # ------------------------------------------------------------------ inputs
    @staticmethod
    def _load_files(repo: Path | None, documents: list) -> dict[str, str]:
        files: dict[str, str] = {}
        if repo is not None and repo.exists():
            for p in sorted(repo.rglob("*")):
                rel = p.relative_to(repo)
                if (p.is_file() and p.suffix.lower() in TEXT_SUFFIXES and not SKIP_DIRS & set(rel.parts)
                        and p.stat().st_size <= MAX_FILE_BYTES):
                    try:
                        files[rel.as_posix()] = p.read_text(encoding="utf-8")
                    except UnicodeDecodeError:
                        continue
        for doc in documents:
            files[doc.path] = doc.text
        return files

    def _describable(self, ln: LinkView) -> bool:
        if ln.rel_type == m.VERIFIES:
            return ln.src_key.removeprefix("TEST:") in self.tests and _versionless(ln.dst_key) in self.criteria
        if ln.rel_type == m.ADDRESSED_BY:
            return _versionless(ln.src_key) in self.requirements and ln.dst_key.startswith("TASK:")
        return False

    def _describe(self, ref: str, ln: LinkView) -> dict:
        base = {"ref": ref, "confidence": round(ln.confidence, 3), "machine_evidence": ln.evidence}
        if ln.rel_type == m.VERIFIES:
            return {**base, "relation": TEST_VERIFIES, "test_id": ln.src_key.removeprefix("TEST:"),
                    "criterion_id": _versionless(ln.dst_key)}
        step = STEP_REF.match(ln.evidence or "")
        return {**base, "relation": REQ_ADDRESSED, "requirement_id": _versionless(ln.src_key),
                "task_id": ln.dst_key.removeprefix("TASK:"), "step_id": step.group(1) if step else None}

    @staticmethod
    def _norm_path(path: str) -> str:
        return path.replace("\\", "/").strip().removeprefix("./")

    @staticmethod
    def _numbered(lines: list[str], start: int, end: int) -> str:
        return "\n".join(f"{i:>4}| {lines[i - 1]}" for i in range(start, end + 1))

    def _source(self, artifact) -> dict | None:
        p = artifact.source_pointer
        if p is None or not p.line_start:
            return None
        return {"path": p.document, "line_start": p.line_start, "line_end": p.line_end or p.line_start}

    # ------------------------------------------------------------------ tools (read-only)
    def list_open_items(self, _: NoArgs) -> dict:
        return {
            "proposed_links": [self._describe(ref, ln) for ref, ln in self.open_links.items()],
            "untested_criteria": [{"criterion_id": c, "requirement_id": self.criteria[c][0].id,
                                   "text": self.criteria[c][1].text} for c in self.untested],
            "orphan_tests": self.orphans,
        }

    def get_criterion(self, a: CriterionArgs) -> dict:
        if a.criterion_id not in self.criteria:
            return {"error": f"unknown criterion {a.criterion_id!r}"}
        rv, ac = self.criteria[a.criterion_id]
        return {"criterion_id": ac.id, "text": ac.text, "kind": ac.kind, "origin": ac.origin,
                "requirement_id": rv.id, "requirement_statement": rv.statement, "source": self._source(ac),
                "linked_tests": [{"test_id": t, "status": s} for t, s in self.verifying.get(ac.id, [])]}

    def get_requirement(self, a: RequirementArgs) -> dict:
        rv = self.requirements.get(a.requirement_id)
        if rv is None:
            return {"error": f"unknown requirement {a.requirement_id!r}"}
        return {"requirement_id": rv.id, "version": rv.version, "statement": rv.statement, "source": self._source(rv),
                "criteria": [{"criterion_id": ac.id, "text": ac.text} for ac in rv.acceptance_criteria]}

    def read_test(self, a: TestArgs) -> dict:
        t = self.tests.get(a.test_id)
        text = self.files.get(t.file) if t else None
        if t is None or text is None:
            return {"error": f"unknown test {a.test_id!r}"}
        lines = text.splitlines()
        fn = next((n for n in ast.walk(ast.parse(text))
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == t.name), None)
        start, end = (fn.lineno, fn.end_lineno or fn.lineno) if fn else (1, min(len(lines), 40))
        asserts = [{"line": n.lineno, "text": lines[n.lineno - 1].strip()}
                   for n in ast.walk(fn) if isinstance(n, ast.Assert)] if fn else []
        return {"test_id": t.id, "file": t.file, "name": t.name, "line_start": start, "line_end": end,
                "docstring": t.docstring, "declared_criteria": t.declared_criteria, "assertions": asserts,
                "imported_files": t.imported_files, "last_outcome": self.outcomes.get(t.id, "not run"),
                "code": self._numbered(lines, start, end)}

    def read_plan_step(self, a: PlanStepArgs) -> dict:
        step = self.steps.get((a.task_id, a.step_id))
        text = self.files.get(step.source) if step else None
        if step is None or text is None:
            return {"error": f"no plan step {a.step_id!r} in task {a.task_id!r}"}
        lines = text.splitlines()
        start = next((i for i, ln in enumerate(lines, 1) if re.search(rf"rpi:task\s+id={re.escape(a.step_id)}\b", ln)), None)
        if start is None:
            return {"error": f"{a.step_id} marker not found in {step.source}"}
        end = next((i - 1 for i in range(start + 1, len(lines) + 1) if "<!-- rpi:" in lines[i - 1]
                    or re.match(r"^#{1,3} ", lines[i - 1])), len(lines))
        end = min(end, start + 60)
        return {"task_id": a.task_id, "step_id": a.step_id, "path": step.source, "line_start": start, "line_end": end,
                "requirement_ids": step.requirement_ids, "text": self._numbered(lines, start, end)}

    def read_file(self, a: FileArgs) -> dict:
        path = self._norm_path(a.path)
        text = self.files.get(path)
        if text is None:
            return {"error": f"no readable file {path!r}; use search_repo to find paths"}
        lines = text.splitlines()
        start = min(a.start, max(len(lines), 1))
        end = min(a.end or start + 149, start + 149, len(lines))
        return {"path": path, "line_start": start, "line_end": end, "total_lines": len(lines),
                "text": self._numbered(lines, start, end) if lines else ""}

    def _in_scope(self, path: str, scope: str) -> bool:
        hve = path.startswith(".copilot-tracking/")
        doc = path in self.doc_paths
        if scope == "all":
            return True
        if scope == "requirements":
            return doc
        if scope == "hve":
            return hve
        if scope == "tests":
            return _is_test_file(path)
        return not (hve or doc or _is_test_file(path) or path.endswith(".md"))

    def search_repo(self, a: SearchArgs) -> dict:
        try:
            rx = re.compile(a.pattern, re.I)
        except re.error:
            rx = re.compile(re.escape(a.pattern), re.I)
        hits, total = [], 0
        for path, text in self.files.items():
            if not self._in_scope(path, a.scope):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    total += 1
                    if len(hits) < 40:
                        hits.append({"path": path, "line": n, "text": line.strip()[:200]})
        return {"pattern": a.pattern, "scope": a.scope, "total_hits": total, "hits": hits}

    def find_criteria(self, a: TextArgs) -> dict:
        want = tokens(a.text)
        scored = []
        for ac_id, (rv, ac) in self.criteria.items():
            have = tokens(ac.text)
            shared = sorted(want & have)
            if shared:
                scored.append({"criterion_id": ac_id, "requirement_id": rv.id, "text": ac.text,
                               "shared_terms": shared, "score": round(len(shared) / max(len(have), 1), 3)})
        scored.sort(key=lambda c: (-len(c["shared_terms"]), -c["score"], c["criterion_id"]))
        return {"candidates": scored[:5]}

    def check_test_stub(self, a: StubArgs) -> dict:
        checks = self.stub_checks(a.criterion_id, a.file, a.code)
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    def tools(self) -> list[Tool]:
        allowed = getattr(self, "_allowed_tools", None)
        return [t for t in self._all_tools() if allowed is None or t.name in allowed]

    # ------------------------------------------------------------------ LLM: one focused conversation per item
    def run(self, goal: str, brain: LLMBrain | ScriptedBrain) -> AgentRun:
        """The scripted policy covers all items in one pass. An LLM investigates each item in its own short
        conversation, seeded with the evidence for that item: context (and token use) stays bounded, and a
        failure costs one item, not the whole investigation."""
        if not isinstance(brain, LLMBrain):
            return super().run(goal, brain)
        items = self.list_open_items(None)
        work = ([("link", i) for i in items["proposed_links"]]
                + [("criterion", c) for c in items["untested_criteria"]]
                + [("orphan", t) for t in items["orphan_tests"]])
        combined = AgentRun(agent=self.name, goal=goal, brain=brain.label)
        merged = InvestigatorOutput()
        failed: list[str] = []
        saved = (self.max_steps, self.max_tool_calls)
        try:
            for n, (kind, item) in enumerate(work, 1):
                label, brief, context = self._brief(kind, item)
                combined.add("note", content=f"Item {n}/{len(work)}: {label}",
                             result=json.dumps(context, ensure_ascii=False)[:6000])
                self._allowed_tools = ITEM_TOOLS[kind]
                self.max_steps, self.max_tool_calls = ITEM_MAX_STEPS[kind], ITEM_MAX_TOOL_CALLS
                sub = super().run(brief, brain.fresh())
                for st in sub.steps[:-1]:                     # the sub-run's closing note is replaced below
                    combined.add(st.kind, content=st.content, tool=st.tool, args=st.args, result=st.result, ms=st.ms)
                for attr in ("tool_calls", "llm_calls", "cache_hits", "tokens"):
                    setattr(combined, attr, getattr(combined, attr) + getattr(sub, attr))
                if sub.status != "completed" or not sub.output:
                    failed.append(label)
                    combined.add("note", content=f"{label}: {sub.status}" + (f" ({sub.error})" if sub.error else ""))
                    if sub.error and ("RateLimit" in sub.error or "quota" in sub.error.lower()):
                        failed += [self._brief(k, i)[0] for k, i in work[n:]]
                        combined.add("note", content="Stopped: provider quota exhausted; remaining items not investigated.")
                        break
                    continue
                self._merge(merged, kind, item, InvestigatorOutput.model_validate(sub.output))
        finally:
            self.max_steps, self.max_tool_calls = saved
            self._allowed_tools = None
        merged.notes = (f"Investigated {len(work) - len(failed)} of {len(work)} item(s) one at a time."
                        + (f" Not completed: {'; '.join(failed)}." if failed else ""))
        combined.output = {**merged.model_dump(mode="json"), "not_investigated": failed}
        combined.status = "completed" if len(failed) < len(work) or not work else "failed"
        if failed and combined.status == "completed":
            combined.add("note", content=f"{len(failed)} item(s) were not completed; they stay open for a human.")
        combined.finished_at = utcnow().isoformat()
        combined.add("note", content=f"{combined.status}: {len(work) - len(failed)}/{len(work)} items, "
                                     f"{combined.tool_calls} tool calls, {combined.llm_calls} LLM calls")
        if combined.status == "failed":
            combined.error = "no item could be investigated"
        return combined

    def _brief(self, kind: str, item) -> tuple[str, str, dict]:
        if kind == "link" and item["relation"] == TEST_VERIFIES:
            label = f"{item['ref']}: {item['test_id']} verifies {item['criterion_id']}"
            context = {"test": self.read_test(TestArgs(test_id=item["test_id"])),
                       "criterion": self.get_criterion(CriterionArgs(criterion_id=item["criterion_id"]))}
        elif kind == "link":
            label = f"{item['ref']}: {item['requirement_id']} addressed by {item['task_id']}"
            context = {"requirement": self.get_requirement(RequirementArgs(requirement_id=item["requirement_id"]))}
            if item.get("step_id"):
                context["plan_step"] = self.read_plan_step(PlanStepArgs(task_id=item["task_id"], step_id=item["step_id"]))
        elif kind == "criterion":
            label = f"untested criterion {item['criterion_id']}"
            crit = self.get_criterion(CriterionArgs(criterion_id=item["criterion_id"]))
            terms = sorted(tokens(crit.get("text", "")), key=lambda t: (-len(t), t))[:4]
            searched = {t: [f"{h['path']}:{h['line']}" for h in self.search_repo(
                SearchArgs(pattern=re.escape(t), scope="code"))["hits"][:8]] for t in terms}
            context = {"criterion": crit, "code_search_by_term": searched,
                       "existing_test_files": sorted({t.file for t in self.scan.tests}),
                       "hint": "The code search above already ran; search at most twice more, then draft the test."}
        else:
            label = f"orphan test {item}"
            test = self.read_test(TestArgs(test_id=item))
            context = {"test": test, "candidate_criteria":
                       self.find_criteria(TextArgs(text=f"{test.get('name', '')} {test.get('docstring') or ''}"))}
        if kind == "link":
            task = f"Assess proposed link {item['ref']} and submit it in link_assessments (link_ref {item['ref']})."
        elif kind == "criterion":
            task = "Draft a test for this untested criterion and submit it in test_stubs."
        else:
            task = "Assess this orphan test and submit it in orphan_tests."
        item_json = json.dumps(item, ensure_ascii=False)
        brief = (f"{task}\n\nItem: {item_json}\n\nEvidence already fetched:\n"
                 f"{json.dumps(context, ensure_ascii=False, indent=1)[:9000]}")
        return label, brief, context

    @staticmethod
    def _merge(merged: InvestigatorOutput, kind: str, item, out: InvestigatorOutput) -> None:
        """Keep only what the sub-run was asked about (a model cannot smuggle in other items)."""
        if kind == "link":
            merged.link_assessments += [a for a in out.link_assessments if a.link_ref.strip() == item["ref"]][:1]
        elif kind == "criterion":
            merged.test_stubs += [s for s in out.test_stubs if s.criterion_id == item["criterion_id"]][:1]
        else:
            merged.orphan_tests += [o for o in out.orphan_tests if o.test_id == item][:1]

    def _all_tools(self) -> list[Tool]:
        return [
            Tool("list_open_items", "Proposed links, untested acceptance criteria and orphan tests.", NoArgs,
                 self.list_open_items),
            Tool("get_criterion", "An acceptance criterion: text, requirement, source lines, linked tests.",
                 CriterionArgs, self.get_criterion),
            Tool("get_requirement", "A requirement: statement, source lines, criteria.", RequirementArgs,
                 self.get_requirement),
            Tool("read_test", "A test's source with line numbers, assertions, imports and last JUnit outcome.",
                 TestArgs, self.read_test),
            Tool("read_plan_step", "An HVE plan step's text with line numbers.", PlanStepArgs, self.read_plan_step),
            Tool("read_file", "Read lines of a repository file or the requirements document.", FileArgs,
                 self.read_file),
            Tool("search_repo", "Regex search over repository files (code, tests, HVE artifacts) and documents.",
                 SearchArgs, self.search_repo),
            Tool("find_criteria", "Acceptance criteria that share terms with a behaviour description.", TextArgs,
                 self.find_criteria),
            Tool("check_test_stub", "Deterministic checks for a draft test (parses, declares the criterion, "
                 "imports resolve, no clash with existing tests).", StubArgs, self.check_test_stub),
        ]

    # ------------------------------------------------------------------ deterministic verification
    def stub_checks(self, criterion_id: str, file: str, code: str) -> list[dict]:
        checks: list[dict] = []

        def add(name: str, ok: bool, detail: str = "") -> None:
            checks.append({"check": name, "ok": bool(ok), "detail": detail})

        add("targets an untested source criterion", criterion_id in self.untested,
            "" if criterion_id in self.untested else f"{criterion_id} is not an untested source criterion")
        path = self._norm_path(file)
        add("test file path", _is_test_file(path) and ".." not in path.split("/") and not Path(path).is_absolute(),
            path)
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            add("parses as Python", False, f"line {exc.lineno}: {exc.msg}")
            return checks
        add("parses as Python", True)
        found = _tests_in(self.repo or Path("."), path, code, "draft")
        add("defines a test function", bool(found), ", ".join(t.name for t in found))
        add(f"declares {criterion_id}", any(criterion_id in t.declared_criteria for t in found),
            'start the docstring with "Verifies: <criterion ID>."')
        unresolved = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [al.name for al in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                modules = [node.module]
            else:
                continue
            for mod in modules:
                top = mod.split(".")[0]
                if top in sys.stdlib_module_names or top == "pytest":
                    continue
                if self.repo is None or not _resolve_module(self.repo, mod):
                    unresolved.append(mod)
        add("imports resolve (stdlib, pytest or repository modules)", not unresolved, ", ".join(unresolved))
        existing = {t.name for t in self.scan.tests if t.file == path}
        clash = [t.name for t in found if t.name in existing]
        add("does not replace an existing test", not clash, ", ".join(clash))
        return checks

    def verify_citation(self, c: Citation) -> dict:
        path = self._norm_path(c.path)
        # our own tools show lines as "  12| text": a copied prefix is formatting, not part of the quote
        quote = "\n".join(LINE_PREFIX.sub("", ln) for ln in c.quote.splitlines()).strip()
        out = {"path": path, "line_start": c.line_start, "line_end": c.line_end or c.line_start, "quote": quote}
        text = self.files.get(path)
        if text is None:
            return {**out, "verified": False, "reason": "file not found"}
        lines = text.splitlines()
        start, end = c.line_start, max(c.line_end or c.line_start, c.line_start)
        if start < 1 or start > len(lines):
            return {**out, "verified": False, "reason": "lines out of range"}
        if len(normalize(quote).strip()) < 8:
            return {**out, "verified": False, "reason": "quote too short to verify"}
        window = "\n".join(lines[max(0, start - 3):min(len(lines), end + 2)])
        ok = find_quote(window, quote) is not None
        return {**out, "verified": ok, "reason": None if ok else "quote not found at the cited lines"}

    def review(self, output: dict | None) -> dict:
        """Check the submission; returns proposals (all ``proposed``) and the items that were dropped."""
        if not output:
            return {"proposals": [], "dropped": [], "summary": {}}
        sub = InvestigatorOutput.model_validate(output)
        proposals: list[dict] = []
        dropped: list[str] = []
        seen: set[tuple[str, str]] = set()

        def keep(kind: str, subject: str) -> bool:
            if (kind, subject) in seen:
                dropped.append(f"duplicate {kind} for {subject}")
                return False
            seen.add((kind, subject))
            return True

        for la in sub.link_assessments:
            ln = self.open_links.get(la.link_ref.strip())
            if ln is None:
                dropped.append(f"link assessment for unknown ref {la.link_ref!r}")
                continue
            if not keep("link-assessment", ln.key):
                continue
            evidence = [self.verify_citation(c) for c in la.evidence]
            d = self._describe(la.link_ref.strip(), ln)
            title = (f"{d['test_id']} verifies {d['criterion_id']}" if d["relation"] == TEST_VERIFIES
                     else f"{d['requirement_id']} addressed by {d['task_id']}")
            proposals.append({"kind": "link-assessment", "subject_key": ln.key, "title": title,
                              "verdict": la.verdict, "rationale": la.rationale.strip(), "evidence": evidence,
                              "verified": bool(evidence) and all(e["verified"] for e in evidence),
                              "link": {"src_key": ln.src_key, "rel_type": ln.rel_type, "dst_key": ln.dst_key,
                                       "relation": d["relation"]}})

        for st in sub.test_stubs:
            if st.criterion_id not in self.criteria:
                dropped.append(f"draft test for unknown criterion {st.criterion_id!r}")
                continue
            if not keep("test-stub", st.criterion_id):
                continue
            checks = self.stub_checks(st.criterion_id, st.file, st.code)
            rv, ac = self.criteria[st.criterion_id]
            proposals.append({"kind": "test-stub", "subject_key": st.criterion_id,
                              "title": f"Draft test for {st.criterion_id}", "verdict": "draft",
                              "rationale": st.rationale.strip(), "evidence": [], "checks": checks,
                              "verified": all(c["ok"] for c in checks), "criterion_id": st.criterion_id,
                              "requirement_id": rv.id, "criterion_text": ac.text, "file": self._norm_path(st.file),
                              "code": st.code, "implementation_found": st.implementation_found})

        for oa in sub.orphan_tests:
            if oa.test_id not in self.tests:
                dropped.append(f"orphan assessment for unknown test {oa.test_id!r}")
                continue
            if oa.criterion_id is not None and oa.criterion_id not in self.criteria:
                dropped.append(f"orphan assessment names unknown criterion {oa.criterion_id!r}")
                continue
            if not keep("orphan-test", oa.test_id):
                continue
            evidence = [self.verify_citation(c) for c in oa.evidence]
            proposals.append({"kind": "orphan-test", "subject_key": oa.test_id, "title": oa.test_id,
                              "verdict": "matches-criterion" if oa.criterion_id else "no-matching-criterion",
                              "criterion_id": oa.criterion_id, "rationale": oa.rationale.strip(),
                              "evidence": evidence,
                              "verified": bool(evidence) and all(e["verified"] for e in evidence)})

        summary = {k: sum(1 for p in proposals if p["kind"] == k)
                   for k in ("link-assessment", "test-stub", "orphan-test")}
        summary["dropped"] = len(dropped)
        return {"proposals": proposals, "dropped": dropped, "summary": summary}

    # ------------------------------------------------------------------ deterministic procedure (offline)
    def policy(self) -> Policy:
        items = (yield "List the open traceability items.", [("list_open_items", {})])[0]
        links, stubs, orphans = [], [], []
        for item in items["proposed_links"]:
            if item["relation"] == TEST_VERIFIES:
                test, crit = yield (f"Read {item['test_id']} and criterion {item['criterion_id']}.",
                                    [("read_test", {"test_id": item["test_id"]}),
                                     ("get_criterion", {"criterion_id": item["criterion_id"]})])
                links.append(_judge_test_link(item, test, crit))
            elif item.get("step_id"):
                req, step = yield (f"Read {item['requirement_id']} and plan step {item['step_id']}.",
                                   [("get_requirement", {"requirement_id": item["requirement_id"]}),
                                    ("read_plan_step", {"task_id": item["task_id"], "step_id": item["step_id"]})])
                links.append(_judge_plan_link(item, req, step))
            else:
                links.append(LinkAssessment(link_ref=item["ref"], verdict="insufficient",
                                            rationale="The proposal names no plan step to compare against.").model_dump())

        for c in items["untested_criteria"]:
            crit = (yield f"Look for an implementation of {c['criterion_id']}.",
                    [("get_criterion", {"criterion_id": c["criterion_id"]})])[0]
            terms = sorted(tokens(crit["text"]), key=lambda t: (-len(t), t))[:3]
            results = yield (f"Search the code for {', '.join(terms)}.",
                             [("search_repo", {"pattern": re.escape(t), "scope": "code"}) for t in terms])
            per_file: dict[str, set[str]] = {}
            for term, res in zip(terms, results):
                for h in res.get("hits", []):
                    per_file.setdefault(h["path"], set()).add(term)
            candidates = sorted(p for p, ts in per_file.items() if len(ts) >= 2)
            file = _draft_file(crit["requirement_id"], self.scan)
            code = _draft_code(crit, terms, candidates)
            check = (yield "Check the draft test.", [("check_test_stub", {"criterion_id": crit["criterion_id"],
                                                                          "code": code, "file": file})])[0]
            stubs.append(DraftTest(
                criterion_id=crit["criterion_id"], file=file, code=code, implementation_found=bool(candidates),
                rationale=(f"No test verifies {crit['criterion_id']}. "
                           + (f"Candidate implementation: {', '.join(candidates)}; complete the arrange/act steps."
                              if candidates else f"No code file mentions two or more of: {', '.join(terms)}. The "
                              "behaviour appears unimplemented, so the draft is skipped until an HVE task implements it.")
                           + ("" if check["ok"] else " Some checks failed.")).strip()).model_dump())

        for tid in items["orphan_tests"]:
            test = (yield f"Read orphan test {tid}.", [("read_test", {"test_id": tid})])[0]
            behaviour = f"{test['name']} {test.get('docstring') or ''}"
            found = (yield "Look for a criterion it could verify.", [("find_criteria", {"text": behaviour})])[0]
            best = next((c for c in found["candidates"] if len(c["shared_terms"]) >= 3), None)
            first = (test.get("assertions") or [{"line": test["line_start"], "text": ""}])[0]
            evidence = [Citation(path=test["file"], line_start=first["line"], quote=first["text"])] if first["text"] else []
            orphans.append(OrphanAssessment(
                test_id=tid, criterion_id=best["criterion_id"] if best else None, evidence=evidence,
                rationale=(f"Shares {', '.join(best['shared_terms'])} with {best['criterion_id']}." if best else
                           "No acceptance criterion describes this behaviour (fewer than three shared terms with "
                           "any criterion). Add a requirement for it, or record the test as outside the "
                           "requirement baseline.")).model_dump())

        yield (f"Assessed {len(links)} link(s), drafted {len(stubs)} test(s), reviewed {len(orphans)} orphan(s)."), [
            ("submit", {"link_assessments": links, "test_stubs": stubs, "orphan_tests": orphans,
                        "notes": "offline policy: polarity and term-overlap checks"})]


# ----------------------------------------------------------------------------------------- offline judgement helpers


def _judge_test_link(item: dict, test: dict, crit: dict) -> dict:
    """Generic rule: a test supports a criterion when they describe the same outcome polarity
    (success vs failure) and share at least two terms."""
    if "error" in test or "error" in crit:
        return LinkAssessment(link_ref=item["ref"], verdict="insufficient",
                              rationale="The test or criterion could not be read.").model_dump()
    asserts = " ".join(a["text"] for a in test["assertions"])
    described = f"{test['name'].replace('_', ' ')} {test.get('docstring') or ''}"
    crit_fail = bool(FAILURE_WORDS.search(crit["text"]))
    test_fail = bool(FAILURE_WORDS.search(described) or NEGATIVE_ASSERT.search(asserts))
    shared = sorted(tokens(crit["text"]) & tokens(described))
    if len(shared) < 2:
        verdict = "insufficient"
    else:
        verdict = "supports" if crit_fail == test_fail else "contradicts"
    outcome = {True: "a failure / rejection", False: "a success"}
    rationale = (f"The criterion describes {outcome[crit_fail]} and the test asserts {outcome[test_fail]}; "
                 f"shared terms: {', '.join(shared) or 'none'}.")
    evidence = [Citation(path=test["file"], line_start=a["line"], quote=a["text"]) for a in test["assertions"][:2]]
    if crit.get("source"):
        s = crit["source"]
        evidence.append(Citation(path=s["path"], line_start=s["line_start"], line_end=s["line_end"], quote=crit["text"]))
    return LinkAssessment(link_ref=item["ref"], verdict=verdict, rationale=rationale, evidence=evidence).model_dump()


def _judge_plan_link(item: dict, req: dict, step: dict) -> dict:
    """Generic rule: the plan step addresses the requirement when one of its lines shares >= 3 terms with it."""
    if "error" in req or "error" in step:
        return LinkAssessment(link_ref=item["ref"], verdict="insufficient",
                              rationale="The requirement or plan step could not be read.").model_dump()
    want = tokens(req["statement"])
    best = (0, None, "")
    for row in step["text"].splitlines():
        n, _, line = row.partition("| ")
        line = line.strip()
        clean = re.sub(r"^[*\-#\s\[\]x]*", "", line).replace("**", "").strip()
        shared = len(want & tokens(clean))
        if shared > best[0] and len(clean) >= 8:
            best = (shared, int(n), clean)
    if best[0] < 3:
        return LinkAssessment(link_ref=item["ref"], verdict="insufficient",
                              rationale=f"No line of {item['step_id']} shares three or more terms with the requirement.",
                              ).model_dump()
    evidence = [Citation(path=step["path"], line_start=best[1], quote=best[2])]
    if req.get("source"):
        s = req["source"]
        evidence.append(Citation(path=s["path"], line_start=s["line_start"], line_end=s["line_end"],
                                 quote=req["statement"]))
    return LinkAssessment(link_ref=item["ref"], verdict="supports", evidence=evidence,
                          rationale=(f"{item['step_id']} of {item['task_id']} restates the requirement "
                                     f"({best[0]} shared terms) but does not cite its ID.")).model_dump()


def _draft_file(requirement_id: str, scan) -> str:
    """Put the draft beside existing tests (their most common directory)."""
    dirs = [t.file.rsplit("/", 1)[0] for t in scan.tests if "/" in t.file]
    folder = max(set(dirs), key=dirs.count) if dirs else "tests"
    slug = re.sub(r"[^a-z0-9]+", "_", requirement_id.lower()).strip("_")
    return f"{folder}/test_{slug}_draft.py"


def _draft_code(crit: dict, terms: list[str], candidates: list[str]) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", crit["text"].lower()) if w not in {"a", "an", "the", "is", "are", "of"}]
    name = "test_" + "_".join(words[:7])
    reason = ("Draft by the trace-investigator agent: complete the arrange/act steps before enabling."
              if candidates else "Draft by the trace-investigator agent: no implementation found in the repository.")
    where = (f"    # Candidate implementation: {', '.join(candidates)}\n" if candidates else
             f"    # No code file mentions two or more of: {', '.join(terms)}. Implement the behaviour first (HVE task).\n")
    return (
        "import pytest\n\n\n"
        f"@pytest.mark.skip(reason={reason!r})\n"
        f"def {name}():\n"
        f'    """Verifies: {crit["criterion_id"]}. {crit["text"]}"""\n'
        f"    # Requirement {crit['requirement_id']}: {crit['requirement_statement']}\n"
        f"{where}"
        "    # Arrange: set up the precondition.\n"
        "    # Act: perform the action under test.\n"
        f"    # Assert: {crit['text']}\n"
        '    pytest.fail("Draft test: not implemented yet.")\n'
    )
