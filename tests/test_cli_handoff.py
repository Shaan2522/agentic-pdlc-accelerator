"""`hve-assurance handoff` / `closure-check` drive the same orchestration as the API, on the system of record."""

import os
import shutil
import stat
import sys
import uuid

import pytest
from typer.testing import CliRunner

from hve_assurance.cli import app
from hve_assurance.config import REPO_ROOT


@pytest.fixture
def env(tmp_path, monkeypatch):
    rel = f".workspace/test-hve-workspaces/{uuid.uuid4().hex[:8]}"
    url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    monkeypatch.setenv("HVE_DATABASE_URL", url)
    monkeypatch.setenv("HVE_WORKSPACE_DIR", rel)
    monkeypatch.setenv("HVE_GRAPH_BACKEND", "memory")
    yield url
    if (REPO_ROOT / rel).exists():
        shutil.rmtree(REPO_ROOT / rel, onexc=lambda f, p, _e: (os.chmod(p, stat.S_IWRITE), f(p)))


def test_cli_handoff_and_closure_check(env):
    from hve_assurance.api import service
    from hve_assurance.db.session import Database

    db = Database(env)
    db.migrate()
    with db.session() as s:
        service.run_ingestion(s, service.ensure_default_project(s), "offline")
    with db.session() as s:
        service.apply_change_request_db(s, service.ensure_default_project(s), "change_requests/CR-002.md", "pat.po",
                                        "offline")
    db.engine.dispose()

    runner = CliRunner()
    r = runner.invoke(app, ["closure-check", "CR-002", "--actor", "rm.lead"])
    assert r.exit_code == 1 and "has not been handed off" in r.output
    r = runner.invoke(app, ["handoff", "CR-002", "--actor", "rm.lead"])
    assert r.exit_code == 0, r.output
    assert "cr-002-change-package.md" in r.output and "simulated HVE Core" in r.output
    workspace = r.output.split("HVE Core: ", 1)[1].split("/.copilot-tracking", 1)[0]
    assert runner.invoke(app, ["handoff", "CR-002", "--actor", "rm.lead"]).exit_code == 1     # only once

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from hve_core_simulator import simulate

    simulate(REPO_ROOT / workspace, "CR-002", REPO_ROOT / "data" / "kyc_poc")
    r = runner.invoke(app, ["closure-check", "CR-002", "--actor", "rm.lead"])
    assert r.exit_code == 3, r.output                      # not closed: people still have to decide
    assert "stage review | verdict open" in r.output
    assert "[GAP] No stale evidence" in r.output and "[needs a person] REQ-014 v2 approved" in r.output
    assert "[met] Every acceptance criterion of REQ-014 v2 has a passing, linked test" in r.output
