"""Database connection from environment variables (never hard-coded credentials).

Resolution order:
1. ``GEODATA_DATABASE_URL`` (e.g. ``postgresql+psycopg://user:pass@host:5432/geodata``)
2. libpq-style variables ``PGHOST``, ``PGPORT``, ``PGUSER``, ``PGPASSWORD``, ``PGDATABASE``
   (defaults: localhost, 5432, current OS user, no password, ``geodata``).

A ``.env`` file in the project root is read if present (see ``.env.example``).
"""

from __future__ import annotations

import getpass
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, Connection, make_url

from geodata_pipeline.utils.config_loader import PROJECT_ROOT

log = logging.getLogger("geodata.database")
SCHEMA = "geodata"


def _load_dotenv() -> None:
    env = PROJECT_ROOT / ".env"
    if env.exists():
        try:
            from dotenv import load_dotenv

            load_dotenv(env, override=False)
        except ImportError:  # pragma: no cover
            pass


def database_url(database: str | None = None) -> URL:
    _load_dotenv()
    raw = os.environ.get("GEODATA_DATABASE_URL")
    if raw:
        url = make_url(raw)
        if url.drivername in ("postgresql", "postgres"):
            url = url.set(drivername="postgresql+psycopg")
    else:
        url = URL.create("postgresql+psycopg", username=os.environ.get("PGUSER") or getpass.getuser(),
                         password=os.environ.get("PGPASSWORD") or None, host=os.environ.get("PGHOST", "localhost"),
                         port=int(os.environ.get("PGPORT", "5432")),
                         database=os.environ.get("PGDATABASE", "geodata"))
    if database:
        url = url.set(database=database)
    return url


def safe_url(url: URL | None = None) -> str:
    """URL for display: password hidden."""
    return (url or database_url()).render_as_string(hide_password=True)


def get_engine(database: str | None = None, statement_timeout_ms: int = 30000, echo: bool = False) -> Engine:
    url = database_url(database)
    return create_engine(url, echo=echo, pool_pre_ping=True, future=True, connect_args={
        "options": f"-c search_path={SCHEMA},public -c statement_timeout={int(statement_timeout_ms)}",
        "connect_timeout": 10, "application_name": "geodata_pipeline"})


def check_connection(engine: Engine | None = None) -> dict[str, Any]:
    """Connectivity and PostGIS status. Never raises; returns ``ok: False`` with the error instead."""
    engine = engine or get_engine()
    try:
        with engine.connect() as c:
            pg = c.execute(text("SELECT version()")).scalar()
            has_postgis = c.execute(text("SELECT count(*) FROM pg_extension WHERE extname='postgis'")).scalar()
            postgis = c.execute(text("SELECT postgis_full_version()")).scalar() if has_postgis else None
            return {"ok": True, "url": safe_url(engine.url), "postgres": pg, "postgis": postgis}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "url": safe_url(engine.url), "error": f"{type(exc).__name__}: {str(exc).splitlines()[0]}"}


@contextmanager
def readonly(engine: Engine, timeout_ms: int = 10000) -> Iterator[Connection]:
    """Connection inside a READ ONLY transaction with a statement timeout; always rolled back."""
    with engine.connect() as c:
        trans = c.begin()
        try:
            c.execute(text("SET TRANSACTION READ ONLY"))
            c.execute(text(f"SET LOCAL statement_timeout = {int(timeout_ms)}"))
            yield c
        finally:
            trans.rollback()


def create_database_if_missing(name: str | None = None) -> bool:
    """Create the target database (connecting to ``postgres``). Returns True if created."""
    url = database_url()
    name = name or url.database
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        exists = c.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}).scalar()
        if not exists:
            c.execute(text(f'CREATE DATABASE "{name}"'))
            log.info("Created database %s", name)
    admin.dispose()
    return not exists
