"""Two-person, offline recovery of an administrator's lost MFA device.

This command clears only the selected administrator's MFA enrollment. Production
MFA enforcement remains enabled, so the next sign-in is restricted to MFA setup
until the administrator enrolls a new authenticator.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row


def _audit_digest(user_id, action, detail, created_at, org_id, previous_hash):
    record = {
        "user_id": user_id,
        "action": action,
        "detail": detail,
        "created_at": created_at,
        "org_id": org_id,
        "previous_hash": previous_hash or "",
    }
    encoded = json.dumps(
        record, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def recover_admin_mfa(
    database_url: str,
    organization_slug: str,
    admin_email: str,
    ticket_id: str,
    approver_one: str,
    approver_two: str,
    reason: str,
    *,
    confirm: bool = False,
) -> dict:
    if not confirm:
        raise ValueError("MFA recovery requires explicit --confirm.")
    if not database_url.startswith(("postgresql://", "postgres://")):
        raise ValueError("SCHEMA_MIGRATION_DATABASE_URL must be a PostgreSQL connection string.")
    slug = organization_slug.strip().lower()
    email = admin_email.strip().lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])", slug):
        raise ValueError("A valid organization slug is required.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
        raise ValueError("A valid administrator email is required.")
    if not re.fullmatch(r"[A-Za-z0-9._/-]{3,80}", ticket_id.strip()):
        raise ValueError("A valid restricted incident/ticket reference is required.")
    first = approver_one.strip()
    second = approver_two.strip()
    if not first or not second or first.casefold() == second.casefold():
        raise ValueError("Two distinct approvers are required.")
    if not 20 <= len(reason.strip()) <= 500 or any(ch in reason for ch in "\r\n"):
        raise ValueError("Provide a non-sensitive 20–500 character reason on one line.")

    with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=10) as db:
        role = db.execute(
            """
            SELECT current_user AS role_name, r.rolsuper, r.rolbypassrls,
                   current_schema() AS schema_name
            FROM pg_roles r WHERE r.rolname = current_user
            """
        ).fetchone()
        if not role or role["rolsuper"] or role["rolbypassrls"]:
            raise RuntimeError(
                "Refusing MFA recovery: use the non-superuser, NOBYPASSRLS schema-migration role."
            )
        if not role["schema_name"]:
            raise RuntimeError("The migration role has no active application schema.")

        owners = db.execute(
            """
            SELECT c.relname, pg_get_userbyid(c.relowner) AS owner
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = %s AND c.relname = ANY(%s)
              AND c.relkind IN ('r', 'p')
            """,
            (role["schema_name"], ["users", "sessions", "audit_log"]),
        ).fetchall()
        owner_map = {row["relname"]: row["owner"] for row in owners}
        required_tables = {"users", "sessions", "audit_log"}
        if set(owner_map) != required_tables or any(
            owner_map[name] != role["role_name"] for name in required_tables
        ):
            raise RuntimeError(
                "Refusing MFA recovery: migration role must own users, sessions, and audit_log."
            )

        organization = db.execute(
            "SELECT id FROM organizations WHERE slug = %s",
            (slug,),
        ).fetchone()
        if not organization:
            raise RuntimeError("Organization not found.")
        org_id = organization["id"]
        db.execute(
            "SELECT set_config('app.current_org_id', %s, true)",
            (str(org_id),),
        )
        db.execute("SELECT pg_advisory_xact_lock(7310042, %s)", (int(org_id),))

        account = db.execute(
            """
            SELECT id, role, active, mfa_enabled
            FROM users
            WHERE email = %s AND org_id = %s
            FOR UPDATE
            """,
            (email, org_id),
        ).fetchone()
        if not account or account["role"] != "admin" or not account["active"]:
            raise RuntimeError("An active administrator account was not found in that organization.")
        if not account["mfa_enabled"]:
            raise RuntimeError("MFA is not currently enabled for this account; no reset was performed.")

        audit_rows = db.execute(
            """
            SELECT id, user_id, action, detail, created_at, org_id,
                   previous_hash, entry_hash
            FROM audit_log
            WHERE org_id = %s
            ORDER BY id
            """,
            (org_id,),
        ).fetchall()
        previous_hash = ""
        for row in audit_rows:
            expected = _audit_digest(
                row["user_id"], row["action"], row["detail"], row["created_at"],
                row["org_id"], previous_hash,
            )
            if row["previous_hash"] != previous_hash or not hmac.compare_digest(
                row["entry_hash"] or "", expected
            ):
                raise RuntimeError(
                    f"Refusing MFA recovery: audit chain is invalid at entry {row['id']}."
                )
            previous_hash = row["entry_hash"]

        db.execute(
            """
            UPDATE users
            SET mfa_secret = NULL,
                mfa_enabled = 0,
                mfa_last_counter = -1,
                mfa_recovery_codes = '[]',
                session_version = session_version + 1
            WHERE id = %s AND org_id = %s
            """,
            (account["id"], org_id),
        )
        sessions = db.execute(
            "DELETE FROM sessions WHERE user_id = %s",
            (account["id"],),
        ).rowcount

        created_at = datetime.now(timezone.utc).isoformat()
        detail = (
            f"Offline MFA recovery; target_user_id={account['id']}; "
            f"ticket={ticket_id.strip()}; approvers={first}/{second}; "
            f"reason={reason.strip()}; all sessions revoked; "
            "administrator must re-enroll MFA before operational access."
        )
        digest = _audit_digest(
            None, "ADMIN_MFA_OFFLINE_RECOVERY", detail, created_at, org_id, previous_hash
        )
        db.execute(
            """
            INSERT INTO audit_log(
                user_id, action, detail, created_at, org_id, previous_hash, entry_hash
            ) VALUES (NULL, %s, %s, %s, %s, %s, %s)
            """,
            (
                "ADMIN_MFA_OFFLINE_RECOVERY", detail, created_at, org_id,
                previous_hash, digest,
            ),
        )

        return {
            "organization_slug": slug,
            "user_id": account["id"],
            "sessions_revoked": sessions,
            "audit_entry_hash": digest,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--organization-slug", required=True)
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--ticket-id", required=True)
    parser.add_argument("--approver-one", required=True)
    parser.add_argument("--approver-two", required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()

    database_url = os.getenv("SCHEMA_MIGRATION_DATABASE_URL", "").strip()
    if not database_url:
        parser.error("SCHEMA_MIGRATION_DATABASE_URL is required.")
    try:
        result = recover_admin_mfa(
            database_url,
            args.organization_slug,
            args.admin_email,
            args.ticket_id,
            args.approver_one,
            args.approver_two,
            args.reason,
            confirm=args.confirm,
        )
    except (ValueError, RuntimeError, psycopg.Error) as exc:
        raise SystemExit(f"MFA recovery refused or failed: {exc}") from None
    print(
        "MFA recovery completed for organization "
        f"{result['organization_slug']} and user id {result['user_id']}; "
        f"sessions revoked={result['sessions_revoked']}. "
        "The administrator must enroll a new authenticator before using operational APIs."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
