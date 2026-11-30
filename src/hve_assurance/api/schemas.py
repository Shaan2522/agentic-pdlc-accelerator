"""API response/request models. They define the OpenAPI schema the React client types are generated from."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database_backend: str
    database_ok: bool
    database_fallback: bool
    llm_provider: str
    available_providers: list[str]
    graph_backend: str
    graph_ok: bool = True
    graph_error: str | None = None
    version: str


class ProjectOut(BaseModel):
    id: str
    name: str
    dataset_path: str
    repo_path: str | None
    last_run: RunOut | None = None


class ProjectCreate(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{2,64}$")
    name: str
    dataset_path: str
    repo_path: str | None = None


class RunOut(BaseModel):
    id: int
    started_at: str
    finished_at: str | None
    provider: str
    status: str
    repo_path: str | None
    summary: dict


class IngestRequest(BaseModel):
    provider: Literal["offline", "groq", "azure"] | None = None


class LinkInfo(BaseModel):
    id: int | None = None
    rel_type: str
    status: str
    link_source: str | None = None
    confidence: float | None = None
    evidence: str | None = None
    human_decision: str | None = None
    decided_by: str | None = None


class CountBy(BaseModel):
    green: int = 0
    amber: int = 0
    red: int = 0


class Dashboard(BaseModel):
    project_id: str
    last_run: RunOut | None
    requirements_total: int
    requirements_approved: int
    requirements_with_provenance: int
    requirements_with_implementation: int
    requirements_ai_proposed: int
    status: CountBy
    criteria_total: int
    criteria_generated: int
    criteria_with_tests: int
    criteria_passing: int
    missing_tests: list[str]
    failing_tests: list[str]
    orphan_tests: list[str]
    tests_total: int
    links_by_status: dict[str, int]
    links_by_type: dict[str, int]
    findings_by_severity: dict[str, int]
    hve_tasks: int
    contradictions: int
    unit_ambiguities: int
    quality_average: float | None
    quality_flagged: int
    approvals_valid: int
    approvals_stale: int
    change_requests: int
    impact_open: int


class RequirementListItem(BaseModel):
    requirement_id: str
    version: int
    statement: str
    req_type: str
    classification: str
    confidence: float
    review_status: str
    source: str | None
    assurance_status: str
    criteria_total: int
    criteria_with_tests: int
    criteria_passing: int
    versions: int


class SourcePassage(BaseModel):
    document: str
    section: str | None
    line_start: int
    line_end: int
    lines: list[SourceLine]


class SourceLine(BaseModel):
    number: int
    text: str
    highlighted: bool


class TestEvidence(BaseModel):
    key: str
    name: str
    file: str
    link: LinkInfo
    outcome: str
    executed_at: str | None = None
    message: str | None = None


class CriterionDetail(BaseModel):
    criterion_id: str
    text: str
    kind: str
    origin: str
    classification: str
    review_status: str
    line_start: int | None
    document: str | None = None
    tests: list[TestEvidence]
    status: str
    reasons: list[str]


class FileEvidence(BaseModel):
    path: str
    link: LinkInfo


class StepDetail(BaseModel):
    key: str
    step_id: str
    title: str | None
    completed: bool
    files: list[FileEvidence]


class TaskDetail(BaseModel):
    key: str
    task_id: str
    title: str | None
    review_outcome: str | None
    link: LinkInfo
    steps: list[StepDetail]
    files: list[FileEvidence]
    artifact_paths: list[str]


class ReviewFindingOut(BaseModel):
    key: str
    finding_id: str
    title: str | None
    severity: str
    resolved: bool
    task_id: str | None


class VersionOut(BaseModel):
    version: int
    statement: str
    review_status: str
    content_hash: str
    is_current: bool
    created_at: str
    change_request_id: str | None
    source_document: str | None = None


class FindingOut(BaseModel):
    id: int | None = None
    finding_id: str
    kind: str
    message: str
    severity: str
    artifact_ids: list[str]
    evidence: str | None = None
    status: str


class RequirementDetail(BaseModel):
    approvals: list["ApprovalOut"] = []
    requirement: RequirementListItem
    reasons: list[str]
    warnings: list[str]
    source: SourcePassage | None
    criteria: list[CriterionDetail]
    tasks: list[TaskDetail]
    review_findings: list[ReviewFindingOut]
    versions: list[VersionOut]
    findings: list[FindingOut]


class RTMRowOut(BaseModel):
    requirement_id: str
    version: int
    requirement: str
    source: str
    classification: str
    review_status: str
    criterion_id: str
    criterion: str
    criterion_origin: str
    hve_tasks: str
    code_evidence: str
    test_cases: str
    latest_result: str
    review_evidence: str
    link_status: str
    assurance_status: str
    reasons: str
    criterion_status: str
    criterion_reasons: str


class GraphNode(BaseModel):
    id: str
    label: str
    title: str
    subtitle: str | None = None
    status: str | None = None
    is_focus: bool = False


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    rel_type: str
    status: str | None
    link_source: str | None = None
    confidence: float | None = None


class GraphOut(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class LinkAssessmentInfo(BaseModel):
    """The trace-investigator agent's advisory assessment of a proposed link (the decision stays human)."""

    proposal_id: int
    verdict: str
    verified: bool
    rationale: str


