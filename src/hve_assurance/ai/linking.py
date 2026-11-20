"""Trace-link generation (spec Feature 8).

Evidence hierarchy, strongest first:

1. Exact stable ID          - plan ``Requirements:`` REQ IDs, test-declared AC IDs, review scope -> VERIFIED
2. Explicit metadata        - plan ``References:`` (planned -> PROPOSED), changes ``Files:`` (-> CONFIRMED)
3. Repository evidence      - git commits naming the task, test imports, JUnit executions   -> VERIFIED
4./5. Rule / semantic       - provider recommendations for items without IDs                 -> PROPOSED
6. Human confirmation       - UI only (PROPOSED -> CONFIRMED / REJECTED)

Semantic similarity proposes a link; it never proves it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from hve_assurance.ai.llm import LLMProvider
from hve_assurance.ai.schemas import LinkText
from hve_assurance.graph import mapping as m
from hve_assurance.ids import finding_id
from hve_assurance.ingest.code_scanner import RepoScan
from hve_assurance.ingest.git_parser import Commit
from hve_assurance.ingest.hve_parser import HVEParseResult
from hve_assurance.models import Finding, LinkStatus, RequirementVersion, Severity, TestExecution, TraceLink


@dataclass
class EvidenceBundle:
    requirements: list[RequirementVersion]          # current versions
    hve: HVEParseResult
    scan: RepoScan
    executions: list[TestExecution]
    commits: list[Commit] | None


@dataclass
class LinkingResult:
    links: list[TraceLink] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def by_type(self, rel_type: str) -> list[TraceLink]:
        return [link for link in self.links if link.rel_type == rel_type]


class _Links:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str, str], TraceLink] = {}
        self.findings: list[Finding] = []

    def add(self, link: TraceLink) -> None:
        key = (link.source_id, link.target_id, link.rel_type)
        existing = self.items.get(key)
        rank = {LinkStatus.PROPOSED: 0, LinkStatus.CONFIRMED: 1, LinkStatus.VERIFIED: 2}
        if existing is None or rank.get(link.status, -1) > rank.get(existing.status, -1):
            self.items[key] = link
        elif existing.evidence and link.evidence and link.evidence not in existing.evidence:
            existing.evidence = f"{existing.evidence}; {link.evidence}"

    def warn(self, kind: str, message: str, artifacts: list[str], severity: Severity = Severity.LOW) -> None:
        self.findings.append(Finding(finding_id=finding_id("LINK", kind, message), kind=kind, message=message,
                                     severity=severity, artifact_ids=artifacts))


def _git_backed(commits: list[Commit] | None, task_id: str, path: str, step_id: str | None = None) -> Commit | None:
    for c in commits or []:
        if path in c.files and c.mentions(task_id) and (step_id is None or step_id in c.step_refs or not c.step_refs):
            return c
    return None


def build_links(bundle: EvidenceBundle, provider: LLMProvider) -> LinkingResult:
    L = _Links()
    reqs = {r.id: r for r in bundle.requirements}
    acs = {ac.id: (r, ac) for r in bundle.requirements for ac in r.acceptance_criteria}
    code_paths = {c.path for c in bundle.scan.code}
    test_ids = {t.id for t in bundle.scan.tests}
    tasks = {t.id: t for t in bundle.hve.tasks}

    # ---- 1. exact IDs -------------------------------------------------------------------
    for step in bundle.hve.steps:
        for rid in step.requirement_ids:
            if rid not in reqs:
                L.warn("unknown-requirement-reference", f"{step.id} references unknown requirement {rid}.", [step.id])
                continue
            L.add(TraceLink(source_id=reqs[rid].key, target_id=m.task_key(step.task_id), rel_type=m.ADDRESSED_BY,
                            link_source="exact-id", status=LinkStatus.VERIFIED, confidence=1.0,
                            evidence=f"{step.source} {step.step_id} Requirements: {rid}", creator="hve-parser"))

    for test in bundle.scan.tests:
        for ac_id in test.declared_criteria:
            if ac_id not in acs:
                L.warn("unknown-criterion-reference", f"{test.id} declares unknown criterion {ac_id}.", [test.id])
                continue
            rv, _ = acs[ac_id]
            L.add(TraceLink(source_id=m.test_key(test.id), target_id=m.ac_key(ac_id, rv.version),
                            rel_type=m.VERIFIES, link_source="exact-id", status=LinkStatus.VERIFIED,
                            evidence=f"{test.file}: declares {ac_id}", creator="code-scanner"))

    for rf in bundle.hve.review_findings:
        for rid in rf.requirement_ids:
            if rid in reqs:
                L.add(TraceLink(source_id=m.review_key(rf.id), target_id=reqs[rid].key, rel_type=m.CONCERNS,
                                link_source="exact-id", status=LinkStatus.VERIFIED,
                                evidence=f"{rf.source} {rf.finding_id} Related scope", creator="hve-parser"))
            else:
                L.warn("unknown-requirement-reference", f"{rf.id} references unknown requirement {rid}.", [rf.id])

    # ---- 2./3. metadata + repository evidence ---------------------------------------------
    def missing_file(path: str, origin: str) -> bool:
        if path in code_paths:
            return False
        L.warn("missing-file", f"{origin} references {path}, which is not in the repository scan.", [origin])
        return True

    for step in bundle.hve.steps:
        L.add(TraceLink(source_id=m.task_key(step.task_id), target_id=m.step_key(step.id), rel_type=m.HAS_PLAN_STEP,
                        link_source="metadata", status=LinkStatus.VERIFIED, evidence=step.source, creator="hve-parser"))
        for path in dict.fromkeys(step.referenced_files + step.changed_files):
            if missing_file(path, step.id):
                continue
            commit = _git_backed(bundle.commits, step.task_id, path, step.step_id)
            if commit:
                status, src, ev = LinkStatus.VERIFIED, "repo-evidence", f"git {commit.sha[:8]}: {commit.subject}"
            elif path in step.changed_files:
                status, src, ev = LinkStatus.CONFIRMED, "metadata", "listed in HVE changes record"
            else:
                status, src, ev = LinkStatus.PROPOSED, "metadata", "planned in References only; no change recorded"
            L.add(TraceLink(source_id=m.step_key(step.id), target_id=m.code_key(path), rel_type=m.MODIFIES,
                            link_source=src, status=status, evidence=ev, creator="hve-parser",
                            confidence=0.5 if status == LinkStatus.PROPOSED else 1.0))

    for task in tasks.values():
        for path in task.changed_files:
            if missing_file(path, task.id):
                continue
            commit = _git_backed(bundle.commits, task.id, path)
            status = LinkStatus.VERIFIED if commit else LinkStatus.CONFIRMED
            L.add(TraceLink(source_id=m.task_key(task.id), target_id=m.code_key(path), rel_type=m.TOUCHES_FILE,
                            link_source="repo-evidence" if commit else "metadata", status=status,
                            evidence=f"git {commit.sha[:8]}: {commit.subject}" if commit else "HVE changes record",
                            creator="hve-parser"))

    for test in bundle.scan.tests:
        for path in test.imported_files:
            if path in code_paths:
                L.add(TraceLink(source_id=m.test_key(test.id), target_id=m.code_key(path), rel_type=m.TESTS,
                                link_source="repo-evidence", status=LinkStatus.VERIFIED,
                                evidence=f"{test.file} imports {path}", creator="code-scanner"))

    for ex in bundle.executions:
        if ex.test_id not in test_ids:
            L.warn("unresolved-execution", f"JUnit result {ex.test_id} matches no scanned test.", [ex.id])
            continue
        L.add(TraceLink(source_id=ex.id, target_id=m.test_key(ex.test_id), rel_type=m.EXECUTES,
                        link_source="repo-evidence", status=LinkStatus.VERIFIED,
                        evidence=f"{ex.report}: {ex.outcome}", creator="junit-parser"))

    # ---- 4./5. rule / semantic recommendations (always PROPOSED) --------------------------------
    untagged_tests = [t for t in bundle.scan.tests if not t.declared_criteria]
    ac_targets = [LinkText(id=ac.id, text=ac.text) for _, ac in acs.values()]
    sources = [LinkText(id=t.id, text=f"{t.name} {t.docstring or ''}") for t in untagged_tests]
    for cand in provider.recommend_links(sources, ac_targets, purpose="test verifies acceptance criterion"):
        if cand.target_id not in acs or cand.source_id not in test_ids:
            continue      # never trust IDs the provider made up
        rv, _ = acs[cand.target_id]
        L.add(TraceLink(source_id=m.test_key(cand.source_id), target_id=m.ac_key(cand.target_id, rv.version),
                        rel_type=m.VERIFIES, link_source=provider.link_source, status=LinkStatus.PROPOSED,
                        confidence=cand.score, evidence=cand.rationale, creator=provider.name))

    untraced_steps = [s for s in bundle.hve.steps if not s.requirement_ids]
    req_targets = [LinkText(id=r.id, text=r.statement) for r in bundle.requirements]
    step_sources = [LinkText(id=s.id, text=" ".join([s.title or "", *s.goals, *s.requirement_text]))
                    for s in untraced_steps]
    steps_by_id = {s.id: s for s in untraced_steps}
    for cand in provider.recommend_links(step_sources, req_targets, purpose="plan step addresses requirement"):
        if cand.target_id not in reqs or cand.source_id not in steps_by_id:
            continue
        step = steps_by_id[cand.source_id]
        L.add(TraceLink(source_id=reqs[cand.target_id].key, target_id=m.task_key(step.task_id),
                        rel_type=m.ADDRESSED_BY, link_source=provider.link_source, status=LinkStatus.PROPOSED,
                        confidence=cand.score, evidence=f"{step.step_id}: {cand.rationale}", creator=provider.name))

    # orphan tests: no VERIFIES link of any kind
    linked_tests = {k[0] for k in L.items if k[2] == m.VERIFIES}
    for t in bundle.scan.tests:
        if m.test_key(t.id) not in linked_tests:
            L.warn("orphan-test", f"Test {t.id} is not linked to any acceptance criterion.", [t.id])

    return LinkingResult(list(L.items.values()), L.findings)
