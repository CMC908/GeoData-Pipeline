"""Create the PostGIS database (if missing) and apply schema migrations.

    python scripts/initialize_database.py            # create DB + migrate
    python scripts/initialize_database.py --status   # show connection and migration status
    python scripts/initialize_database.py --reset    # DROP the geodata schema and recreate (asks first)

Connection settings come from environment variables or .env (GEODATA_DATABASE_URL
or PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE). Passwords are never printed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sqlalchemy import text  # noqa: E402

from geodata_pipeline.database.connection import (  # noqa: E402
    check_connection,
    create_database_if_missing,
    database_url,
    get_engine,
    safe_url,
)
from geodata_pipeline.database.migrations import MIGRATIONS, applied_migrations, drop_schema, migrate  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--status", action="store_true")
    p.add_argument("--reset", action="store_true")
    p.add_argument("--yes", action="store_true", help="do not ask before --reset")
    a = p.parse_args(argv)
    print(f"Database: {safe_url(database_url())}")
    if not a.status:
        try:
            if create_database_if_missing():
                print("Created database.")
        except Exception as exc:  # noqa: BLE001
            print(f"Could not create the database (it may already exist or you lack CREATEDB): "
                  f"{str(exc).splitlines()[0]}")
    eng = get_engine(statement_timeout_ms=0)
    st = check_connection(eng)
    if not st["ok"]:
        print(f"NOT CONNECTED: {st['error']}\nSee docs/troubleshooting.md.")
        return 2
    print(f"PostgreSQL: {st['postgres'].split(',')[0]}")
    if a.status:
        print(f"PostGIS: {st.get('postgis') or 'not enabled'}")
        done = applied_migrations(eng)
        for v, name, _ in MIGRATIONS:
            print(f"  migration {v:03d} {name:12s} {'applied' if v in done else 'PENDING'}")
        return 0
    if a.reset:
        if not a.yes and input("Drop schema 'geodata' and ALL its data? Type 'yes': ").strip() != "yes":
            print("Cancelled.")
            return 1
        drop_schema(eng)
        print("Schema dropped.")
    try:
        applied = migrate(eng)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).splitlines()[0]
        if "postgis" in msg.lower() and ("not available" in msg.lower() or "could not open" in msg.lower()):
            print("PostGIS is not installed on the server. Install it (see docs/installation_*.md) and retry.")
        else:
            print(f"Migration failed: {msg}")
        return 3
    print(f"Applied migrations: {applied or 'none (up to date)'}")
    with eng.connect() as c:
        print("PostGIS:", c.execute(text("SELECT postgis_lib_version()")).scalar())
        n = c.execute(text("SELECT count(*) FROM information_schema.tables WHERE table_schema='geodata'")).scalar()
        print(f"Tables in schema geodata: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
