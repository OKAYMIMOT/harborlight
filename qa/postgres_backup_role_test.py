"""Exercise read-only backup role grants on newly created PostgreSQL objects."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg
from psycopg import errors

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.pg_backup import validate_backup_role

MIGRATION_URL = os.environ["SCHEMA_MIGRATION_DATABASE_URL"]
BACKUP_URL = os.environ["BACKUP_DATABASE_URL"]
RUNTIME_URL = os.environ["RUNTIME_DATABASE_URL"]
TABLE = "harborlight_backup_role_probe"
SEQUENCE = "harborlight_backup_role_probe_id_seq"


def expect_denied(connection, statement: str, label: str) -> None:
    try:
        connection.execute(statement)
    except errors.InsufficientPrivilege:
        return
    raise AssertionError(f"Backup role unexpectedly succeeded at {label}.")


def verify_backup_connection_preflight() -> None:
    validate_backup_role(BACKUP_URL)
    try:
        validate_backup_role(RUNTIME_URL)
    except RuntimeError as exc:
        if "BYPASSRLS" not in str(exc):
            raise
    else:
        raise AssertionError("The application runtime role must not be accepted for a full-database backup.")


def main() -> None:
    verify_backup_connection_preflight()
    with psycopg.connect(MIGRATION_URL, autocommit=True) as migration:
        migration.execute(f'DROP TABLE IF EXISTS public."{TABLE}"')
        migration.execute(
            f'CREATE TABLE public."{TABLE}" (id BIGSERIAL PRIMARY KEY, payload TEXT NOT NULL)'
        )

    try:
        with psycopg.connect(BACKUP_URL, autocommit=True) as backup:
            row = backup.execute(
                f'SELECT COUNT(*) FROM public."{TABLE}"'
            ).fetchone()
            if row[0] != 0:
                raise AssertionError("New backup-role probe table should be empty.")

            backup.execute(
                f'SELECT last_value FROM public."{SEQUENCE}"'
            ).fetchone()

            expect_denied(
                backup,
                f'INSERT INTO public."{TABLE}" (payload) VALUES (\'not allowed\')',
                "INSERT on a newly created table",
            )
            expect_denied(
                backup,
                f'UPDATE public."{TABLE}" SET payload=payload',
                "UPDATE on a newly created table",
            )
            expect_denied(
                backup,
                f'DELETE FROM public."{TABLE}"',
                "DELETE on a newly created table",
            )
            expect_denied(
                backup,
                f"SELECT nextval('public.{SEQUENCE}')",
                "sequence advancement on a newly created sequence",
            )
    finally:
        with psycopg.connect(MIGRATION_URL, autocommit=True) as migration:
            migration.execute(f'DROP TABLE IF EXISTS public."{TABLE}"')

    print("Backup role can SELECT future tables/sequences but cannot write or advance sequences.")


if __name__ == "__main__":
    main()
