"""Step 15: evaluation endpoints (development and held-out datasets). Results go to a temp dir, never eval/results."""

import pytest
from fastapi.testclient import TestClient

from hve_assurance import evaluation as ev
from hve_assurance.api.app import create_app
from hve_assurance.db.session import Database


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(ev, "FIRST_RUNS_DIR", tmp_path / "holdout")
    db = Database(f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    with TestClient(create_app(db)) as c:
        yield c
    db.engine.dispose()


def test_evaluation_lists_datasets_and_runs_offline(client, tmp_path):
    datasets = {d["name"]: d for d in client.get("/api/evaluation").json()}
    kyc = datasets["kyc_poc"]
    assert kyc["held_out"] is False and kyc["latest"] == [] and len(kyc["ground_truth_sha256"]) == 64

    r = client.post("/api/evaluation/runs", json={"dataset": "kyc_poc"})
    assert r.status_code == 201, r.text
    latest = r.json()["latest"]
    assert [x["provider"] for x in latest] == ["offline"] and latest[0]["all_targets_met"]
    rows = {row["label"]: row for row in latest[0]["rows"]}
    assert rows["Impact recall"]["met"] is True and rows["Impact recall"]["target"] == "≥80%"
    assert rows["Quality-rule recall"]["met"] is None                   # no spec target
    assert latest[0]["ground_truth_sha256"] == kyc["ground_truth_sha256"]
    assert (tmp_path / "results" / "kyc_poc" / "offline-latest.json").exists()
    assert not (tmp_path / "holdout").exists()                          # the UI never records a first run


def test_unknown_dataset_is_404(client):
    assert client.post("/api/evaluation/runs", json={"dataset": "../kyc_poc"}).status_code == 404
