#!/usr/bin/env python3
"""Wipe all fictional/pilot operational data while preserving real user accounts, orgs, MFA, and audit logs.

Usage:
    python scripts/wipe_fictional_operational_data.py --confirm

Works against both PostgreSQL (with forced tenant RLS via app.current_org_id) and local SQLite.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Ordered child-first for foreign-key safety.
# NEVER includes: organizations, users, sessions, password_reset_tokens,
# audit_log, sj_audit_log, sj_role_assignments, user_organization_memberships.
OPERATIONAL_TABLES = [
    "provider_communication_logs",
    "provider_followup_tasks",
    "referrals",
    "providers",
    "fulfillment_allocations",
    "fulfillment_events",
    "request_assessments",
    "requests",
    "message_delivery_attempts",
    "communication_consents",
    "messages",
    "volunteer_shift_assignments",
    "shifts",
    "people",
    "donations",
    "donors",
    "movements",
    "inventory",
    "partner_transfers",
    "partner_organizations",
    "logistics_deliveries",
    "resource_assets",
    "attention_dismissals",
    "nl_action_drafts",
    "sj_inventory_ledger",
    "sj_inventory_lots",
    "sj_visits",
    "sj_neighbor_authorizations",
    "sj_eligibility_reviews",
    "sj_deliveries",
    "sj_households",
    "sj_pantry_needs",
    "sj_package_batches",
    "sj_package_templates",
    "sj_rotating_bag_plans",
    "sj_holiday_events",
    "sj_expenses",
    "sj_contacts",
    "sj_camera_catalog",
    "sj_partner_exports",
    "assist_suggestion",
    "assist_event",
    "donor_pattern",
    "household_pattern",
    "item_alias",
    "item_usage_rate",
    "flow_telemetry",
    "smart_undo_log",
]


def wipe_postgres(dsn: str) -> dict:
    import psycopg

    deleted: dict[str, int] = {}
    skipped: list[str] = []
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM organizations ORDER BY id")
            org_ids = [int(r[0]) for r in cur.fetchall()]
            if not org_ids:
                org_ids = [1]

            cur.execute("SELECT COUNT(*) FROM users")
            users_before = int(cur.fetchone()[0])

            for org_id in org_ids:
                cur.execute("SELECT set_config('app.current_org_id', %s, true)", (str(org_id),))
                for tbl in OPERATIONAL_TABLES:
                    cur.execute("SAVEPOINT sp_wipe")
                    try:
                        cur.execute(f'DELETE FROM "{tbl}"')
                        n = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
                        if n:
                            deleted[tbl] = deleted.get(tbl, 0) + n
                        cur.execute("RELEASE SAVEPOINT sp_wipe")
                    except Exception as exc:
                        cur.execute("ROLLBACK TO SAVEPOINT sp_wipe")
                        cur.execute("RELEASE SAVEPOINT sp_wipe")
                        msg = f"{tbl}: {type(exc).__name__}: {str(exc).splitlines()[0]}"
                        if msg not in skipped:
                            skipped.append(msg)

            cur.execute("SELECT COUNT(*) FROM users")
            users_after = int(cur.fetchone()[0])
        conn.commit()
    return {
        "backend": "postgresql",
        "orgs_cleaned": len(org_ids),
        "users_preserved": users_after,
        "users_unchanged": users_before == users_after,
        "deleted_rows": deleted,
        "total_deleted": sum(deleted.values()),
        "skipped": skipped,
    }


def wipe_sqlite(db_path: str) -> dict:
    if not os.path.exists(db_path):
        return {"backend": "sqlite", "db_path": db_path, "status": "not_found"}
    deleted: dict[str, int] = {}
    skipped: list[str] = []
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing = {r[0] for r in cur.fetchall()}
        users_before = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] if "users" in existing else 0
        for tbl in OPERATIONAL_TABLES:
            if tbl not in existing:
                continue
            try:
                cur.execute(f'DELETE FROM "{tbl}"')
                n = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
                if n:
                    deleted[tbl] = n
            except Exception as exc:
                skipped.append(f"{tbl}: {exc}")
        conn.commit()
        users_after = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] if "users" in existing else 0
    finally:
        conn.close()
    return {
        "backend": "sqlite",
        "db_path": db_path,
        "users_preserved": users_after,
        "users_unchanged": users_before == users_after,
        "deleted_rows": deleted,
        "total_deleted": sum(deleted.values()),
        "skipped": skipped,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm", action="store_true", help="Required flag to execute wipe")
    parser.add_argument("--sqlite-path", default="", help="Optional explicit SQLite DB path")
    args = parser.parse_args()
    if not args.confirm:
        print("Refusing to wipe without --confirm flag.", file=sys.stderr)
        return 2

    if args.sqlite_path:
        res = wipe_sqlite(args.sqlite_path)
    else:
        dsn = os.getenv("SCHEMA_MIGRATION_DATABASE_URL") or os.getenv("DATABASE_URL") or ""
        if dsn.startswith(("postgres://", "postgresql://")):
            res = wipe_postgres(dsn)
        else:
            db_path = os.getenv("DATABASE_PATH") or str(ROOT / "harborlight.db")
            res = wipe_sqlite(db_path)

    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
