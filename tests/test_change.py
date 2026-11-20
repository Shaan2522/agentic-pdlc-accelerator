"""Change requests, versioning, approvals, impact analysis and the HVE change package (spec Features 12-15)."""

import pytest

from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.assurance.approvals import approval_state
from hve_assurance.assurance.change_package import build_package, component_name, render_markdown
from hve_assurance.assurance.contradictions import extract_constraints
from hve_assurance.assurance.impact import analyse_impact
from hve_assurance.assurance.versioning import ChangeRequestError, apply_change_request
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.ingest.cr_parser import parse_change_request
from hve_assurance.models import ApprovalStatus, ReviewStatus
from hve_assurance.pipeline import analyse, ingest_and_extract, ingest_repository, record_approval


@pytest.fixture(scope="module")
def scenario(ground_truth):
    return ground_truth["change_scenarios"][0]


@pytest.fixture(scope="module")
def cr(dataset, scenario):
    return parse_change_request(dataset / scenario["change_request"], dataset)


@pytest.fixture
def world(dataset):
    store, p = MemoryGraphStore(), OfflineProvider()
    run = ingest_and_extract(dataset, p, store, "T")
    ingest_repository(run, dataset / "repo", p, store, "T")
    analyse(run, p)
    return run, store


def _req(run, rid):
    return next(r for r in run.extraction.requirements if r.id == rid)


# ---------------------------------------------------------------- parsing + versioning


def test_change_request_parsed(cr, scenario):
    assert (cr.cr_id, cr.requirement_id) == ("CR-002", scenario["requirement"])
    assert "10 MB" in cr.new_statement and cr.new_statement_lines == (19, 20)
    assert sorted(cr.ac_changes) == scenario["criteria_modified"]
    assert len(cr.open_questions) == 2 and cr.warnings == []


def test_apply_creates_new_version_without_touching_old(world, cr, scenario):
    run, _ = world
    old = _req(run, "REQ-014")
    old_hash, old_statement = old.content_hash, old.statement
    new, diff = apply_change_request(old, cr)
    assert (old.version, old.statement, old.content_hash) == (1, old_statement, old_hash)     # unchanged
    assert new.version == 2 and new.change_request_id == "CR-002" and new.content_hash != old_hash
    assert new.review_status == ReviewStatus.PROPOSED                                        # never auto-approved
    assert new.source_pointer.document == "change_requests/CR-002.md" and new.source_pointer.line_start == 19
    assert diff.criteria_modified == scenario["criteria_modified"]
    assert diff.criteria_unchanged == scenario["criteria_unchanged"]
    changes = {c.kind: (c.old, c.new) for c in diff.constraint_changes}
    assert changes["max-size"] == tuple(scenario["constraint_changes"]["max-size"])
    assert {c.kind: c.new_values for c in diff.constraint_changes}["file-types"] == scenario["constraint_changes"]["file-types"][1]
    by_id = {a.id: a for a in new.acceptance_criteria}
    assert by_id["AC-014-02"].kind == "negative" and by_id["AC-014-02"].source_pointer.document == cr.path
    assert by_id["AC-014-04"].text == {a.id: a for a in old.acceptance_criteria}["AC-014-04"].text


def test_change_request_must_target_the_requirement(world, cr):
    run, _ = world
    with pytest.raises(ChangeRequestError):
        apply_change_request(_req(run, "REQ-015"), cr)


def test_approval_state_is_hash_bound():
    assert approval_state("approved", "h1", "h1") == ApprovalStatus.APPROVED
    assert approval_state("approved", "h1", "h2") == ApprovalStatus.STALE
    assert approval_state("rejected", "h1", "h2") == ApprovalStatus.REJECTED


# ---------------------------------------------------------------- impact


def _impact(world, cr, provider=None):
    run, store = world
    old = _req(run, "REQ-014")
    record_approval(store, old, "po", "product-owner", "approved", "t-1")
    _, diff = apply_change_request(old, cr)
    return analyse_impact(store, diff, extract_constraints(run.repo, run.scan), provider)


def _match(items, exp):
    return [i for i in items if i.label == exp["label"] and (i.title == exp["match"] or i.title.startswith(exp["match"]))]


