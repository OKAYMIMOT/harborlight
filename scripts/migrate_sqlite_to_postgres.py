"""Safely copy a Harborlight SQLite database into an empty PostgreSQL database.

The source SQLite database is opened read-only and is never modified. All target
inserts occur in one PostgreSQL transaction; any error rolls the entire import
back. The tool refuses non-empty target tables to prevent accidental overwrite.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

TABLES = (
    "organizations",
    "users",
    "requests",
    "inventory",
    "people",
    "donors",
    "providers",
    "messages",
    "donations",
    "movements",
    "shifts",
    "volunteer_shift_assignments",
    "referrals",
    "provider_followup_tasks",
    "provider_communication_logs",
    "sessions",
    "password_reset_tokens",
    "request_assessments",
    "fulfillment_allocations",
    "fulfillment_events",
    "communication_consents",
    "message_delivery_attempts",
    "audit_log",
)
OPTIONAL_TABLES = {
    "donations","providers","volunteer_shift_assignments","referrals",
    "provider_followup_tasks","provider_communication_logs",
    "password_reset_tokens","request_assessments","fulfillment_allocations",
    "fulfillment_events","communication_consents","message_delivery_attempts"
}
BATCH_SIZE = 500


def _ensure_target_schema(database_url: str) -> None:
    os.environ["DATABASE_URL"] = database_url
    os.environ["AUTH_DISABLED"] = "true"
    os.environ["SEED_DEMO_DATA"] = "false"
    # This is an explicit one-shot migration process, never the application runtime.
    os.environ["APP_ENV"] = "development"
    repo_root = str(Path(__file__).resolve().parents[1])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    import main

    if main.DATABASE_URL != database_url:
        raise RuntimeError("The imported application is configured for a different DATABASE_URL.")
    # Re-run schema initialization for each migration invocation. A recovery test
    # or operator may have cleared a disposable target after the first import.
    main.init()


def _set_target_rls(target, enabled: bool) -> None:
    """Temporarily disable RLS inside the migration transaction for complete preflight/import."""
    for table in TABLES[1:]:
        target.execute(sql.SQL("ALTER TABLE {} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(table)))
        target.execute(sql.SQL("ALTER TABLE {} " + ("ENABLE" if enabled else "DISABLE") + " ROW LEVEL SECURITY").format(sql.Identifier(table)))
        if enabled:
            target.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table)))


def _source_metadata(source: sqlite3.Connection) -> tuple[dict[str, list[str]], dict[str, int]]:
    integrity = source.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise ValueError(f"SQLite integrity_check failed: {integrity}")
    foreign_key_errors = source.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_errors:
        raise ValueError(f"SQLite foreign_key_check found {len(foreign_key_errors)} violation(s).")

    columns: dict[str, list[str]] = {}
    counts: dict[str, int] = {}
    existing = {
        row[0]
        for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    missing = sorted(set(TABLES) - existing - OPTIONAL_TABLES)
    if missing:
        raise ValueError("SQLite source is missing required application tables: " + ", ".join(missing))
    for table in TABLES:
        if table not in existing and table in OPTIONAL_TABLES:
            # Older application databases legitimately lack this optional table.
            columns[table] = []
            counts[table] = 0
            continue
        info = source.execute(f'PRAGMA table_info("{table}")').fetchall()
        columns[table] = [row[1] for row in info]
        counts[table] = source.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    return columns, counts


def validate_encrypted_source_backup(backup_path: str | Path, source_path: str | Path, key: bytes) -> None:
    """Decrypt and compare schema, counts, and every row against the read-only source."""
    from scripts.restore_db import read_backup, validate_database

    with tempfile.TemporaryDirectory(prefix="harborlight-migration-backup-check-") as directory:
        restored = Path(directory) / "verified-source.sqlite"
        restored.write_bytes(read_backup(Path(backup_path), key))
        validate_database(restored)
        source_uri = Path(source_path).expanduser().resolve(strict=True).as_uri() + "?mode=ro"
        with sqlite3.connect(source_uri, uri=True) as source, sqlite3.connect(restored) as backup:
            source_columns, source_counts = _source_metadata(source)
            backup_columns, backup_counts = _source_metadata(backup)
            if source_columns != backup_columns or source_counts != backup_counts:
                raise ValueError("Encrypted backup schema or row counts do not match the migration source.")
            for table in TABLES:
                if not source_columns[table]:
                    continue
                source_rows = source.execute('SELECT * FROM "' + table + '" ORDER BY rowid')
                backup_rows = backup.execute('SELECT * FROM "' + table + '" ORDER BY rowid')
                source_digest = hashlib.sha256()
                backup_digest = hashlib.sha256()
                for row in source_rows:
                    source_digest.update(repr(tuple(row)).encode("utf-8") + bytes([10]))
                for row in backup_rows:
                    backup_digest.update(repr(tuple(row)).encode("utf-8") + bytes([10]))
                if source_digest.digest() != backup_digest.digest():
                    raise ValueError("Encrypted backup content differs from migration source in table " + table)


def migrate_sqlite_to_postgres(
    source_path: str | Path,
    database_url: str,
    *,
    dry_run: bool = False,
    manifest_path: str | Path | None = None,
) -> dict:
    source_path = Path(source_path).expanduser().resolve()
    if not source_path.is_file():
        raise FileNotFoundError(f"SQLite source database not found: {source_path}")
    if not database_url:
        raise ValueError("A PostgreSQL DATABASE_URL is required.")

    _ensure_target_schema(database_url)
    source_uri = source_path.as_uri() + "?mode=ro"
    with sqlite3.connect(source_uri, uri=True) as source:
        source.execute("BEGIN")
        source_columns, source_counts = _source_metadata(source)

        with psycopg.connect(database_url, row_factory=dict_row) as target:
            _set_target_rls(target, False)
            target_columns: dict[str, list[str]] = {}
            for table in TABLES:
                result = target.execute(
                    """SELECT column_name FROM information_schema.columns
                       WHERE table_schema=current_schema() AND table_name=%s
                       ORDER BY ordinal_position""",
                    (table,),
                ).fetchall()
                target_columns[table] = [row["column_name"] for row in result]
                if table in OPTIONAL_TABLES and not source_columns[table]:
                    pass
                elif target_columns[table] != source_columns[table]:
                    raise ValueError(
                        f"Schema mismatch for {table}: SQLite={source_columns[table]}, "
                        f"PostgreSQL={target_columns[table]}"
                    )
                count = target.execute(
                    sql.SQL("SELECT COUNT(*) AS n FROM {}").format(sql.Identifier(table))
                ).fetchone()["n"]
                if count:
                    if table == "organizations" and count == 1:
                        default_org = target.execute("SELECT COUNT(*) AS n FROM organizations WHERE slug='harborlight-default'").fetchone()["n"]
                        if default_org == 1:
                            continue
                    raise ValueError(
                        f"Target table {table} is not empty ({count} row(s)); migration refused."
                    )

            if dry_run:
                _set_target_rls(target, True)
                return {
                    "status": "dry_run",
                    "source": str(source_path),
                    "tables": source_counts,
                    "total_rows": sum(source_counts.values()),
                }

            if not dry_run:
                target.execute("DELETE FROM organizations WHERE slug='harborlight-default'")
            default_org_row = source.execute("SELECT id FROM organizations WHERE slug='harborlight-default'").fetchone()
            default_org_id = default_org_row[0] if default_org_row else None
            for table in TABLES:
                columns = source_columns[table]
                if not columns:
                    continue
                org_index = columns.index("org_id") if "org_id" in columns else None
                insert = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(map(sql.Identifier, columns)),
                    sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                )
                cursor = source.execute(f'SELECT * FROM "{table}"')
                while rows := cursor.fetchmany(BATCH_SIZE):
                    if org_index is not None and default_org_id is not None:
                        rows = [tuple(default_org_id if value is None and index == org_index else value for index, value in enumerate(row)) for row in rows]
                    target.cursor().executemany(insert, rows)

            target.execute("SET CONSTRAINTS ALL IMMEDIATE")
            verified_counts: dict[str, int] = {}
            for table in TABLES:
                count = target.execute(
                    sql.SQL("SELECT COUNT(*) AS n FROM {}").format(sql.Identifier(table))
                ).fetchone()["n"]
                verified_counts[table] = count
                if count != source_counts[table]:
                    raise RuntimeError(
                        f"Row-count verification failed for {table}: "
                        f"source={source_counts[table]}, target={count}"
                    )

            for table in TABLES:
                if "id" not in source_columns[table]:
                    continue
                target.execute(
                    sql.SQL(
                        """SELECT setval(pg_get_serial_sequence(%s, 'id'),
                           GREATEST(COALESCE(MAX(id), 1), 1), MAX(id) IS NOT NULL)
                           FROM {}"""
                    ).format(sql.Identifier(table)),
                    (table,),
                )
            _set_target_rls(target, True)

        source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
        manifest = {
            "format": "harborlight-sqlite-postgresql-migration",
            "version": 1,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "source_path": str(source_path),
            "source_sha256": source_hash,
            "tables": verified_counts,
            "total_rows": sum(verified_counts.values()),
            "source_preserved": True,
            "target": "PostgreSQL",
        }
        if manifest_path:
            destination = Path(manifest_path).expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_suffix(destination.suffix + ".tmp")
            temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            temporary.replace(destination)
        return manifest


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Migrate Harborlight SQLite data into PostgreSQL.")
    parser.add_argument("--source", required=True, help="Path to the existing Harborlight SQLite database")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""), help="Empty PostgreSQL target URL")
    parser.add_argument("--dry-run", action="store_true", help="Validate schemas and counts without copying rows")
    parser.add_argument("--confirm", action="store_true", help="Confirm the one-way copy into an empty PostgreSQL target")
    parser.add_argument("--backup-file", help="Existing encrypted SQLite backup created before migration")
    parser.add_argument("--manifest", default="migration-manifest.json", help="Output verification manifest path")
    args = parser.parse_args()

    if not args.dry_run:
        if not args.confirm:
            parser.error("A real migration requires --confirm.")
        if not args.backup_file or not Path(args.backup_file).is_file() or Path(args.backup_file).stat().st_size == 0:
            parser.error("A non-empty encrypted --backup-file is required before migration.")
        backup_key = os.environ.get("BACKUP_ENCRYPTION_KEY", "").strip().encode("ascii", "ignore")
        if not backup_key:
            parser.error("BACKUP_ENCRYPTION_KEY is required to verify the encrypted source backup.")
        try:
            validate_encrypted_source_backup(args.backup_file, args.source, backup_key)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
            parser.error("Pre-migration backup verification failed: " + str(exc))
    result = migrate_sqlite_to_postgres(
        args.source,
        args.database_url,
        dry_run=args.dry_run,
        manifest_path=None if args.dry_run else args.manifest,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