class LinkOut(BaseModel):
    id: int
    src_key: str
    src_title: str
    src_label: str
    dst_key: str
    dst_title: str
    dst_label: str
    rel_type: str
    status: str
    link_source: str
    confidence: float
    evidence: str | None
    creator: str
    human_decision: str | None
    decided_by: str | None
    active: bool
    updated_at: str
    agent_assessment: LinkAssessmentInfo | None = None
    stale_reason: str | None = Field(None, description="Set while the link's evidence is stale (until it changes)")


class LinkDecision(BaseModel):
    decision: Literal["confirm", "reject", "reset"]
    actor: str = Field(min_length=2, max_length=100)
    comment: str | None = Field(None, max_length=1000)


class AuditOut(BaseModel):
    id: int
    at: str
    actor: str
    action: str
    target_type: str
    target_key: str
    before: dict | None
    after: dict | None
    comment: str | None


class KindCoverageOut(BaseModel):
    criteria: list[str]
    tested: list[str]
    passing: list[str]
    tests: list[str]


class RequirementCoverageOut(BaseModel):
    requirement_id: str
    version: int
    statement: str
    req_type: str
    has_threshold: bool
    criteria_total: int
    criteria_with_tests: int
    criteria_passing: int
    kinds: dict[str, KindCoverageOut]
    gaps: list[str]


class CoverageOut(BaseModel):
    requirements: list[RequirementCoverageOut]
    criteria_total: int
    criteria_with_tests: int
    criteria_passing: int
    criterion_coverage: float
    passing_coverage: float
    tests_total: int
    orphan_tests: list[str]


class QualityIssueOut(BaseModel):
    rule: str
    severity: str
    message: str
    evidence: str | None
    source: str


class QualityOut(BaseModel):
    requirement_id: str
    version: int
    statement: str
    score: int
    issues: list[QualityIssueOut]
    questions: list[str]
    suggested_rewrite: str | None
    sources: list[str]
    is_current: bool


class ConsistencyOut(BaseModel):
    contradictions: list[FindingOut]
    unit_ambiguities: list[FindingOut]
    unit_convention: str


class ApprovalIn(BaseModel):
    decision: Literal["approve", "reject"]
    actor: str = Field(min_length=2, max_length=100)
    role: Literal["product-owner", "business-analyst", "architect", "qa-lead", "security", "reviewer"] = "product-owner"
    comment: str | None = Field(None, max_length=1000)
    version: int | None = Field(None, description="Version being reviewed; must be the current one")


class ApprovalOut(BaseModel):
    id: int
    requirement_id: str
    version: int
    approver: str
    role: str
    decision: str
    state: str                       # approved | rejected | stale
    approved_hash: str
    decided_at: str
    comment: str | None


class AvailableChangeRequest(BaseModel):
    path: str
    cr_id: str | None
    requirement_id: str | None
    new_statement: str | None
    applied: bool
    warnings: list[str]


class ApplyChangeRequest(BaseModel):
    path: str
    actor: str = Field(min_length=2, max_length=100)
    provider: Literal["offline", "groq", "azure"] | None = None


class ConstraintChangeOut(BaseModel):
    kind: str
    old: str
    new: str


class ChangeDiffOut(BaseModel):
    from_version: int
    to_version: int
    category: str | None
    changed_fields: list[str]
    old_statement: str
    new_statement: str
    criteria_modified: list[str]
    criteria_added: list[str]
    criteria_removed: list[str]
    criteria_unchanged: list[str]
    constraint_changes: list[ConstraintChangeOut]
    old_hash: str
    new_hash: str


class ImpactItemOut(BaseModel):
    id: int
    artifact_key: str
    label: str
    title: str
    category: str
    confidence: float
    rank: int
    evidence: list[str]
    paths: list[str]
    recommended_action: str
    reviewer: str
    explanation: str | None
    explanation_source: str | None
    status: str
    decided_by: str | None
    origin: str = "deterministic"


class ChangeRequestOut(BaseModel):
    id: int
    cr_id: str
    requirement_id: str
    from_version: int
    to_version: int
    document_path: str
    applied_by: str
    applied_at: str
    provider: str
    impact_summary: str
    counts: dict[str, int]
    decided: int


class ChangeRequestDetail(ChangeRequestOut):
    reason: str | None
    requestor: str | None
    date: str | None
    open_questions: list[str]
    diff: ChangeDiffOut
    items: list[ImpactItemOut]
    stale_approvals: list[ApprovalOut]
    contradictions: list[FindingOut]
    package: dict


class ImpactDecision(BaseModel):
    decision: Literal["confirm", "not-affected", "reset"]
    actor: str = Field(min_length=2, max_length=100)
    comment: str | None = Field(None, max_length=1000)


