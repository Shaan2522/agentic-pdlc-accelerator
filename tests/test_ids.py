from hve_assurance.ids import derived_requirement_id, generated_ac_id
from hve_assurance.models import RequirementVersion


def test_derived_id_is_deterministic_and_pointer_based():
    a = derived_requirement_id("brd/KYC.md", "4.2 Upload", 10, 12)
    b = derived_requirement_id("brd/KYC.md", "4.2 Upload", 10, 12)
    assert a == b and a.startswith("REQ-X-") and len(a) == len("REQ-X-") + 8


def test_derived_id_changes_with_pointer():
    base = derived_requirement_id("brd/KYC.md", "4.2 Upload", 10, 12)
    assert base != derived_requirement_id("brd/KYC.md", "4.2 Upload", 10, 13)
    assert base != derived_requirement_id("brd/KYC.md", "4.3 Upload", 10, 12)
    assert base != derived_requirement_id("brd/OTHER.md", "4.2 Upload", 10, 12)


def test_windows_and_posix_paths_give_same_id():
    assert derived_requirement_id("brd\\KYC.md", "s", 1, 2) == derived_requirement_id("brd/KYC.md", "s", 1, 2)


def test_generated_ac_id_is_stable():
    assert generated_ac_id("REQ-014", "boundary") == generated_ac_id("REQ-014", "boundary")
    assert generated_ac_id("REQ-014", "boundary") != generated_ac_id("REQ-014", "negative")
    assert generated_ac_id("REQ-014", "x").startswith("AC-REQ-014-G")


def test_requirement_versions_have_distinct_graph_keys():
    v1 = RequirementVersion(id="REQ-014", statement="a", version=1)
    v2 = RequirementVersion(id="REQ-014", statement="b", version=2)
    assert v1.key == "REQ-014@v1" and v2.key == "REQ-014@v2"
