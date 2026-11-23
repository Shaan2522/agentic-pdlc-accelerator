"""End-to-end orchestration (spec §5).

ingest BRD -> extract -> ingest HVE artifacts, code, tests, JUnit, git -> link -> graph -> RTM
(-> step 6: change, impact, package).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from hve_assurance.ai.extraction import ExtractionResult, extract_requirements
from hve_assurance.ai.linking import EvidenceBundle, LinkingResult, build_links
from hve_assurance.ai.llm import LLMProvider
from hve_assurance.assurance import quality, rtm
from hve_assurance.assurance.change_package import build_package, render_markdown
from hve_assurance.assurance.impact import ImpactReport, analyse_impact
from hve_assurance.assurance.versioning import ChangeDiff, apply_change_request
from hve_assurance.hashing import hash_requirement_version
from hve_assurance.ingest.cr_parser import ParsedChangeRequest, parse_change_request
from hve_assurance.models import RequirementVersion, ReviewStatus
from hve_assurance.assurance.contradictions import check_consistency, extract_constraints
from hve_assurance.assurance.coverage import coverage_report
from hve_assurance.config import REPO_ROOT
from hve_assurance.graph import mapping
from hve_assurance.graph.store import GraphStore
from hve_assurance.ids import finding_id
from hve_assurance.ingest.brd_parser import BRDDocument, parse_brd
from hve_assurance.ingest.code_scanner import RepoScan, scan_repo
from hve_assurance.ingest.git_parser import read_git_log
from hve_assurance.ingest.hve_parser import HVEParseResult, parse_hve_artifacts
from hve_assurance.ingest.junit_parser import parse_junit
from hve_assurance.models import Finding, Severity, TestExecution


@dataclass
class AssuranceRun:
    dataset: Path
    repo: Path | None = None
    documents: list[BRDDocument] = field(default_factory=list)
    extraction: ExtractionResult = field(default_factory=ExtractionResult)
    hve: HVEParseResult = field(default_factory=HVEParseResult)
    scan: RepoScan = field(default_factory=RepoScan)
    executions: list[TestExecution] = field(default_factory=list)
    git_commits: int | None = None
    linking: LinkingResult = field(default_factory=LinkingResult)
    findings: list[Finding] = field(default_factory=list)
    quality: list[quality.QualityResult] = field(default_factory=list)
    changes: list = field(default_factory=list)
    agent_runs: list = field(default_factory=list)
    rtm_rows: list[rtm.RTMRow] = field(default_factory=list)
    summaries: list[rtm.RequirementSummary] = field(default_factory=list)
    outputs: dict[str, Path] = field(default_factory=dict)


def _note(kind: str, message: str, severity: Severity = Severity.LOW) -> Finding:
    return Finding(finding_id=finding_id("PIPE", kind, message), kind=kind, message=message, severity=severity)


def discover_brds(dataset: Path) -> list[Path]:
    brd_dir = dataset / "brd"
    paths = sorted(brd_dir.glob("*.md")) + sorted(brd_dir.glob("*.txt"))
    if not paths:
        raise FileNotFoundError(f"No BRD (*.md / *.txt) found in {brd_dir}")
    return paths


def resolve_repo(dataset: Path, repo: Path | None = None) -> Path | None:
    """Explicit repo > built sample repo (build/<dataset>_repo, has git history) > dataset/repo."""
    if repo is not None:
        return repo
    built = REPO_ROOT / "build" / f"{dataset.name}_repo"
    if built.exists():
        return built
    plain = dataset / "repo"
    return plain if plain.exists() else None


def ingest_and_extract(dataset: Path, provider: LLMProvider, store: GraphStore, project_id: str,
                       agents: bool = True) -> AssuranceRun:
    run = AssuranceRun(dataset=dataset)
    for path in discover_brds(dataset):
        doc = parse_brd(path, dataset)
        run.documents.append(doc)
        mapping.load_document(store, doc)
        result = extract_requirements(doc, provider, project_id=project_id)
        if agents:
            _run_requirements_analyst(run, doc, result, provider, project_id)
        run.extraction.requirements += result.requirements
        run.extraction.findings += result.findings
        for rv in result.requirements:
            mapping.load_requirement(store, rv, is_current=True)
    run.findings += run.extraction.findings
    return run


def _run_requirements_analyst(run: AssuranceRun, doc: BRDDocument, result: ExtractionResult, provider: LLMProvider,
                              project_id: str) -> None:
    """Second pass by the requirements-analyst agent; what it adds is verified like first-pass output."""
    from hve_assurance.agents.requirements_analyst import RequirementsAnalyst, integrate
    from hve_assurance.agents.runtime import brain_for

    agent = RequirementsAnalyst(doc, result)
    agent_run = agent.run(f"Make the requirement list for {doc.path} complete. The first pass extracted "
                          f"{len(result.requirements)} requirements.", brain_for(provider, agent.policy))
    added = integrate(doc, result, agent_run.output, provider, agent_run.id, project_id) \
        if agent_run.status == "completed" else []
    agent_run.output = {**(agent_run.output or {}), "added": added, "document": doc.path}
    # once the agent has looked, a gap it could not close stays visible for a human
    result.findings = [f for f in result.findings
                       if f.kind != "possible-missed-requirement" or f.artifact_ids[0] not in added]
    run.agent_runs.append(agent_run)


def ingest_repository(run: AssuranceRun, repo: Path | None, provider: LLMProvider, store: GraphStore,
                      project_id: str) -> AssuranceRun:
    run.repo = repo
    if repo is None:
        run.findings.append(_note("no-repository", "No repository found; implementation and test evidence skipped.",
                                  Severity.MEDIUM))
        return run

    run.hve = parse_hve_artifacts(repo, project_id)
    run.scan = scan_repo(repo, project_id)
    run.findings += run.hve.findings
    run.findings += [_note("scan-warning", w) for w in run.scan.warnings]

    test_ids = [t.id for t in run.scan.tests]
    reports = sorted((repo / "test-results").glob("*.xml")) if (repo / "test-results").exists() else []
    if not reports:
        run.findings.append(_note("no-test-results", "No JUnit XML found in test-results/; tests count as not run.",
                                  Severity.MEDIUM))
    for report in reports:
        execs, unresolved = parse_junit(report, report.relative_to(repo).as_posix(), test_ids, project_id)
        run.executions += execs
        run.findings += [_note("unresolved-execution", f"{report.name}: {u} matches no scanned test") for u in unresolved]

    commits = read_git_log(repo)
    run.git_commits = None if commits is None else len(commits)
    if commits is None:
        run.findings.append(_note("no-git", f"{repo} is not a git repository; links are not git-verified. "
                                            "Run scripts/build_sample_repo.py for git evidence."))

    for t in run.hve.tasks:
        mapping.load_task(store, t)
    for s in run.hve.steps:
        mapping.load_step(store, s)
    for rf in run.hve.review_findings:
        mapping.load_review_finding(store, rf)
    for c in run.scan.code:
        mapping.load_code(store, c)
    for t in run.scan.tests:
        mapping.load_test(store, t)
    for e in run.executions:
        mapping.load_execution(store, e)

    bundle = EvidenceBundle(run.extraction.requirements, run.hve, run.scan, run.executions, commits)
    run.linking = build_links(bundle, provider)
    for link in run.linking.links:
        mapping.add_link(store, link)
    run.findings += run.linking.findings
    return run


def investigate_traces(run: AssuranceRun, provider: LLMProvider, links: list | None = None,
                       documents: list | None = None):
    """Trace-investigator agent over the open items (proposed links, untested criteria, orphan tests).

    ``links`` are the stored links (machine status merged with human decisions); by default the links of
    this run. ``documents`` are the citable source documents (default: this run's BRDs; the API also passes
    stored change-request documents, which are the source of criteria changed by a CR). Its proposals are
    reviewed deterministically and never applied."""
    from hve_assurance.agents.runtime import brain_for
    from hve_assurance.agents.trace_investigator import LinkView, TraceInvestigator

    if run.repo is None:
        return None
    if links is None:
        links = [LinkView(ln.source_id, ln.target_id, ln.rel_type, ln.status.value, ln.confidence, ln.evidence)
                 for ln in run.linking.links]
    sources = run.documents if documents is None else documents
    agent = TraceInvestigator(run.repo, sources, run.extraction.requirements, run.scan, run.executions,
                              run.hve.steps, links)
    items = agent.list_open_items(None)
    goal = (f"Investigate the open traceability items: {len(items['proposed_links'])} proposed link(s), "
            f"{len(items['untested_criteria'])} untested criterion/criteria, {len(items['orphan_tests'])} orphan test(s).")
    agent_run = agent.run(goal, brain_for(provider, agent.policy))
    reviewed = agent.review(agent_run.output) if agent_run.status == "completed" else         {"proposals": [], "dropped": [], "summary": {}}
    agent_run.output = {**(agent_run.output or {}), **reviewed, "subject": "open traceability items"}
    run.agent_runs.append(agent_run)
    return agent_run


def analyse(run: AssuranceRun, provider: LLMProvider) -> AssuranceRun:
    """Consistency checks, requirement quality, and provider warnings (spec Features 4, 11)."""
    constraints = extract_constraints(run.repo, run.scan) if run.repo else []
    run.findings += check_consistency(run.extraction.requirements, constraints, run.linking.links)
    run.quality = quality.assess(run.extraction.requirements, provider)
    for warning in getattr(provider, "warnings", []):
        run.findings.append(_note("llm-warning", warning, Severity.MEDIUM))
    return run


@dataclass
class ChangeResult:
    cr: ParsedChangeRequest
    old: RequirementVersion
    new: RequirementVersion
    diff: ChangeDiff
    impact: ImpactReport
    package: dict
    markdown: str
    contradictions: list[Finding]


def record_approval(store: GraphStore, rv: RequirementVersion, approver: str, role: str, decision: str,
                    approval_id: int | str) -> None:
    """Graph-side effect of a HUMAN approval decision (the API persists it; the CLI demo replays scripted ones)."""
    mapping.load_approval(store, {"id": approval_id, "artifact_id": rv.id, "artifact_version": rv.version,
                                  "approved_hash": rv.content_hash or hash_requirement_version(rv),
                                  "approver": approver, "role": role, "decision": decision})
    status = ReviewStatus.APPROVED if decision == "approved" else ReviewStatus.REJECTED
    rv.review_status = status
    for ac in rv.acceptance_criteria:
        ac.review_status = status
    mapping.load_requirement(store, rv, is_current=True)


def run_impact_analyst(store: GraphStore, diff, report: ImpactReport, repo: Path | None, documents: list,
                       provider: LLMProvider, agent_runs: list | None = None):
    """Impact-analyst agent: proposes affected artifacts outside the graph (cited, verified, ``possible``)."""
    from hve_assurance.agents.impact_analyst import ImpactAnalyst, merge_items
    from hve_assurance.agents.runtime import brain_for

    if repo is None:
        return None
    agent = ImpactAnalyst(store, diff, report, repo, documents)
    agent_run = agent.run(f"Find artifacts affected by {diff.cr_id} ({diff.requirement_id} v{diff.from_version} -> "
                          f"v{diff.to_version}) that the impact list of {len(report.items)} item(s) does not contain.",
                          brain_for(provider, agent.policy))
    reviewed = agent.review(agent_run.output, agent_run.id) if agent_run.status == "completed" else \
        {"items": [], "dropped": [], "summary": {}}
    merge_items(report, reviewed["items"])
    agent_run.output = {**(agent_run.output or {}), "added": [i.title for i in reviewed["items"]],
                        "dropped": reviewed["dropped"], "summary": reviewed["summary"], "subject": diff.cr_id}
    if agent_runs is not None:
        agent_runs.append(agent_run)
    return agent_run


def apply_change(run: AssuranceRun, store: GraphStore, cr_path: Path, provider: LLMProvider) -> ChangeResult:
    """Apply a change request in the graph: new version, superseded old version, impact, stale evidence, package."""
    cr = parse_change_request(cr_path, run.dataset)
    old = next((r for r in run.extraction.requirements if r.id == cr.requirement_id), None)
    if old is None:
        raise ValueError(f"{cr.cr_id}: requirement {cr.requirement_id} not found")
    new, diff = apply_change_request(old, cr)
    constraints = extract_constraints(run.repo, run.scan) if run.repo else []
    impact = analyse_impact(store, diff, constraints, provider)
    run_impact_analyst(store, diff, impact, run.repo, run.documents, provider, run.agent_runs)

    old.review_status = ReviewStatus.SUPERSEDED
    mapping.load_requirement(store, old, is_current=False)
    mapping.load_requirement(store, new, is_current=True)
    for link in impact.carried_links:
        if store.get_node(link.source_id) and store.get_node(link.target_id):
            mapping.add_link(store, link)
    run.extraction.requirements = [new if r.id == new.id else r for r in run.extraction.requirements]
    contradictions = check_consistency([new], constraints, [])
    run.findings = [f for f in run.findings if not (f.kind in ("contradiction", "unit-ambiguity")
                                                     and new.id in f.artifact_ids)] + contradictions
    package = build_package(cr, old, new, impact, [f.message for f in contradictions if f.kind == "contradiction"])
    return ChangeResult(cr, old, new, diff, impact, package, render_markdown(package), contradictions)


def _dump(path: Path, items: list) -> Path:
    path.write_text(json.dumps([i.model_dump(mode="json") for i in items], indent=2, ensure_ascii=False),
                    encoding="utf-8")
    return path


def build_outputs(run: AssuranceRun, store: GraphStore, out_dir: Path) -> AssuranceRun:
    out_dir.mkdir(parents=True, exist_ok=True)
    run.rtm_rows, run.summaries = rtm.build_rtm(store, run.findings)
    run.outputs["rtm_csv"] = rtm.write_csv(run.rtm_rows, out_dir / "rtm.csv")
    run.outputs["rtm_md"] = rtm.write_markdown(run.rtm_rows, run.summaries, out_dir / "rtm.md")
    run.outputs["requirements"] = _dump(out_dir / "requirements.json", run.extraction.requirements)
    run.outputs["links"] = _dump(out_dir / "links.json", run.linking.links)
    run.outputs["findings"] = _dump(out_dir / "findings.json", run.findings)
    quality_path = out_dir / "quality.json"
    quality_path.write_text(json.dumps([q.as_dict() for q in run.quality], indent=2, ensure_ascii=False), encoding="utf-8")
    run.outputs["quality"] = quality_path
    coverage_path = out_dir / "coverage.json"
    coverage_path.write_text(json.dumps(coverage_report(store).as_dict(), indent=2, ensure_ascii=False),
                             encoding="utf-8")
    run.outputs["coverage"] = coverage_path
    if hasattr(store, "save"):
        store.save(out_dir / "graph.json")
        run.outputs["graph"] = out_dir / "graph.json"
    return run


def run_demo(dataset: Path, out_dir: Path, provider: LLMProvider, store: GraphStore,
             project_id: str = "KYC-POC", repo: Path | None = None, with_change: bool = True) -> AssuranceRun:
    """Spec §15 scenario. With ``with_change``: replay the dataset's scripted human approvals, write the
    baseline RTM to ``out/before-change/``, then apply the change requests and write impact + packages."""
    store.clear()
    run = ingest_and_extract(dataset, provider, store, project_id)
    ingest_repository(run, resolve_repo(dataset, repo), provider, store, project_id)
    analyse(run, provider)
    investigate_traces(run, provider)
    decisions_path = dataset / "decisions.json"
    if not with_change or not decisions_path.exists():
        return build_outputs(run, store, out_dir)

    decisions = json.loads(decisions_path.read_text(encoding="utf-8"))
    by_id = {r.id: r for r in run.extraction.requirements}
    for n, a in enumerate(decisions.get("approvals", []), 1):
        rv = by_id.get(a["requirement_id"])
        if rv is not None and rv.version == a["version"]:
            record_approval(store, rv, a["approver"], a["role"], a["decision"], f"demo-{n}")
    build_outputs(run, store, out_dir / "before-change")

    change_dir = out_dir / "change"
    change_dir.mkdir(parents=True, exist_ok=True)
    for rel in decisions.get("change_requests", []):
        result = apply_change(run, store, dataset / rel, provider)
        cid = result.cr.cr_id
        (change_dir / f"{cid}-impact.json").write_text(json.dumps(
            {"summary": result.impact.summary, "diff": result.diff.as_dict(),
             "items": [i.as_dict() for i in result.impact.items],
             "stale_approvals": result.impact.stale_approvals}, indent=2, ensure_ascii=False), encoding="utf-8")
        (change_dir / f"{cid}-package.json").write_text(json.dumps(result.package, indent=2, ensure_ascii=False),
                                                       encoding="utf-8")
        (change_dir / f"{cid}-package.md").write_text(result.markdown, encoding="utf-8")
        run.outputs[f"{cid}-impact"] = change_dir / f"{cid}-impact.json"
        run.outputs[f"{cid}-package"] = change_dir / f"{cid}-package.md"
        run.changes.append(result)
    return build_outputs(run, store, out_dir)
