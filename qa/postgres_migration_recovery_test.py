"""End-to-end SQLite migration and encrypted PostgreSQL backup/restore test.

Runs only against a disposable PostgreSQL database explicitly marked by CI.
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.backup_db import create_backup
from scripts.migrate_sqlite_to_postgres import TABLES, OPTIONAL_TABLES, _ensure_target_schema, migrate_sqlite_to_postgres, validate_encrypted_source_backup
from scripts.pg_backup import create_pg_backup
from scripts.pg_restore import restore_pg_backup


def require_disposable_target() -> str:
    if os.getenv("HARBORLIGHT_ALLOW_TEST_DATABASE_RESET") != "true":
        raise RuntimeError("Refusing to reset PostgreSQL without HARBORLIGHT_ALLOW_TEST_DATABASE_RESET=true.")
    url = os.getenv("DATABASE_URL", "")
    if not url:
        raise RuntimeError("DATABASE_URL is required.")
    return url


def create_source(path: Path, *, invalid: bool = False) -> None:
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["DATABASE_PATH"] = str(path)
    env["AUTH_DISABLED"] = "true"
    env["SEED_DEMO_DATA"] = "false"
    subprocess.run(
        [sys.executable, "-c", "import main"],
        cwd=ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        # Simulate a database created before recovery and fulfillment support existed.
        for optional_table in ("provider_communication_logs","provider_followup_tasks","referrals","volunteer_shift_assignments","donations","providers","message_delivery_attempts","communication_consents","fulfillment_events","fulfillment_allocations","request_assessments","password_reset_tokens"):
            db.execute(f"DROP TABLE IF EXISTS {optional_table}")
        db.execute(
            "INSERT INTO users(id,email,password_hash,role,active) VALUES(41,?,?,?,?)",
            ("migration-qa@example.invalid", "test-only-password-hash", "admin", 1),
        )
        db.execute(
            """INSERT INTO requests(id,ref,name,phone,email,household,need,urgency,notes,status,
               assigned_to,created_at,updated_at,follow_up)
               VALUES(42,'MIG-001','Migration Test Household','','',2,'Food','Standard','','New','','2026-12-01','2026-12-01','')"""
        )
        quantity = "not-an-integer" if invalid else 7
        db.execute(
            """INSERT INTO inventory(id,name,category,quantity,unit,reorder_at,location,updated_at)
               VALUES(43,'Migration QA stock','Food',?,'cases',1,'QA shelf','2026-12-01')""",
            (quantity,),
        )
        db.execute(
            """INSERT INTO people(id,name,role,email,phone,availability,status,skills)
               VALUES(44,'Migration QA Volunteer','Volunteer','','','Weekdays','Active','Packing')"""
        )
        db.execute(
            """INSERT INTO donors(id,name,donor_type,email,phone,contribution,amount,last_gift,notes)
               VALUES(45,'Migration QA Donor','Individual','','','Food',25,'2026-12-01','Fictional test record')"""
        )
        db.execute(
            """INSERT INTO messages(id,kind,recipient,subject,body,status,created_at,approved_by,approved_at)
               VALUES(46,'email','qa@example.invalid','Migration test','Fictional body','Draft','2026-12-01','','')"""
        )
        db.execute(
            """INSERT INTO movements(id,item_id,delta,reason,note,created_at)
               VALUES(47,43,7,'Opening balance','Migration fixture','2026-12-01')"""
        )
        db.execute(
            """INSERT INTO shifts(id,person_id,title,shift_date,start_time,end_time,location,status)
               VALUES(48,44,'Packing','2026-12-10','09:00','12:00','QA','Scheduled')"""
        )
        db.execute(
            "INSERT INTO sessions(token_hash,user_id,expires,csrf) VALUES(?,?,?,?)",
            ("fictional-session-hash", 41, 2000000000.0, "fictional-csrf"),
        )
        db.execute(
            "INSERT INTO audit_log(id,user_id,action,detail,created_at) VALUES(49,41,?,?,?)",
            ("MIGRATION_TEST", "Fictional migration fixture", "2026-12-01"),
        )


def set_rls(db, enabled: bool) -> None:
    for table in TABLES[1:]:
        db.execute(sql.SQL("ALTER TABLE {} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(table)))
        db.execute(sql.SQL("ALTER TABLE {} " + ("ENABLE" if enabled else "DISABLE") + " ROW LEVEL SECURITY").format(sql.Identifier(table)))
        if enabled:
            db.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table)))


def clear_target(url: str) -> None:
    with psycopg.connect(url) as db:
        set_rls(db, False)
        for extra in ("attention_dismissals", "knowledge_documents", "nl_action_drafts"):
            db.execute(sql.SQL("ALTER TABLE {} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(extra)))
            db.execute(sql.SQL("ALTER TABLE {} DISABLE ROW LEVEL SECURITY").format(sql.Identifier(extra)))
            db.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier(extra)))
            db.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(extra)))
            db.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(sql.Identifier(extra)))
        db.execute("DELETE FROM organization_memberships")
        for table in reversed(TABLES):
            if table == "audit_log":
                # Audit rows are append-only; TRUNCATE is reserved for this
                # disposable integration database reset, not application code.
                db.execute("TRUNCATE TABLE audit_log RESTART IDENTITY")
            else:
                db.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier(table)))
        set_rls(db, True)


def counts(url: str) -> dict[str, int]:
    with psycopg.connect(url, row_factory=psycopg.rows.dict_row) as db:
        set_rls(db, False)
        result = {
            table: db.execute(sql.SQL("SELECT COUNT(*) AS n FROM {}").format(sql.Identifier(table))).fetchone()["n"]
            for table in TABLES
        }
        set_rls(db, True)
        return result


def alternate_database_url(url: str, database: str) -> str:
    parsed = urlsplit(url)
    return urlunsplit((parsed.scheme, parsed.netloc, "/" + database, parsed.query, parsed.fragment))


def verify_backup_restore(url: str, temp: Path) -> None:
    key = Fernet.generate_key().decode("ascii")
    os.environ["BACKUP_ENCRYPTION_KEY"] = key
    backup = temp / "harborlight-postgres-test.enc"
    create_pg_backup(os.getenv("BACKUP_DATABASE_URL", url), backup, pg_dump_bin=os.getenv("PG_DUMP_BIN", "pg_dump"))
    assert backup.is_file() and backup.stat().st_size > 0
    assert b"PGDMP" not in backup.read_bytes()

    restore_name = "harborlight_restore_qa"
    restore_url = alternate_database_url(url, restore_name)
    admin_url = alternate_database_url(url, "postgres")
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(restore_name)))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(restore_name)))
    try:
        restore_pg_backup(backup, restore_url, confirm=True, pg_restore_bin=os.getenv('PG_RESTORE_BIN', 'pg_restore'))
        assert counts(restore_url) == counts(url)
        with psycopg.connect(restore_url, row_factory=psycopg.rows.dict_row) as restored:
            restored.execute("SELECT set_config('app.current_org_id','1',true)")
            item = restored.execute("SELECT quantity FROM inventory WHERE id=43").fetchone()
            assert item["quantity"] == 7, item
            next_id = restored.execute(
                "INSERT INTO donors(name,org_id) VALUES('Sequence verification',1) RETURNING id"
            ).fetchone()["id"]
            assert next_id > 45, next_id
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(restore_name)))


def main() -> None:
    url = require_disposable_target()
    _ensure_target_schema(url)
    clear_target(url)
    with tempfile.TemporaryDirectory(prefix="harborlight-migration-qa-") as directory:
        temp = Path(directory)
        bad_source = temp / "invalid-source.sqlite"
        create_source(bad_source, invalid=True)
        try:
            migrate_sqlite_to_postgres(bad_source, url)
            raise AssertionError("Invalid source data should fail PostgreSQL type validation.")
        except psycopg.DataError:
            pass
        assert counts(url) == {"organizations": 1, **{table: 0 for table in TABLES if table != "organizations"}}, "Failed migration left partial rows in PostgreSQL."

        source = temp / "source.sqlite"
        create_source(source)
        backup_key = Fernet.generate_key()
        os.environ["BACKUP_ENCRYPTION_KEY"] = backup_key.decode("ascii")
        encrypted_source_backup = temp / "source-pre-migration.enc"
        create_backup(source, encrypted_source_backup)
        validate_encrypted_source_backup(encrypted_source_backup, source, backup_key)
        with sqlite3.connect(source) as source_db:
            source_db.execute("UPDATE requests SET name='Tampered fixture' WHERE id=42")
        try:
            validate_encrypted_source_backup(encrypted_source_backup, source, backup_key)
            raise AssertionError("A same-count backup with different source content must be rejected.")
        except ValueError as exc:
            assert "content differs" in str(exc)
        with sqlite3.connect(source) as source_db:
            source_db.execute("UPDATE requests SET name='Migration Test Household' WHERE id=42")
        validate_encrypted_source_backup(encrypted_source_backup, source, backup_key)
        dry_run = migrate_sqlite_to_postgres(source, url, dry_run=True)
        assert dry_run["status"] == "dry_run" and dry_run["total_rows"] == sum(dry_run["tables"].values()), dry_run
        assert all(dry_run["tables"][table] == 0 for table in OPTIONAL_TABLES)
        manifest = temp / "migration-manifest.json"
        result = migrate_sqlite_to_postgres(source, url, manifest_path=manifest)
        assert result["total_rows"] == sum(result["tables"].values()), result
        assert manifest.is_file()
        # Verify actual source row counts rather than assuming one fixture per table.
        with sqlite3.connect(source) as source_db:
            present = {r[0] for r in source_db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            expected = {table: source_db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] if table in present else 0 for table in TABLES}
        assert dry_run["tables"] == expected, (dry_run["tables"], expected)
        assert result["tables"] == expected, (result["tables"], expected)
        assert counts(url) == expected, (counts(url), expected)
        with psycopg.connect(url, row_factory=psycopg.rows.dict_row) as db:
            db.execute("SELECT set_config('app.current_org_id','1',true)")
            assert db.execute("SELECT name FROM requests WHERE id=42").fetchone()["name"] == "Migration Test Household"
            assert db.execute("SELECT person_id FROM shifts WHERE id=48").fetchone()["person_id"] == 44
            assert db.execute("SELECT item_id FROM movements WHERE id=47").fetchone()["item_id"] == 43
            next_id = db.execute("INSERT INTO donors(name,org_id) VALUES('Sequence verification',1) RETURNING id").fetchone()["id"]
            assert next_id > 45, next_id
        try:
            migrate_sqlite_to_postgres(source, url)
            raise AssertionError("A second migration into a non-empty target must be refused.")
        except ValueError as exc:
            assert "not empty" in str(exc)
        expected_after_insert = dict(expected)
        expected_after_insert["donors"] += 1
        assert counts(url) == expected_after_insert, (counts(url), expected_after_insert)
        verify_backup_restore(url, temp)

    print("PASS PostgreSQL migration/recovery: dry-run, source integrity, atomic rollback, all-table copy, relationships, sequence reset, non-empty target protection, encrypted pg_dump/pg_restore round-trip")


if __name__ == "__main__":
    main()
