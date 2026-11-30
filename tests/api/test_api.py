"""FastAPI + system-of-record tests.

Runs against SQLite always and against PostgreSQL when TEST_DATABASE_URL is reachable
(the PostgreSQL database is wiped first - never point it at real data).
"""

import functools
import os
import shutil
import uuid

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import text

from hve_assurance.api import handoff_service as handoffs_service
from hve_assurance.api.app import create_app
from hve_assurance.config import REPO_ROOT
from hve_assurance.db.models import Base
from hve_assurance.db.session import Database, ping

P = "/api/projects/KYC-POC"


def _pg_url() -> str | None:
    return os.environ.get("TEST_DATABASE_URL") or dotenv_values(REPO_ROOT / ".env").get("TEST_DATABASE_URL")


@functools.cache
def _pg_reachable(url: str) -> bool:
    db = Database(url)
    try:
        return ping(db.engine)
    finally:
        db.engine.dispose()


@pytest.fixture(params=["sqlite", "postgresql"])
def database(request, tmp_path):
    if request.param == "sqlite":
        db = Database(f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    else:
        url = _pg_url()
        if not url:
            pytest.skip("TEST_DATABASE_URL not configured")
        if not _pg_reachable(url):
            pytest.skip("TEST_DATABASE_URL not reachable")
        db = Database(url)
        Base.metadata.drop_all(db.engine)
        with db.engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    yield db
    db.engine.dispose()


@pytest.fixture
def client(database):
    with TestClient(create_app(database)) as c:
        yield c


@pytest.fixture
def ingested(client):
    r = client.post(f"{P}/runs", json={"provider": "offline"})
    assert r.status_code == 201, r.text
    return client


# ---------------------------------------------------------------------------- system


def test_health_reports_database(client, database):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["database_ok"]
    assert h["database_backend"] == database.engine.url.get_backend_name()
    assert h["database_fallback"] == (h["database_backend"] == "sqlite")


def test_default_project_seeded_and_requires_ingestion(client):
    assert [p["id"] for p in client.get("/api/projects").json()] == ["KYC-POC"]
    assert client.get(f"{P}/dashboard").status_code == 409
    assert client.get("/api/projects/NOPE/dashboard").status_code == 404


def test_project_paths_must_stay_inside_repo(client):
    r = client.post("/api/projects", json={"id": "EVIL", "name": "x", "dataset_path": "../../Windows"})
    assert r.status_code == 422
    r = client.post("/api/projects", json={"id": "OK-1", "name": "x", "dataset_path": "data/kyc_poc"})
    assert r.status_code == 201
    assert client.post("/api/projects", json={"id": "OK-1", "name": "x", "dataset_path": "data/kyc_poc"}).status_code == 409


# ---------------------------------------------------------------------------- read models


def test_dashboard_matches_ground_truth(ingested, ground_truth):
    d = ingested.get(f"{P}/dashboard").json()
    assert d["requirements_total"] == len(ground_truth["requirements"])
    assert d["requirements_with_provenance"] == len(ground_truth["requirements"])
    assert d["requirements_approved"] == 0                         # nothing auto-approved
    assert d["missing_tests"] == ground_truth["missing_tests"]
    assert d["failing_tests"] == [t.split("::")[-1] for t in ground_truth["failing_tests"]]
    assert d["orphan_tests"] == ground_truth["orphan_tests"]
    assert d["tests_total"] == len(ground_truth["tests"])
    assert d["hve_tasks"] == len(ground_truth["hve_tasks"])
    assert sum(d["status"].values()) == d["requirements_total"]
    assert d["links_by_status"].get("proposed", 0) >= 6
    assert d["last_run"]["status"] == "completed"


def test_requirement_list_and_detail(ingested, ground_truth):
    items = {i["requirement_id"]: i for i in ingested.get(f"{P}/requirements").json()}
    assert set(items) == {r["id"] or r["expected_id"] for r in ground_truth["requirements"]}

    det = ingested.get(f"{P}/requirements/REQ-015").json()
    assert det["requirement"]["assurance_status"] == "red"
    gt = next(r for r in ground_truth["requirements"] if r["id"] == "REQ-015")
    highlighted = [ln["number"] for ln in det["source"]["lines"] if ln["highlighted"]]
    assert highlighted == list(range(gt["line_start"], gt["line_end"] + 1))
    outcomes = {c["criterion_id"]: [(t["name"], t["outcome"], t["link"]["status"]) for t in c["tests"]]
                for c in det["criteria"]}
    assert outcomes["AC-015-02"] == [("test_infected_document_never_stored", "failed", "verified")]
    assert [t["task_id"] for t in det["tasks"]] == ["HVE-TASK-007"]
    assert det["tasks"][0]["review_outcome"] == "Defects found"
    assert [s["step_id"] for s in det["tasks"][0]["steps"]] == ["P02-T01"]
    assert [r["finding_id"] for r in det["review_findings"]] == ["RV-001"]
    assert det["versions"][0]["is_current"] and det["versions"][0]["version"] == 1
    assert ingested.get(f"{P}/requirements/REQ-404").status_code == 404


def test_rtm_json_and_csv(ingested):
    rows = ingested.get(f"{P}/rtm").json()
    assert {r["assurance_status"] for r in rows} <= {"green", "amber", "red"}
    assert len(rows) == 16                        # one row per current criterion
    csv_text = ingested.get(f"{P}/rtm.csv")
    assert csv_text.headers["content-type"].startswith("text/csv")
    assert csv_text.text.splitlines()[0].startswith("requirement_id,version,requirement")
    assert len(csv_text.text.strip().splitlines()) == 17


def test_graph_focus(ingested):
    g = ingested.get(f"{P}/graph", params={"focus": "REQ-014"}).json()
    labels = {n["label"] for n in g["nodes"]}
    assert {"Requirement", "AcceptanceCriterion", "TestCase", "TestExecution", "HVETask", "Source"} <= labels
    assert sum(n["is_focus"] for n in g["nodes"]) == 1
    others = [n["title"] for n in g["nodes"] if n["label"] in ("Requirement", "AcceptanceCriterion")
              and not n["title"].startswith(("REQ-014", "AC-014"))]
    assert others == []                                  # no unrelated requirements via the shared BRD
    ids = {n["id"] for n in g["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in g["edges"])
    assert ingested.get(f"{P}/graph", params={"focus": "REQ-404"}).status_code == 404
    full = ingested.get(f"{P}/graph").json()
    assert len(full["nodes"]) > len(g["nodes"])


def test_findings(ingested):
    kinds = {f["kind"] for f in ingested.get(f"{P}/findings").json()}
    assert {"orphan-test", "no-source-criteria"} <= kinds


# ---------------------------------------------------------------------------- human review


def _proposed_test_link(client):
    links = client.get(f"{P}/links", params={"status": "proposed", "rel_type": "VERIFIES"}).json()
    assert links and all(link["link_source"] in ("rule", "semantic") for link in links)
    return links[0]


def test_confirm_reject_reset_are_audited(ingested):
    link = _proposed_test_link(ingested)
    url = f"{P}/links/{link['id']}"
    r = ingested.patch(url, json={"decision": "confirm", "actor": "qa.lead", "comment": "assertion checked"})
    assert r.status_code == 200 and r.json()["status"] == "confirmed" and r.json()["decided_by"] == "qa.lead"
    assert ingested.patch(url, json={"decision": "reject", "actor": "qa.lead"}).json()["status"] == "rejected"
    assert ingested.patch(url, json={"decision": "reset", "actor": "qa.lead"}).json()["status"] == "proposed"
    audit = ingested.get(f"{P}/audit").json()
    assert [a["action"] for a in audit] == ["link-reset", "link-reject", "link-confirm"]
    assert audit[-1]["comment"] == "assertion checked" and audit[-1]["before"]["status"] == "proposed"


def test_confirmed_link_turns_rtm_row_from_proposed(ingested):
    link = _proposed_test_link(ingested)
    ingested.patch(f"{P}/links/{link['id']}", json={"decision": "confirm", "actor": "qa.lead"})
    rows = ingested.get(f"{P}/rtm").json()
    assert not any(f"test link {link['src_title']} only proposed" in r["reasons"] for r in rows)
    assert any(f"test link {link['src_title']} confirmed but not verified" in r["reasons"] for r in rows)


def test_verified_links_cannot_be_overridden(ingested):
    verified = ingested.get(f"{P}/links", params={"status": "verified"}).json()[0]
    r = ingested.patch(f"{P}/links/{verified['id']}", json={"decision": "reject", "actor": "qa.lead"})
    assert r.status_code == 409
    assert ingested.get(f"{P}/audit").json() == []


def test_invalid_decisions_rejected(ingested):
    link = _proposed_test_link(ingested)
    assert ingested.patch(f"{P}/links/{link['id']}", json={"decision": "approve", "actor": "qa"}).status_code == 422
    assert ingested.patch(f"{P}/links/{link['id']}", json={"decision": "confirm", "actor": ""}).status_code == 422
    assert ingested.patch(f"{P}/links/999999", json={"decision": "confirm", "actor": "qa.lead"}).status_code == 404


def test_reingestion_is_idempotent_and_keeps_human_decisions(ingested):
    links = ingested.get(f"{P}/links", params={"status": "proposed", "rel_type": "VERIFIES"}).json()
    confirm, reject = links[0], links[1]
    ingested.patch(f"{P}/links/{confirm['id']}", json={"decision": "confirm", "actor": "qa.lead"})
    ingested.patch(f"{P}/links/{reject['id']}", json={"decision": "reject", "actor": "qa.lead"})

    run2 = ingested.post(f"{P}/runs", json={}).json()
    assert run2["summary"]["new_versions"] == []
    by_id = {link["id"]: link for link in ingested.get(f"{P}/links").json()}
    assert by_id[confirm["id"]]["status"] == "confirmed"
    assert by_id[reject["id"]]["status"] == "rejected"
    det = ingested.get(f"{P}/requirements/REQ-014").json()
    assert [v["version"] for v in det["versions"]] == [1]
    assert len(ingested.get(f"{P}/runs").json()) == 2


def test_changed_source_creates_new_version_and_keeps_history(client):
    work = REPO_ROOT / ".workspace" / "test-datasets" / uuid.uuid4().hex[:8]
    try:
        (work / "brd").mkdir(parents=True)
        brd = (REPO_ROOT / "data" / "kyc_poc" / "brd" / "KYC_BRD_v1.md").read_text(encoding="utf-8")
        (work / "brd" / "KYC_BRD_v1.md").write_text(brd, encoding="utf-8")
        rel = work.relative_to(REPO_ROOT).as_posix()
        assert client.post("/api/projects", json={"id": "VER", "name": "v", "dataset_path": rel}).status_code == 201
        assert client.post("/api/projects/VER/runs", json={}).status_code == 201

        (work / "brd" / "KYC_BRD_v1.md").write_text(
            brd.replace("maximum file size of\n5 MB per file", "maximum file size of\n10 MB per file"), encoding="utf-8")
        run = client.post("/api/projects/VER/runs", json={}).json()
        assert run["summary"]["new_versions"] == ["REQ-014"]

        det = client.get("/api/projects/VER/requirements/REQ-014").json()
        assert [(v["version"], v["is_current"], v["review_status"]) for v in det["versions"]] == [
            (2, True, "proposed-for-review"), (1, False, "superseded")]
        assert "10 MB" in det["versions"][0]["statement"] and "5 MB" in det["versions"][1]["statement"]
        audit = client.get("/api/projects/VER/audit").json()
        assert audit[0]["action"] == "requirement-superseded" and audit[0]["actor"] == "system"
        other = client.get("/api/projects/VER/requirements/REQ-015").json()
        assert [v["version"] for v in other["versions"]] == [1]
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------- migrations


def test_postgres_migration_sql_renders_offline(capsys):
    """Render the migration as PostgreSQL DDL without a server - catches dialect errors early."""
    from alembic import command

    from hve_assurance.db.session import alembic_config

    command.upgrade(alembic_config("postgresql+psycopg://u:p@localhost/x"), "head", sql=True)
    ddl = capsys.readouterr().out
    assert "CREATE TABLE requirement_versions" in ddl and "JSONB" in ddl
    assert "CREATE TABLE audit_log" in ddl


# ---------------------------------------------------------------------------- step 5 endpoints


def test_consistency_endpoint_reports_seeded_contradictions(ingested, ground_truth):
    c = ingested.get(f"{P}/consistency").json()
    pairs = {(f["artifact_ids"][0], f["artifact_ids"][1]) for f in c["contradictions"]}
    assert pairs == {(i["requirement"], i["artifact"]) for i in ground_truth["inconsistencies"]}
    assert [f["artifact_ids"][1] for f in c["unit_ambiguities"]] == ["frontend/upload_form.js"]
    assert "1,048,576" in c["unit_convention"]
    rtm = {r["requirement_id"]: r for r in ingested.get(f"{P}/requirements").json()}
    assert rtm["REQ-014"]["assurance_status"] == "red"            # unresolved contradiction -> red


def test_coverage_endpoint(ingested, ground_truth):
    cov = ingested.get(f"{P}/coverage").json()
    assert cov["criteria_total"] == 16 and cov["criteria_with_tests"] == 11
    assert cov["criterion_coverage"] == pytest.approx(11 / 16)
    assert cov["orphan_tests"] == ground_truth["orphan_tests"]
    by_id = {r["requirement_id"]: r for r in cov["requirements"]}
    assert set(by_id["REQ-014"]["kinds"]) == {"positive", "negative", "boundary"}


def test_quality_endpoint(ingested):
    q = ingested.get(f"{P}/quality").json()
    assert q[0]["requirement_id"] == "REQ-017"                    # sorted worst first
    rules = {i["rule"] for i in q[0]["issues"]}
    assert {"vague-term", "missing-threshold"} <= rules
    assert all(i["source"] == "rule" for x in q for i in x["issues"])
    assert len(q) == 10


def test_ingest_with_unconfigured_provider_is_rejected(client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    import hve_assurance.config as cfg
    monkeypatch.setattr(cfg, "load_dotenv", lambda *a, **k: None)
    r = client.post(f"{P}/runs", json={"provider": "groq"})
    assert r.status_code == 422 and "GROQ_API_KEY" in r.json()["detail"]
    assert "groq" not in client.get("/api/health").json()["available_providers"]


def test_criterion_status_reflects_its_own_evidence(ingested):
    det = ingested.get(f"{P}/requirements/REQ-014").json()
    assert det["requirement"]["assurance_status"] == "red"          # contradictions are requirement-level
    by_id = {c["criterion_id"]: c for c in det["criteria"]}
    assert by_id["AC-014-03"]["status"] == "green" and by_id["AC-014-03"]["reasons"] == []   # verified + passing
    assert by_id["AC-014-02"]["status"] == "amber"                  # only a proposed (rule) test link
    assert not any("contradiction" in r for c in det["criteria"] for r in c["reasons"])


# ---------------------------------------------------------------------------- step 6: change, approvals, impact


def _approve(c, rid, version, actor="pat.po", decision="approve"):
    return c.post(f"{P}/requirements/{rid}/approvals",
                  json={"decision": decision, "actor": actor, "role": "product-owner", "version": version})


def test_human_approval_is_hash_bound_and_audited(ingested):
    r = _approve(ingested, "REQ-011", 1)
    assert r.status_code == 201 and r.json()["state"] == "approved"
    reqs = {x["requirement_id"]: x for x in ingested.get(f"{P}/requirements").json()}
    assert reqs["REQ-011"]["review_status"] == "approved" and reqs["REQ-011"]["assurance_status"] == "green"
    assert _approve(ingested, "REQ-011", 7).status_code == 409                   # reviewed a different version
    assert ingested.get(f"{P}/audit").json()[0]["action"] == "requirement-approve"
    assert _approve(ingested, "REQ-404", 1).status_code == 404


def test_apply_change_request_end_to_end(ingested, ground_truth):
    sc = ground_truth["change_scenarios"][0]
    _approve(ingested, "REQ-014", 1)
    avail = ingested.get(f"{P}/change-requests/available").json()
    assert [(a["cr_id"], a["applied"]) for a in avail] == [("CR-002", False)]

    r = ingested.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["from_version"], d["to_version"]) == (1, 2)
    assert d["diff"]["criteria_modified"] == sc["criteria_modified"]
    assert [(a["version"], a["state"]) for a in d["stale_approvals"]] == [(1, "stale")]
    assert d["counts"]["direct"] >= 4 and d["package"]["affected_criteria"] == sc["criteria_modified"]
    got = {(c["artifact_ids"][1]) for c in d["contradictions"]}
    assert got == set(sc["contradictions_after_change"])

    assert ingested.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "x.y"}).status_code == 409
    assert ingested.post(f"{P}/change-requests", json={"path": "../brd/KYC_BRD_v1.md", "actor": "x.y"}).status_code == 422

    det = ingested.get(f"{P}/requirements/REQ-014").json()
    assert [(v["version"], v["is_current"], v["review_status"]) for v in det["versions"]] == [
        (2, True, "proposed-for-review"), (1, False, "superseded")]
    assert det["requirement"]["assurance_status"] == "red"
    assert any("stale approval" in x for x in det["reasons"])
    tests = {t["name"]: t["link"]["status"] for c in det["criteria"] for t in c["tests"]}
    assert tests["test_non_pdf_rejected"] == "stale" and tests["test_rejection_message_states_reason"] == "proposed"
    assert ingested.get(f"{P}/change-requests/CR-002/package.md").text.startswith("# Change package CR-002")
    assert ingested.get(f"{P}/change-requests/CR-002/package").json()["change_request_id"] == "CR-002"
    assert [a["action"] for a in ingested.get(f"{P}/audit").json()][0] == "change-request-applied"


def test_impact_items_need_human_decisions(ingested):
    ingested.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
    items = ingested.get(f"{P}/change-requests/CR-002").json()["items"]
    assert all(i["status"] == "proposed" for i in items)
    url = f"{P}/change-requests/CR-002/impact/{items[-1]['id']}"
    assert ingested.patch(url, json={"decision": "not-affected", "actor": "qa.lead"}).json()["status"] == "not-affected"
    assert ingested.patch(url, json={"decision": "reset", "actor": "qa.lead"}).json()["status"] == "proposed"
    assert ingested.get(f"{P}/change-requests").json()[0]["decided"] == 0
    assert ingested.patch(f"{P}/change-requests/CR-002/impact/999999", json={"decision": "confirm", "actor": "q.a"}).status_code == 404


def test_reingestion_keeps_change_request_version(ingested):
    ingested.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
    run = ingested.post(f"{P}/runs", json={}).json()
    assert run["summary"]["new_versions"] == []                  # the old BRD text must not create a v3
    det = ingested.get(f"{P}/requirements/REQ-014").json()
    assert det["requirement"]["version"] == 2
    tests = {t["name"]: t["link"]["status"] for c in det["criteria"] for t in c["tests"]}
    assert tests["test_non_pdf_rejected"] == "stale"              # evidence unchanged -> still stale
    kinds = {f["kind"] for f in ingested.get(f"{P}/findings").json()}
    assert "source-outdated" in kinds


def test_stale_link_clears_only_when_evidence_changes(client):
    import shutil
    import uuid

    work = REPO_ROOT / ".workspace" / "test-datasets" / uuid.uuid4().hex[:8]
    try:
        src = REPO_ROOT / "data" / "kyc_poc"
        shutil.copytree(src / "brd", work / "brd")
        shutil.copytree(src / "change_requests", work / "change_requests")
        shutil.copytree(src / "repo", work / "repo")
        rel = work.relative_to(REPO_ROOT).as_posix()
        assert client.post("/api/projects", json={"id": "EVI", "name": "e", "dataset_path": rel,
                                                  "repo_path": f"{rel}/repo"}).status_code == 201
        client.post("/api/projects/EVI/runs", json={})
        client.post("/api/projects/EVI/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})

        # HVE Core updates one test for v2 (JPG is now allowed, so use GIF as the invalid type)
        tf = work / "repo" / "tests" / "test_upload_validator.py"
        tf.write_text(tf.read_text(encoding="utf-8").replace('validate_upload("photo.jpg", "image/jpeg", 1 * MB',
                                                             'validate_upload("photo.gif", "image/gif", 1 * MB'),
                      encoding="utf-8")
        client.post("/api/projects/EVI/runs", json={})
        det = client.get("/api/projects/EVI/requirements/REQ-014").json()
        tests = {t["name"]: t["link"]["status"] for c in det["criteria"] for t in c["tests"]}
        assert tests["test_non_pdf_rejected"] == "verified"     # its evidence changed -> re-evaluated
        assert tests["test_valid_pdf_accepted"] == "stale"      # untouched -> still stale
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------- step 7: Neo4j projection


def _neo4j_up() -> bool:
    try:
        from hve_assurance.config import load_settings
        from hve_assurance.graph.neo4j_store import Neo4jGraphStore

        s = load_settings()
        st = Neo4jGraphStore(s.neo4j_uri, s.neo4j_user, s.neo4j_password, namespace="probe")
        st.ping()
        st.close()
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _neo4j_up(), reason="Neo4j not reachable")
def test_neo4j_projection_matches_memory_and_follows_writes(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'n.db').as_posix()}")
    with TestClient(create_app(db, graph_backend="neo4j")) as c:
        h = c.get("/api/health").json()
        assert h["graph_backend"] == "neo4j" and h["graph_ok"]
        c.post(f"{P}/runs", json={})
        neo = c.get(f"{P}/graph", params={"focus": "REQ-014"}).json()
        graph_sync = c.app.state.graph
        assert graph_sync.reader("KYC-POC") is not None                     # served from Neo4j
        mem = TestClient(create_app(Database(f"sqlite:///{(tmp_path / 'm.db').as_posix()}"), graph_backend="memory"))
        with mem:
            mem.post(f"{P}/runs", json={})
            ref = mem.get(f"{P}/graph", params={"focus": "REQ-014"}).json()
        assert sorted(n["id"] for n in neo["nodes"]) == sorted(n["id"] for n in ref["nodes"])
        assert sorted(e["id"] for e in neo["edges"]) == sorted(e["id"] for e in ref["edges"])

        link = c.get(f"{P}/links", params={"status": "proposed", "rel_type": "VERIFIES"}).json()[0]
        c.patch(f"{P}/links/{link['id']}", json={"decision": "confirm", "actor": "qa.lead"})
        edge = graph_sync.reader("KYC-POC").get_edge(link["src_key"], link["dst_key"], "VERIFIES")
        assert edge["status"] == "confirmed" and edge["decided_by"] == "qa.lead"
        graph_sync.reader("KYC-POC").clear()
    db.engine.dispose()


