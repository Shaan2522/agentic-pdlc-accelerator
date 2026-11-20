"""Canonical artifact model (spec Feature 6).

Every artifact - BRD requirement, HVE task, code file, test, approval - is normalized into one of
these pydantic models. Normalization never discards the original evidence: every artifact keeps a
``source`` (file) and, where applicable, a ``source_pointer`` (section + line span + quote).
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- enums


class Classification(StrEnum):
    """Where a requirement / criterion came from (spec Feature 2)."""

    EXPLICIT = "explicit"          # directly stated in the source, quote verified
    DERIVED = "derived"            # logically derived from explicit content, quote verified
    AI_PROPOSED = "ai-proposed"    # model suggestion, no verified source passage


class ReviewStatus(StrEnum):
    """Human review state of a requirement version. AI output always starts at PROPOSED."""

    PROPOSED = "proposed-for-review"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"      # an older version replaced by a newer one (kept for audit)


class LinkStatus(StrEnum):
    """Trace-link lifecycle (spec Feature 8). Semantic links always start PROPOSED."""

    PROPOSED = "proposed"
    CONFIRMED = "confirmed"        # a human accepted it
    VERIFIED = "verified"          # deterministic evidence (exact ID, execution result) backs it
    REJECTED = "rejected"
    STALE = "stale"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    STALE = "stale"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ImpactCategory(StrEnum):
    DIRECT = "direct"
    INDIRECT = "indirect"
    POSSIBLE = "possible"
    UNAFFECTED = "unaffected"


class AssuranceStatus(StrEnum):
    GREEN = "green"
    AMBER = "amber"
    RED = "red"


# --------------------------------------------------------------------------- base


class SourcePointer(BaseModel):
    """Pointer back to the original evidence. Line numbers are 1-based and inclusive."""

    document: str
    section: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    quote: str | None = None


class Artifact(BaseModel):
    """Common fields shared by every canonical artifact."""

    id: str
    artifact_type: str
    project_id: str = "default"
    title: str | None = None
    version: int = 1
    source: str | None = None                  # originating file (relative path)
    source_pointer: SourcePointer | None = None
    content_hash: str | None = None
    status: str = "current"
    created_at: datetime = Field(default_factory=utcnow)
    warnings: list[str] = Field(default_factory=list)

    @property
    def key(self) -> str:
        """Graph node key. Versioned artifacts override this so each version is a distinct node."""
        return self.id


# --------------------------------------------------------------------------- requirements


class AcceptanceCriterion(Artifact):
    artifact_type: Literal["acceptance_criterion"] = "acceptance_criterion"
    requirement_id: str
    text: str
    origin: Literal["source", "generated"] = "source"
    kind: Literal["positive", "negative", "boundary", "other"] = "other"
    classification: Classification = Classification.EXPLICIT
    review_status: ReviewStatus = ReviewStatus.PROPOSED


class RequirementVersion(Artifact):
    """One immutable version of a requirement. Editing creates a new version (spec Feature 12)."""

    artifact_type: Literal["requirement"] = "requirement"
    statement: str
    req_type: str = "functional"
    classification: Classification = Classification.EXPLICIT
    confidence: float = 1.0
    review_status: ReviewStatus = ReviewStatus.PROPOSED
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)
    change_request_id: str | None = None      # set when this version was produced by a CR

    @property
    def key(self) -> str:
        return f"{self.id}@v{self.version}"


class Requirement(BaseModel):
    """Stable requirement identity holding the full, append-only version history."""

    requirement_id: str
    versions: list[RequirementVersion] = Field(default_factory=list)

    @property
    def current(self) -> RequirementVersion:
        return max(self.versions, key=lambda v: v.version)

    def get(self, version: int) -> RequirementVersion:
        for v in self.versions:
            if v.version == version:
                return v
        raise KeyError(f"{self.requirement_id} has no version {version}")


# --------------------------------------------------------------------------- HVE artifacts


class HVETask(Artifact):
    artifact_type: Literal["hve_task"] = "hve_task"
    task_slug: str
    task_date: str | None = None
    requirement_ids: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    planned_files: list[str] = Field(default_factory=list)
    changed_files: list[str] = Field(default_factory=list)
    tests_executed: list[str] = Field(default_factory=list)
    review_outcome: str | None = None
    follow_ups: list[str] = Field(default_factory=list)
    artifact_paths: dict[str, str] = Field(default_factory=dict)   # kind -> path


class PlanStep(Artifact):
    artifact_type: Literal["plan_step"] = "plan_step"
    task_id: str
    step_id: str                        # e.g. P01-T01
    requirement_ids: list[str] = Field(default_factory=list)
    referenced_files: list[str] = Field(default_factory=list)   # planned (plan References:)
    changed_files: list[str] = Field(default_factory=list)      # reported in the changes record
    requirement_text: list[str] = Field(default_factory=list)   # Requirements: bullets without an ID
    goals: list[str] = Field(default_factory=list)
    completed: bool = False


class CodeArtifact(Artifact):
    artifact_type: Literal["code"] = "code"
    path: str
    language: str | None = None
    symbols: list[str] = Field(default_factory=list)
    constants: dict[str, str] = Field(default_factory=dict)


class TestCase(Artifact):
    __test__ = False  # not a pytest class
    artifact_type: Literal["test_case"] = "test_case"
    name: str
    file: str
    classname: str | None = None
    declared_criteria: list[str] = Field(default_factory=list)    # IDs found in docstring/marker
    docstring: str | None = None
    assertions: list[str] = Field(default_factory=list)
    imported_files: list[str] = Field(default_factory=list)      # repo files the test module imports
    literals: list[str] = Field(default_factory=list)            # numeric / string literals in the body


class TestExecution(Artifact):
    __test__ = False
    artifact_type: Literal["test_execution"] = "test_execution"
    test_id: str
    outcome: Literal["passed", "failed", "error", "skipped"]
    duration_s: float | None = None
    message: str | None = None
    report: str | None = None
    executed_at: str | None = None     # JUnit testsuite timestamp


class ReviewFinding(Artifact):
    artifact_type: Literal["review_finding"] = "review_finding"
    task_id: str
    finding_id: str
    severity: Severity = Severity.MEDIUM
    requirement_ids: list[str] = Field(default_factory=list)
    step_ids: list[str] = Field(default_factory=list)
    details: dict[str, str] = Field(default_factory=dict)
    resolved: bool = False


# --------------------------------------------------------------------------- governance


class Approval(Artifact):
    """Approval bound to artifact ID + version + content hash (spec Feature 14)."""

    artifact_type: Literal["approval"] = "approval"
    artifact_id: str
    artifact_version: int
    approved_hash: str
    approver: str
    role: str = "reviewer"
    decision: ApprovalStatus = ApprovalStatus.APPROVED
    decided_at: datetime = Field(default_factory=utcnow)


class ChangeRequest(Artifact):
    artifact_type: Literal["change_request"] = "change_request"
    requirement_id: str
    from_version: int | None = None
    to_version: int | None = None
    new_statement: str
    ac_changes: dict[str, str | None] = Field(default_factory=dict)  # AC id -> new text (None = remove)
    reason: str | None = None
    requestor: str | None = None
    category: str | None = None
    changed_fields: list[str] = Field(default_factory=list)


class TraceLink(BaseModel):
    """Typed relationship with the provenance properties required by spec Feature 7."""

    source_id: str
    target_id: str
    rel_type: str
    link_source: str = "unknown"      # exact-id | metadata | repo-evidence | rule | semantic | human
    confidence: float = 1.0
    evidence: str | None = None
    status: LinkStatus = LinkStatus.PROPOSED
    creator: str = "system"
    created_at: datetime = Field(default_factory=utcnow)
    verified_at: datetime | None = None
    stale_reason: str | None = None            # e.g. "CR-002 changed AC-014-02"
    stale_evidence_hash: str | None = None     # evidence content hash when it went stale; a new hash clears it


class Finding(BaseModel):
    """Any assurance finding: parse warning, quality issue, contradiction, missing evidence..."""

    finding_id: str
    kind: str
    message: str
    severity: Severity = Severity.MEDIUM
    artifact_ids: list[str] = Field(default_factory=list)
    evidence: str | None = None
    confidence: float | None = None
    status: str = "requires-review"
