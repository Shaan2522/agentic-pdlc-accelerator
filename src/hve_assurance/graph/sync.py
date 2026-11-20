"""Keeps the external graph store (Neo4j) in step with the system of record.

PostgreSQL stays authoritative. After every write the project's projection is rebuilt in memory
and pushed to Neo4j in bulk (namespace = project ID). If Neo4j is unavailable the write still
succeeds; the failure is logged and reported by /api/health, and graph reads fall back to the
in-memory projection.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.orm import Session

from hve_assurance.config import Settings, load_settings
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.models import utcnow

log = logging.getLogger("hve_assurance.graph")


class GraphSync:
    def __init__(self, settings: Settings | None = None, backend: str | None = None):
        self.settings = settings or load_settings()
        self.backend = (backend or self.settings.graph_backend).lower()
        self.last_error: str | None = None
        self.last_sync: dict[str, datetime] = {}
        self._stores: dict = {}

    @property
    def enabled(self) -> bool:
        return self.backend == "neo4j"

    def _store(self, project_id: str):
        if project_id not in self._stores:
            from hve_assurance.graph.neo4j_store import Neo4jGraphStore

            s = self.settings
            self._stores[project_id] = Neo4jGraphStore(s.neo4j_uri, s.neo4j_user, s.neo4j_password, namespace=project_id)
        return self._stores[project_id]

    def sync(self, session: Session, project_id: str) -> bool:
        if not self.enabled:
            return False
        from hve_assurance.db.repository import project_graph

        mem = project_graph(session, project_id, MemoryGraphStore())
        nodes = [(n["key"], n["label"], {k: v for k, v in n.items() if k not in ("key", "label")}) for n in mem.nodes()]
        edges = [(e["src"], e["dst"], e["rel_type"], {k: v for k, v in e.items() if k not in ("src", "dst", "rel_type")})
                 for e in mem.edges()]
        try:
            store = self._store(project_id)
            store.clear()
            store.load_bulk(nodes, edges)
        except Exception as exc:          # Neo4j is a projection: never fail the write because of it
            self.last_error = f"{type(exc).__name__}: {exc}"
            log.warning("Neo4j sync failed for %s: %s", project_id, self.last_error)
            return False
        self.last_error = None
        self.last_sync[project_id] = utcnow()
        return True

    def reader(self, project_id: str):
        """Neo4j store for graph reads when it is enabled and has been synced; otherwise None."""
        if not self.enabled or project_id not in self.last_sync or self.last_error:
            return None
        return self._store(project_id)

    def ping(self) -> bool:
        if not self.enabled:
            return True
        try:
            self._store("health").ping()
            return True
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            return False

    def close(self) -> None:
        for s in self._stores.values():
            s.close()
        self._stores.clear()
