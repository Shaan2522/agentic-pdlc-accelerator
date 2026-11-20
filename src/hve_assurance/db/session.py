"""Database engine / session management and Alembic migration helpers."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from hve_assurance.config import REPO_ROOT, load_settings

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
DEFAULT_SQLITE = f"sqlite:///{(REPO_ROOT / '.workspace' / 'hve_assurance.db').as_posix()}"


def database_url() -> str:
    """``HVE_DATABASE_URL`` overrides ``DATABASE_URL``; without either, a local SQLite file is used."""
    load_settings()   # loads .env
    return os.environ.get("HVE_DATABASE_URL") or os.environ.get("DATABASE_URL") or DEFAULT_SQLITE


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        db_path = make_url(url).database
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite needs FK enforcement switched on per connection
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
        return engine
    return create_engine(url, pool_pre_ping=True)


def describe(engine: Engine) -> dict:
    url = engine.url
    return {"backend": url.get_backend_name(), "database": url.database, "host": url.host,
            "fallback": url.get_backend_name() == "sqlite"}


def ping(engine: Engine) -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("select 1"))
        return True
    except Exception:
        return False


def alembic_config(url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def upgrade(url: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(url), revision)


class Database:
    def __init__(self, url: str | None = None):
        self.url = url or database_url()
        self.engine = make_engine(self.url)
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self.SessionLocal()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    def migrate(self) -> None:
        upgrade(self.url)


@lru_cache(maxsize=1)
def default_database() -> Database:
    return Database()
