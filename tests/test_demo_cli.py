"""Smoke test: the `hve-assurance demo` command runs end to end and writes the RTM."""

import csv
import json

from typer.testing import CliRunner

from hve_assurance.cli import app


def test_demo_writes_rtm(tmp_path, dataset, ground_truth):
    res = CliRunner().invoke(app, ["demo", "--dataset", str(dataset), "--out", str(tmp_path),
                                   "--llm", "offline", "--backend", "memory", "--repo", str(dataset / "repo")])
    assert res.exit_code == 0, res.output
    assert "Requirements extracted: 10" in res.output
    assert "HVE tasks: 2" in res.output and "tests: 13" in res.output and "(1 failing)" in res.output

    summary = (tmp_path / "rtm.md").read_text(encoding="utf-8")
    assert "| REQ-015 v1 | RED |" in summary and "failing test test_infected_document_never_stored" in summary
    assert "| REQ-018 v1 | RED |" in summary
    assert "| REQ-011 v1 | AMBER |" in summary        # fully tested but not yet approved by a human

    rows = list(csv.DictReader((tmp_path / "rtm.csv").open(encoding="utf-8")))
    expected = {r["id"] or r["expected_id"] for r in ground_truth["requirements"]}
    assert {r["requirement_id"] for r in rows} == expected
    assert all(r["assurance_status"] in {"green", "amber", "red"} for r in rows)

    md = (tmp_path / "rtm.md").read_text(encoding="utf-8")
    assert md.startswith("# Requirements Traceability Matrix") and "REQ-014" in md

    reqs = json.loads((tmp_path / "requirements.json").read_text(encoding="utf-8"))
    assert all(r["review_status"] == "proposed-for-review" for r in reqs)
    graph = json.loads((tmp_path / "graph.json").read_text(encoding="utf-8"))
    assert any(n["key"] == "REQ-014@v1" for n in graph["nodes"])