# ---------------------------------------------------------------------------- step 9: edits, finding decisions


def test_human_edit_creates_new_version_through_change_path(ingested):
    _approve(ingested, "REQ-017", 1)
    body = {"statement": "The system should complete a 5 MB upload within 3 seconds at the 95th percentile.",
            "criteria": {"AC-017-01": "A 5 MB upload completes within 3 seconds at the 95th percentile."},
            "reason": "Make the performance requirement measurable", "actor": "ba.lee", "version": 1}
    r = ingested.post(f"{P}/requirements/REQ-017/edits", json=body)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["cr_id"] == "EDIT-REQ-017-v2" and (d["from_version"], d["to_version"]) == (1, 2)
    assert d["diff"]["criteria_added"] == ["AC-017-01"]
    assert [(a["version"], a["state"]) for a in d["stale_approvals"]] == [(1, "stale")]
    det = ingested.get(f"{P}/requirements/REQ-017").json()
    assert det["requirement"]["version"] == 2 and det["source"]["document"] == "manual_edits/EDIT-REQ-017-v2.md"
    assert any(h["number"] for h in det["source"]["lines"] if h["highlighted"])
    assert ingested.post(f"{P}/requirements/REQ-017/edits", json=body).status_code == 409          # stale version
    same = {**body, "version": 2}
    assert ingested.post(f"{P}/requirements/REQ-017/edits", json=same).status_code == 422           # nothing changed
    q = {x["requirement_id"]: x for x in ingested.get(f"{P}/quality").json()}
    assert ingested.get(f"{P}/audit").json()[0]["action"] == "change-request-applied"
    assert q["REQ-017"]["version"] == 2 and q["REQ-017"]["score"] > 40          # measurable now: score improved
    assert not any(i["rule"] == "missing-threshold" for i in q["REQ-017"]["issues"])


