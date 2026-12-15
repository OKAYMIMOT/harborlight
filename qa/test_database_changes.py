"""Tests for PR 1.14 — Database changes governance."""
from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

import database_changes as dc
import main


def test_default_migration_registry_is_valid():
    result = dc.validate_migration_registry()
    assert result["valid"] is True
    assert result["errors"] == []
    assert result["count"] >= 2


def test_validate_migration_registry_catches_ordering_and_rollback_errors():
    bad = (
        dc.MigrationSpec(
            version="0002_second",
            name="Second",
            description="Out of order",
            up_sql="CREATE TABLE t1 (id INTEGER PRIMARY KEY);",
            down_sql="",  # missing rollback for reversible migration
            reversible=True,
        ),
        dc.MigrationSpec(
            version="0001_first",
            name="First",
            description="Out of order",
            up_sql="CREATE TABLE t2 (id INTEGER PRIMARY KEY);",
            down_sql="DROP TABLE t2;",
            reversible=True,
        ),
    )
    result = dc.validate_migration_registry(bad)
    assert result["valid"] is False
    assert any("missing down_sql" in e for e in result["errors"])
    assert any("out of order" in e for e in result["errors"])


def test_apply_idempotent_checksum_drift_and_rollback_sqlite():
    conn = sqlite3.connect(":memory:")
    try:
        first_run = dc.apply_migrations_sqlite(conn)
        assert first_run["applied"] == [m.version for m in dc.MIGRATION_REGISTRY]
        assert first_run["skipped"] == []
        assert first_run["postgres_verification_required"] is True

        # Idempotent re-run skips already-applied migrations
        second_run = dc.apply_migrations_sqlite(conn)
        assert second_run["applied"] == []
        assert second_run["skipped"] == [m.version for m in dc.MIGRATION_REGISTRY]

        # Checksum drift raises ValueError
        drifted = (
            dc.MigrationSpec(
                version=dc.MIGRATION_REGISTRY[0].version,
                name=dc.MIGRATION_REGISTRY[0].name,
                description="Modified SQL",
                up_sql="CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY);",
                down_sql="DROP TABLE IF EXISTS schema_migrations;",
            ),
        )
        with pytest.raises(ValueError, match="Checksum drift"):
            dc.apply_migrations_sqlite(conn, migrations=drifted)

        # Rollback of 0002 removes db_change_audit_log and updates ledger
        rb = dc.rollback_migration_sqlite(conn, dc.MIGRATION_REGISTRY[1])
        assert rb["rolled_back"] is True
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='db_change_audit_log'"
        ).fetchone()
        assert exists is None
    finally:
        conn.close()


def test_failed_migration_rolls_back_atomically():
    conn = sqlite3.connect(":memory:")
    try:
        failing = (
            dc.MigrationSpec(
                version="0001_atomic_fail",
                name="Atomic failure test",
                description="First statement succeeds, second fails",
                up_sql=(
                    "CREATE TABLE partial_table (id INTEGER PRIMARY KEY);"
                    "INSERT INTO nonexistent_table (id) VALUES (1);"
                ),
                down_sql="DROP TABLE IF EXISTS partial_table;",
            ),
        )
        with pytest.raises(sqlite3.OperationalError):
            dc.apply_migrations_sqlite(conn, migrations=failing)

        # partial_table must NOT exist because the transaction rolled back
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='partial_table'"
        ).fetchone()
        assert exists is None
    finally:
        conn.close()


def test_runtime_ddl_scanner_flags_route_handlers_only():
    source = '''
from fastapi import APIRouter
router = APIRouter()

def migration_helper(db):
    db.execute("CREATE TABLE IF NOT EXISTS helper_ok (id INTEGER PRIMARY KEY)")

@router.post("/bad-endpoint")
def bad_handler(db):
    db.execute("ALTER TABLE requests ADD COLUMN rogue TEXT")
    return {"ok": True}

@router.get("/good-endpoint")
def good_handler(db):
    return db.execute("SELECT id FROM requests").fetchall()
'''
    violations = dc.scan_runtime_ddl_violations(source, filename="sample.py")
    assert len(violations) == 1
    assert violations[0]["handler"] == "bad_handler"
    assert violations[0]["ddl"] == "ALTER TABLE"


