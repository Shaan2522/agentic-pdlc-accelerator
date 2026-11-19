"""Integrity checks for the frozen synthetic dataset (spec §11) and its ground truth."""

import json
import re
from pathlib import Path

import pytest

from hve_assurance.config import REPO_ROOT
from hve_assurance.ids import derived_requirement_id
from hve_assurance.textnorm import find_quote

DATASET = REPO_ROOT / "data" / "kyc_poc"


@pytest.fixture(scope="module")
def gt() -> dict:
    return json.loads((DATASET / "ground_truth.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def brd(gt) -> str:
    return (DATASET / gt["source_document"]).read_text(encoding="utf-8")


def test_dataset_size_matches_spec(gt):
    reqs = gt["requirements"]
    acs = [ac for r in reqs for ac in r["acceptance_criteria"]]
    assert 8 <= len(reqs) <= 10
    assert 12 <= len(acs) <= 15
    assert any(r["id"] is None for r in reqs), "need untagged requirements"
    assert gt["quality_issues"], "need at least one vague requirement"


def test_ids_unique(gt):
    ids = [r["id"] or r["expected_id"] for r in gt["requirements"]]
    ac_ids = [ac["id"] for r in gt["requirements"] for ac in r["acceptance_criteria"]]
    assert len(ids) == len(set(ids))
    assert len(ac_ids) == len(set(ac_ids))


def test_every_requirement_quote_is_at_its_line_span(gt, brd):
    for r in gt["requirements"]:
        assert find_quote(brd, r["quote"]) == (r["line_start"], r["line_end"]), r["quote"]


def test_section_headings_exist(gt, brd):
    headings = {m.group(1).strip() for m in re.finditer(r"^#{2,4}\s+(.+)$", brd, re.M)}
    for r in gt["requirements"]:
        assert r["section"] in headings


def test_untagged_expected_ids_are_pointer_derived(gt):
    for r in gt["requirements"]:
        if r["id"] is None:
            expected = derived_requirement_id(gt["source_document"], r["section"], r["line_start"], r["line_end"])
            assert r["expected_id"] == expected


def test_acceptance_criteria_text_on_declared_line(gt, brd):
    lines = brd.splitlines()
    for r in gt["requirements"]:
        for ac in r["acceptance_criteria"]:
            line = lines[ac["line"] - 1]
            assert ac["id"] in line
            assert find_quote(brd, ac["text"]) == (ac["line"], ac["line"])
            assert ac["kind"] in {"positive", "negative", "boundary", "other"}


def test_non_requirement_trap_present(gt, brd):
    for n in gt["non_requirements"]:
        assert find_quote(brd, n["quote"]) == (n["line"], n["line"])


def test_no_real_identifiers_in_dataset():
    """Synthetic data only: no PAN-like (ABCDE1234F) or Aadhaar-like (12 digits) values."""
    for path in DATASET.rglob("*"):
        if path.is_file() and path.suffix in {".md", ".json", ".py", ".yaml", ".xml", ".js"}:
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", text), path
            assert not re.search(r"\b\d{4}\s?\d{4}\s?\d{4}\b", text), path