def test_resolving_a_contradiction_is_audited_and_affects_rtm(ingested):
    contr = ingested.get(f"{P}/consistency").json()["contradictions"]
    for f in contr:
        r = ingested.patch(f"{P}/findings/{f['id']}", json={"status": "dismissed", "actor": "arch.kim",
                                                            "comment": "accepted risk for the PoC"})
        assert r.status_code == 200 and r.json()["status"] == "dismissed"
    det = ingested.get(f"{P}/requirements/REQ-014").json()
    assert not any("contradiction" in x for x in det["reasons"])
    assert ingested.get(f"{P}/audit").json()[0]["action"] == "finding-dismissed"
    run = ingested.post(f"{P}/runs", json={}).json()                     # re-ingest keeps the human decision
    statuses = {f["status"] for f in ingested.get(f"{P}/consistency").json()["contradictions"]}
    assert statuses == {"dismissed"} and run["status"] == "completed"
    assert ingested.patch(f"{P}/findings/999999", json={"status": "resolved", "actor": "a.b"}).status_code == 404


def test_agent_runs_are_stored_with_their_trace(ingested):
    runs = ingested.get(f"{P}/agent-runs").json()
    assert sorted(r["agent"] for r in runs) == ["requirements-analyst", "trace-investigator"]
    r = next(r for r in runs if r["agent"] == "requirements-analyst")
    assert r["status"] == "completed" and r["brain"] == "offline-policy" and r["subject"] == "brd/KYC_BRD_v1.md"
    assert r["added"] == []                              # the offline first pass is already complete
    detail = ingested.get(f"{P}/agent-runs/{r['id']}").json()
    kinds = [s["kind"] for s in detail["steps"]]
    assert "tool_call" in kinds and "submit" in kinds and kinds[-1] == "note"
    assert ingested.get(f"{P}/agent-runs/nope").status_code == 404
    # re-ingestion adds a new run; earlier traces are kept
    ingested.post(f"{P}/runs", json={"provider": "offline"})
    assert len(ingested.get(f"{P}/agent-runs").json()) == 4