def test_verify_runtime_role_permissions():
    good = dc.verify_runtime_role_permissions(
        {
            "role_name": "harborlight_app",
            "rolsuper": False,
            "rolbypassrls": False,
            "rolcreatedb": False,
            "rolcreaterole": False,
            "owns_tables": False,
            "privileges": ["SELECT", "INSERT", "UPDATE", "DELETE"],
        }
    )
    assert good["compliant"] is True
    assert good["violations"] == []

    bad = dc.verify_runtime_role_permissions(
        {
            "role_name": "harborlight_unsafe",
            "rolsuper": False,
            "rolbypassrls": True,
            "owns_tables": True,
            "privileges": ["SELECT", "CREATE", "DROP"],
        }
    )
    assert bad["compliant"] is False
    assert len(bad["violations"]) == 3


def test_audit_schema_constraints_sqlite():
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            """
            CREATE TABLE orgs (
                id INTEGER PRIMARY KEY,
                slug TEXT NOT NULL UNIQUE
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE items (
                id INTEGER PRIMARY KEY,
                org_id INTEGER NOT NULL REFERENCES orgs(id),
                qty INTEGER NOT NULL CHECK (qty >= 0)
            )
            """
        )
        report = dc.audit_schema_constraints_sqlite(conn)
        assert report["foreign_keys_enabled"] is True
        assert report["table_count"] == 2
        items_row = next(t for t in report["tables"] if t["table"] == "items")
        assert items_row["foreign_key_count"] == 1
        assert items_row["check_constraint_count"] == 1
        assert items_row["org_id_indexed"] is False
        assert any("org_id column without an index" in w for w in report["warnings"])
    finally:
        conn.close()


def test_sqlite_postgres_parity_checker():
    bad_sql = "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, ts DATETIME); INSERT OR IGNORE INTO t VALUES (1, strftime('%s', 'now'));"
    res = dc.check_sqlite_postgres_parity(bad_sql)
    assert res["portable"] is False
    codes = {f["code"] for f in res["findings"]}
    assert {"sqlite_autoincrement", "untyped_datetime", "sqlite_insert_or_ignore", "sqlite_strftime"} <= codes

    good_sql = "INSERT INTO items (id, org_id, qty) VALUES (1, 1, 5) ON CONFLICT (id) DO NOTHING;"
    ok = dc.check_sqlite_postgres_parity(good_sql)
    assert ok["portable"] is True
    assert ok["findings"] == []


def test_database_changes_api_endpoints_mounted():
    from fastapi import FastAPI

    # 1. Verify all PR 1.14 routes are mounted in main.app and auth-protected
    assert hasattr(main, "database_changes_router")
    router_paths = {getattr(r, "path", "") for r in main.database_changes_router.routes}
    expected_paths = {
        "/api/database-changes/summary",
        "/api/database-changes/migrations",
        "/api/database-changes/constraints",
        "/api/database-changes/check-ddl",
        "/api/database-changes/verify-role",
    }
    assert expected_paths <= router_paths

    # Unauthenticated request to main.app must be blocked (401)
    main_client = TestClient(main.app)
    assert main_client.get("/api/database-changes/summary").status_code == 401

    # 2. Exercise router handlers directly via isolated FastAPI app
    test_app = FastAPI()
    test_app.include_router(dc.router)
    client = TestClient(test_app)

    r_summary = client.get("/api/database-changes/summary")
    assert r_summary.status_code == 200
    assert r_summary.json()["pr"] == "PR 1.14"
    assert r_summary.json()["migration_registry_valid"] is True

    r_migrations = client.get("/api/database-changes/migrations")
    assert r_migrations.status_code == 200
    assert r_migrations.json()["validation"]["valid"] is True

    r_ddl = client.post(
        "/api/database-changes/check-ddl",
        json={
            "python_source": "@app.post('/x')\ndef h():\n    return 'CREATE TABLE x (id INT)'\n",
            "sql_text": "SELECT * FROM items;",
        },
    )
    assert r_ddl.status_code == 200
    body = r_ddl.json()
    assert body["runtime_ddl_compliant"] is False
    assert body["sqlite_postgres_parity"]["portable"] is True

    r_role = client.post(
        "/api/database-changes/verify-role",
        json={
            "role_name": "harborlight_runtime",
            "rolsuper": False,
            "rolbypassrls": False,
            "privileges": ["SELECT", "INSERT", "UPDATE", "DELETE"],
        },
    )
    assert r_role.status_code == 200
    assert r_role.json()["compliant"] is True
