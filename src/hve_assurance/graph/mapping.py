"""Mapping canonical models <-> graph nodes/edges (spec Feature 7 ontology).

Node labels: Source, Requirement, AcceptanceCriterion, Decision, HVETask, PlanStep, CodeArtifact,
TestCase, TestExecution, ReviewFinding, Approval, ChangeRequest.

Requirement and AcceptanceCriterion nodes are versioned (``REQ-014@v1``, ``AC-014-01@v1``) so a
change never overwrites history. ``is_current`` marks the latest version.
"""

from __future__ import annotations

from hve_assurance.graph.store import GraphStore
from hve_assurance.ingest.brd_parser import BRDDocument
from hve_assurance.models import LinkStatus, RequirementVersion, SourcePointer, TraceLink

# relationship types
SUPPORTS = "SUPPORTS"
HAS_CRITERION = "HAS_CRITERION"
ADDRESSED_BY = "ADDRESSED_BY"
HAS_PLAN_STEP = "HAS_PLAN_STEP"
MODIFIES = "MODIFIES"
TOUCHES_FILE = "TOUCHES_FILE"
IMPLEMENTS = "IMPLEMENTS"
VERIFIES = "VERIFIES"
TESTS = "TESTS"
EXECUTES = "EXECUTES"
CONCERNS = "CONCERNS"
APPROVES = "APPROVES"
REFERENCES = "REFERENCES"
MOTIVATES = "MOTIVATES"
CHANGES = "CHANGES"        # ChangeRequest -> Requirement version
IMPACTS = "IMPACTS"


def source_key(document: str) -> str:
    return f"SRC:{document}"


def ac_key(ac_id: str, version: int) -> str:
    return f"{ac_id}@v{version}"


def pointer_props(p: SourcePointer | None) -> dict:
    if p is None:
        return {}
    return {"src_document": p.document, "src_section": p.section, "src_line_start": p.line_start,
            "src_line_end": p.line_end, "src_quote": p.quote}


def link_props(link: TraceLink) -> dict:
    return {"link_source": link.link_source, "confidence": link.confidence, "evidence": link.evidence,
            "status": link.status, "creator": link.creator, "created_at": link.created_at,
            "verified_at": link.verified_at, "stale_reason": link.stale_reason}


def add_link(store: GraphStore, link: TraceLink) -> None:
    store.upsert_edge(link.source_id, link.target_id, link.rel_type, link_props(link))


def load_document(store: GraphStore, doc: BRDDocument) -> str:
    key = source_key(doc.path)
    store.upsert_node(key, "Source", {"document": doc.path, "content_hash": doc.content_hash})
    return key


def load_requirement(store: GraphStore, rv: RequirementVersion, is_current: bool = True) -> str:
    store.upsert_node(rv.key, "Requirement", {
        "requirement_id": rv.id, "version": rv.version, "statement": rv.statement, "req_type": rv.req_type,
        "classification": rv.classification, "confidence": rv.confidence, "review_status": rv.review_status,
        "content_hash": rv.content_hash, "is_current": is_current, "created_at": rv.created_at,
        "change_request_id": rv.change_request_id, "project_id": rv.project_id, "warnings": rv.warnings,
        **pointer_props(rv.source_pointer)})

    p = rv.source_pointer
    if p and p.line_start is not None:
        skey = source_key(p.document)
        if store.get_node(skey) is None:
            store.upsert_node(skey, "Source", {"document": p.document})
        add_link(store, TraceLink(source_id=skey, target_id=rv.key, rel_type=SUPPORTS, link_source="quote-match",
                                  evidence=f"{p.document}:L{p.line_start}-{p.line_end}", status=LinkStatus.VERIFIED,
                                  creator="extraction"))

    for ac in rv.acceptance_criteria:
        k = ac_key(ac.id, rv.version)
        store.upsert_node(k, "AcceptanceCriterion", {
            "criterion_id": ac.id, "requirement_id": rv.id, "requirement_version": rv.version, "text": ac.text,
            "kind": ac.kind, "origin": ac.origin, "classification": ac.classification,
            "review_status": ac.review_status, "is_current": is_current, **pointer_props(ac.source_pointer)})
        add_link(store, TraceLink(
            source_id=rv.key, target_id=k, rel_type=HAS_CRITERION,
            link_source="source-structure" if ac.origin == "source" else "generated",
            status=LinkStatus.VERIFIED if ac.origin == "source" else LinkStatus.PROPOSED,
            confidence=1.0 if ac.origin == "source" else 0.5, creator="extraction"))
    return rv.key


def task_key(task_id: str) -> str:
    return f"TASK:{task_id}"


def step_key(step_id: str) -> str:
    return f"STEP:{step_id}"


def code_key(path: str) -> str:
    return f"CODE:{path}"