def test_trace_investigator_proposals_are_reviewed_by_humans(ingested, ground_truth):
    runs = ingested.get(f"{P}/agent-runs").json()
    inv = next(r for r in runs if r["agent"] == "trace-investigator")
    assert inv["status"] == "completed" and inv["summary"]["test-stub"] == 2 and inv["summary"]["dropped"] == 0
    props = ingested.get(f"{P}/agent-proposals").json()
    kinds = sorted({p["kind"] for p in props})
    assert kinds == ["link-assessment", "orphan-test", "test-stub"]
    stubs = [p for p in props if p["kind"] == "test-stub"]
    assert sorted(p["criterion_id"] for p in stubs) == sorted(ground_truth["missing_tests"])
    assert all(p["status"] == "proposed" and p["verified"] and p["code"] for p in props if p["kind"] == "test-stub")

    # link assessments annotate proposed links; the decision stays on the link
    links = ingested.get(f"{P}/links", params={"status": "proposed"}).json()
    assessed = [ln for ln in links if ln["agent_assessment"]]
    assert assessed and all(ln["agent_assessment"]["verdict"] == "supports" for ln in assessed)
    la = next(p for p in props if p["kind"] == "link-assessment")
    assert la["link_id"] and la["link_status"] == "proposed"
    r = ingested.patch(f"{P}/agent-proposals/{la['id']}", json={"decision": "accept", "actor": "qa.lead"})
    assert r.status_code == 409
    ingested.patch(f"{P}/links/{la['link_id']}", json={"decision": "confirm", "actor": "qa.lead"})

    # accepting a draft test is audited, does not touch the repository, and survives re-ingestion
    stub = stubs[0]
    acc = ingested.patch(f"{P}/agent-proposals/{stub['id']}", json={"decision": "accept", "actor": "qa.lead",
                                                                    "comment": "hand to HVE"}).json()
    assert acc["status"] == "accepted" and acc["decided_by"] == "qa.lead"
    audit = ingested.get(f"{P}/audit").json()
    assert audit[0]["action"] == "proposal-accept" and audit[0]["target_key"] == f"test-stub:{stub['criterion_id']}"
    draft = ingested.get(f"{P}/agent-proposals/{stub['id']}/draft.py")
    assert draft.status_code == 200 and f"Verifies: {stub['criterion_id']}" in draft.text
    assert "attachment" in draft.headers["content-disposition"]
    assert ingested.get(f"{P}/agent-proposals/{la['id']}/draft.py").status_code == 404
    assert ingested.patch(f"{P}/agent-proposals/999999", json={"decision": "accept", "actor": "qa"}).status_code == 404

    ingested.post(f"{P}/runs", json={"provider": "offline"})
    after = {p["id"]: p for p in ingested.get(f"{P}/agent-proposals").json()}
    assert after[stub["id"]]["status"] == "accepted"                   # same content -> decision kept
    assert la["id"] not in after                                       # the confirmed link is no longer open
    assert la["id"] in {p["id"] for p in ingested.get(f"{P}/agent-proposals",
                                                     params={"include_inactive": True}).json()}


