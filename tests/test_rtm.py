"""RTM Green/Amber/Red logic (spec Feature 9) on hand-built graphs."""

from hve_assurance.assurance.rtm import build_rtm
from hve_assurance.graph import mapping as m
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.hashing import hash_requirement_version
from hve_assurance.models import AcceptanceCriterion, Finding, LinkStatus, RequirementVersion, ReviewStatus, TraceLink


def _req(status=ReviewStatus.APPROVED):
    rv = RequirementVersion(id="REQ-1", statement="Files up to 5 MB are accepted.", review_status=status,
                            acceptance_criteria=[AcceptanceCriterion(id="AC-1-01", requirement_id="REQ-1",
                                                                     text="A 5 MB file is accepted.")])
    rv.acceptance_criteria[0].review_status = status
    rv.content_hash = hash_requirement_version(rv)
    return rv


def _green_graph(outcome="passed", test_link=LinkStatus.VERIFIED, task_link=LinkStatus.VERIFIED):
    s = MemoryGraphStore()
    rv = _req()
    m.load_requirement(s, rv)
    s.upsert_node("TASK-1", "HVETask", {"review_outcome": "Conformant"})
    s.upsert_node("src/v.py", "CodeArtifact", {"path": "src/v.py"})
    s.upsert_node("T1", "TestCase", {"name": "test_accept"})
    s.upsert_node("X1", "TestExecution", {"outcome": outcome, "executed_at": "2026-11-19T10:00:00"})
    m.add_link(s, TraceLink(source_id=rv.key, target_id="TASK-1", rel_type=m.ADDRESSED_BY, status=task_link))
    m.add_link(s, TraceLink(source_id="TASK-1", target_id="src/v.py", rel_type=m.TOUCHES_FILE, status=LinkStatus.VERIFIED))
    m.add_link(s, TraceLink(source_id="T1", target_id=m.ac_key("AC-1-01", 1), rel_type=m.VERIFIES, status=test_link))
    m.add_link(s, TraceLink(source_id="X1", target_id="T1", rel_type=m.EXECUTES, status=LinkStatus.VERIFIED))
    return s, rv


def _status(store, findings=()):
    rows, summaries = build_rtm(store, findings)
    return summaries[0].assurance_status.value, rows, summaries[0]


def test_green_when_everything_verified_and_passing():
    s, _ = _green_graph()
    status, rows, summ = _status(s)
    assert status == "green", summ.reasons
    assert rows[0].test_cases == "test_accept" and rows[0].latest_result == "passed"
    assert rows[0].code_evidence == "src/v.py" and rows[0].link_status == "verified"


def test_red_when_test_fails():
    s, _ = _green_graph(outcome="failed")
    status, rows, summ = _status(s)
    assert status == "red" and any("failing test" in r for r in summ.reasons)


def test_red_when_test_missing():
    s = MemoryGraphStore()
    m.load_requirement(s, _req())
    status, rows, summ = _status(s)
    assert status == "red" and any("missing test" in r for r in summ.reasons)
    assert rows[0].latest_result == "no test"


def test_amber_when_test_link_only_proposed():
    s, _ = _green_graph(test_link=LinkStatus.PROPOSED)
    status, _, summ = _status(s)
    assert status == "amber" and any("only proposed" in r for r in summ.reasons)


def test_amber_when_requirement_not_approved():
    s2, rv = _green_graph()
    s2.upsert_node(rv.key, "Requirement", {"review_status": "proposed-for-review"})
    status, _, summ = _status(s2)
    assert status == "amber" and "AMBER: requirement not approved" in summ.reasons


def test_amber_when_test_not_run():
    s, _ = _green_graph()
    s.g.remove_node("X1")
    status, rows, _ = _status(s)
    assert status == "amber" and rows[0].latest_result == "not run"


def test_red_on_stale_approval():
    s, rv = _green_graph()
    s.upsert_node("APR-1", "Approval", {"artifact_id": "REQ-1", "artifact_version": 1, "decision": "approved",
                                        "approved_hash": "sha256:old", "approver": "po"})
    status, _, summ = _status(s)
    assert status == "red" and any("stale approval" in r for r in summ.reasons)


def test_red_on_unresolved_contradiction():
    s, _ = _green_graph()
    f = Finding(finding_id="CONFLICT-1", kind="contradiction", message="5 MB vs 10 MB", artifact_ids=["REQ-1"])
    status, _, summ = _status(s, [f])
    assert status == "red"
    f.status = "resolved"
    assert _status(s, [f])[0] == "green"


def test_rejected_requirements_excluded_and_no_criteria_is_red():
    s = MemoryGraphStore()
    rv = RequirementVersion(id="REQ-2", statement="x", review_status=ReviewStatus.APPROVED)
    rv.content_hash = hash_requirement_version(rv)
    m.load_requirement(s, rv)
    rej = RequirementVersion(id="REQ-3", statement="y", review_status=ReviewStatus.REJECTED)
    m.load_requirement(s, rej)
    rows, summaries = build_rtm(s)
    assert [x.requirement_id for x in summaries] == ["REQ-2"]
    assert summaries[0].assurance_status.value == "red" and rows[0].criterion_id == "-"
