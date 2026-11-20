"""GraphStore contract suite, run identically against every backend (plan item #2).

The neo4j parameter is skipped unless NEO4J_URI is set and the server is reachable.
"""

import os
from datetime import datetime, timezone

import pytest

from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.graph.store import GraphStore, within_hops


def _neo4j_store():
    from hve_assurance.config import load_settings
    from hve_assurance.graph.neo4j_store import Neo4jGraphStore

    s = load_settings()
    uri = os.environ.get("NEO4J_URI") or s.neo4j_uri
    if not uri or not s.neo4j_password:
        pytest.skip("Neo4j not configured")
    try:
        # dedicated namespace: the suite clears it, so it can never touch a real project's projection
        store = Neo4jGraphStore(uri, s.neo4j_user, s.neo4j_password, namespace="contract-test")
        store.ping()
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Neo4j unreachable: {exc}")
    return store


@pytest.fixture(params=["memory", "neo4j"])
def store(request) -> GraphStore:
    s = MemoryGraphStore() if request.param == "memory" else _neo4j_store()
    s.clear()
    yield s
    s.clear()
    if request.param == "neo4j":
        s.close()


def _small_graph(s: GraphStore):
    s.upsert_node("R@v1", "Requirement", {"requirement_id": "R", "version": 1})
    s.upsert_node("AC1@v1", "AcceptanceCriterion", {"criterion_id": "AC1"})
    s.upsert_node("T1", "TestCase", {"name": "test_one"})
    s.upsert_node("X1", "TestExecution", {"outcome": "passed"})
    s.upsert_edge("R@v1", "AC1@v1", "HAS_CRITERION", {"status": "verified"})
    s.upsert_edge("T1", "AC1@v1", "VERIFIES", {"status": "proposed", "confidence": 0.7})
    s.upsert_edge("X1", "T1", "EXECUTES", {"status": "verified"})


def test_is_graph_store(store):
    assert isinstance(store, GraphStore)


def test_upsert_node_idempotent_and_merges(store):
    store.upsert_node("N1", "Requirement", {"a": 1, "b": "x"})
    store.upsert_node("N1", "Requirement", {"b": "y", "c": True})
    assert len(store.nodes()) == 1
    n = store.get_node("N1")
    assert n["key"] == "N1" and n["label"] == "Requirement"
    assert (n["a"], n["b"], n["c"]) == (1, "y", True)


def test_node_property_roundtrip(store):
    ts = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    store.upsert_node("N", "CodeArtifact", {"s": "text", "i": 3, "f": 0.5, "b": False, "l": ["a", "b"],
                                            "ts": ts, "none": None})
    n = store.get_node("N")
    assert n["s"] == "text" and n["i"] == 3 and n["f"] == 0.5 and n["b"] is False
    assert list(n["l"]) == ["a", "b"]
    assert n["ts"] == ts.isoformat()
    assert "none" not in n
    assert store.get_node("missing") is None


def test_nested_props_rejected(store):
    with pytest.raises(TypeError):
        store.upsert_node("N", "X", {"bad": {"nested": 1}})


def test_nodes_filtered_by_label(store):
    _small_graph(store)
    assert {n["key"] for n in store.nodes("TestCase")} == {"T1"}
    assert len(store.nodes()) == 4


def test_edge_properties_roundtrip(store):
    _small_graph(store)
    now = datetime(2026, 11, 19, tzinfo=timezone.utc)
    props = {"link_source": "semantic", "confidence": 0.89, "evidence": "both mention 5 MB", "status": "proposed",
             "creator": "offline", "created_at": now, "verified_at": None}
    store.upsert_edge("T1", "R@v1", "REFERENCES", props)
    e = store.get_edge("T1", "R@v1", "REFERENCES")
    assert e["src"] == "T1" and e["dst"] == "R@v1" and e["rel_type"] == "REFERENCES"
    assert e["link_source"] == "semantic" and e["confidence"] == 0.89 and e["evidence"] == "both mention 5 MB"
    assert e["status"] == "proposed" and e["creator"] == "offline" and e["created_at"] == now.isoformat()
    assert "verified_at" not in e