def test_impact_analyst_adds_cited_outside_graph_items(ingested, ground_truth):
    sc = ground_truth["change_scenarios"][0]
    r = ingested.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
    assert r.status_code == 201, r.text
    items = r.json()["items"]
    agent_items = [i for i in items if i["origin"] == "agent"]
    expected = sorted(e["match"] for e in sc["expected_impact"] if e.get("outside_graph"))
    assert sorted(i["title"] for i in agent_items) == expected
    assert all(i["category"] == "possible" and i["status"] == "proposed" and i["label"] == "Document"
               for i in agent_items)
    assert all(i["origin"] == "deterministic" for i in items if not i["title"].startswith("docs/"))
    # a human decides on agent items exactly like any other impact item (audited)
    d = ingested.patch(f"{P}/change-requests/CR-002/impact/{agent_items[0]['id']}",
                       json={"decision": "confirm", "actor": "pat.po"})
    assert d.status_code == 200 and d.json()["status"] == "confirmed" and d.json()["origin"] == "agent"
    runs = [a for a in ingested.get(f"{P}/agent-runs").json() if a["agent"] == "impact-analyst"]
    assert len(runs) == 1 and runs[0]["subject"] == "CR-002" and sorted(runs[0]["added"]) == expected
    pkg = ingested.get(f"{P}/change-requests/CR-002/package").json()
    assert sorted(x["path"] for x in pkg["documents_to_update"]) == expected


