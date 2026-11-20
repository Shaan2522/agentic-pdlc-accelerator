"""Neo4j implementation of the GraphStore contract (spec Feature 7).

* Every node carries the generic label ``:Node`` plus its real label (``:Requirement``, ``:TestCase`` ...)
  so the graph is browsable in Neo4j Browser.
* Projects share one database through a namespace: ``uid = "<namespace>::<key>"`` (unique constraint).
* Relationship types are the real types (``VERIFIES``, ``ADDRESSED_BY`` ...). Labels and types are
  validated as identifiers before being placed in Cypher; all values are passed as parameters.
* Must pass the identical contract suite as the in-memory store (tests/graph/test_store_contract.py).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from neo4j import GraphDatabase

from hve_assurance.graph.store import Direction, Edge, Node, sanitize_props

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
RESERVED = {"uid", "ns", "key", "label"}


def _ident(value: str) -> str:
    if not IDENT.match(value):
        raise ValueError(f"Invalid label / relationship type: {value!r}")
    return value


def _clean(props: Mapping[str, Any] | None) -> dict[str, Any]:
    out = sanitize_props(props or {})
    for k in RESERVED & set(out):
        raise ValueError(f"Reserved property name: {k}")
    return out


class Neo4jGraphStore:
    backend = "neo4j"

    def __init__(self, uri: str, user: str, password: str, database: str | None = None, namespace: str = "default"):
        self.driver = GraphDatabase.driver(uri, auth=(user, password), connection_timeout=5.0)
        self.database = database or None
        self.ns = namespace
        self._constraints_ready = False

    # ------------------------------------------------------------------ plumbing
    def _run(self, query: str, **params) -> list[dict]:
        records, _, _ = self.driver.execute_query(query, params, database_=self.database)
        return [r.data() for r in records]

    def _uid(self, key: str) -> str:
        return f"{self.ns}::{key}"

    def ping(self) -> None:
        self.driver.verify_connectivity()
        self.ensure_constraints()

    def ensure_constraints(self) -> None:
        if not self._constraints_ready:
            self._run("CREATE CONSTRAINT hve_node_uid IF NOT EXISTS FOR (n:Node) REQUIRE n.uid IS UNIQUE")
            self._run("CREATE INDEX hve_node_ns IF NOT EXISTS FOR (n:Node) ON (n.ns)")
            self._constraints_ready = True

    @staticmethod
    def _node(rec: dict) -> Node:
        props = dict(rec["props"])
        for k in ("uid", "ns"):
            props.pop(k, None)
        key, label = props.pop("key"), props.pop("label")
        return {"key": key, "label": label, **props}

    @staticmethod
    def _edge(rec: dict) -> Edge:
        return {"src": rec["src"], "dst": rec["dst"], "rel_type": rec["rel_type"], **dict(rec["props"])}

    # ------------------------------------------------------------------ nodes
    def upsert_node(self, key: str, label: str, props: Mapping[str, Any] | None = None) -> None:
        self.ensure_constraints()
        lbl = _ident(label)
        clean = _clean(props)
        existing = self._run("MATCH (n:Node {uid: $uid}) RETURN n.label AS label", uid=self._uid(key))
        if existing and existing[0]["label"] != lbl:
            self._run(f"MATCH (n:Node {{uid: $uid}}) REMOVE n:{_ident(existing[0]['label'])}", uid=self._uid(key))
        self._run(f"MERGE (n:Node {{uid: $uid}}) SET n:{lbl}, n.ns = $ns, n.key = $key, n.label = $label, n += $props",
                  uid=self._uid(key), ns=self.ns, key=key, label=lbl, props=clean)

    def get_node(self, key: str) -> Node | None:
        rows = self._run("MATCH (n:Node {uid: $uid}) RETURN properties(n) AS props", uid=self._uid(key))
        return self._node(rows[0]) if rows else None

    def nodes(self, label: str | None = None) -> list[Node]:
        rows = self._run("MATCH (n:Node {ns: $ns}) WHERE $label IS NULL OR n.label = $label "
                         "RETURN properties(n) AS props", ns=self.ns, label=label)
        return [self._node(r) for r in rows]

    # ------------------------------------------------------------------ edges
    def upsert_edge(self, src: str, dst: str, rel_type: str, props: Mapping[str, Any] | None = None) -> None:
        rel = _ident(rel_type)
        rows = self._run(f"MATCH (a:Node {{uid: $s}}), (b:Node {{uid: $d}}) MERGE (a)-[r:{rel}]->(b) "
                         "SET r += $props RETURN count(r) AS n",
                         s=self._uid(src), d=self._uid(dst), props=_clean(props))
        if not rows or rows[0]["n"] == 0:
            missing = src if self.get_node(src) is None else dst
            raise KeyError(f"Node {missing!r} does not exist")

    _EDGE_RETURN = "RETURN a.key AS src, b.key AS dst, type(r) AS rel_type, properties(r) AS props"

    def get_edge(self, src: str, dst: str, rel_type: str) -> Edge | None:
        rel = _ident(rel_type)
        rows = self._run(f"MATCH (a:Node {{uid: $s}})-[r:{rel}]->(b:Node {{uid: $d}}) {self._EDGE_RETURN}",
                         s=self._uid(src), d=self._uid(dst))
        return self._edge(rows[0]) if rows else None

    def edges(self, rel_type: str | None = None, src: str | None = None, dst: str | None = None) -> list[Edge]:
        rows = self._run("MATCH (a:Node {ns: $ns})-[r]->(b:Node {ns: $ns}) "
                         "WHERE ($rel IS NULL OR type(r) = $rel) AND ($src IS NULL OR a.key = $src) "
                         f"AND ($dst IS NULL OR b.key = $dst) {self._EDGE_RETURN}",
                         ns=self.ns, rel=rel_type, src=src, dst=dst)
        return [self._edge(r) for r in rows]

    def update_edge(self, src: str, dst: str, rel_type: str, props: Mapping[str, Any]) -> None:
        rel = _ident(rel_type)
        rows = self._run(f"MATCH (a:Node {{uid: $s}})-[r:{rel}]->(b:Node {{uid: $d}}) SET r += $props "
                         "RETURN count(r) AS n", s=self._uid(src), d=self._uid(dst), props=_clean(props))
        if not rows or rows[0]["n"] == 0:
            raise KeyError(f"Edge {src}-[{rel_type}]->{dst} does not exist")

    def neighbors(self, key: str, edge_types: Iterable[str] | None = None, direction: Direction = "out",
                  statuses: Iterable[str] | None = None) -> list[tuple[Edge, Node]]:
        types = list(edge_types) if edge_types is not None else None
        sts = list(statuses) if statuses is not None else None
        out: list[tuple[Edge, Node]] = []
        where = "($types IS NULL OR type(r) IN $types) AND ($sts IS NULL OR r.status IN $sts)"
        if direction in ("out", "both"):
            rows = self._run(f"MATCH (a:Node {{uid: $uid}})-[r]->(b:Node) WHERE {where} "
                             "RETURN a.key AS src, b.key AS dst, type(r) AS rel_type, properties(r) AS props, "
                             "properties(b) AS node", uid=self._uid(key), types=types, sts=sts)
            out += [(self._edge(r), self._node({"props": r["node"]})) for r in rows]
        if direction in ("in", "both"):
            rows = self._run(f"MATCH (a:Node)-[r]->(b:Node {{uid: $uid}}) WHERE {where} "
                             "RETURN a.key AS src, b.key AS dst, type(r) AS rel_type, properties(r) AS props, "
                             "properties(a) AS node", uid=self._uid(key), types=types, sts=sts)
            out += [(self._edge(r), self._node({"props": r["node"]})) for r in rows]
        return out

    # ------------------------------------------------------------------ bulk + lifecycle
    def load_bulk(self, nodes: list[tuple[str, str, dict]], edges: list[tuple[str, str, str, dict]]) -> None:
        """Fast path for projections: one UNWIND per label / relationship type."""
        self.ensure_constraints()
        by_label: dict[str, list[dict]] = {}
        for key, label, props in nodes:
            by_label.setdefault(_ident(label), []).append({"uid": self._uid(key), "key": key, "props": _clean(props)})
        for label, rows in by_label.items():
            self._run(f"UNWIND $rows AS row MERGE (n:Node {{uid: row.uid}}) "
                      f"SET n:{label}, n.ns = $ns, n.key = row.key, n.label = $label, n += row.props",
                      rows=rows, ns=self.ns, label=label)
        by_rel: dict[str, list[dict]] = {}
        for src, dst, rel, props in edges:
            by_rel.setdefault(_ident(rel), []).append({"s": self._uid(src), "d": self._uid(dst), "props": _clean(props)})
        for rel, rows in by_rel.items():
            self._run(f"UNWIND $rows AS row MATCH (a:Node {{uid: row.s}}), (b:Node {{uid: row.d}}) "
                      f"MERGE (a)-[r:{rel}]->(b) SET r += row.props", rows=rows)

    def clear(self) -> None:
        self._run("MATCH (n:Node {ns: $ns}) DETACH DELETE n", ns=self.ns)

    def close(self) -> None:
        self.driver.close()
