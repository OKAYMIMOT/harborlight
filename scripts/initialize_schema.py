"""Initialize or migrate the Harborlight PostgreSQL schema with a controlled owner role.

Use SCHEMA_MIGRATION_DATABASE_URL for this one-shot operator/deployment job.
The application service must use a separate restricted DATABASE_URL.
"""
from __future__ import annotations

import os
import re
import sys

import psycopg
from psycopg.rows import dict_row

DATABASE_URL=os.getenv("SCHEMA_MIGRATION_DATABASE_URL","").strip()
ADMIN_EMAIL=os.getenv("ADMIN_EMAIL","").strip().lower()
ADMIN_PASSWORD=os.getenv("ADMIN_PASSWORD","")

if not DATABASE_URL.startswith(("postgresql://","postgres://")):
    raise SystemExit("SCHEMA_MIGRATION_DATABASE_URL must be a PostgreSQL connection string.")
if not re.fullmatch(r"[^@\s]+@[^\s]+\.[^\s]+",ADMIN_EMAIL):
    raise SystemExit("ADMIN_EMAIL must be a valid email address.")
if len(ADMIN_PASSWORD)<16:
    raise SystemExit("ADMIN_PASSWORD must be set to a unique secret of at least 16 characters.")

with psycopg.connect(DATABASE_URL,row_factory=dict_row) as db:
    role=db.execute("SELECT current_user AS role,rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()
    if not role or role["rolsuper"] or role["rolbypassrls"]:
        raise SystemExit("Schema migration role must be a non-superuser without BYPASSRLS.")
    db.execute("SELECT 1")

os.environ["DATABASE_URL"]=DATABASE_URL
os.environ["APP_ENV"]="development"
os.environ["AUTH_DISABLED"]="false"
os.environ["SEED_DEMO_DATA"]="false"
os.environ["HARBORLIGHT_SCHEMA_MIGRATION"]="1"
if str(os.getenv("ADMIN_EMAIL","")).strip().lower()!=ADMIN_EMAIL:
    os.environ["ADMIN_EMAIL"]=ADMIN_EMAIL
repo_root=str(__import__("pathlib").Path(__file__).resolve().parents[1])
if repo_root not in sys.path:
    sys.path.insert(0,repo_root)

# Import performs the versioned schema bootstrap, legacy audit-chain backfill,
# and append-only audit-trigger installation. It never prints the supplied password.
import main  # noqa: E402
from st_josephs_ops import ensure_st_josephs_tables
ensure_st_josephs_tables()
from smart_workflows import ensure_smart_workflow_tables
ensure_smart_workflow_tables()
from connectivity_resilience import ensure_idempotency_table
ensure_idempotency_table()

with psycopg.connect(DATABASE_URL,row_factory=dict_row) as db:
    db.execute("ALTER TABLE idempotency_records ENABLE ROW LEVEL SECURITY")
    db.execute("ALTER TABLE idempotency_records FORCE ROW LEVEL SECURITY")
    db.execute("DROP POLICY IF EXISTS idempotency_tenant ON idempotency_records")
    db.execute("""CREATE POLICY idempotency_tenant ON idempotency_records
                  USING (org_id = nullif(current_setting('app.current_org_id', true), ''))
                  WITH CHECK (org_id = nullif(current_setting('app.current_org_id', true), ''))""")
    db.execute("""CREATE INDEX IF NOT EXISTS idempotency_response_expiry
                  ON idempotency_records(org_id,expires_at) WHERE response_body IS NOT NULL""")
    role_name=db.execute("SELECT current_user AS role").fetchone()["role"]
    tables=("requests","inventory","movements","people","shifts","volunteer_shift_assignments",
            "donors","donations","messages","users","sessions","audit_log","password_reset_tokens",
            "request_assessments","fulfillment_allocations","fulfillment_events","communication_consents",
            "message_delivery_attempts","providers","referrals","provider_followup_tasks","provider_communication_logs")
    for table in tables:
        owner=db.execute("""SELECT pg_get_userbyid(relowner) AS owner FROM pg_class
            WHERE oid=%s::regclass""",(table,)).fetchone()
        if not owner or owner["owner"]!=role_name:
            raise SystemExit("Schema migration role must own application table "+table+".")
    default_org=db.execute("SELECT id FROM organizations WHERE slug='harborlight-default'").fetchone()
    if not default_org:
        raise SystemExit("Default Harborlight organization is missing after schema initialization.")
    db.execute("SELECT set_config('app.current_org_id',%s,false)",(str(default_org["id"]),))
    admin=db.execute("SELECT id FROM users WHERE email=%s AND role='admin' AND active=1",(ADMIN_EMAIL,)).fetchone()
    if not admin:
        raise SystemExit("Initial active administrator was not provisioned; verify ADMIN_EMAIL and schema migration output.")

print("Harborlight PostgreSQL schema initialized and verified.")
print("Next: provision the restricted runtime login and run scripts/grant_runtime_permissions.py.")