def test_investigator_citations_verify_after_a_change_request(ingested):
    """After a CR, criteria keep their own source documents (BRD or CR document) and stay citable."""
    assert ingested.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"}).status_code == 201
    ingested.post(f"{P}/runs", json={"provider": "offline"})
    links = [p for p in ingested.get(f"{P}/agent-proposals").json() if p["kind"] == "link-assessment"]
    assert links and all(p["verified"] for p in links), [
        (p["title"], [e for e in p["evidence"] if not e["verified"]]) for p in links if not p["verified"]]
    ac04 = next(p for p in links if p["title"].endswith("AC-014-04"))
    assert any((e["path"], e["line_start"]) == ("brd/KYC_BRD_v1.md", 61) for e in ac04["evidence"])


def test_criterion_keeps_its_own_source_document_across_versions(ingested):
    """An unchanged criterion of a CR version still points into the BRD, not into the CR document."""
    ingested.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
    d = ingested.get(f"{P}/requirements/REQ-014").json()
    by_id = {c["criterion_id"]: c for c in d["criteria"]}
    assert (by_id["AC-014-04"]["document"], by_id["AC-014-04"]["line_start"]) == ("brd/KYC_BRD_v1.md", 61)
    assert by_id["AC-014-01"]["document"] == "change_requests/CR-002.md"         # modified by the CR


