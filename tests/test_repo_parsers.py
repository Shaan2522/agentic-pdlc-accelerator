"""JUnit, code scanner and git parsers."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hve_assurance.config import REPO_ROOT
from hve_assurance.ingest.code_scanner import scan_repo
from hve_assurance.ingest.git_parser import read_git_log
from hve_assurance.ingest.junit_parser import candidate_test_ids, parse_junit, resolve_test_id


@pytest.fixture(scope="module")
def scan(dataset):
    return scan_repo(dataset / "repo")


# ---- code scanner ------------------------------------------------------------------------


def test_tests_found_with_declared_criteria(scan, ground_truth):
    tests = {t.id: t for t in scan.tests}
    assert set(tests) == set(ground_truth["tests"])
    for tid, gt in ground_truth["tests"].items():
        if gt["declared"]:
            assert tests[tid].declared_criteria == gt["criteria"], tid
        else:
            assert tests[tid].declared_criteria == [], tid


def test_marker_docstring_imports_literals(scan):
    tests = {t.id: t for t in scan.tests}
    enc = tests["tests/test_scanner_storage.py::test_stored_object_encrypted_aes256"]
    assert enc.declared_criteria == ["AC-016-01"]                     # from @pytest.mark.verifies
    over = tests["tests/test_upload_validator.py::test_oversized_pdf_rejected"]
    assert "5 * MB + 1" in over.literals
    assert over.docstring.startswith("A PDF larger")
    assert "src/kyc/upload_validator.py" in over.imported_files and "src/kyc/config.py" in over.imported_files
    assert any("accepted" in a for a in tests["tests/test_upload_validator.py::test_valid_pdf_accepted"].assertions)


def test_code_artifacts_and_constants(scan):
    code = scan.code_by_path()
    assert {"src/kyc/config.py", "src/kyc/upload_validator.py", "api/openapi.yaml", "frontend/upload_form.js"} <= set(code)
    assert code["src/kyc/config.py"].constants["MAX_UPLOAD_SIZE_BYTES"] == "5 * 1024 * 1024"
    assert code["frontend/upload_form.js"].constants["ACCEPTED_TYPES"] == '".pdf,.jpg"'
    assert "validate_upload" in code["src/kyc/upload_validator.py"].symbols
    assert not any(p.startswith("tests/") for p in code)
    assert "src/kyc/__init__.py" not in code


# ---- junit -------------------------------------------------------------------------------


def test_candidate_ids():
    assert candidate_test_ids("tests.test_api.TestX", "test_y") == [
        "tests/test_api/TestX.py::test_y", "tests/test_api.py::TestX::test_y", "tests.py::test_api::TestX::test_y"]
    assert resolve_test_id("tests.test_api", "test_y[case1]", ["tests/test_api.py::test_y"]) == "tests/test_api.py::test_y"


def test_junit_results(scan, dataset, ground_truth):
    execs, unresolved = parse_junit(dataset / "repo" / "test-results" / "junit.xml", "test-results/junit.xml",
                                    [t.id for t in scan.tests])
    assert unresolved == []
    assert {e.test_id for e in execs} == set(ground_truth["tests"])
    assert sorted(e.test_id for e in execs if e.outcome == "failed") == ground_truth["failing_tests"]
    assert all(e.executed_at for e in execs)


def test_junit_unresolved_and_error_kinds(tmp_path):
    xml = tmp_path / "r.xml"
    xml.write_text('<testsuites><testsuite name="s" timestamp="2026-11-19T10:00:00">'
                   '<testcase classname="tests.test_a" name="test_ok" time="0.1"/>'
                   '<testcase classname="tests.test_a" name="test_err"><error message="boom"/></testcase>'
                   '<testcase classname="tests.test_a" name="test_skip"><skipped/></testcase>'
                   '</testsuite></testsuites>', encoding="utf-8")
    execs, unresolved = parse_junit(xml, "r.xml", ["tests/test_a.py::test_ok"])
    assert [e.outcome for e in execs] == ["passed", "error", "skipped"]
    assert unresolved == ["tests.test_a::test_err", "tests.test_a::test_skip"]
    assert execs[1].message == "boom"


# ---- git ---------------------------------------------------------------------------------


def test_git_never_falls_through_to_parent_repository(dataset):
    # data/kyc_poc/repo lives inside this project's git repo but has no .git of its own
    assert read_git_log(dataset / "repo") is None


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_build_sample_repo_and_read_git_log(tmp_path, ground_truth):
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import build_sample_repo
    finally:
        sys.path.pop(0)
    target = build_sample_repo.build(source=REPO_ROOT / "data" / "kyc_poc" / "repo", target=tmp_path / "repo")
    commits = read_git_log(target)
    assert commits and len(commits) == len(build_sample_repo.COMMITS)
    assert any("HVE-TASK-007" in c.subject and "src/kyc/config.py" in c.files for c in commits)
    assert commits[1].step_refs == ["P01-T01", "P01-T02"]
    assert (target / "test-results" / "junit.xml").exists()
    status = subprocess.run(["git", "-C", str(target), "status", "--porcelain"], capture_output=True, text=True)
    assert [line for line in status.stdout.splitlines() if "test-results" not in line] == []
    assert not (REPO_ROOT / "data" / "kyc_poc" / "repo" / ".git").exists()
