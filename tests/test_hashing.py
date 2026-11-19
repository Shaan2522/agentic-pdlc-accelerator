"""Content-hash semantics: wording changes make approvals stale; metadata changes do not."""

from datetime import timedelta

from hve_assurance.hashing import hash_requirement_version, requirement_hash
from hve_assurance.models import AcceptanceCriterion, Classification, RequirementVersion, ReviewStatus


def _req(**overrides) -> RequirementVersion:
    acs = [
        AcceptanceCriterion(id="AC-014-01", requirement_id="REQ-014", text="A valid PDF of 5 MB or less is accepted."),
        AcceptanceCriterion(id="AC-014-02", requirement_id="REQ-014", text="A PDF larger than 5 MB is rejected."),
    ]
    base = dict(id="REQ-014", statement="Customers may upload PDF KYC documents up to 5 MB.", acceptance_criteria=acs)
    base.update(overrides)
    return RequirementVersion(**base)


def is_stale(approved_hash: str, rv: RequirementVersion) -> bool:
    return approved_hash != hash_requirement_version(rv)


def test_hash_is_prefixed_and_deterministic():
    h1, h2 = hash_requirement_version(_req()), hash_requirement_version(_req())
    assert h1 == h2 and h1.startswith("sha256:")


# (a) content changes -> STALE --------------------------------------------------


def test_statement_change_makes_approval_stale():
    approved = hash_requirement_version(_req())
    changed = _req(statement="Customers may upload PDF, JPG and PNG KYC documents up to 10 MB.")
    assert is_stale(approved, changed)


def test_ac_text_change_makes_approval_stale():
    approved = hash_requirement_version(_req())
    rv = _req()
    rv.acceptance_criteria[1].text = "A PDF larger than 10 MB is rejected."
    assert is_stale(approved, rv)


def test_ac_added_or_removed_makes_approval_stale():
    approved = hash_requirement_version(_req())
    rv = _req()
    rv.acceptance_criteria.append(
        AcceptanceCriterion(id="AC-014-03", requirement_id="REQ-014", text="A non-PDF document is rejected.")
    )
    assert is_stale(approved, rv)
    rv2 = _req()
    rv2.acceptance_criteria.pop()
    assert is_stale(approved, rv2)


# (b) metadata changes -> NOT stale ----------------------------------------------


def test_metadata_changes_do_not_make_approval_stale():
    original = _req()
    approved = hash_requirement_version(original)
    meta_changed = _req(
        review_status=ReviewStatus.APPROVED,
        confidence=0.42,
        classification=Classification.DERIVED,
        created_at=original.created_at + timedelta(days=3),
        status="archived",
        title="Renamed title",
    )
    meta_changed.acceptance_criteria[0].review_status = ReviewStatus.APPROVED
    assert not is_stale(approved, meta_changed)


def test_whitespace_reflow_does_not_make_approval_stale():
    approved = hash_requirement_version(_req())
    reflowed = _req(statement="  Customers may upload PDF KYC\n   documents up to 5 MB.  ")
    assert not is_stale(approved, reflowed)


def test_ac_order_does_not_matter():
    rv = _req()
    reordered = _req(acceptance_criteria=list(reversed(rv.acceptance_criteria)))
    assert requirement_hash(rv.statement, rv.acceptance_criteria) == hash_requirement_version(reordered)
