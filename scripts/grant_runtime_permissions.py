"""Grant least-privilege DML access to a non-owner Harborlight runtime role.

The DBA creates the runtime LOGIN role separately. This script only grants the
application's required table/sequence privileges using the schema migration role.
"""
from __future__ import annotations

import os
import re

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

DATABASE_URL=os.getenv("SCHEMA_MIGRATION_DATABASE_URL","").strip()
RUNTIME_ROLE=os.getenv("HARBORLIGHT_RUNTIME_DB_ROLE","harborlight_runtime").strip()
if not DATABASE_URL.startswith(("postgresql://","postgres://")):
    raise SystemExit("SCHEMA_MIGRATION_DATABASE_URL must be a PostgreSQL connection string.")
if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}",RUNTIME_ROLE):
    raise SystemExit("HARBORLIGHT_RUNTIME_DB_ROLE must be a simple lowercase PostgreSQL role name.")

TABLE_PRIVILEGES={
    "organizations":("SELECT",),
    "idempotency_records":("SELECT","INSERT","UPDATE"),
    "login_rate_limits":("SELECT","INSERT","UPDATE","DELETE"),
    "public_intake_rate_limits":("SELECT","INSERT","UPDATE"),
    "requests":("SELECT","INSERT","UPDATE"),
    "inventory":("SELECT","INSERT","UPDATE"),
    "movements":("SELECT","INSERT"),
    "people":("SELECT","INSERT","UPDATE"),
    "shifts":("SELECT","INSERT","UPDATE"),
    "volunteer_shift_assignments":("SELECT","INSERT","UPDATE"),
    "donors":("SELECT","INSERT","UPDATE"),
    "donations":("SELECT","INSERT","UPDATE"),
    "messages":("SELECT","INSERT","UPDATE"),
    "users":("SELECT","INSERT","UPDATE"),
    "sessions":("SELECT","INSERT","UPDATE","DELETE"),
    "audit_log":("SELECT","INSERT"),
    "password_reset_tokens":("SELECT","INSERT","UPDATE","DELETE"),
    "request_assessments":("SELECT","INSERT","UPDATE"),
    "fulfillment_allocations":("SELECT","INSERT","UPDATE"),
    "fulfillment_events":("SELECT","INSERT","UPDATE"),
    "communication_consents":("SELECT","INSERT","UPDATE"),
    "message_delivery_attempts":("SELECT","INSERT","UPDATE"),
    "providers":("SELECT","INSERT","UPDATE"),
    "referrals":("SELECT","INSERT","UPDATE"),
    "provider_followup_tasks":("SELECT","INSERT","UPDATE"),
    "provider_communication_logs":("SELECT","INSERT"),
    "resource_assets":("SELECT","INSERT","UPDATE"),
    "partner_organizations":("SELECT","INSERT","UPDATE"),
    "partner_transfers":("SELECT","INSERT","UPDATE"),
    "logistics_deliveries":("SELECT","INSERT","UPDATE"),
    "organization_memberships":("SELECT","INSERT","UPDATE"),
    "attention_dismissals":("SELECT","INSERT"),
    "knowledge_documents":("SELECT","INSERT","UPDATE","DELETE"),
    "nl_action_drafts":("SELECT","INSERT","UPDATE"),
    "sj_audit_log":("SELECT","INSERT"),
    "sj_role_assignments":("SELECT","INSERT","UPDATE"),
    "sj_households":("SELECT","INSERT","UPDATE"),
    "sj_visits":("SELECT","INSERT","UPDATE"),
    "sj_eligibility_reviews":("SELECT","INSERT","UPDATE"),
    "sj_neighbor_authorizations":("SELECT","INSERT","UPDATE"),
    "sj_deliveries":("SELECT","INSERT","UPDATE"),
    "sj_inventory_lots":("SELECT","INSERT","UPDATE"),
    "sj_inventory_ledger":("SELECT","INSERT"),
    "sj_package_templates":("SELECT","INSERT","UPDATE"),
    "sj_package_batches":("SELECT","INSERT","UPDATE"),
    "sj_pantry_needs":("SELECT","INSERT","UPDATE"),
    "sj_holiday_events":("SELECT","INSERT","UPDATE"),
    "sj_expenses":("SELECT","INSERT","UPDATE"),
    "sj_contacts":("SELECT","INSERT","UPDATE"),
    "sj_partner_exports":("SELECT","INSERT"),
    "sj_camera_catalog":("SELECT","INSERT","UPDATE"),
    "sj_rotating_bag_plans":("SELECT","INSERT","UPDATE","DELETE"),
    "assist_rule_config":("SELECT","INSERT","UPDATE"),
    "assist_suggestion":("SELECT","INSERT","UPDATE"),
    "assist_event":("SELECT","INSERT"),
    "household_pattern":("SELECT","INSERT","UPDATE","DELETE"),
    "donor_pattern":("SELECT","INSERT","UPDATE","DELETE"),
    "item_usage_rate":("SELECT","INSERT","UPDATE"),
    "item_alias":("SELECT","INSERT","UPDATE","DELETE"),
    "storage_location":("SELECT","INSERT","UPDATE","DELETE"),
    "vendor_category_map":("SELECT","INSERT","UPDATE","DELETE"),
    "flow_telemetry":("SELECT","INSERT"),
    "smart_undo_log":("SELECT","INSERT","UPDATE"),
}

