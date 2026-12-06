"""Grant a dedicated BYPASSRLS but read-only PostgreSQL role for full backups.

Run as the schema migration/table-owner role after the DBA creates the backup
LOGIN role. The backup identity is highly sensitive because BYPASSRLS lets it
read every tenant, but it receives no write, DDL, ownership, or role privileges.
"""
from __future__ import annotations

import os
import re

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

DATABASE_URL = os.getenv("SCHEMA_MIGRATION_DATABASE_URL", "").strip()
BACKUP_ROLE = os.getenv("HARBORLIGHT_BACKUP_DB_ROLE", "harborlight_backup").strip()

if not DATABASE_URL.startswith(("postgresql://", "postgres://")):
    raise SystemExit("SCHEMA_MIGRATION_DATABASE_URL must be a PostgreSQL connection string.")
if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", BACKUP_ROLE):
    raise SystemExit("HARBORLIGHT_BACKUP_DB_ROLE must be a simple lowercase PostgreSQL role name.")

with psycopg.connect(DATABASE_URL, row_factory=dict_row) as db:
    migration = db.execute(
        "SELECT current_user AS role, rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user"
    ).fetchone()
    if not migration or migration["rolsuper"] or migration["rolbypassrls"]:
        raise SystemExit("Schema migration role must be a non-superuser without BYPASSRLS.")

    backup = db.execute(
        """SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole,
                  rolreplication, rolinherit
           FROM pg_roles WHERE rolname=%s""",
        (BACKUP_ROLE,),
    ).fetchone()
    if not backup or not backup["rolcanlogin"]:
        raise SystemExit("Create the backup LOGIN role before running this grant script.")
    if (
        backup["rolsuper"]
        or not backup["rolbypassrls"]
        or backup["rolcreatedb"]
        or backup["rolcreaterole"]
        or backup["rolreplication"]
        or backup["rolinherit"]
    ):
        raise SystemExit(
            "Backup role must be LOGIN BYPASSRLS NOSUPERUSER NOCREATEDB "
            "NOCREATEROLE NOREPLICATION NOINHERIT."
        )

    memberships = db.execute(
        """SELECT parent.rolname
           FROM pg_auth_members m
           JOIN pg_roles parent ON parent.oid=m.roleid
           JOIN pg_roles member ON member.oid=m.member
           WHERE member.rolname=%s""",
        (BACKUP_ROLE,),
    ).fetchall()
    if memberships:
        raise SystemExit("Backup role must not inherit membership in other PostgreSQL roles.")

    schema = db.execute(
        "SELECT current_schema() AS schema, current_database() AS database"
    ).fetchone()
    database_owner = db.execute(
        "SELECT pg_get_userbyid(datdba) AS owner FROM pg_database WHERE datname=current_database()"
    ).fetchone()
    if not database_owner or database_owner["owner"] == BACKUP_ROLE:
        raise SystemExit("Backup role must not own the PostgreSQL database.")
    if db.execute(
        "SELECT has_schema_privilege(%s,%s,'CREATE') AS allowed",
        (BACKUP_ROLE, schema["schema"]),
    ).fetchone()["allowed"]:
        raise SystemExit("Backup role must not have CREATE privilege on the application schema.")
    if db.execute(
        "SELECT has_database_privilege(%s,%s,'CREATE') AS allowed",
        (BACKUP_ROLE, schema["database"]),
    ).fetchone()["allowed"]:
        raise SystemExit("Backup role must not have CREATE privilege on the database.")

    objects = db.execute(
        """SELECT c.relname, c.relkind, pg_get_userbyid(c.relowner) AS owner
           FROM pg_class c
           JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname=%s AND c.relkind IN ('r','p','S')
           ORDER BY c.relname""",
        (schema["schema"],),
    ).fetchall()
    if not objects:
        raise SystemExit("No application tables or sequences found in the current schema.")
    not_owned_by_migrator = [obj["relname"] for obj in objects if obj["owner"] != migration["role"]]
    if not_owned_by_migrator:
        raise SystemExit(
            "Schema migration role must own every application table and sequence before backup grants: "
            + ", ".join(not_owned_by_migrator)
        )
    owned_by_backup = [obj["relname"] for obj in objects if obj["owner"] == BACKUP_ROLE]
    if owned_by_backup:
        raise SystemExit("Backup role must not own application objects: " + ", ".join(owned_by_backup))

    db.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(schema["database"]), sql.Identifier(BACKUP_ROLE)
        )
    )
    db.execute(
        sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
            sql.Identifier(schema["schema"]), sql.Identifier(BACKUP_ROLE)
        )
    )
    db.execute(
        sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA {} FROM {}").format(
            sql.Identifier(schema["schema"]), sql.Identifier(BACKUP_ROLE)
        )
    )
    db.execute(
        sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA {} FROM {}").format(
            sql.Identifier(schema["schema"]), sql.Identifier(BACKUP_ROLE)
        )
    )
    db.execute(
        sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
            sql.Identifier(schema["schema"]), sql.Identifier(BACKUP_ROLE)
        )
    )
    db.execute(
        sql.SQL("GRANT SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(
            sql.Identifier(schema["schema"]), sql.Identifier(BACKUP_ROLE)
        )
    )
    db.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} "
            "GRANT SELECT ON TABLES TO {}"
        ).format(
            sql.Identifier(migration["role"]),
            sql.Identifier(schema["schema"]),
            sql.Identifier(BACKUP_ROLE),
        )
    )
    db.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} "
            "GRANT SELECT ON SEQUENCES TO {}"
        ).format(
            sql.Identifier(migration["role"]),
            sql.Identifier(schema["schema"]),
            sql.Identifier(BACKUP_ROLE),
        )
    )

    forbidden_table_privileges = ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
    for obj in objects:
        if obj["relkind"] == "S":
            if not db.execute(
                "SELECT has_sequence_privilege(%s,%s,'SELECT') AS allowed",
                (BACKUP_ROLE, obj["relname"]),
            ).fetchone()["allowed"]:
                raise SystemExit("Backup role is missing SELECT on sequence " + obj["relname"])
            for privilege in ("USAGE", "UPDATE"):
                if db.execute(
                    "SELECT has_sequence_privilege(%s,%s,%s) AS allowed",
                    (BACKUP_ROLE, obj["relname"], privilege),
                ).fetchone()["allowed"]:
                    raise SystemExit("Backup role unexpectedly has sequence " + privilege + " privilege.")
            continue
        for privilege in forbidden_table_privileges:
            if db.execute(
                "SELECT has_table_privilege(%s,%s,%s) AS allowed",
                (BACKUP_ROLE, obj["relname"], privilege),
            ).fetchone()["allowed"]:
                raise SystemExit(
                    "Backup role unexpectedly has " + privilege + " on " + obj["relname"]
                )
        if not db.execute(
            "SELECT has_table_privilege(%s,%s,'SELECT') AS allowed",
            (BACKUP_ROLE, obj["relname"]),
        ).fetchone()["allowed"]:
            raise SystemExit("Backup role is missing SELECT on " + obj["relname"])

    db.commit()

print("Harborlight backup role grants applied and verified.")
print("The role can read all tenants for backup, but has no table/sequence write or DDL privileges.")
print("Keep its credential separate from the application runtime and migration credentials.")
