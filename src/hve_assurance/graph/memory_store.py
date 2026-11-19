"""In-memory Assurance Graph backed by a NetworkX MultiDiGraph, with JSON persistence."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import networkx as nx

from hve_assurance.graph.store import Direction, Edge, Node, edge_matches, sanitize_props


class MemoryGraphStore:
    backend = "memory"

    def __init__(self, path: Path | str | None = None):
        self.g = nx.MultiDiGraph()
        self.path = Path(path) if path else None
        if self.path and self.path.exists():
            self.load(self.path)

    # ------------------------------------------------------------------ nodes
    def upsert_node(self, key: str, label: str, props: Mapping[str, Any] | None = None) -> None:
        clean = sanitize_props(props or {})
        if key in self.g:
            data = self.g.nodes[key]
            data["label"] = label
            data["props"].update(clean)
        else:
            self.g.add_node(key, label=label, props=clean)

    def get_node(self, key: str) -> Node | None:
        if key not in self.g:
            return None
        return self._node(key)

    def _node(self, key: str) -> Node:
        d = self.g.nodes[key]
        return {"key": key, "label": d["label"], **d["props"]}

    def nodes(self, label: str | None = None) -> list[Node]:
        return [self._node(k) for k, d in self.g.nodes(data=True) if label is None or d["label"] == label]

    # ------------------------------------------------------------------ edges
    def upsert_edge(self, src: str, dst: str, rel_type: str, props: Mapping[str, Any] | None = None) -> None:
        for k in (src, dst):
            if k not in self.g:
                raise KeyError(f"Node {k!r} does not exist")
        clean = sanitize_props(props or {})
        if self.g.has_edge(src, dst, key=rel_type):
            self.g.edges[src, dst, rel_type]["props"].update(clean)
        else:
            self.g.add_edge(src, dst, key=rel_type, props=clean)

    def _edge(self, src: str, dst: str, rel_type: str) -> Edge:
        return {"src": src, "dst": dst, "rel_type": rel_type, **self.g.edges[src, dst, rel_type]["props"]}

    def get_edge(self, src: str, dst: str, rel_type: str) -> Edge | None:
        if not self.g.has_edge(src, dst, key=rel_type):
            return None
        return self._edge(src, dst, rel_type)

    def edges(self, rel_type: str | None = None, src: str | None = None, dst: str | None = None) -> list[Edge]:
        out = []
        for s, d, k in self.g.edges(keys=True):
            if (rel_type is None or k == rel_type) and (src is None or s == src) and (dst is None or d == dst):
                out.append(self._edge(s, d, k))
        return out

    def update_edge(self, src: str, dst: str, rel_type: str, props: Mapping[str, Any]) -> None:
        if not self.g.has_edge(src, dst, key=rel_type):
            raise KeyError(f"Edge {src}-[{rel_type}]->{dst} does not exist")
        self.g.edges[src, dst, rel_type]["props"].update(sanitize_props(props))

    def neighbors(self, key: str, edge_types: Iterable[str] | None = None, direction: Direction = "out",
                  statuses: Iterable[str] | None = None) -> list[tuple[Edge, Node]]:
        if key not in self.g:
            return []
        et = set(edge_types) if edge_types is not None else None
        st = set(statuses) if statuses is not None else None
        out: list[tuple[Edge, Node]] = []
        if direction in ("out", "both"):
            for _, d, k in self.g.out_edges(key, keys=True):
                e = self._edge(key, d, k)
                if edge_matches(e, et, st):
                    out.append((e, self._node(d)))
        if direction in ("in", "both"):
            for s, _, k in self.g.in_edges(key, keys=True):
                e = self._edge(s, key, k)
                if edge_matches(e, et, st):
                    out.append((e, self._node(s)))
        return out

    # ------------------------------------------------------------------ lifecycle
    def clear(self) -> None:
        self.g.clear()

    def close(self) -> None:
        if self.path:
            self.save(self.path)

    def save(self, path: Path | str) -> None:
        data = {
            "nodes": [{"key": k, "label": d["label"], "props": d["props"]} for k, d in self.g.nodes(data=True)],
            "edges": [{"src": s, "dst": t, "rel_type": k, "props": d["props"]}
                      for s, t, k, d in self.g.edges(keys=True, data=True)],
        }
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    def load(self, path: Path | str) -> None:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.g.clear()
        for n in data["nodes"]:
            self.g.add_node(n["key"], label=n["label"], props=n["props"])
        for e in data["edges"]:
            self.g.add_edge(e["src"], e["dst"], key=e["rel_type"], props=e["props"])
