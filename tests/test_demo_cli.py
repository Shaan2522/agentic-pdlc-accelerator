"""Smoke test: `hve-assurance demo` runs the spec §15 scenario end to end."""

import csv
import json

from typer.testing import CliRunner

from hve_assurance.cli import app


def test_demo_runs_full_scenario(tmp_path, dataset, ground_truth):
    res = CliRunner().invoke(app, ["demo", "--dataset", str(dataset), "--out", str(tmp_path),
                                   "--llm", "offline", "--backend", "memory", "--repo", str(dataset / "repo")])
    assert res.exit_code == 0, res.output
    assert "Requirements extracted: 10" in res.output
    assert "HVE tasks: 2" in res.output and "tests: 13" in res.output and "(1 failing)" in res.output

    # baseline (after the scripted human approvals, before the change)
    before = (tmp_path / "before-change" / "rtm.md").read_text(encoding="utf-8")
    assert "| REQ-015 v1 | RED |" in before and "failing test test_infected_document_never_stored" in before
    assert "| REQ-018 v1 | RED |" in before
    assert "| REQ-011 v1 | GREEN |" in before                  # approved + verified + passing
    assert "| REQ-014 v1 | RED |" in before and "unresolved contradiction" in before

    # after CR-002
    after = (tmp_path / "rtm.md").read_text(encoding="utf-8")
    assert "| REQ-014 v2 | RED |" in after and "stale approval by demo.product-owner (v1)" in after
    assert "| REQ-011 v1 | GREEN |" in after                   # unrelated requirement unaffected
    rows = list(csv.DictReader((tmp_path / "rtm.csv").open(encoding="utf-8")))
    assert {r["requirement_id"] for r in rows} == {r["id"] or r["expected_id"] for r in ground_truth["requirements"]}

    impact = json.loads((tmp_path / "change" / "CR-002-impact.json").read_text(encoding="utf-8"))
    assert impact["diff"]["from_version"] == 1 and impact["diff"]["to_version"] == 2
    assert impact["stale_approvals"]
    pkg = json.loads((tmp_path / "change" / "CR-002-package.json").read_text(encoding="utf-8"))
    assert pkg["affected_criteria"] == ["AC-014-01", "AC-014-02", "AC-014-03"]
    assert (tmp_path / "change" / "CR-002-package.md").read_text(encoding="utf-8").startswith("# Change package CR-002")

    reqs = json.loads((tmp_path / "requirements.json").read_text(encoding="utf-8"))
    assert all(r["review_status"] == "proposed-for-review" for r in reqs if r["id"] not in ("REQ-011", "REQ-016"))