# ---------------------------------------------------------------------------- step 14: HVE orchestrator


@pytest.fixture
def hve_workspace(monkeypatch):
    """Per-test workspace root inside the project (git marks objects read-only on Windows)."""
    import stat

    rel = f".workspace/test-hve-workspaces/{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("HVE_WORKSPACE_DIR", rel)
    yield REPO_ROOT / rel

    def onexc(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if (REPO_ROOT / rel).exists():
        shutil.rmtree(REPO_ROOT / rel, onexc=onexc)


def _simulate(workspace, leave_out=()):
    import sys

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from hve_core_simulator import simulate

    return simulate(workspace, "CR-002", REPO_ROOT / "data" / "kyc_poc", set(leave_out))


def _check(c, actor="rm.lead", cr="CR-002", timeout=120):
    """Start the background closure check and wait for it, as the UI does."""
    import time

    r = c.post(f"{P}/change-requests/{cr}/handoff/check", json={"actor": actor})
    assert r.status_code == 202, r.text
    assert r.json()["check_running"] is True
    deadline = time.monotonic() + timeout
    while True:
        h = c.get(f"{P}/change-requests/{cr}/handoff").json()
        if not h["check_running"]:
            assert h["check_error"] is None, h["check_error"]
            return h
        assert time.monotonic() < deadline, "closure check did not finish"
        time.sleep(0.2)


def test_hve_orchestrator_hands_off_and_checks_closure(ingested, hve_workspace):
    c = ingested
    assert _approve(c, "REQ-014", 1).status_code == 201
    c.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
    assert c.get(f"{P}/change-requests/CR-002/handoff").json() is None
    assert c.post(f"{P}/change-requests/CR-002/handoff/check", json={"actor": "rm.lead"}).status_code == 409

    # the impact review a person does before handing off
    for it in c.get(f"{P}/change-requests/CR-002").json()["items"]:
        decision = ("not-affected" if it["title"] == "src/kyc/storage.py" else
                    "confirm" if it["category"] == "direct" or it["origin"] == "agent" else None)
        if decision:
            c.patch(f"{P}/change-requests/CR-002/impact/{it['id']}", json={"decision": decision, "actor": "qa.lead"})

    h = c.post(f"{P}/change-requests/CR-002/handoff", json={"actor": "rm.lead"})
    assert h.status_code == 201, h.text
    h = h.json()
    ws = REPO_ROOT / h["workspace"]
    assert ws.is_relative_to(hve_workspace) and h["stage"] == "handed-off" and h["verdict"] is None
    handoff_md = (ws / h["handoff_paths"][0]).read_text(encoding="utf-8")
    assert handoff_md.startswith("# Change package CR-002") and "Reference `CR-002`" in handoff_md
    assert (REPO_ROOT / "data/kyc_poc/repo/src/kyc/config.py").read_text().count("5 * 1024 * 1024") == 1   # sample untouched
    assert c.post(f"{P}/change-requests/CR-002/handoff", json={"actor": "rm.lead"}).status_code == 409

    # before HVE Core has done anything: open, with the reasons
    h = _check(c)
    status = {x["id"]: x["status"] for x in h["checks"]}
    assert h["verdict"] == "open" and h["stage"] == "handed-off"
    assert status["rpi"] == status["contradictions"] == status["files"] == "fail" and status["approval"] == "human"

    # simulated HVE Core leaves one confirmed document out: the closure check catches it
    _simulate(ws, leave_out={"docs/support-macros.md"})
    h = _check(c)
    checks = {x["id"]: x for x in h["checks"]}
    assert h["stage"] == "review" and h["verdict"] == "open"
    assert checks["rpi"]["status"] == checks["criteria"]["status"] == checks["contradictions"]["status"] == "pass"
    assert checks["files"]["status"] == "fail" and "docs/support-macros.md" in " ".join(checks["files"]["details"])
    assert checks["stale"]["status"] == "fail" and "HVE-TASK-007" in " ".join(checks["stale"]["details"])

    # the rest of the work; humans resolve what only they may: the superseded task link and the v2 approval
    _simulate(ws)
    h = _check(c)
    assert {x["id"] for x in h["checks"] if x["blocking"] and x["status"] != "pass"} == {"stale", "approval"}
    stale = [l for l in c.get(f"{P}/links").json() if l["status"] == "stale"]
    assert [l["dst_key"] for l in stale] == ["TASK:HVE-TASK-007"]
    assert c.patch(f"{P}/links/{stale[0]['id']}", json={"decision": "confirm", "actor": "qa.lead"}).status_code == 409
    assert c.patch(f"{P}/links/{stale[0]['id']}", json={"decision": "reject", "actor": "qa.lead",
                                                         "comment": "Implemented v1; superseded by HVE-TASK-009"}).status_code == 200
    assert c.patch(f"{P}/links/{stale[0]['id']}", json={"decision": "confirm", "actor": "qa.lead"}).status_code == 409
    h = _check(c)
    assert h["verdict"] == "awaiting-human"                    # only the approval is left, and only a person gives it
    assert _approve(c, "REQ-014", 2).status_code == 201
    h = _check(c)
    assert h["verdict"] == "closed", h["checks"]
    rtm = {r["requirement_id"]: r for r in c.get(f"{P}/rtm").json()}
    assert rtm["REQ-014"]["assurance_status"] == "green"
    assert c.get(f"{P}/handoffs").json()[0]["verdict"] == "closed"
    actions = [a["action"] for a in c.get(f"{P}/audit").json()]
    assert {"repository-workspace-created", "hve-handoff", "hve-closure-check", "link-reject"} <= set(actions)


def test_one_long_write_per_project_at_a_time(ingested, hve_workspace):
    """A second ingestion, change request or closure check while one runs gets 409, not a duplicate-key 500."""
    c = ingested
    c.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
    assert c.post(f"{P}/change-requests/CR-002/handoff", json={"actor": "rm.lead"}).status_code == 201
    jobs = c.app.state.jobs
    job = jobs.acquire("KYC-POC", "closure-check", "CR-002", "rm.lead")
    try:
        h = c.get(f"{P}/change-requests/CR-002/handoff").json()
        assert h["check_running"] is True and h["check_started_by"] == "rm.lead"
        assert c.get(f"{P}/handoffs").json()[0]["check_running"] is True
        for method, url, body in [("post", f"{P}/runs", {"provider": "offline"}),
                                  ("post", f"{P}/change-requests/CR-002/handoff/check", {"actor": "qa.lead"})]:
            r = getattr(c, method)(url, json=body)
            assert r.status_code == 409, r.text
            assert "already running" in r.json()["detail"] and "rm.lead" in r.json()["detail"]
    finally:
        jobs.release(job)
    assert c.get(f"{P}/change-requests/CR-002/handoff").json()["check_running"] is False
    assert c.post(f"{P}/runs", json={"provider": "offline"}).status_code == 201       # free again


def test_background_closure_check_reports_a_failure(ingested, hve_workspace, monkeypatch):
    c = ingested
    c.post(f"{P}/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
    assert c.post(f"{P}/change-requests/CR-002/handoff", json={"actor": "rm.lead"}).status_code == 201

    def boom(*_a, **_k):
        raise RuntimeError("internal detail that must not reach the page")
    monkeypatch.setattr(handoffs_service, "check_closure", boom)
    assert c.post(f"{P}/change-requests/CR-002/handoff/check", json={"actor": "rm.lead"}).status_code == 202
    import time

    for _ in range(100):
        h = c.get(f"{P}/change-requests/CR-002/handoff").json()
        if not h["check_running"]:
            break
        time.sleep(0.1)
    assert h["check_running"] is False and h["verdict"] is None
    assert "RuntimeError" in h["check_error"] and "internal detail" not in h["check_error"]
    monkeypatch.undo()
    h = _check(c)                                    # a later successful check clears the error
    assert h["verdict"] == "open" and h["check_error"] is None


def test_updating_the_brd_after_a_change_clears_source_outdated(client):
    """A business analyst brings the BRD in line with CR-002: no new version, and the advisory clears."""
    work = REPO_ROOT / ".workspace" / "test-datasets" / uuid.uuid4().hex[:8]
    try:
        src = REPO_ROOT / "data" / "kyc_poc"
        for d in ("brd", "change_requests", "repo"):
            shutil.copytree(src / d, work / d)
        rel = work.relative_to(REPO_ROOT).as_posix()
        assert client.post("/api/projects", json={"id": "BRD", "name": "b", "dataset_path": rel,
                                                  "repo_path": f"{rel}/repo"}).status_code == 201
        client.post("/api/projects/BRD/runs", json={})
        client.post("/api/projects/BRD/change-requests", json={"path": "change_requests/CR-002.md", "actor": "pat.po"})
        client.post("/api/projects/BRD/runs", json={})
        kinds = lambda: {f["kind"] for f in client.get("/api/projects/BRD/findings").json()     # noqa: E731
                         if "REQ-014" in f["artifact_ids"]}
        assert "source-outdated" in kinds()

        brd = work / "brd" / "KYC_BRD_v1.md"
        text = brd.read_text(encoding="utf-8")
        for old, new in [
            ("in PDF format with a maximum file size of\n5 MB per file.",
             "in PDF, JPG or PNG format with a maximum file size of\n10 MB per file."),
            ("A valid PDF smaller than or equal to 5 MB is accepted.",
             "A valid PDF, JPG or PNG document smaller than or equal to 10 MB is accepted."),
            ("A PDF larger than 5 MB is rejected.", "A document larger than 10 MB is rejected."),
            ("A non-PDF document is rejected.", "A document that is not PDF, JPG or PNG is rejected.")]:
            assert old in text, old
            text = text.replace(old, new)
        brd.write_text(text, encoding="utf-8")
        client.post("/api/projects/BRD/runs", json={})
        assert "source-outdated" not in kinds()
        assert client.get("/api/projects/BRD/requirements/REQ-014").json()["requirement"]["version"] == 2   # no v3
    finally:
        shutil.rmtree(work, ignore_errors=True)
