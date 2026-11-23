"""Relational system of record (PostgreSQL; portable to SQLite for local fallback and tests).

The graph store is a *projection* of these tables, rebuilt for traversal and RTM computation.

Invariants enforced here:
* ``requirement_versions`` is append-only: a changed statement/criteria creates a new row.
* Human link decisions survive re-ingestion (see ``repository.persist_links``).
* Every human action writes an ``audit_log`` row.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from hve_assurance.models import utcnow

JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    dataset_path: Mapped[str] = mapped_column(Text)
    repo_path: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider: Mapped[str] = mapped_column(String(32))
    repo_path: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="running")
    summary: Mapped[dict] = mapped_column(JSONType, default=dict)


class SourceDocument(Base):
    __tablename__ = "source_documents"
    __table_args__ = (UniqueConstraint("project_id", "path", "content_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(Text)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RequirementVersionRow(Base):
    __tablename__ = "requirement_versions"
    __table_args__ = (UniqueConstraint("project_id", "requirement_id", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    requirement_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    statement: Mapped[str] = mapped_column(Text)
    req_type: Mapped[str] = mapped_column(String(32))
    classification: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float)
    review_status: Mapped[str] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(80))
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    src_document: Mapped[str | None] = mapped_column(Text)
    src_section: Mapped[str | None] = mapped_column(Text)
    src_line_start: Mapped[int | None] = mapped_column(Integer)
    src_line_end: Mapped[int | None] = mapped_column(Integer)
    src_quote: Mapped[str | None] = mapped_column(Text)
    warnings: Mapped[list] = mapped_column(JSONType, default=list)
    change_request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    criteria: Mapped[list[CriterionRow]] = relationship(back_populates="requirement_version",
                                                        cascade="all, delete-orphan", order_by="CriterionRow.criterion_id")


class CriterionRow(Base):
    __tablename__ = "acceptance_criteria"
    __table_args__ = (UniqueConstraint("requirement_version_id", "criterion_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    requirement_version_id: Mapped[int] = mapped_column(ForeignKey("requirement_versions.id", ondelete="CASCADE"),
                                                        index=True)
    criterion_id: Mapped[str] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    origin: Mapped[str] = mapped_column(String(16))
    classification: Mapped[str] = mapped_column(String(32))
    review_status: Mapped[str] = mapped_column(String(32))
    # A criterion can live in a different document than its requirement version: after a change request the
    # version's source is the CR document, while unchanged criteria still point into the BRD.
    src_document: Mapped[str | None] = mapped_column(Text)
    src_line_start: Mapped[int | None] = mapped_column(Integer)
    src_line_end: Mapped[int | None] = mapped_column(Integer)
    warnings: Mapped[list] = mapped_column(JSONType, default=list)

    requirement_version: Mapped[RequirementVersionRow] = relationship(back_populates="criteria")


class ArtifactRow(Base):
    """Evidence artifacts (HVE tasks, plan steps, code, tests, executions, review findings)."""

    __tablename__ = "artifacts"
    __table_args__ = (UniqueConstraint("project_id", "artifact_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    artifact_type: Mapped[str] = mapped_column(String(32), index=True)
    artifact_key: Mapped[str] = mapped_column(String(300))
    title: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSONType)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TraceLinkRow(Base):
    __tablename__ = "trace_links"
    __table_args__ = (UniqueConstraint("project_id", "src_key", "dst_key", "rel_type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    src_key: Mapped[str] = mapped_column(String(300))
    dst_key: Mapped[str] = mapped_column(String(300))
    rel_type: Mapped[str] = mapped_column(String(32), index=True)
    link_source: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    evidence: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), index=True)
    creator: Mapped[str] = mapped_column(String(100))
    human_decision: Mapped[str | None] = mapped_column(String(16))   # confirmed | rejected (sticky)
    decided_by: Mapped[str | None] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(Boolean, default=True)       # false when no longer produced
    stale_reason: Mapped[str | None] = mapped_column(Text)
    stale_evidence_hash: Mapped[str | None] = mapped_column(String(80))   # evidence hash when it went stale
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class FindingRow(Base):
    __tablename__ = "findings"
    __table_args__ = (UniqueConstraint("project_id", "finding_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    finding_id: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(48), index=True)
    message: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16))
    artifact_ids: Mapped[list] = mapped_column(JSONType, default=list)
    evidence: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(24), default="requires-review")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class QualityAssessmentRow(Base):
    """Advisory quality review of one requirement version (spec Feature 4). Rule and AI issues are labelled."""

    __tablename__ = "quality_assessments"
    __table_args__ = (UniqueConstraint("project_id", "requirement_id", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    requirement_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(80))
    score: Mapped[int] = mapped_column(Integer)
    issues: Mapped[list] = mapped_column(JSONType, default=list)
    questions: Mapped[list] = mapped_column(JSONType, default=list)
    suggested_rewrite: Mapped[str | None] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApprovalRow(Base):
    """Human approval bound to requirement ID + version + content hash + approver + role + time (Feature 14)."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    artifact_id: Mapped[str] = mapped_column(String(64), index=True)
    artifact_version: Mapped[int] = mapped_column(Integer)
    approved_hash: Mapped[str] = mapped_column(String(80))
    approver: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(48))
    decision: Mapped[str] = mapped_column(String(16))          # approved | rejected
    comment: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChangeRequestRow(Base):
    __tablename__ = "change_requests"
    __table_args__ = (UniqueConstraint("project_id", "cr_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    cr_id: Mapped[str] = mapped_column(String(64))
    requirement_id: Mapped[str] = mapped_column(String(64))
    from_version: Mapped[int] = mapped_column(Integer)
    to_version: Mapped[int] = mapped_column(Integer)
    document_path: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSONType)                     # parsed CR + diff
    impact_summary: Mapped[str] = mapped_column(Text)
    applied_by: Mapped[str] = mapped_column(String(100))
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    provider: Mapped[str] = mapped_column(String(32))


class ImpactItemRow(Base):
    __tablename__ = "impact_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    change_request_id: Mapped[int] = mapped_column(ForeignKey("change_requests.id", ondelete="CASCADE"), index=True)
    artifact_key: Mapped[str] = mapped_column(String(300))
    label: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(16))
    confidence: Mapped[float] = mapped_column(Float)
    rank: Mapped[int] = mapped_column(Integer)
    evidence: Mapped[list] = mapped_column(JSONType, default=list)
    paths: Mapped[list] = mapped_column(JSONType, default=list)
    recommended_action: Mapped[str] = mapped_column(Text)
    reviewer: Mapped[str] = mapped_column(String(64))
    explanation: Mapped[str | None] = mapped_column(Text)
    explanation_source: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="proposed")  # proposed | confirmed | not-affected
    origin: Mapped[str] = mapped_column(String(16), default="deterministic", server_default="deterministic")
    decided_by: Mapped[str | None] = mapped_column(String(100))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChangePackageRow(Base):
    __tablename__ = "change_packages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    change_request_id: Mapped[int] = mapped_column(ForeignKey("change_requests.id", ondelete="CASCADE"), index=True)
    payload: Mapped[dict] = mapped_column(JSONType)
    markdown: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class HandoffRow(Base):
    """A change package handed to HVE Core, and the closure checks run against HVE Core's results.

    The orchestrator never implements anything and never approves: it hands off, observes the RPI artifacts HVE
    Core writes, re-ingests, and records which definition-of-done checks hold."""

    __tablename__ = "hve_handoffs"
    __table_args__ = (UniqueConstraint("project_id", "change_request_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    change_request_id: Mapped[int] = mapped_column(ForeignKey("change_requests.id", ondelete="CASCADE"), index=True)
    workspace: Mapped[str] = mapped_column(Text)                        # repository HVE Core works in
    handoff_paths: Mapped[list] = mapped_column(JSONType, default=list)  # files written into the workspace
    base_commit: Mapped[str | None] = mapped_column(String(64))
    snapshot: Mapped[dict] = mapped_column(JSONType, default=dict)       # impacted file -> sha256 at handoff
    stage: Mapped[str] = mapped_column(String(32), default="handed-off")  # handed-off | research | plan | changes | review
    verdict: Mapped[str | None] = mapped_column(String(32))              # open | awaiting-human | closed
    checks: Mapped[list] = mapped_column(JSONType, default=list)
    progress: Mapped[dict] = mapped_column(JSONType, default=dict)       # phase -> RPI artifact paths
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    checked_by: Mapped[str | None] = mapped_column(String(100))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))


