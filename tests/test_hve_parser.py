"""HVE RPI artifact parsing against the sample repo and against malformed artifacts."""

from pathlib import Path

import pytest

from hve_assurance.ingest.hve_parser import classify_path, parse_hve_artifacts, resolve_links


@pytest.fixture(scope="module")
def parsed(dataset):
    return parse_hve_artifacts(dataset / "repo", "KYC-POC")


def test_classify_paths():
    assert classify_path(".copilot-tracking/plans/2026-11-10/my-task-plan.md") == ("plan", "2026-11-10", "my-task")
    assert classify_path(".copilot-tracking/reviews/logs/2026-11-13/my-task-review-2.md")[0] == "review"
    assert classify_path(".copilot-tracking/reviews/plans/2026-11-13/my-task-plan-critique.md")[0] == "critique"
    assert classify_path("docs/readme.md") is None


def test_resolve_relative_links():
    links = resolve_links("[a](../../../src/x.py) [b](https://example.com) [c](#anchor)",
                          ".copilot-tracking/plans/2026-11-10/t-plan.md")
    assert links == ["src/x.py"]


def test_tasks_match_ground_truth(parsed, ground_truth):
    by_id = {t.id: t for t in parsed.tasks}
    assert set(by_id) == set(ground_truth["hve_tasks"])
    for tid, gt in ground_truth["hve_tasks"].items():
        t = by_id[tid]
        assert t.task_slug == gt["slug"]
        assert sorted(t.artifact_paths) == sorted(gt["artifacts"])
        assert t.review_outcome == gt["review_outcome"]
        explicit = [r for r in gt["requirements"] if r not in gt.get("requirements_without_id_in_plan", [])]
        assert sorted(t.requirement_ids) == sorted(explicit)
        for path in gt.get("planned_not_changed", []):
            assert path in t.planned_files and path not in t.changed_files


def test_plan_steps_and_changed_files(parsed):
    steps = {s.id: s for s in parsed.steps}
    assert len(steps) == 7
    s = steps["HVE-TASK-007:P01-T01"]
    assert s.completed and s.requirement_ids == ["REQ-014", "REQ-011"]
    assert "api/openapi.yaml" in s.referenced_files and "api/openapi.yaml" not in s.changed_files
    assert steps["HVE-TASK-008:P01-T03"].requirement_text == ["Upload page must be operable by keyboard only (accessibility)."]


def test_review_findings(parsed, ground_truth):
    got = {f.id: f for f in parsed.review_findings}
    for fid, gt in ground_truth["review_findings"].items():
        assert got[fid].severity.value == gt["severity"]
        assert got[fid].requirement_ids == gt["requirements"]
        assert not got[fid].resolved


def test_no_warnings_for_well_formed_artifacts(parsed):
    assert parsed.findings == []


def test_missing_fields_are_not_invented(tmp_path: Path):
    plan = tmp_path / ".copilot-tracking" / "plans" / "2026-01-01" / "broken-plan.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# RPI Plan: Broken\n\n## Task Metadata\n\n* Task slug: broken\n\n## Phase Checklist\n\n"
                    "<!-- rpi:task id=P01-T01 -->\n#### [ ] P01-T01: Something\n\nGoals:\n\n* x\n", encoding="utf-8")
    review = tmp_path / ".copilot-tracking" / "reviews" / "logs" / "2026-01-02" / "broken-review.md"
    review.parent.mkdir(parents=True)
    review.write_text("# Review: Broken\n\n## Executive Summary\n\n* Assessment: n/a\n", encoding="utf-8")

    res = parse_hve_artifacts(tmp_path)
    task = res.tasks[0]
    assert task.id == "broken"                  # slug fallback, not an invented ID
    assert task.review_outcome is None          # stored as missing
    assert res.steps[0].requirement_ids == [] and res.steps[0].referenced_files == []
    messages = " ".join(f.message for f in res.findings)
    assert "Task ID" in messages and "Requirements:" in messages and "References:" in messages
    assert "Assessed outcome" in messages
    assert all(f.kind == "parse-warning" for f in res.findings)