class RequirementEdit(BaseModel):
    statement: str = Field(min_length=5, max_length=4000)
    criteria: dict[str, str | None] = Field(default_factory=dict, description="criterion ID -> new text; null removes")
    reason: str = Field(min_length=3, max_length=1000)
    actor: str = Field(min_length=2, max_length=100)
    version: int = Field(description="The version being edited; must be the current one")


class FindingDecision(BaseModel):
    status: Literal["resolved", "dismissed", "requires-review"]
    actor: str = Field(min_length=2, max_length=100)
    comment: str | None = Field(None, max_length=1000)


ProjectOut.model_rebuild()
SourcePassage.model_rebuild()

RequirementDetail.model_rebuild()


class AgentStepOut(BaseModel):
    n: int
    kind: str
    content: str | None = None
    tool: str | None = None
    args: dict | None = None
    result: str | None = None
    ms: int = 0


class AgentRunOut(BaseModel):
    id: str
    run_id: int | None
    agent: str
    subject: str | None
    goal: str
    brain: str
    status: str
    started_at: str
    finished_at: str | None
    tool_calls: int
    llm_calls: int
    cache_hits: int
    tokens: int
    added: list[str]
    notes: str | None
    error: str | None
    summary: dict[str, int] = Field(default_factory=dict)


class AgentRunDetail(AgentRunOut):
    steps: list[AgentStepOut]
    output: dict | None


class AgentCitation(BaseModel):
    path: str
    line_start: int
    line_end: int | None = None
    quote: str
    verified: bool
    reason: str | None = None


class StubCheck(BaseModel):
    check: str
    ok: bool
    detail: str = ""


class AgentProposalOut(BaseModel):
    """A reviewed agent proposal. ``verified`` = every cited passage was found at the cited lines (link and
    orphan assessments) or every deterministic check passed (draft tests)."""

    id: int
    agent: str
    agent_run_id: str | None
    kind: str                       # link-assessment | test-stub | orphan-test
    subject_key: str
    title: str
    verdict: str
    verified: bool
    rationale: str
    evidence: list[AgentCitation]
    checks: list[StubCheck] = Field(default_factory=list)
    code: str | None = None
    file: str | None = None
    criterion_id: str | None = None
    requirement_id: str | None = None
    criterion_text: str | None = None
    implementation_found: bool | None = None
    link_id: int | None = None
    link_status: str | None = None
    status: str                     # proposed | accepted | dismissed
    decided_by: str | None
    decided_at: str | None
    active: bool
    updated_at: str


class ProposalDecision(BaseModel):
    decision: Literal["accept", "dismiss", "reset"]
    actor: str = Field(min_length=2, max_length=100)
    comment: str | None = Field(None, max_length=1000)


# ---- HVE orchestration (handoff to HVE Core and closure check)


class HandoffIn(BaseModel):
    actor: str = Field(min_length=2, max_length=100)


class ClosureCheckIn(BaseModel):
    actor: str = Field(min_length=2, max_length=100)
    provider: str | None = Field(None, description="AI provider for re-ingestion; default: the project's")


class ClosureCheckOut(BaseModel):
    id: str
    title: str
    status: Literal["pass", "fail", "human", "warn"]
    blocking: bool
    details: list[str]
    action: str | None


class HandoffOut(BaseModel):
    cr_id: str
    requirement_id: str
    to_version: int
    workspace: str
    handoff_paths: list[str]
    base_commit: str | None
    stage: Literal["handed-off", "research", "plan", "changes", "review"]
    verdict: Literal["open", "awaiting-human", "closed"] | None
    progress: dict[str, list[str]]
    checks: list[ClosureCheckOut]
    created_by: str
    created_at: str
    checked_by: str | None
    checked_at: str | None
    check_running: bool = Field(False, description="A closure check is running in the background; poll until false")
    check_started_at: str | None = None
    check_started_by: str | None = None
    check_error: str | None = Field(None, description="Why the last background closure check failed, if it did")
    simulator_command: str = Field(description="Demo only: the command that plays HVE Core's part (simulated)")


class MetricRow(BaseModel):
    label: str
    value: str
    target: str | None = Field(description="Spec §12 target, when the metric has one")
    met: bool | None = Field(description="Whether the target is met; null for metrics without a target")


class EvaluationResultOut(BaseModel):
    provider: str
    model: str | None
    evaluated_at: str | None
    all_targets_met: bool
    ground_truth_sha256: str | None = Field(description="Ground truth the result was scored against")
    rows: list[MetricRow]
    impact_missed: list[str]
    impact_unexpected: list[str]
    llm_calls: int
    llm_warnings: int


class EvaluationDatasetOut(BaseModel):
    name: str
    held_out: bool = Field(description="Authored blind and frozen before the system first ran on it")
    frozen: str | None
    ground_truth_sha256: str
    notes: list[str]
    first_runs: list[EvaluationResultOut] = Field(description="Tracked first run per provider (held-out score)")
    latest: list[EvaluationResultOut] = Field(description="Most recent run per provider (local, gitignored)")


class EvaluationRunIn(BaseModel):
    dataset: str = Field(description="Dataset name under data/, e.g. kyc_poc")
