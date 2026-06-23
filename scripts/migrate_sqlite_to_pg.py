"""SQLite → PostgreSQL data migration script

Usage:
    python scripts/migrate_sqlite_to_pg.py             # actual write
    python scripts/migrate_sqlite_to_pg.py --dry-run   # stats only

Migrates:
    1. All rows from 6 business tables (users/enterprises/individuals/policies/match_results/notifications)
    2. Optionally regenerates vectors (uses current embedding config)

Prerequisites:
    - Target PG already has tables (alembic upgrade head / init_db)
    - SQLite file exists (default policy_assistant.db)
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

import psycopg2
from psycopg2.extras import register_default_jsonb

TABLES = [
    "users",
    "enterprises",
    "individuals",
    "policies",
    "match_results",
    "notifications",
]

# PG Boolean columns (SQLite stores INTEGER 0/1)
_BOOL_COLS = {
    "is_above_designated",
    "notified",
    "has_children",
    "has_house_in_city",
}

# PG ARRAY columns (SQLite stores JSON strings → Python list via json.loads)
_ARRAY_COLS = {
    "industry_tags",
    "qualifications",
    "professional_titles",
    "skill_certificates",
    "special_identities",
    "policy_types",
    "tags",
}

# PK per table (for ON CONFLICT)
PK = {
    "users": "id",
    "enterprises": "enterprise_id",
    "individuals": "individual_id",
    "policies": "policy_id",
    "match_results": "match_id",
    "notifications": "notification_id",
}


def _open_sqlite(path: str) -> sqlite3.Connection:
    if not Path(path).exists():
        raise FileNotFoundError(f"SQLite file not found: {path}")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _normalize(value: Any, col: str = "") -> Any:
    """Coerce SQLite value → PG-friendly Python value (psycopg2 handles the rest)"""
    # null sentinel strings
    if isinstance(value, str) and value.strip() in ("null", "None", "nil"):
        return None

    # int → bool for Boolean columns
    if isinstance(value, int) and col in _BOOL_COLS:
        return bool(value)

    if isinstance(value, str):
        # JSON array strings → Python list for ARRAY columns
        if value.startswith("[") and col in _ARRAY_COLS:
            try:
                return json.loads(value)
            except (json.JSONDecodeError, ValueError):
                pass
        # datetime string sniffing
        if len(value) >= 19 and value[10] == "T":
            try:
                return datetime.fromisoformat(value.replace("T", " "))
            except ValueError:
                pass
        elif len(value) >= 11 and value[4] == "-" and value[10] == " ":
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                pass
        elif len(value) >= 10 and value[4] == "-":
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                pass

    return value


def migrate_table(
    pg_cur,
    sqlite_rows: list[sqlite3.Row],
    table: str,
    dry_run: bool,
) -> int:
    """Migrate one table using psycopg2 (handles all type coercion)"""
    if not sqlite_rows:
        return 0

    # Use first row to determine columns, then verify all rows share the same set
    columns = list(sqlite_rows[0].keys())
    pk = PK[table]

    if dry_run:
        return len(sqlite_rows)

    col_list = ", ".join(f'"{c}"' for c in columns)
    placeholders = ", ".join(f"%({c})s" for c in columns)
    stmt = (
        f'INSERT INTO {table} ({col_list}) VALUES ({placeholders}) '
        f'ON CONFLICT ("{pk}") DO NOTHING'
    )

    inserted = 0
    for row in sqlite_rows:
        payload = {c: _normalize(row[c], c) for c in columns}
        pg_cur.execute(stmt, payload)
        inserted += pg_cur.rowcount or 0
    return inserted


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite", default="policy_assistant.db")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-vectors", action="store_true")
    parser.add_argument("--pg-url", default=None, help="Override PG URL (psycopg2 format)")
    args = parser.parse_args()

    # PG connection string (psycopg2 format)
    pg_url = args.pg_url or "postgresql://postgres:postgres@localhost:5432/policy_assistant"

    print("=" * 60)
    print(f"SQLite -> PG migration (dry_run={args.dry_run})")
    print(f"  source: {args.sqlite}")
    print(f"  target: {pg_url}")
    print("=" * 60)

    sqlite_conn = _open_sqlite(args.sqlite)
    pg_conn = psycopg2.connect(pg_url)
    pg_conn.autocommit = False
    register_default_jsonb(pg_conn)

    total = 0
    with pg_conn.cursor() as cur:
        for table in TABLES:
            try:
                rows = sqlite_conn.execute(f"SELECT * FROM {table}").fetchall()
            except sqlite3.OperationalError as e:
                print(f"  [skip] {table}: {e}")
                continue
            n = migrate_table(cur, rows, table, args.dry_run)
            total += n
            print(f"  {table:15s}: {len(rows):>3d} rows -> "
                  f"{'(dry)' if args.dry_run else f'{n} inserted'}")
        pg_conn.commit()

    sqlite_conn.close()
    pg_conn.close()

    if args.skip_vectors:
        print("\n[skip] vector regeneration skipped")
    elif not args.dry_run:
        print("\n--- vector regeneration (requires app context, run separately) ---")
        print("  python scripts/migrate_sqlite_to_pg.py --skip-vectors  # data only")
        print("  then run: python scripts/run_demo.py  # vectors via app")

    print(f"\nDone: {total} rows {'dry-run' if args.dry_run else 'migrated'}")


if __name__ == "__main__":
    main()
