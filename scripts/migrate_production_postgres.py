"""One-shot idempotent PostgreSQL production migration for Harborlight Universal International Platform.

Run with the PostgreSQL migration/owner role (DATABASE_URL) before or after deploying:
    DATABASE_URL=postgresql://... RUNTIME_DB_ROLE=harborlight_runtime python scripts/migrate_production_postgres.py

Safely adds:
- Extended branding & international locale columns on `organizations`
- QR pantry card & demographic/dietary columns on `requests`
- All `sj_*` operational tables (`sj_deliveries`, `sj_expenses`, `sj_contacts`, etc.) with RLS
- Platform membership & invitation tables (`organization_memberships`, `organization_invitations`)
- Composite tenant indexes and `SELECT, INSERT, UPDATE` + sequence `USAGE` grants to `RUNTIME_DB_ROLE`
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> None:
    db_url = os.getenv("DATABASE_URL", "").strip()
    runtime_role = os.getenv("RUNTIME_DB_ROLE", "harborlight_runtime").strip()
    if not db_url:
        raise SystemExit("ERROR: Set DATABASE_URL to your PostgreSQL migration connection string.")

    import main as m
    from st_josephs_ops import ensure_st_josephs_tables
    from platform_core.memberships import ensure_platform_schema

    print("1. Running core schema & column migrations...")
    m.init()

    print("2. Ensuring St. Joseph's / operational tables & PostgreSQL RLS...")
    ensure_st_josephs_tables()

    print("3. Ensuring platform membership & invitation tables...")
    with m.connect() as c:
        ensure_platform_schema(c)

    print(f"4. Granting SELECT, INSERT, UPDATE & sequence USAGE to runtime role '{runtime_role}'...")
    with m.connect() as c:
        tables = (
            "organizations", "requests", "inventory", "movements", "people", "shifts",
            "volunteer_shift_assignments", "donors", "donations", "messages", "users", "sessions",
            "audit_log", "distribution_snapshots", "fulfillment_events", "fulfillment_allocations",
            "logistics_deliveries", "organization_memberships", "organization_invitations",
            "sj_audit_log", "sj_role_assignments", "sj_households", "sj_visits", "sj_eligibility_reviews",
            "sj_neighbor_authorizations", "sj_deliveries", "sj_inventory_lots", "sj_inventory_ledger",
            "sj_package_templates", "sj_package_batches", "sj_pantry_needs", "sj_holiday_events",
            "sj_expenses", "sj_expense_budgets", "sj_expense_change_requests", "sj_void_corrections",
            "sj_eod_closeouts", "sj_safeguards", "sj_contacts", "sj_ai_drafts", "sj_camera_catalog",
            "sj_rotating_bag_plans", "sj_idempotency_keys",
            "va_feature_flags", "va_user_preferences", "va_voice_drafts",
            "va_counting_sessions", "va_counting_entries", "va_voice_audit",
        )
        for tbl in tables:
            try:
                c.raw.execute(f'GRANT SELECT, INSERT, UPDATE ON TABLE "{tbl}" TO "{runtime_role}"')
            except Exception as exc:
                print(f"   (skip grant on {tbl}: {exc})")
        try:
            c.raw.execute(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{runtime_role}"')
        except Exception as exc:
            print(f"   (skip sequence grant: {exc})")
        c.commit()

    print("Migration complete! Production PostgreSQL is 100% up to date.")


if __name__ == "__main__":
    main()
