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

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime_privileges import OPTIONAL_TABLE_PRIVILEGES, TABLE_PRIVILEGES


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
    for table,privileges in OPTIONAL_TABLE_PRIVILEGES.items():
        exists=db.execute("SELECT to_regclass(%s) IS NOT NULL AS ready",(schema["schema"]+"."+table,)).fetchone()["ready"]
        if exists:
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
    # Expose only creation of a new organization and branding of the authenticated admin's pantry.
    # Fixed object references and pg_temp last keep caller-created objects outside name resolution.
    db.execute("""CREATE OR REPLACE FUNCTION public.hl_create_pantry(
        text,text,text,text,text,text,text,text,text,text,text,text) RETURNS bigint
        LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
        INSERT INTO public.organizations(slug,name,created_at,tagline,city_region,primary_color,accent_color,
            default_language,currency_code,currency_symbol,unit_system,country_code)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
        ON CONFLICT(slug) DO NOTHING RETURNING id
        $$""")
    db.execute("""CREATE OR REPLACE FUNCTION public.hl_update_pantry_branding(
        text,text,text,text,text,text,text,text,text,text,text,text,text) RETURNS boolean
        LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
        WITH changed AS (
            UPDATE public.organizations o SET name=$2,tagline=$3,city_region=$4,primary_color=$5,
                accent_color=$6,logo_data=$7,default_language=$8,currency_code=$9,currency_symbol=$10,
                unit_system=$11,country_code=$12,custom_domain=$13
            WHERE o.id=nullif(current_setting('app.current_org_id',true),'')::bigint
            AND EXISTS (SELECT 1 FROM public.sessions s JOIN public.users u ON u.id=s.user_id
                JOIN public.organization_memberships m ON m.org_id=s.org_id AND m.user_id=u.id
                WHERE s.token_hash=$1 AND s.org_id=o.id AND s.expires>extract(epoch FROM now())
                  AND u.active=1 AND u.mfa_enabled=1 AND s.session_version=u.session_version
                  AND m.role='admin' AND m.status='active')
            RETURNING id
        ) SELECT EXISTS(SELECT 1 FROM changed)
        $$""")
    for name, count in (("hl_create_pantry",12),("hl_update_pantry_branding",13)):
        signature = sql.SQL("public.{}({})").format(sql.Identifier(name), sql.SQL(",").join([sql.SQL("text")]*count))
        db.execute(sql.SQL("REVOKE ALL ON FUNCTION {} FROM PUBLIC").format(signature))
        db.execute(sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(signature,sql.Identifier(RUNTIME_ROLE)))
    db.commit()

print("Least-privilege Harborlight runtime grants applied.")
print("Runtime role is not a table owner and has no superuser/BYPASSRLS or inherited role membership.")