class AgentRunRow(Base):
    """One bounded agent run: its full reasoning/tool trace and its (validated) submission.

    Agents only propose. What they add (e.g. requirements) is stored through the normal tables as
    ``proposed-for-review``; this row is the explanation of how it was found."""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    agent: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str | None] = mapped_column(Text)
    goal: Mapped[str] = mapped_column(Text)
    brain: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16))
    steps: Mapped[list] = mapped_column(JSONType, default=list)
    output: Mapped[dict | None] = mapped_column(JSONType)
    metrics: Mapped[dict] = mapped_column(JSONType, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentProposalRow(Base):
    """One agent proposal (link assessment, draft test, orphan-test assessment) after deterministic review.

    Proposals never change other tables: a link's status stays a human decision on the link itself, and a
    draft test is never written to the repository. ``status`` is the human decision on the proposal."""

    __tablename__ = "agent_proposals"
    __table_args__ = (UniqueConstraint("project_id", "kind", "subject_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    agent_run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    agent: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32), index=True)
    subject_key: Mapped[str] = mapped_column(String(400))
    title: Mapped[str] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(String(32))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    payload: Mapped[dict] = mapped_column(JSONType)
    content_hash: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), default="proposed")    # proposed | accepted | dismissed
    decided_by: Mapped[str | None] = mapped_column(String(100))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(48))
    target_type: Mapped[str] = mapped_column(String(32))
    target_key: Mapped[str] = mapped_column(Text)
    before: Mapped[dict | None] = mapped_column(JSONType)
    after: Mapped[dict | None] = mapped_column(JSONType)
    comment: Mapped[str | None] = mapped_column(Text)