def test_key(test_id: str) -> str:
    return f"TEST:{test_id}"


def review_key(finding_id: str) -> str:
    return f"RF:{finding_id}"


def load_task(store: GraphStore, t) -> str:  # t: HVETask
    k = task_key(t.id)
    store.upsert_node(k, "HVETask", {
        "task_id": t.id, "title": t.title, "task_slug": t.task_slug, "task_date": t.task_date,
        "requirement_ids": t.requirement_ids, "decisions": t.decisions, "assumptions": t.assumptions,
        "planned_files": t.planned_files, "changed_files": t.changed_files, "tests_executed": t.tests_executed,
        "review_outcome": t.review_outcome, "follow_ups": t.follow_ups, "content_hash": t.content_hash,
        "artifact_paths": [f"{kind}={path}" for kind, path in sorted(t.artifact_paths.items())],
        "source": t.source})
    return k


def load_step(store: GraphStore, s) -> str:  # s: PlanStep
    k = step_key(s.id)
    store.upsert_node(k, "PlanStep", {
        "step_id": s.step_id, "task_id": s.task_id, "title": s.title, "requirement_ids": s.requirement_ids,
        "requirement_text": s.requirement_text, "referenced_files": s.referenced_files,
        "changed_files": s.changed_files, "goals": s.goals, "completed": s.completed, "source": s.source})
    return k


def load_code(store: GraphStore, c) -> str:  # c: CodeArtifact
    k = code_key(c.path)
    store.upsert_node(k, "CodeArtifact", {
        "path": c.path, "language": c.language, "symbols": c.symbols,
        "constants": [f"{name}={value}" for name, value in c.constants.items()], "content_hash": c.content_hash})
    return k


def load_test(store: GraphStore, t) -> str:  # t: TestCase
    k = test_key(t.id)
    store.upsert_node(k, "TestCase", {
        "test_id": t.id, "name": t.name, "file": t.file, "classname": t.classname, "docstring": t.docstring,
        "declared_criteria": t.declared_criteria, "assertions": t.assertions, "literals": t.literals,
        "imported_files": t.imported_files, "content_hash": t.content_hash})
    return k


def load_execution(store: GraphStore, e) -> str:  # e: TestExecution
    store.upsert_node(e.id, "TestExecution", {
        "test_id": e.test_id, "outcome": e.outcome, "duration_s": e.duration_s, "message": e.message,
        "report": e.report, "executed_at": e.executed_at, "content_hash": e.content_hash})
    return e.id


def approval_key(approval_id: int | str) -> str:
    return f"APR:{approval_id}"


def load_approval(store: GraphStore, a: dict) -> str | None:
    """a: approval row as dict (id, artifact_id, artifact_version, approved_hash, approver, role, decision, decided_at)."""
    k = approval_key(a["id"])
    store.upsert_node(k, "Approval", {key: a.get(key) for key in (
        "artifact_id", "artifact_version", "approved_hash", "approver", "role", "decision", "decided_at", "comment")})
    target = f"{a['artifact_id']}@v{a['artifact_version']}"
    if store.get_node(target) is not None:
        store.upsert_edge(k, target, APPROVES, {"status": "verified", "link_source": "human", "creator": a.get("approver")})
    return k


def load_review_finding(store: GraphStore, rf) -> str:  # rf: ReviewFinding
    k = review_key(rf.id)
    store.upsert_node(k, "ReviewFinding", {
        "finding_id": rf.finding_id, "task_id": rf.task_id, "title": rf.title, "severity": rf.severity,
        "requirement_ids": rf.requirement_ids, "step_ids": rf.step_ids, "resolved": rf.resolved,
        "source": rf.source, **{f"detail_{i}": f"{key}: {val}" for i, (key, val) in enumerate(rf.details.items())}})
    return k


def current_requirements(store: GraphStore) -> list[dict]:
    reqs = [n for n in store.nodes("Requirement") if n.get("is_current")]
    return sorted(reqs, key=lambda n: n["requirement_id"])


def node_title(node: dict) -> str:
    """Short human-readable title of a graph node."""
    label = node["label"]
    if label == "Requirement":
        return f"{node['requirement_id']} v{node['version']}"
    if label == "AcceptanceCriterion":
        return node["criterion_id"]
    if label == "HVETask":
        return node["task_id"]
    if label == "PlanStep":
        return f"{node['task_id']} {node['step_id']}"
    if label == "CodeArtifact":
        return node["path"]
    if label == "TestCase":
        return node["name"]
    if label == "TestExecution":
        return f"{node['outcome']}"
    if label == "ReviewFinding":
        return node["finding_id"]
    if label == "Source":
        return node["document"]
    if label == "Approval":
        return f"{node.get('artifact_id')} v{node.get('artifact_version')} approval by {node.get('approver')}"
    return node["key"]