def test_edge_upsert_idempotent_and_multi_edges_by_type(store):
    _small_graph(store)
    store.upsert_edge("T1", "AC1@v1", "VERIFIES", {"confidence": 0.9})
    store.upsert_edge("T1", "AC1@v1", "REFERENCES", {"status": "proposed"})
    pair = store.edges(src="T1", dst="AC1@v1")
    assert sorted(e["rel_type"] for e in pair) == ["REFERENCES", "VERIFIES"]
    verifies = store.get_edge("T1", "AC1@v1", "VERIFIES")
    assert verifies["confidence"] == 0.9 and verifies["status"] == "proposed"   # merged, not replaced
    assert len(store.edges("VERIFIES")) == 1


def test_edge_requires_existing_nodes(store):
    store.upsert_node("A", "X")
    with pytest.raises(KeyError):
        store.upsert_edge("A", "missing", "REL")


def test_neighbors_direction_type_status(store):
    _small_graph(store)
    out = store.neighbors("R@v1", ["HAS_CRITERION"], "out")
    assert [n["key"] for _, n in out] == ["AC1@v1"]
    inc = store.neighbors("AC1@v1", ["VERIFIES"], "in")
    assert [(e["rel_type"], n["key"]) for e, n in inc] == [("VERIFIES", "T1")]
    assert store.neighbors("AC1@v1", ["VERIFIES"], "in", ["verified"]) == []
    both = {n["key"] for _, n in store.neighbors("AC1@v1", None, "both")}
    assert both == {"R@v1", "T1"}
    assert store.neighbors("missing") == []


def test_two_hop_traversal(store):
    _small_graph(store)
    reach = within_hops(store, "R@v1", 2)
    assert {k: v["hops"] for k, v in reach.items()} == {"AC1@v1": 1, "T1": 2}
    assert [e["rel_type"] for e in reach["T1"]["path"]] == ["HAS_CRITERION", "VERIFIES"]
    three = within_hops(store, "R@v1", 3)
    assert three["X1"]["hops"] == 3
    only_verified = within_hops(store, "R@v1", 3, statuses=["verified"])
    assert set(only_verified) == {"AC1@v1"}


def test_traversal_include_and_expand_filters(store):
    _small_graph(store)
    store.upsert_node("SRC", "Source", {})
    store.upsert_node("R2@v1", "Requirement", {"requirement_id": "R2"})
    store.upsert_edge("SRC", "R@v1", "SUPPORTS", {"status": "verified"})
    store.upsert_edge("SRC", "R2@v1", "SUPPORTS", {"status": "verified"})
    assert "R2@v1" in within_hops(store, "R@v1", 2)                     # reached through the hub
    no_hub = within_hops(store, "R@v1", 2, expand=lambda n: n["label"] != "Source")
    assert "SRC" in no_hub and "R2@v1" not in no_hub
    no_tests = within_hops(store, "R@v1", 3, include=lambda n: n["label"] != "TestCase")
    assert "T1" not in no_tests and "X1" not in no_tests                 # excluded nodes are not traversed


def test_update_edge_status(store):
    _small_graph(store)
    store.update_edge("T1", "AC1@v1", "VERIFIES", {"status": "confirmed", "creator": "alice"})
    e = store.get_edge("T1", "AC1@v1", "VERIFIES")
    assert e["status"] == "confirmed" and e["creator"] == "alice" and e["confidence"] == 0.7
    with pytest.raises(KeyError):
        store.update_edge("T1", "R@v1", "VERIFIES", {"status": "x"})


def test_versioned_nodes_coexist(store):
    store.upsert_node("REQ-1@v1", "Requirement", {"requirement_id": "REQ-1", "version": 1, "is_current": False})
    store.upsert_node("REQ-1@v2", "Requirement", {"requirement_id": "REQ-1", "version": 2, "is_current": True})
    reqs = sorted(store.nodes("Requirement"), key=lambda n: n["version"])
    assert [(n["key"], n["is_current"]) for n in reqs] == [("REQ-1@v1", False), ("REQ-1@v2", True)]


def test_clear(store):
    _small_graph(store)
    store.clear()
    assert store.nodes() == [] and store.edges() == []
