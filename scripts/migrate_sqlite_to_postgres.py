"""One-time, transactional SQLite-to-PostgreSQL data migration.

Usage:
  DATABASE_URL=postgresql://... python scripts/migrate_sqlite_to_postgres.py --source ./harborlight.db

The destination must be empty. The script never deletes or modifies the SQLite source.
Use a dedicated database backup and test this migration against a copy first.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database import TABLES, connect, init, IS_POSTGRES

def migrate(source: Path) -> dict[str, int]:
    if not IS_POSTGRES:
        raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection string before running migration.")
    source = source.expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError("Source must be an existing SQLite database file.")

    init()
    counts: dict[str, int] = {}
    with sqlite3.connect(source) as src:
        src.row_factory = sqlite3.Row
        integrity = src.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"Source SQLite integrity check failed: {integrity}")
        source_tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = set(TABLES[:10]) - source_tables
        if missing:
            raise RuntimeError("Source schema missing required tables: " + ", ".join(sorted(missing)))

        with connect() as dst:
            for table in TABLES:
                existing = dst.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
                if existing:
                    raise RuntimeError(f"Destination table {table} is not empty; refusing to merge or overwrite data.")
            for table in TABLES:
                if table not in source_tables:
                    counts[table] = 0
                    continue
                rows = src.execute(f"SELECT * FROM {table}").fetchall()
                columns = [column[1] for column in src.execute(f"PRAGMA table_info({table})")]
                if rows:
                    placeholders = ", ".join(["%s"] * len(columns))
                    column_sql = ", ".join(columns)
                    sql = f"INSERT INTO {table} ({column_sql}) VALUES ({placeholders})"
                    dst.executemany(sql, [tuple(row[column] for column in columns) for row in rows])
                counts[table] = len(rows)
            for table in ("requests", "inventory", "movements", "people", "shifts", "donors", "messages", "users", "audit_log", "resource_reservations", "deliveries", "request_events"):
                dst.raw.execute(
                    f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                    f"COALESCE((SELECT MAX(id) FROM {table}), 1), "
                    f"EXISTS(SELECT 1 FROM {table}))"
                )
    return counts

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=os.getenv("DATABASE_PATH", "./harborlight.db"))
    args = parser.parse_args()
    try:
        counts = migrate(Path(args.source))
    except Exception as exc:
        parser.exit(2, f"Migration failed: {exc}\n")
    for table, count in counts.items():
        print(f"{table}: {count} rows copied")
    print("Migration complete. SQLite source was left unchanged.")

if __name__ == "__main__":
    main()
