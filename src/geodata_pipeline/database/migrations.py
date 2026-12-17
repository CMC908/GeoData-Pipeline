"""Minimal, ordered SQL migrations recorded in ``geodata.schema_migrations``.

Each migration is a SQL file applied once, in a transaction; its SHA-256 is
stored so that a later edit of an applied migration is detected.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from sqlalchemy import Engine, text

from geodata_pipeline.utils.config_loader import PROJECT_ROOT

log = logging.getLogger("geodata.database")
SQL_DIR = PROJECT_ROOT / "sql"
MIGRATIONS: list[tuple[int, str, Path]] = [
    (1, "schema", SQL_DIR / "schema.sql"),
    (2, "indexes", SQL_DIR / "indexes.sql"),
    (3, "views", SQL_DIR / "migrations" / "003_views.sql"),
]


class MigrationError(RuntimeError):
    pass


def _checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def applied_migrations(engine: Engine) -> dict[int, str]:
    with engine.begin() as c:
        c.execute(text("CREATE SCHEMA IF NOT EXISTS geodata"))
        c.execute(text("CREATE TABLE IF NOT EXISTS geodata.schema_migrations (version integer PRIMARY KEY, "
                       "name text NOT NULL, checksum char(64) NOT NULL, "
                       "applied_at timestamptz NOT NULL DEFAULT now())"))
        rows = c.execute(text("SELECT version, checksum FROM geodata.schema_migrations")).all()
    return {int(v): str(cs) for v, cs in rows}


def migrate(engine: Engine, strict: bool = True) -> list[int]:
    """Apply pending migrations. Returns the versions applied in this call."""
    done = applied_migrations(engine)
    applied: list[int] = []
    for version, name, path in MIGRATIONS:
        cs = _checksum(path)
        if version in done:
            if done[version] != cs and strict:
                raise MigrationError(f"Migration {version} ({path.name}) changed after it was applied")
            continue
        sql = path.read_text(encoding="utf-8")
        with engine.begin() as c:
            c.exec_driver_sql(sql)
            c.execute(text("INSERT INTO geodata.schema_migrations (version, name, checksum) VALUES (:v, :n, :c)"),
                      {"v": version, "n": name, "c": cs})
        log.info("Applied migration %03d_%s", version, name)
        applied.append(version)
    return applied


def drop_schema(engine: Engine) -> None:
    """Remove all GeoData Pipeline objects (used by tests and --reset)."""
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS geodata CASCADE"))