with psycopg.connect(DATABASE_URL,row_factory=dict_row) as db:
    migration=db.execute("SELECT current_user AS role,rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()
    if not migration or migration["rolsuper"] or migration["rolbypassrls"]:
        raise SystemExit("Schema migration role must be a non-superuser without BYPASSRLS.")
    runtime=db.execute("""SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,
        rolreplication,rolinherit FROM pg_roles WHERE rolname=%s""",(RUNTIME_ROLE,)).fetchone()
    if not runtime or not runtime["rolcanlogin"]:
        raise SystemExit("Create the runtime LOGIN role before running this grant script.")
    if any(runtime[key] for key in ("rolsuper","rolbypassrls","rolcreatedb","rolcreaterole","rolreplication","rolinherit")):
        raise SystemExit("Runtime role must be NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT.")
    memberships=db.execute("""SELECT parent.rolname FROM pg_auth_members m
        JOIN pg_roles parent ON parent.oid=m.roleid
        JOIN pg_roles member ON member.oid=m.member
        WHERE member.rolname=%s""",(RUNTIME_ROLE,)).fetchall()
    if memberships:
        raise SystemExit("Runtime role must not inherit membership in other PostgreSQL roles.")
    schema=db.execute("SELECT current_schema() AS schema,current_database() AS database").fetchone()
    if db.execute("SELECT has_schema_privilege(%s,%s,'CREATE') AS allowed",(RUNTIME_ROLE,schema["schema"])).fetchone()["allowed"]:
        raise SystemExit("Runtime role must not have CREATE privilege on the application schema.")
    database_owner=db.execute("SELECT pg_get_userbyid(datdba) AS owner FROM pg_database WHERE datname=current_database()").fetchone()
    if not database_owner or database_owner["owner"]==RUNTIME_ROLE:
        raise SystemExit("Runtime role must not own the PostgreSQL database.")
    for table in TABLE_PRIVILEGES:
        row=db.execute("""SELECT pg_get_userbyid(relowner) AS owner FROM pg_class
            WHERE oid=%s::regclass""",(table,)).fetchone()
        if not row or row["owner"]!=migration["role"]:
            raise SystemExit("Migration role must own table "+table+" before granting runtime access.")
        if row["owner"]==RUNTIME_ROLE:
            raise SystemExit("Runtime role must not own application table "+table+".")
    db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
        sql.Identifier(schema["database"]),sql.Identifier(RUNTIME_ROLE)))
    db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
        sql.Identifier(schema["schema"]),sql.Identifier(RUNTIME_ROLE)))
    db.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA {} FROM {}").format(
        sql.Identifier(schema["schema"]),sql.Identifier(RUNTIME_ROLE)))
    db.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA {} FROM {}").format(
        sql.Identifier(schema["schema"]),sql.Identifier(RUNTIME_ROLE)))
    for table,privileges in TABLE_PRIVILEGES.items():
        db.execute(sql.SQL("GRANT {} ON TABLE {}.{} TO {}").format(
            sql.SQL(", ").join(sql.SQL(p) for p in privileges),
            sql.Identifier(schema["schema"]),sql.Identifier(table),sql.Identifier(RUNTIME_ROLE)))
    db.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(
        sql.Identifier(schema["schema"]),sql.Identifier(RUNTIME_ROLE)))
    owned_sequences=db.execute("""SELECT c.relname FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname=%s AND c.relkind='S' AND pg_get_userbyid(c.relowner)=%s""",
        (schema["schema"],RUNTIME_ROLE)).fetchall()
    if owned_sequences:
        raise SystemExit("Runtime role must not own PostgreSQL sequences.")
    db.commit()

print("Least-privilege Harborlight runtime grants applied.")
print("Runtime role is not a table owner and has no superuser/BYPASSRLS or inherited role membership.")