def test_impact_matches_ground_truth(world, cr, scenario):
    report = _impact(world, cr)
    # the deterministic analysis covers what the graph and rules can reach; outside-graph items are the
    # impact-analyst agent's job (tests/test_impact_analyst.py, evaluation)
    expected = [e for e in scenario["expected_impact"] if not e.get("outside_graph")]
    found = [e for e in expected if _match(report.items, e)]
    recall = len(found) / len(expected)
    matched = {i.key for e in expected for i in _match(report.items, e)}
    precision = len(matched) / len(report.items)
    assert recall == 1.0, [e["match"] for e in expected if e not in found]
    assert precision >= 0.75, [i.title for i in report.items if i.key not in matched]
    for title in scenario["not_impacted"]:
        assert not any(i.title == title for i in report.items), title


def test_impact_categories_and_ranking(world, cr, scenario):
    report = _impact(world, cr)
    for e in scenario["expected_impact"]:
        if e["category"] == "direct":
            assert all(i.category == "direct" for i in _match(report.items, e)), e["match"]
    order = {"direct": 0, "indirect": 1, "possible": 2}
    ranks = [(order[i.category], -i.confidence) for i in report.items]
    assert ranks == sorted(ranks) and [i.rank for i in report.items] == list(range(1, len(report.items) + 1))
    frontend = next(i for i in report.items if i.title == "frontend/upload_form.js")
    assert frontend.paths == ["rule: MAX_FILE_SIZE", "rule: ACCEPTED_TYPES"] or all(p.startswith("rule:") for p in frontend.paths)
    assert all(i.recommended_action and i.reviewer for i in report.items)


def test_stale_marking_of_carried_evidence(world, cr):
    report = _impact(world, cr)
    carried = {(link.source_id.split("::")[-1], link.target_id): link for link in report.carried_links}
    assert carried[("test_non_pdf_rejected", "AC-014-03@v2")].status.value == "stale"
    assert carried[("test_non_pdf_rejected", "AC-014-03@v2")].stale_evidence_hash
    assert carried[("test_rejection_message_states_reason", "AC-014-04@v2")].status.value == "proposed"   # unchanged AC
    impl = [link for link in report.carried_links if link.rel_type == "ADDRESSED_BY"]
    assert impl and all(link.status.value == "stale" for link in impl)
    assert report.stale_approvals == ["APR:t-1"]


class ExplainingProvider(OfflineProvider):
    name = "fake-llm"

    def explain_impact(self, change, items):
        return {items[0].id: "Because the limit changed.", "CODE:not/a/real/file.py": "invented"}


def test_ai_can_only_explain_existing_items(world, cr):
    baseline = _impact(world, cr)
    run, store = world
    report = analyse_impact(store, baseline.diff, extract_constraints(run.repo, run.scan), ExplainingProvider())
    assert [i.key for i in report.items] == [i.key for i in baseline.items]          # nothing added
    assert report.items[0].explanation == "Because the limit changed." and report.items[0].explanation_source == "fake-llm"
    assert all(i.explanation is None for i in report.items[1:])


# ---------------------------------------------------------------- change package


def test_change_package_fields(world, cr):
    run, store = world
    old = _req(run, "REQ-014")
    new, diff = apply_change_request(old, cr)
    report = analyse_impact(store, diff, extract_constraints(run.repo, run.scan))
    pkg = build_package(cr, old, new, report, ["openapi only allows PDF"])
    for key in ("change_request_id", "requirement_id", "old_requirement", "new_requirement", "reason",
                "affected_criteria", "candidate_components", "candidate_files", "tests_to_review", "open_questions",
                "required_validations", "definition_of_done"):
        assert pkg[key], key
    files = [f["path"] for f in pkg["candidate_files"]]
    assert files.index("src/kyc/config.py") < files.index("src/kyc/storage.py")          # ranked
    assert any("JPG" in v and "PNG" in v for v in pkg["required_validations"])
    assert any("10 MB" in v for v in pkg["required_validations"])
    assert "HVE Core owns" in pkg["hve_boundary"]
    md = render_markdown(pkg)
    assert md.startswith("# Change package CR-002") and "## Definition of done" in md and "openapi only allows PDF" in md
    assert component_name("frontend/upload_form.js") == "UI: upload form"
    assert component_name("api/openapi.yaml") == "API contract: openapi"
