"""Assurance Graph storage contract (spec Feature 7).

Every backend (in-memory NetworkX, Neo4j) implements ``GraphStore`` and must pass the identical
contract suite in ``tests/graph/test_store_contract.py``.

Conventions
* Nodes are identified by a unique ``key`` and carry one ``label`` plus flat primitive properties.
* Edges are identified by ``(src, dst, rel_type)``: multiple edges between the same pair are allowed
  when their types differ. Upserting an existing edge merges properties.
* Property values must be primitives (str, int, float, bool) or lists of primitives. ``None`` values
  are dropped (Neo4j semantics). Datetimes and enums are converted to ISO strings / values.
* Upserting an edge whose endpoints do not exist raises ``KeyError``.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from enum import Enum
from typing import Any, Literal, Protocol, runtime_checkable

Direction = Literal["out", "in", "both"]
Node = dict[str, Any]   # {"key", "label", **props}
Edge = dict[str, Any]   # {"src", "dst", "rel_type", **props}


def sanitize_props(props: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in props.items():
        if k in {"key", "label", "src", "dst", "rel_type"}:
            raise ValueError(f"Reserved property name: {k}")
        v = _primitive(k, v)
        if v is not None:
            out[k] = v
    return out


def _primitive(k: str, v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, (list, tuple, set)):
        items = [_primitive(k, i) for i in v]
        if any(isinstance(i, (list, dict)) for i in items):
            raise TypeError(f"Property {k!r}: nested collections are not allowed")
        return [i for i in items if i is not None]
    raise TypeError(f"Property {k!r}: unsupported type {type(v).__name__}; flatten it first")


@runtime_checkable
class GraphStore(Protocol):
    backend: str

    def upsert_node(self, key: str, label: str, props: Mapping[str, Any] | None = None) -> None: ...
    def get_node(self, key: str) -> Node | None: ...
    def nodes(self, label: str | None = None) -> list[Node]: ...
    def upsert_edge(self, src: str, dst: str, rel_type: str, props: Mapping[str, Any] | None = None) -> None: ...
    def get_edge(self, src: str, dst: str, rel_type: str) -> Edge | None: ...
    def edges(self, rel_type: str | None = None, src: str | None = None, dst: str | None = None) -> list[Edge]: ...
    def update_edge(self, src: str, dst: str, rel_type: str, props: Mapping[str, Any]) -> None: ...
    def neighbors(self, key: str, edge_types: Iterable[str] | None = None, direction: Direction = "out",
                  statuses: Iterable[str] | None = None) -> list[tuple[Edge, Node]]: ...
    def clear(self) -> None: ...
    def close(self) -> None: ...


def edge_matches(edge: Edge, edge_types: set[str] | None, statuses: set[str] | None) -> bool:
    if edge_types is not None and edge["rel_type"] not in edge_types:
        return False
    if statuses is not None and edge.get("status") not in statuses:
        return False
    return True


def within_hops(store: GraphStore, start: str, max_hops: int, edge_types: Iterable[str] | None = None,
                statuses: Iterable[str] | None = None, direction: Direction = "both",
                include: Callable[[Node], bool] | None = None,
                expand: Callable[[Node], bool] | None = None) -> dict[str, dict[str, Any]]:
    """Breadth-first traversal shared by all backends.

    Returns ``{node_key: {"hops": n, "node": Node, "path": [Edge, ...]}}`` for every node reachable
    within ``max_hops`` (excluding ``start``), using the first shortest path found.

    ``include(node)`` False -> the node is neither returned nor traversed through.
    ``expand(node)``  False -> the node is returned but the traversal does not continue through it
    (use for hub nodes such as a source document that every requirement links to).
    """
    if max_hops < 1:
        return {}
    found: dict[str, dict[str, Any]] = {}
    queue: deque[tuple[str, int, list[Edge]]] = deque([(start, 0, [])])
    visited = {start}
    et = list(edge_types) if edge_types is not None else None
    st = list(statuses) if statuses is not None else None
    while queue:
        key, hops, path = queue.popleft()
        if hops >= max_hops:
            continue
        for edge, node in store.neighbors(key, et, direction, st):
            nk = node["key"]
            if nk in visited or (include is not None and not include(node)):
                continue
            visited.add(nk)
            new_path = path + [edge]
            found[nk] = {"hops": hops + 1, "node": node, "path": new_path}
            if expand is None or expand(node):
                queue.append((nk, hops + 1, new_path))
    return found


def get_store(backend: str | None = None, **kwargs: Any) -> GraphStore:
    from hve_assurance.config import load_settings

    settings = load_settings()
    backend = (backend or settings.graph_backend).lower()
    if backend == "memory":
        from hve_assurance.graph.memory_store import MemoryGraphStore

        return MemoryGraphStore(**kwargs)
    if backend == "neo4j":
        from hve_assurance.graph.neo4j_store import Neo4jGraphStore

        store = Neo4jGraphStore(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password,
                                namespace=kwargs.get("namespace", "cli-demo"))
        try:
            store.ping()
        except Exception as exc:
            store.close()
            raise ValueError(f"Neo4j is not reachable at {settings.neo4j_uri}: {exc}. "
                             "Start it with `docker compose up -d neo4j`.") from exc
        return store
    raise ValueError(f"Unknown graph backend {backend!r}")
