"""Regression guard: the offline baseline must keep meeting every spec §12 target (docs/metrics.md)."""

from hve_assurance.evaluation import evaluate, render_table


def test_offline_baseline_meets_all_targets(dataset):
    r = evaluate(dataset, "offline", dataset / "repo")
    assert r["all_targets_met"], r["target_checks"]
    m = r["metrics"]
    assert m["impact"]["missed"] == [] and m["impact"]["not_impacted_violations"] == []
    assert m["stale_approvals"]["false_stale"] == []
    assert m["timing_seconds"]["manual_baseline"] is None          # never fabricate a manual baseline
    assert "Impact recall" in render_table([r])
