"""Operator-controlled creation of a Harborlight organization and its first administrator.

Requires the application schema to have been initialized and a controlled PostgreSQL
table-owner credential. The administrator password is read only from the environment.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import secrets
import os
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310000)
    return salt.hex() + "$" + digest.hex()



def valid_admin_password(password: str) -> bool:
    """Match the production administrator bootstrap password policy."""
    return 16 <= len(password) <= 200


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="Organization display name")
    parser.add_argument("--slug", required=True, help="Unique lowercase organization slug")
    parser.add_argument("--admin-email", required=True, help="First administrator email")
    parser.add_argument("--confirm", action="store_true", help="Confirm creation")
    args = parser.parse_args()

    database_url = os.getenv("SCHEMA_MIGRATION_DATABASE_URL", "").strip()
    password = os.getenv("ORGANIZATION_ADMIN_PASSWORD", "")
    email = args.admin_email.strip().lower()
    slug = args.slug.strip().lower()

    if not database_url.startswith(("postgresql://", "postgres://")):
        parser.error("SCHEMA_MIGRATION_DATABASE_URL must point to the PostgreSQL schema-migration database.")
    if not args.confirm:
        parser.error("Organization creation requires --confirm.")
    if not args.name.strip() or len(args.name) > 160:
        parser.error("Organization name must contain 1–160 characters.")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])", slug):
        parser.error("Slug must be 3–63 lowercase letters, digits, or hyphens.")
    if "@" not in email or len(email) > 254:
        parser.error("A valid administrator email is required.")
    if not valid_admin_password(password):
        parser.error("Set ORGANIZATION_ADMIN_PASSWORD to a 16–200 character secret.")

    try:
        with psycopg.connect(database_url, row_factory=dict_row) as db:
            schema = db.execute(
                "SELECT COUNT(*) AS n FROM information_schema.tables "
                "WHERE table_schema=current_schema() AND table_name='organizations'"
            ).fetchone()["n"]
            if schema != 1:
                raise RuntimeError("Harborlight schema is not initialized. Start the current application first.")
            org_id = db.execute(
                "INSERT INTO organizations(name,slug,created_at) VALUES(%s,%s,%s) RETURNING id",
                (args.name.strip(), slug, datetime.now(timezone.utc).isoformat()),
            ).fetchone()["id"]
            db.execute("SELECT set_config('app.current_org_id', %s, false)", (str(org_id),))
            db.execute(
                "INSERT INTO users(email,password_hash,role,active,org_id) VALUES(%s,%s,'admin',1,%s)",
                (email, password_hash(password), org_id),
            )
        print(f"Created organization {slug} (id={org_id}) and first administrator {email}.")
        return 0
    except psycopg.IntegrityError as exc:
        raise SystemExit(f"Organization creation rolled back: a slug or administrator email is already in use ({exc.diag.constraint_name}).") from None


if __name__ == "__main__":
    raise SystemExit(main())
