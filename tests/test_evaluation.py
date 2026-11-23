"""Regression guard: the offline baseline must keep meeting every spec §12 target (docs/metrics.md)."""

import pytest

from hve_assurance import evaluation as ev
from hve_assurance.evaluation import evaluate, render_table


def test_first_run_is_recorded_once_and_never_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "FIRST_RUNS_DIR", tmp_path / "holdout")
    result = {"provider": "offline", "dataset": "demo_ds", "metrics": {}}
    written = ev.save_result(result, tmp_path / "results", record_first_run=True)
    assert (tmp_path / "holdout" / "demo_ds" / "first-run-offline.json") in written
    assert ev.latest_results("demo_ds", tmp_path / "results")[0]["provider"] == "offline"
    with pytest.raises(FileExistsError):
        ev.save_result(result, tmp_path / "results", record_first_run=True)
    ev.save_result(result, tmp_path / "results")                    # ordinary runs keep working


def test_ground_truth_digest_ignores_line_endings(tmp_path):
    (tmp_path / "ground_truth.json").write_bytes(b'{"a": 1}\r\n')
    crlf = ev.ground_truth_digest(tmp_path)
    (tmp_path / "ground_truth.json").write_bytes(b'{"a": 1}\n')
    assert ev.ground_truth_digest(tmp_path) == crlf


def test_offline_baseline_meets_all_targets(dataset):
    r = evaluate(dataset, "offline", dataset / "repo")
    assert r["all_targets_met"], r["target_checks"]
    m = r["metrics"]
    assert m["impact"]["missed"] == [] and m["impact"]["not_impacted_violations"] == []
    assert m["stale_approvals"]["false_stale"] == []
    assert m["timing_seconds"]["manual_baseline"] is None          # never fabricate a manual baseline
    assert "Impact recall" in render_table([r])
