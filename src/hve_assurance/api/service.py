"""Application services shared by the API (and later the CLI): ingestion into the system of record
and graph projection out of it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from sqlalchemy import select

from hve_assurance.ai.llm import get_provider
from hve_assurance.assurance import rtm
from hve_assurance.assurance.quality import assess as quality_assess
from hve_assurance.assurance.change_package import build_package, render_markdown
from hve_assurance.assurance.contradictions import check_consistency, extract_constraints
from hve_assurance.assurance.impact import analyse_impact
from hve_assurance.assurance.versioning import apply_change_request
from hve_assurance.config import REPO_ROOT
from hve_assurance.db import repository as repo_db
from hve_assurance.db.models import (
    ArtifactRow,
    ChangePackageRow,
    ChangeRequestRow,
    FindingRow,
    ImpactItemRow,
    Project,
    RequirementVersionRow,
    Run,
    SourceDocument,
    TraceLinkRow,
)
from hve_assurance.graph import mapping
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.ids import finding_id
from hve_assurance.ingest.brd_parser import parse_markdown
from hve_assurance.ingest.code_scanner import RepoScan
from hve_assurance.ingest.cr_parser import discover_change_requests, parse_change_request
from hve_assurance.models import CodeArtifact, Finding, ReviewStatus, Severity, utcnow
from hve_assurance.agents.trace_investigator import LinkView
from hve_assurance.pipeline import (
    analyse,
    ingest_and_extract,
    ingest_repository,
    investigate_traces,
    resolve_repo,
    run_impact_analyst,
)

DEFAULT_PROJECT = {"id": "KYC-POC", "name": "KYC document upload (synthetic PoC)",
                   "dataset_path": "data/kyc_poc", "repo_path": None}


class PathNotAllowed(ValueError):
    pass


def safe_path(path: str | None) -> Path | None:
    """Resolve a project path; only paths inside the project root are allowed."""
    if not path:
        return None
    p = Path(path)
    p = (REPO_ROOT / p).resolve() if not p.is_absolute() else p.resolve()
    if not p.is_relative_to(REPO_ROOT.resolve()):
        raise PathNotAllowed(f"Path must be inside the project root: {path}")
    if not p.exists():
        raise PathNotAllowed(f"Path does not exist: {path}")
    return p


def ensure_default_project(session: Session) -> Project:
    d = DEFAULT_PROJECT
    return repo_db.get_or_create_project(session, d["id"], d["name"], d["dataset_path"], d["repo_path"])


def run_ingestion(session: Session, project: Project, provider_name: str | None = None) -> Run:
    provider = get_provider(provider_name)
    dataset = safe_path(project.dataset_path)
    repo = resolve_repo(dataset, safe_path(project.repo_path))
    run_row = repo_db.start_run(session, project.id, provider.name, str(repo) if repo else None)

    scratch = MemoryGraphStore()
    run = ingest_and_extract(dataset, provider, scratch, project.id)
    repo_db.persist_documents(session, project.id, run.documents)
    sync = repo_db.persist_requirements(session, project.id, run.extraction.requirements)
    changed = sync.changed
    if sync.kept_from_change_request:
        # The BRD still states the superseded wording: keep using the change-request version.
        run.extraction.requirements = [
            repo_db.requirement_version_model(sync.kept_from_change_request[r.id])
            if r.id in sync.kept_from_change_request else r for r in run.extraction.requirements]
        for rid, row in sync.kept_from_change_request.items():
            run.findings.append(Finding(
                finding_id=finding_id("SRC", "outdated", rid, row.version), kind="source-outdated",
                severity=Severity.LOW, artifact_ids=[rid],
                message=f"{rid} v{row.version} comes from {row.change_request_id}, but the source document still "
                        f"states the superseded wording. Update the BRD."))
    # The scratch graph was built before stored version numbers were known: rebuild it with the final versions
    # so links point at the right REQ-xxx@vN nodes.
    scratch.clear()
    for doc in run.documents:
        mapping.load_document(scratch, doc)
    for rv in run.extraction.requirements:
        mapping.load_requirement(scratch, rv, is_current=True)
    for rid in repo_db.missing_requirements(session, project.id, {r.id for r in run.extraction.requirements}):
        run.findings.append(Finding(finding_id=finding_id("SRC", "removed", rid), kind="requirement-removed-from-source",
                                    message=f"{rid} is no longer found in the source documents.",
                                    severity=Severity.MEDIUM, artifact_ids=[rid]))

    ingest_repository(run, repo, provider, scratch, project.id)
    analyse(run, provider)
    repo_db.persist_artifacts(session, project.id, run_row.id, {
        "hve_task": run.hve.tasks, "plan_step": run.hve.steps, "review_finding": run.hve.review_findings,
        "code": run.scan.code, "test_case": run.scan.tests, "test_execution": run.executions})
    session.flush()
    repo_db.persist_links(session, project.id, run.linking.links, repo_db.evidence_hashes(session, project.id))
    session.flush()
    # The trace investigator works on the STORED links: human decisions are already merged in.
    stored = [LinkView(r.src_key, r.dst_key, r.rel_type, r.status, r.confidence, r.evidence)
              for r in session.scalars(select(TraceLinkRow).where(TraceLinkRow.project_id == project.id,
                                                                  TraceLinkRow.active.is_(True)))]
    # every current source document is citable, including change-request documents (criteria changed by a CR
    # point at them)
    sources = list(session.scalars(select(SourceDocument).where(SourceDocument.project_id == project.id,
                                                                SourceDocument.is_current.is_(True))))
    investigation = investigate_traces(run, provider, stored, sources)
    repo_db.persist_findings(session, project.id, run_row.id, run.findings)
    repo_db.persist_quality(session, project.id, run_row.id, run.quality)
    repo_db.persist_agent_runs(session, project.id, run_row.id, run.agent_runs)
    session.flush()
    proposals = repo_db.persist_agent_proposals(session, project.id, investigation) if investigation else 0
    repo_db.finish_run(run_row, {
        "requirements": len(run.extraction.requirements), "new_versions": changed,
        "hve_tasks": len(run.hve.tasks), "tests": len(run.scan.tests), "executions": len(run.executions),
        "links": len(run.linking.links), "findings": len(run.findings), "git_commits": run.git_commits,
        "contradictions": sum(1 for f in run.findings if f.kind == "contradiction"),
        "llm_calls": getattr(provider, "calls", 0), "llm_cache_hits": getattr(provider, "cache_hits", 0),
        "llm_warnings": len(getattr(provider, "warnings", [])),
        "agent_runs": len(run.agent_runs),
        "agent_added": sum(len((a.output or {}).get("added", [])) for a in run.agent_runs),
        "agent_proposals": proposals,
        "repo": repo.relative_to(REPO_ROOT).as_posix() if repo and repo.is_relative_to(REPO_ROOT) else (str(repo) if repo else None)})
    session.flush()
    return run_row


@dataclass
class Projection:
    store: MemoryGraphStore
    findings: list[Finding]
    rows: list[rtm.RTMRow]
    summaries: list[rtm.RequirementSummary]


def build_projection(session: Session, project_id: str) -> Projection:
    store = repo_db.project_graph(session, project_id, MemoryGraphStore())
    findings = repo_db.active_findings(session, project_id)
    rows, summaries = rtm.build_rtm(store, findings)
    return Projection(store, findings, rows, summaries)


# --------------------------------------------------------------------------------------------- change requests


class ChangeRequestConflict(ValueError):
    pass


def available_change_requests(session: Session, project: Project) -> list[dict]:
    dataset = safe_path(project.dataset_path)
    applied = {r.cr_id for r in session.scalars(select(ChangeRequestRow).where(ChangeRequestRow.project_id == project.id))}
    out = []
    for path in discover_change_requests(dataset):
        cr = parse_change_request(path, dataset)
        out.append({"path": cr.path, "cr_id": cr.cr_id, "requirement_id": cr.requirement_id,
                    "new_statement": cr.new_statement, "applied": cr.cr_id in applied, "warnings": cr.warnings})
    return out


def _repo_constraints(session: Session, project: Project):
    run = repo_db.latest_run(session, project.id)
    repo = Path(run.repo_path) if run and run.repo_path else None
    code = [CodeArtifact.model_validate(a.payload) for a in session.scalars(
        select(ArtifactRow).where(ArtifactRow.project_id == project.id, ArtifactRow.artifact_type == "code"))]
    if repo is not None and not repo.exists():
        repo = None
    return extract_constraints(repo, RepoScan(code=code))


def apply_change_request_db(session: Session, project: Project, cr_rel_path: str, actor: str,
                            provider_name: str | None = None) -> ChangeRequestRow:
    """Apply a change-request document: new requirement version (old one superseded and kept), impact analysis,
    stale evidence, contradictions against the new version, and the HVE change package. Audited."""
    dataset = safe_path(project.dataset_path)
    path = safe_path(str(Path(project.dataset_path) / cr_rel_path))
    if not path.is_relative_to(dataset / "change_requests"):
        raise PathNotAllowed("Change requests must live in the dataset's change_requests/ folder")
    return _apply_parsed_change(session, project, parse_change_request(path, dataset), actor, provider_name)


def edit_requirement_db(session: Session, project: Project, requirement_id: str, statement: str,
                        criteria: dict[str, str | None], reason: str, actor: str,
                        provider_name: str | None = None) -> ChangeRequestRow:
    """A human edit of a requirement (spec Feature 2: "editing creates a new version").

    The edit is recorded as a generated change-request document (``EDIT-...``) so it goes through exactly the
    same path as a formal change request: new version, impact analysis, stale evidence, package, audit."""
    from hve_assurance.hashing import file_hash
    from hve_assurance.ingest.cr_parser import ParsedChangeRequest

    current = session.scalars(select(RequirementVersionRow).where(
        RequirementVersionRow.project_id == project.id, RequirementVersionRow.requirement_id == requirement_id,
        RequirementVersionRow.is_current.is_(True))).first()
    if current is None:
        raise ChangeRequestConflict(f"Requirement {requirement_id} not found")
    edit_id = f"EDIT-{requirement_id}-v{current.version + 1}"
    new_statement = " ".join(statement.split())
    lines = [f"# Change Request: {edit_id}", "", "| Field | Value |", "|---|---|", f"| Change request | {edit_id} |",
             f"| Requirement | {requirement_id} |", f"| Requestor | {actor} |",
             f"| Date | {utcnow().date().isoformat()} |", "| Category | editorial |", "", "## Reason", "",
             reason.strip(), "", "## New statement", "", new_statement, "", "## Acceptance criteria changes", ""]
    for cid, text in criteria.items():
        lines.append(f"- **{cid}**: {'removed' if text is None else ' '.join(text.split())}")
    text = "\n".join(lines) + "\n"
    path = f"manual_edits/{edit_id}.md"
    doc = parse_markdown(text, path)
    stmt = next(b for b in doc.blocks if b.section == "New statement")
    cr = ParsedChangeRequest(
        cr_id=edit_id, requirement_id=requirement_id, path=path, text=text,
        content_hash=file_hash(text.encode("utf-8")), requestor=actor, date=utcnow().date().isoformat(),
        category="editorial", reason=reason.strip(), new_statement=new_statement,
        new_statement_lines=(stmt.line_start, stmt.line_end),
        ac_changes={k: (None if v is None else " ".join(v.split())) for k, v in criteria.items()})
    return _apply_parsed_change(session, project, cr, actor, provider_name)


def _change_provider(requested: str | None, ingested_with: str | None):
    """An explicit provider wins; otherwise reuse the project's ingestion provider, so the impact explanation and the
    impact-analyst agent run on the same model as ingestion. Falls back to the default if that one is unavailable."""
    if requested:
        return get_provider(requested)
    if ingested_with:
        try:
            return get_provider(ingested_with)
        except ValueError:
            pass
    return get_provider(None)


def _apply_parsed_change(session: Session, project: Project, cr, actor: str,
                         provider_name: str | None = None) -> ChangeRequestRow:
    latest = repo_db.latest_run(session, project.id)
    if latest is None:
        raise ChangeRequestConflict("Ingest the project before applying change requests")
    provider = _change_provider(provider_name, latest.provider)
    if cr.cr_id and session.scalars(select(ChangeRequestRow).where(
            ChangeRequestRow.project_id == project.id, ChangeRequestRow.cr_id == cr.cr_id)).first():
        raise ChangeRequestConflict(f"{cr.cr_id} has already been applied")
    current_row = session.scalars(select(RequirementVersionRow).where(
        RequirementVersionRow.project_id == project.id, RequirementVersionRow.requirement_id == cr.requirement_id,
        RequirementVersionRow.is_current.is_(True))).first()
    if current_row is None:
        raise ChangeRequestConflict(f"Requirement {cr.requirement_id} not found")
    old = repo_db.requirement_version_model(current_row)
    new, diff = apply_change_request(old, cr)            # raises ChangeRequestError (ValueError) if incomplete

    store = build_projection(session, project.id).store
    constraints = _repo_constraints(session, project)
    report = analyse_impact(store, diff, constraints, provider)
    latest = repo_db.latest_run(session, project.id)
    repo = Path(latest.repo_path) if latest and latest.repo_path and Path(latest.repo_path).exists() else None
    documents = list(session.scalars(select(SourceDocument).where(SourceDocument.project_id == project.id,
                                                                  SourceDocument.is_current.is_(True))))
    impact_agent = run_impact_analyst(store, diff, report, repo, documents, provider)

    # --- requirement history: old version superseded, new version appended (never overwritten)
    before = {"version": current_row.version, "review_status": current_row.review_status}
    current_row.is_current = False
    current_row.review_status = ReviewStatus.SUPERSEDED.value
    session.add(repo_db._version_row(project.id, new, new.version))
    repo_db.persist_documents(session, project.id, [parse_markdown(cr.text, cr.path)])
    session.flush()

    # --- evidence carried to the new version (stale where the change invalidates it)
    repo_db.add_links(session, project.id, report.carried_links)

    # --- contradictions now evaluated against the new version
    for f in session.scalars(select(FindingRow).where(FindingRow.project_id == project.id,
                                                      FindingRow.kind.in_(["contradiction", "unit-ambiguity"]))):
        if cr.requirement_id in (f.artifact_ids or []):
            f.active = False
    contradictions = check_consistency([new], constraints, [])
    repo_db.add_findings(session, project.id, contradictions)
    repo_db.persist_quality(session, project.id, None, quality_assess([new], provider))   # assess the new wording

    row = ChangeRequestRow(
        project_id=project.id, cr_id=cr.cr_id, requirement_id=cr.requirement_id, from_version=diff.from_version,
        to_version=diff.to_version, document_path=cr.path, content_hash=cr.content_hash,
        payload={"reason": cr.reason, "requestor": cr.requestor, "date": cr.date, "category": cr.category,
                 "open_questions": cr.open_questions, "ac_changes": cr.ac_changes, "warnings": cr.warnings,
                 "diff": diff.as_dict(), "stale_approvals": report.stale_approvals,
                 "impact_agent_run": impact_agent.id if impact_agent else None},
        impact_summary=report.summary, applied_by=actor, applied_at=utcnow(), provider=provider.name)
    session.add(row)
    session.flush()
    if impact_agent is not None:
        repo_db.persist_agent_runs(session, project.id, None, [impact_agent])
    for item in report.items:
        session.add(ImpactItemRow(
            project_id=project.id, change_request_id=row.id, artifact_key=item.key, label=item.label,
            title=item.title, category=item.category, confidence=item.confidence, rank=item.rank,
            evidence=item.evidence, paths=item.paths, recommended_action=item.recommended_action,
            reviewer=item.reviewer, explanation=item.explanation, explanation_source=item.explanation_source,
            status="proposed", origin=item.origin))
    package = build_package(cr, old, new, report, [f.message for f in contradictions if f.kind == "contradiction"])
    session.add(ChangePackageRow(project_id=project.id, change_request_id=row.id, payload=package,
                                 markdown=render_markdown(package)))
    for w in getattr(provider, "warnings", []):
        repo_db.add_findings(session, project.id, [Finding(
            finding_id=finding_id("LLM", cr.cr_id, w), kind="llm-warning", message=w, severity=Severity.MEDIUM)])
    repo_db.audit(session, project.id, actor, "change-request-applied", "requirement", cr.requirement_id,
                  before=before, after={"version": new.version, "change_request": cr.cr_id,
                                        "impact_items": len(report.items)}, comment=cr.reason)
    session.flush()
    return row
