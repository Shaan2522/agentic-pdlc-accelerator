"""Persistence of pipeline runs into the system of record, and graph projection back out of it.

Rules:
* Requirement versions are append-only. An unchanged requirement (same content hash) keeps its row
  and its human review state; a changed one gets ``version + 1`` and the old row becomes
  ``superseded`` (spec Feature 12).
* Evidence artifacts mirror the current repository state (upsert; removed artifacts are deleted).
* Trace links keep human decisions across re-ingestion: a rejected link stays rejected; a confirmed
  link stays confirmed unless deterministic evidence upgrades it to verified. Links that are no
  longer produced are deactivated, never deleted (audit trail).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from hve_assurance.db.models import (
    ApprovalRow,
    ArtifactRow,
    AuditLog,
    CriterionRow,
    FindingRow,
    Project,
    QualityAssessmentRow,
    RequirementVersionRow,
    Run,
    SourceDocument,
    TraceLinkRow,
)
from hve_assurance.graph import mapping as m
from hve_assurance.graph.store import GraphStore
from hve_assurance.ingest.brd_parser import BRDDocument
from hve_assurance.models import (
    AcceptanceCriterion,
    CodeArtifact,
    Finding,
    HVETask,
    LinkStatus,
    PlanStep,
    RequirementVersion,
    ReviewFinding,
    ReviewStatus,
    SourcePointer,
    TestCase,
    TestExecution,
    TraceLink,
    utcnow,
)

SYSTEM_ACTOR = "system"

ARTIFACT_TYPES = {
    "hve_task": (HVETask, lambda a: m.task_key(a.id), m.load_task),
    "plan_step": (PlanStep, lambda a: m.step_key(a.id), m.load_step),
    "code": (CodeArtifact, lambda a: m.code_key(a.path), m.load_code),
    "test_case": (TestCase, lambda a: m.test_key(a.id), m.load_test),
    "test_execution": (TestExecution, lambda a: a.id, m.load_execution),
    "review_finding": (ReviewFinding, lambda a: m.review_key(a.id), m.load_review_finding),
}


def audit(session: Session, project_id: str, actor: str, action: str, target_type: str, target_key: str,
          before: dict | None = None, after: dict | None = None, comment: str | None = None) -> AuditLog:
    row = AuditLog(project_id=project_id, actor=actor, action=action, target_type=target_type,
                   target_key=target_key, before=before, after=after, comment=comment, at=utcnow())
    session.add(row)
    return row


# ----------------------------------------------------------------------------- projects / runs


def get_or_create_project(session: Session, project_id: str, name: str, dataset_path: str,
                          repo_path: str | None = None) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        project = Project(id=project_id, name=name, dataset_path=dataset_path, repo_path=repo_path)
        session.add(project)
        session.flush()
    return project


def start_run(session: Session, project_id: str, provider: str, repo_path: str | None) -> Run:
    run = Run(project_id=project_id, provider=provider, repo_path=repo_path, status="running", summary={})
    session.add(run)
    session.flush()
    return run


# ----------------------------------------------------------------------------- documents + requirements


def persist_documents(session: Session, project_id: str, docs: Iterable[BRDDocument]) -> None:
    for doc in docs:
        existing = session.scalars(select(SourceDocument).where(
            SourceDocument.project_id == project_id, SourceDocument.path == doc.path)).all()
        match = next((d for d in existing if d.content_hash == doc.content_hash), None)
        for d in existing:
            d.is_current = d is match
        if match is None:
            session.add(SourceDocument(project_id=project_id, path=doc.path, content_hash=doc.content_hash,
                                       text=doc.text, is_current=True))


def _criterion_row(ac: AcceptanceCriterion) -> CriterionRow:
    p = ac.source_pointer
    return CriterionRow(criterion_id=ac.id, text=ac.text, kind=ac.kind, origin=ac.origin,
                        classification=ac.classification.value, review_status=ac.review_status.value,
                        src_document=(p.document or None) if p else None,
                        src_line_start=p.line_start if p else None, src_line_end=p.line_end if p else None,
                        warnings=list(ac.warnings))


def _version_row(project_id: str, rv: RequirementVersion, version: int) -> RequirementVersionRow:
    p = rv.source_pointer or SourcePointer(document="")
    row = RequirementVersionRow(
        project_id=project_id, requirement_id=rv.id, version=version, statement=rv.statement,
        req_type=rv.req_type, classification=rv.classification.value, confidence=rv.confidence,
        review_status=rv.review_status.value, content_hash=rv.content_hash or "", is_current=True,
        src_document=p.document or None, src_section=p.section, src_line_start=p.line_start,
        src_line_end=p.line_end, src_quote=p.quote, warnings=list(rv.warnings),
        change_request_id=rv.change_request_id)
    row.criteria = [_criterion_row(ac) for ac in rv.acceptance_criteria]
    return row


@dataclass
class RequirementSync:
    changed: list[str] = field(default_factory=list)                 # got a new version from the source
    kept_from_change_request: dict[str, RequirementVersionRow] = field(default_factory=dict)


def persist_requirements(session: Session, project_id: str, versions: list[RequirementVersion]) -> RequirementSync:
    """Append-only persistence. Mutates each ``rv.version`` (and its criteria) to the stored version.

    A current version created by a change request is kept when the source document still states the
    wording it superseded (the BRD simply has not been updated yet); the caller should then use the
    stored change-request version instead of the extracted text.
    """
    sync = RequirementSync()
    for rv in versions:
        current = session.scalars(select(RequirementVersionRow).where(
            RequirementVersionRow.project_id == project_id, RequirementVersionRow.requirement_id == rv.id,
            RequirementVersionRow.is_current.is_(True))).first()
        if current is not None and current.change_request_id and current.content_hash != rv.content_hash:
            last_from_source = session.scalars(select(RequirementVersionRow).where(
                RequirementVersionRow.project_id == project_id, RequirementVersionRow.requirement_id == rv.id,
                RequirementVersionRow.change_request_id.is_(None)).order_by(RequirementVersionRow.version.desc())).first()
            if last_from_source is not None and last_from_source.content_hash == rv.content_hash:
                sync.kept_from_change_request[rv.id] = current
                rv.version = current.version
                continue
        if current is not None and current.content_hash == rv.content_hash:
            version = current.version
        else:
            version = 1 if current is None else current.version + 1
            if current is not None:
                current.is_current = False
                before = {"version": current.version, "review_status": current.review_status}
                current.review_status = ReviewStatus.SUPERSEDED.value
                sync.changed.append(rv.id)
                audit(session, project_id, SYSTEM_ACTOR, "requirement-superseded", "requirement", rv.id,
                      before=before, after={"version": version}, comment="Source text changed on re-ingestion")
            session.add(_version_row(project_id, rv, version))
        rv.version = version
        for ac in rv.acceptance_criteria:
            ac.version = version
    session.flush()
    return sync


def missing_requirements(session: Session, project_id: str, present: set[str]) -> list[str]:
    rows = session.scalars(select(RequirementVersionRow.requirement_id).where(
        RequirementVersionRow.project_id == project_id, RequirementVersionRow.is_current.is_(True))).all()
    return sorted(set(rows) - present)


# ----------------------------------------------------------------------------- evidence


def persist_artifacts(session: Session, project_id: str, run_id: int, artifacts: dict[str, list]) -> None:
    keep: set[str] = set()
    existing = {a.artifact_key: a for a in session.scalars(
        select(ArtifactRow).where(ArtifactRow.project_id == project_id))}
    for artifact_type, items in artifacts.items():
        _, keyfn, _ = ARTIFACT_TYPES[artifact_type]
        for item in items:
            key = keyfn(item)
            keep.add(key)
            payload = item.model_dump(mode="json")
            row = existing.get(key)
            if row is None:
                session.add(ArtifactRow(project_id=project_id, run_id=run_id, artifact_type=artifact_type,
                                        artifact_key=key, title=item.title, content_hash=item.content_hash,
                                        payload=payload))
            else:
                row.run_id, row.artifact_type, row.title = run_id, artifact_type, item.title
                row.content_hash, row.payload = item.content_hash, payload
    for key, row in existing.items():
        if key not in keep:
            session.delete(row)


def _merged_status(machine: LinkStatus, human: str | None) -> str:
    if human == "rejected":
        return LinkStatus.REJECTED.value
    if machine == LinkStatus.VERIFIED:
        return LinkStatus.VERIFIED.value
    if human == "confirmed":
        return LinkStatus.CONFIRMED.value
    return machine.value


EVIDENCE_AT_DST = {"ADDRESSED_BY", "TOUCHES_FILE", "MODIFIES"}


def evidence_key(src_key: str, dst_key: str, rel_type: str) -> str:
    """The artifact whose content backs a link (test for VERIFIES, task/code for implementation links)."""
    return dst_key if rel_type in EVIDENCE_AT_DST else src_key


def _still_stale(row: TraceLinkRow, hashes: dict[str, str | None]) -> bool:
    if not row.stale_reason:
        return False
    current = hashes.get(evidence_key(row.src_key, row.dst_key, row.rel_type))
    if current is not None and current == row.stale_evidence_hash:
        return True
    row.stale_reason, row.stale_evidence_hash = None, None      # the evidence changed: re-evaluate normally
    return False


def persist_links(session: Session, project_id: str, links: list[TraceLink],
                  hashes: dict[str, str | None] | None = None) -> None:
    """Upsert machine links. Human decisions stay sticky; stale links stay stale until their evidence changes."""
    hashes = hashes or {}
    existing = {(r.src_key, r.dst_key, r.rel_type): r for r in session.scalars(
        select(TraceLinkRow).where(TraceLinkRow.project_id == project_id))}
    produced = set()
    for link in links:
        key = (link.source_id, link.target_id, link.rel_type)
        produced.add(key)
        row = existing.get(key)
        if row is None:
            row = TraceLinkRow(project_id=project_id, src_key=link.source_id, dst_key=link.target_id,
                               rel_type=link.rel_type, created_at=link.created_at)
            session.add(row)
        row.link_source, row.confidence, row.evidence = link.link_source, link.confidence, link.evidence
        row.creator, row.active = link.creator, True
        if _still_stale(row, hashes):
            row.status = LinkStatus.REJECTED.value if row.human_decision == "rejected" else LinkStatus.STALE.value
            continue
        row.status = _merged_status(link.status, row.human_decision)
        row.verified_at = link.verified_at or (utcnow() if row.status == "verified" and row.verified_at is None
                                               else row.verified_at)
    for key, row in existing.items():
        if key not in produced and not _still_stale(row, hashes):
            row.active = False


def add_links(session: Session, project_id: str, links: list[TraceLink]) -> None:
    """Insert or overwrite specific links (e.g. carried / stale links) without touching any others."""
    existing = {(r.src_key, r.dst_key, r.rel_type): r for r in session.scalars(
        select(TraceLinkRow).where(TraceLinkRow.project_id == project_id))}
    for link in links:
        row = existing.get((link.source_id, link.target_id, link.rel_type))
        if row is None:
            row = TraceLinkRow(project_id=project_id, src_key=link.source_id, dst_key=link.target_id,
                               rel_type=link.rel_type, created_at=link.created_at)
            session.add(row)
        row.link_source, row.confidence, row.evidence, row.creator = (link.link_source, link.confidence,
                                                                      link.evidence, link.creator)
        row.status, row.active = link.status.value, True
        row.stale_reason, row.stale_evidence_hash = link.stale_reason, link.stale_evidence_hash


def evidence_hashes(session: Session, project_id: str) -> dict[str, str | None]:
    return {a.artifact_key: a.content_hash for a in session.scalars(
        select(ArtifactRow).where(ArtifactRow.project_id == project_id))}


def persist_findings(session: Session, project_id: str, run_id: int, findings: list[Finding]) -> None:
    existing = {r.finding_id: r for r in session.scalars(select(FindingRow).where(FindingRow.project_id == project_id))}
    produced = set()
    for f in findings:
        if f.finding_id in produced:
            continue
        produced.add(f.finding_id)
        row = existing.get(f.finding_id)
        if row is None:
            row = FindingRow(project_id=project_id, finding_id=f.finding_id, status=f.status)
            session.add(row)
        row.run_id, row.kind, row.message, row.severity = run_id, f.kind, f.message, f.severity.value
        row.artifact_ids, row.evidence, row.confidence, row.active = list(f.artifact_ids), f.evidence, f.confidence, True
    for fid, row in existing.items():
        if fid not in produced:
            row.active = False


def persist_quality(session: Session, project_id: str, run_id: int, results: list) -> None:
    """Upsert one advisory assessment per requirement version (latest run wins)."""
    existing = {(r.requirement_id, r.version): r for r in session.scalars(
        select(QualityAssessmentRow).where(QualityAssessmentRow.project_id == project_id))}
    for q in results:
        row = existing.get((q.requirement_id, q.version))
        if row is None:
            row = QualityAssessmentRow(project_id=project_id, requirement_id=q.requirement_id, version=q.version)
            session.add(row)
        row.run_id, row.content_hash, row.score = run_id, q.content_hash, q.score
        row.issues = [vars(i) for i in q.issues]
        row.questions, row.suggested_rewrite, row.sources = list(q.questions), q.suggested_rewrite, list(q.sources)
        row.created_at = utcnow()


def add_findings(session: Session, project_id: str, findings: list[Finding], run_id: int | None = None) -> None:
    """Upsert findings without deactivating any others."""
    existing = {r.finding_id: r for r in session.scalars(select(FindingRow).where(FindingRow.project_id == project_id))}
    for f in findings:
        row = existing.get(f.finding_id)
        if row is None:
            row = FindingRow(project_id=project_id, finding_id=f.finding_id, status=f.status)
            session.add(row)
            existing[f.finding_id] = row
        row.run_id, row.kind, row.message, row.severity = run_id, f.kind, f.message, f.severity.value
        row.artifact_ids, row.evidence, row.confidence, row.active = list(f.artifact_ids), f.evidence, f.confidence, True


# ----------------------------------------------------------------------------- approvals


def approvals_for(session: Session, project_id: str, requirement_id: str | None = None) -> list[ApprovalRow]:
    q = select(ApprovalRow).where(ApprovalRow.project_id == project_id)
    if requirement_id:
        q = q.where(ApprovalRow.artifact_id == requirement_id)
    return list(session.scalars(q.order_by(ApprovalRow.id)))


def record_approval(session: Session, project_id: str, row: RequirementVersionRow, actor: str, role: str,
                    decision: str, comment: str | None) -> ApprovalRow:
    """A HUMAN approval or rejection of one requirement version (and its criteria), bound to its content hash."""
    before = {"review_status": row.review_status}
    status = ReviewStatus.APPROVED.value if decision == "approved" else ReviewStatus.REJECTED.value
    row.review_status = status
    for c in row.criteria:
        c.review_status = status
    approval = ApprovalRow(project_id=project_id, artifact_id=row.requirement_id, artifact_version=row.version,
                           approved_hash=row.content_hash, approver=actor, role=role, decision=decision,
                           comment=comment, decided_at=utcnow())
    session.add(approval)
    audit(session, project_id, actor, f"requirement-{'approve' if decision == 'approved' else 'reject'}",
          "requirement", f"{row.requirement_id} v{row.version}", before=before,
          after={"review_status": status, "content_hash": row.content_hash, "role": role}, comment=comment)
    session.flush()
    return approval


def finish_run(run: Run, summary: dict, status: str = "completed") -> None:
    run.summary, run.status, run.finished_at = summary, status, utcnow()


# ----------------------------------------------------------------------------- reading back


def requirement_version_model(row: RequirementVersionRow) -> RequirementVersion:
    pointer = SourcePointer(document=row.src_document or "", section=row.src_section, line_start=row.src_line_start,
                            line_end=row.src_line_end, quote=row.src_quote)
    criteria = [AcceptanceCriterion(
        id=c.criterion_id, requirement_id=row.requirement_id, version=row.version, text=c.text, kind=c.kind,
        origin=c.origin, classification=c.classification, review_status=c.review_status,
        source_pointer=SourcePointer(document=c.src_document or row.src_document or "", section=row.src_section,
                                     line_start=c.src_line_start, line_end=c.src_line_end)
        if c.src_line_start else None, warnings=c.warnings or []) for c in row.criteria]
    return RequirementVersion(
        id=row.requirement_id, project_id=row.project_id, version=row.version, statement=row.statement,
        req_type=row.req_type, classification=row.classification, confidence=row.confidence,
        review_status=row.review_status, content_hash=row.content_hash,
        source=row.src_document, source_pointer=pointer if row.src_document else None,
        acceptance_criteria=criteria, change_request_id=row.change_request_id, warnings=row.warnings or [],
        created_at=row.created_at)


def requirement_rows(session: Session, project_id: str, current_only: bool = False) -> list[RequirementVersionRow]:
    q = (select(RequirementVersionRow).where(RequirementVersionRow.project_id == project_id)
         .options(selectinload(RequirementVersionRow.criteria))
         .order_by(RequirementVersionRow.requirement_id, RequirementVersionRow.version))
    if current_only:
        q = q.where(RequirementVersionRow.is_current.is_(True))
    return list(session.scalars(q))


def active_findings(session: Session, project_id: str) -> list[Finding]:
    rows = session.scalars(select(FindingRow).where(FindingRow.project_id == project_id, FindingRow.active.is_(True)))
    return [Finding(finding_id=r.finding_id, kind=r.kind, message=r.message, severity=r.severity,
                    artifact_ids=r.artifact_ids or [], evidence=r.evidence, confidence=r.confidence, status=r.status)
            for r in rows]


def project_graph(session: Session, project_id: str, store: GraphStore) -> GraphStore:
    """Rebuild the graph projection from the system of record."""
    store.clear()
    for row in requirement_rows(session, project_id):
        m.load_requirement(store, requirement_version_model(row), is_current=row.is_current)
    for a in session.scalars(select(ArtifactRow).where(ArtifactRow.project_id == project_id)):
        model_cls, _, loader = ARTIFACT_TYPES[a.artifact_type]
        loader(store, model_cls.model_validate(a.payload))
    for a in approvals_for(session, project_id):
        m.load_approval(store, {"id": a.id, "artifact_id": a.artifact_id, "artifact_version": a.artifact_version,
                                "approved_hash": a.approved_hash, "approver": a.approver, "role": a.role,
                                "decision": a.decision, "decided_at": a.decided_at, "comment": a.comment})
    for link in session.scalars(select(TraceLinkRow).where(TraceLinkRow.project_id == project_id,
                                                           TraceLinkRow.active.is_(True))):
        if store.get_node(link.src_key) is None or store.get_node(link.dst_key) is None:
            continue
        store.upsert_edge(link.src_key, link.dst_key, link.rel_type, {
            "link_id": link.id, "link_source": link.link_source, "confidence": link.confidence,
            "evidence": link.evidence, "status": link.status, "creator": link.creator,
            "human_decision": link.human_decision, "decided_by": link.decided_by,
            "created_at": link.created_at, "verified_at": link.verified_at, "stale_reason": link.stale_reason})
    return store


def latest_run(session: Session, project_id: str) -> Run | None:
    return session.scalars(select(Run).where(Run.project_id == project_id).order_by(Run.id.desc())).first()


def as_dict(row) -> dict:
    out = {}
    for col in row.__table__.columns:
        v = getattr(row, col.name)
        out[col.name] = v.isoformat() if isinstance(v, datetime) else v
    return out


def persist_agent_runs(session: Session, project_id: str, run_id: int | None, agent_runs: list) -> None:
    """Store agent traces (append-only: a run is never rewritten)."""
    from datetime import datetime

    from hve_assurance.db.models import AgentRunRow

    for a in agent_runs:
        if session.get(AgentRunRow, a.id) is not None:
            continue
        out = a.output or {}
        session.add(AgentRunRow(
            id=a.id, project_id=project_id, run_id=run_id, agent=a.agent, subject=out.get("document") or out.get("subject"),
            goal=a.goal, brain=a.brain, status=a.status, steps=[st.as_dict() for st in a.steps], output=a.output,
            metrics={"tool_calls": a.tool_calls, "llm_calls": a.llm_calls, "cache_hits": a.cache_hits, "tokens": a.tokens},
            error=a.error, started_at=datetime.fromisoformat(a.started_at),
            finished_at=datetime.fromisoformat(a.finished_at) if a.finished_at else None))


def persist_agent_proposals(session: Session, project_id: str, agent_run) -> int:
    """Upsert the reviewed proposals of a completed agent run.

    A human decision on a proposal stays while the proposal's content is unchanged; if the agent proposes
    something different for the same subject, the proposal is reopened (and that is audited). Proposals the
    agent no longer makes are deactivated, never deleted."""
    import hashlib
    import json

    from hve_assurance.db.models import AgentProposalRow

    if agent_run.status != "completed":
        return 0
    existing = {(r.kind, r.subject_key): r for r in session.scalars(
        select(AgentProposalRow).where(AgentProposalRow.project_id == project_id))}
    produced = set()
    for p in (agent_run.output or {}).get("proposals", []):
        key = (p["kind"], p["subject_key"])
        produced.add(key)
        digest = "sha256:" + hashlib.sha256(json.dumps(p, sort_keys=True, default=str).encode()).hexdigest()
        row = existing.get(key)
        if row is None:
            row = AgentProposalRow(project_id=project_id, kind=p["kind"], subject_key=p["subject_key"],
                                   status="proposed", created_at=utcnow())
            session.add(row)
            existing[key] = row
        elif row.content_hash != digest and row.status != "proposed":
            audit(session, project_id, "system", "proposal-reopened", "agent_proposal",
                  f"{p['kind']}:{p['subject_key']}", before={"status": row.status, "decided_by": row.decided_by},
                  after={"status": "proposed"}, comment=f"agent run {agent_run.id} proposed different content")
            row.status, row.decided_by, row.decided_at = "proposed", None, None
        row.agent, row.agent_run_id = agent_run.agent, agent_run.id
        row.title, row.verdict, row.verified = p["title"], p["verdict"], bool(p["verified"])
        row.payload, row.content_hash, row.active = p, digest, True
    if not (agent_run.output or {}).get("not_investigated"):     # only a full pass can retire old proposals
        for key, row in existing.items():
            if key not in produced and row.agent == agent_run.agent:
                row.active = False
    return len(produced)
