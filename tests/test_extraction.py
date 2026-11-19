"""Extraction: provenance, deterministic IDs, never auto-approve, relabelling of unsupported items."""

import pytest

from hve_assurance.ai.extraction import extract_requirements
from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.ai.schemas import CandidateCriterion, CandidateRequirement, ExtractionOutput
from hve_assurance.models import Classification, ReviewStatus


@pytest.fixture(scope="module")
def result(brd_doc):
    return extract_requirements(brd_doc, OfflineProvider())


def _gt_id(r):
    return r["id"] or r["expected_id"]


def test_all_ground_truth_requirements_extracted_with_correct_spans(result, ground_truth):
    got = result.by_id()
    for r in ground_truth["requirements"]:
        rv = got[_gt_id(r)]
        assert rv.source_pointer.line_start == r["line_start"]
        assert rv.source_pointer.line_end == r["line_end"]
        assert rv.source_pointer.section == r["section"]
        assert rv.classification == Classification.EXPLICIT
        assert rv.req_type == r["req_type"]


def test_no_false_positive_requirements(result, ground_truth):
    expected = {_gt_id(r) for r in ground_truth["requirements"]}
    assert set(result.by_id()) == expected


def test_source_criteria_ids_and_spans(result, ground_truth):
    got = result.by_id()
    for r in ground_truth["requirements"]:
        source_acs = {a.id: a for a in got[_gt_id(r)].acceptance_criteria if a.origin == "source"}
        assert set(source_acs) == {a["id"] for a in r["acceptance_criteria"]}
        for a in r["acceptance_criteria"]:
            assert source_acs[a["id"]].source_pointer.line_start == a["line"]


def test_generated_criteria_only_where_source_has_none(result, ground_truth):
    got = result.by_id()
    for rid in ground_truth["requirements_without_source_acs"]:
        acs = got[rid].acceptance_criteria
        assert acs and all(a.origin == "generated" and a.classification == Classification.AI_PROPOSED for a in acs)
    for r in ground_truth["requirements"]:
        if r["acceptance_criteria"]:
            assert all(a.origin == "source" for a in got[_gt_id(r)].acceptance_criteria)


def test_nothing_is_auto_approved(result):
    for rv in result.requirements:
        assert rv.review_status == ReviewStatus.PROPOSED
        assert all(a.review_status == ReviewStatus.PROPOSED for a in rv.acceptance_criteria)
        assert rv.content_hash and rv.content_hash.startswith("sha256:")


def test_extraction_is_deterministic(brd_doc, result):
    again = extract_requirements(brd_doc, OfflineProvider())
    assert [r.id for r in again.requirements] == [r.id for r in result.requirements]
    assert [r.content_hash for r in again.requirements] == [r.content_hash for r in result.requirements]


def test_provenance_coverage_at_least_95_percent(result):
    ok = sum(1 for r in result.requirements
             if (r.source_pointer and r.source_pointer.line_start) or r.classification == Classification.AI_PROPOSED)
    assert ok / len(result.requirements) >= 0.95


# ---- untrusted provider behaviour -----------------------------------------------------


class FakeProvider:
    name = "fake"

    def __init__(self, reqs):
        self.reqs = reqs

    def extract_requirements(self, document):
        return ExtractionOutput(requirements=self.reqs)

    def generate_criteria(self, statement, req_type):
        return []


def test_hallucinated_quote_is_relabelled_ai_proposed_with_warning(brd_doc):
    fake = FakeProvider([CandidateRequirement(
        requirement_id="REQ-014", statement="Customers may upload JPG files.",
        source_quote="The customer may upload JPG files of any size.", classification="explicit")])
    res = extract_requirements(brd_doc, fake)
    rv = res.requirements[0]
    assert rv.classification == Classification.AI_PROPOSED
    assert rv.id.startswith("REQ-X-")           # explicit ID not trusted without a source match
    assert rv.source_pointer.line_start is None
    assert any(f.kind == "missing-source-evidence" for f in res.findings)
    assert rv.review_status == ReviewStatus.PROPOSED


def test_invented_id_not_present_in_source_is_replaced(brd_doc):
    fake = FakeProvider([CandidateRequirement(
        requirement_id="REQ-999",
        statement="Stored KYC documents must be encrypted at rest using AES-256.",
        source_quote="Stored KYC documents must be encrypted at rest using AES-256.")])
    res = extract_requirements(brd_doc, fake)
    rv = res.requirements[0]
    assert rv.id != "REQ-999" and rv.id.startswith("REQ-X-")
    assert rv.classification == Classification.EXPLICIT    # quote is real, only the ID was wrong
    assert any(f.kind == "id-not-in-source" for f in res.findings)


def test_ai_proposed_items_are_kept_but_labelled(brd_doc):
    fake = FakeProvider([CandidateRequirement(
        statement="Uploads should be resumable after network loss.", classification="ai-proposed",
        source_section="4.3 Document Upload", confidence=0.4,
        acceptance_criteria=[CandidateCriterion(text="An interrupted upload can resume.", origin="source")])])
    res = extract_requirements(brd_doc, fake, generate_missing_criteria=False)
    rv = res.requirements[0]
    assert rv.classification == Classification.AI_PROPOSED and rv.review_status == ReviewStatus.PROPOSED
    assert rv.acceptance_criteria[0].origin == "generated"    # criterion text not in source either
    # stable ID for the same proposal
    assert extract_requirements(brd_doc, fake, generate_missing_criteria=False).requirements[0].id == rv.id
