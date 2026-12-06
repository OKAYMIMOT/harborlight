"""Create an encrypted, consistent PostgreSQL backup of Harborlight.

Environment:
  BACKUP_DATABASE_URL       PostgreSQL backup-role connection string (preferred)
  DATABASE_URL              Application PostgreSQL connection string (fallback)
  BACKUP_ENCRYPTION_KEY     Fernet key; keep it separate from backup files

Usage:
  python scripts/pg_backup.py --output backups/harborlight-pg-2026-12-04.enc
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet
import psycopg
from psycopg.rows import dict_row


def get_fernet_key() -> bytes:
    key = os.environ.get("BACKUP_ENCRYPTION_KEY", "").strip()
    if not key:
        raise ValueError("BACKUP_ENCRYPTION_KEY must be set.")
    Fernet(key.encode("utf-8"))
    return key.encode("utf-8")



def validate_backup_role(database_url: str) -> None:
    """Fail closed unless this connection is the dedicated all-tenant, read-only backup role."""
    with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=10) as db:
        role = db.execute(
            """
            SELECT current_user AS role_name, r.rolcanlogin, r.rolsuper, r.rolbypassrls, r.rolcreatedb,
                   r.rolcreaterole, r.rolreplication, r.rolinherit,
                   pg_get_userbyid(d.datdba) AS database_owner,
                   has_database_privilege(current_user, current_database(), 'CREATE') AS database_create,
                   current_schema() AS schema_name,
                   has_schema_privilege(current_user, current_schema(), 'USAGE') AS schema_usage,
                   has_schema_privilege(current_user, current_schema(), 'CREATE') AS schema_create
            FROM pg_roles r
            JOIN pg_database d ON d.datname = current_database()
            WHERE r.rolname = current_user
            """
        ).fetchone()
        if not role:
            raise RuntimeError("Unable to verify PostgreSQL backup role.")
        required_false = (
            "rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication",
            "rolinherit", "database_create", "schema_create",
        )
        if not role["rolcanlogin"] or not role["rolbypassrls"] or any(role[name] for name in required_false):
            raise RuntimeError(
                "Refusing PostgreSQL backup: connection must use a dedicated LOGIN BYPASSRLS "
                "NOSUPERUSER NOINHERIT role without database/schema CREATE privileges."
            )
        if role["database_owner"] == role["role_name"]:
            raise RuntimeError("Refusing PostgreSQL backup: backup role must not own the database.")
        if not role["schema_name"] or not role["schema_usage"]:
            raise RuntimeError("Refusing PostgreSQL backup: backup role must have schema USAGE.")

        memberships = db.execute(
            """
            SELECT parent.rolname
            FROM pg_auth_members m
            JOIN pg_roles parent ON parent.oid = m.roleid
            JOIN pg_roles member ON member.oid = m.member
            WHERE member.rolname = current_user
            """
        ).fetchall()
        if memberships:
            raise RuntimeError("Refusing PostgreSQL backup: backup role must not belong to other roles.")

        objects = db.execute(
            """
            SELECT c.relname, c.relkind, pg_get_userbyid(c.relowner) AS owner,
                   CASE WHEN c.relkind = 'S'
                        THEN has_sequence_privilege(current_user, c.oid, 'SELECT')
                        ELSE has_table_privilege(current_user, c.oid, 'SELECT')
                   END AS can_select,
                   CASE WHEN c.relkind = 'S'
                        THEN has_sequence_privilege(current_user, c.oid, 'USAGE')
                        ELSE has_table_privilege(current_user, c.oid, 'INSERT')
                   END AS can_write_a,
                   CASE WHEN c.relkind = 'S'
                        THEN has_sequence_privilege(current_user, c.oid, 'UPDATE')
                        ELSE has_table_privilege(current_user, c.oid, 'UPDATE')
                   END AS can_write_b,
                   CASE WHEN c.relkind = 'S' THEN false
                        ELSE has_table_privilege(current_user, c.oid, 'DELETE')
                   END AS can_delete,
                   CASE WHEN c.relkind = 'S' THEN false
                        ELSE has_table_privilege(current_user, c.oid, 'TRUNCATE')
                   END AS can_truncate,
                   CASE WHEN c.relkind = 'S' THEN false
                        ELSE has_table_privilege(current_user, c.oid, 'REFERENCES')
                   END AS can_references,
                   CASE WHEN c.relkind = 'S' THEN false
                        ELSE has_table_privilege(current_user, c.oid, 'TRIGGER')
                   END AS can_trigger
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'S')
            ORDER BY c.relname
            """,
            (role["schema_name"],),
        ).fetchall()
        if not objects:
            raise RuntimeError("Refusing PostgreSQL backup: no application tables or sequences found.")
        for obj in objects:
            if obj["owner"] == role["role_name"]:
                raise RuntimeError(f"Refusing PostgreSQL backup: backup role owns database object {obj['relname']}.")
            if not obj["can_select"]:
                raise RuntimeError(f"Refusing PostgreSQL backup: SELECT is missing on {obj['relname']}.")
            if any(obj[name] for name in (
                "can_write_a", "can_write_b", "can_delete", "can_truncate",
                "can_references", "can_trigger",
            )):
                raise RuntimeError(f"Refusing PostgreSQL backup: write privileges exist on {obj['relname']}.")


def create_pg_backup(
    database_url: str,
    destination: Path,
    overwrite: bool = False,
    pg_dump_bin: str = "pg_dump",
) -> None:
    if not database_url:
        raise ValueError("DATABASE_URL must be set.")
    if destination.exists() and not overwrite:
        raise FileExistsError(f"Backup already exists: {destination} (pass --overwrite to replace)")

    validate_backup_role(database_url)
    key = get_fernet_key()
    fernet = Fernet(key)
    destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="harborlight-pg-backup-") as tmp:
        dump_path = Path(tmp) / "harborlight.dump"
        result = subprocess.run(
            [
                pg_dump_bin,
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--file",
                str(dump_path),
                database_url,
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {result.stderr.strip() or result.stdout.strip()}")

        raw_bytes = dump_path.read_bytes()
        envelope = {
            "format": "harborlight-pg-backup",
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "payload_b64": base64.b64encode(raw_bytes).decode("ascii"),
        }
        encrypted = fernet.encrypt(json.dumps(envelope).encode("utf-8"))

        tmp_out = destination.with_suffix(destination.suffix + ".tmp")
        tmp_out.write_bytes(encrypted)
        tmp_out.replace(destination)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an encrypted PostgreSQL backup.")
    parser.add_argument("--output", required=True, help="Output .enc backup file path")
    parser.add_argument("--database-url", default=os.environ.get("BACKUP_DATABASE_URL", os.environ.get("DATABASE_URL", "")), help="PostgreSQL backup-role URL (defaults to BACKUP_DATABASE_URL, then DATABASE_URL)")
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing backup file")
    args = parser.parse_args()

    create_pg_backup(args.database_url, Path(args.output), overwrite=args.overwrite)
    print(f"Encrypted PostgreSQL backup created: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
