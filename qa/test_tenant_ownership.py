"""Unit and API tests for PR 1.13 — Tenant ownership."""
from __future__ import annotations

import os
import sqlite3
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

os.environ.setdefault("HARBORLIGHT_AUTH_DISABLED", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import app
from tenant_ownership import (
    TABLE_OWNERSHIP_REGISTRY,
    assert_record_ownership,
    audit_sqlite_tenant_ownership,
    filter_records_by_tenant,
    generate_forced_rls_sql,
    get_tenant_owned_tables,
    require_tenant_id,
    router as tenant_ownership_router,
    stamp_tenant_ownership,
    verify_runtime_role_restrictions,
)


def test_registry_separates_tenant_and_global_tables():
    assert TABLE_OWNERSHIP_REGISTRY["organizations"].scope == "global_system"
    assert TABLE_OWNERSHIP_REGISTRY["organizations"].requires_forced_rls is False
    assert TABLE_OWNERSHIP_REGISTRY["requests"].scope == "tenant_owned"
    assert TABLE_OWNERSHIP_REGISTRY["requests"].requires_forced_rls is True
    assert TABLE_OWNERSHIP_REGISTRY["requests"].tenant_column == "org_id"
    assert len(get_tenant_owned_tables()) >= 15


def test_require_tenant_id_validation():
    assert require_tenant_id(1) == 1
    assert require_tenant_id(42) == 42
    for bad in (None, 0, -1, True, False, "1"):
        with pytest.raises(ValueError):
            require_tenant_id(bad)


def test_assert_record_ownership_enforces_explicit_org_id():
    assert assert_record_ownership({"id": 10, "org_id": 7}, 7) == 7

    with pytest.raises(PermissionError, match="missing explicit tenant ownership"):
        assert_record_ownership({"id": 10}, 7)

    with pytest.raises(PermissionError, match="missing explicit tenant ownership"):
        assert_record_ownership({"id": 10, "org_id": None}, 7)

    with pytest.raises(PermissionError, match="Cross-tenant ownership violation"):
        assert_record_ownership({"id": 10, "org_id": 8}, 7)


def test_stamp_tenant_ownership_prevents_cross_tenant_overwrite():
    stamped = stamp_tenant_ownership({"name": "Pantry Box"}, 3)
    assert stamped == {"name": "Pantry Box", "org_id": 3}

    same = stamp_tenant_ownership({"name": "Pantry Box", "org_id": 3}, 3)
    assert same["org_id"] == 3

    with pytest.raises(PermissionError, match="already owned by"):
        stamp_tenant_ownership({"name": "Pantry Box", "org_id": 9}, 3)


def test_filter_records_by_tenant_drops_foreign_and_orphan_records():
    rows = [
        {"id": 1, "org_id": 2},
        {"id": 2, "org_id": 5},
        {"id": 3},
        {"id": 4, "org_id": None},
        {"id": 5, "org_id": True},
        {"id": 6, "org_id": 2},
    ]
    filtered = filter_records_by_tenant(rows, 2)
    assert [r["id"] for r in filtered] == [1, 6]


def test_generate_forced_rls_sql_contains_enable_force_and_policy():
    sql = generate_forced_rls_sql(["requests", "donations"])
    assert "ALTER TABLE requests ENABLE ROW LEVEL SECURITY;" in sql
    assert "ALTER TABLE requests FORCE ROW LEVEL SECURITY;" in sql
    assert "CREATE POLICY requests_tenant_isolation ON requests" in sql
    assert "USING (org_id = NULLIF(current_setting('app.current_org_id', true), '')::bigint)" in sql
    assert "WITH CHECK (org_id = NULLIF(current_setting('app.current_org_id', true), '')::bigint)" in sql
    assert "ALTER TABLE donations FORCE ROW LEVEL SECURITY;" in sql

    with pytest.raises(ValueError, match="global_system"):
        generate_forced_rls_sql(["organizations"])

    with pytest.raises(ValueError, match="Invalid SQL identifier"):
        generate_forced_rls_sql(["requests; DROP TABLE users;--"])


def test_verify_runtime_role_restrictions():
    ok = verify_runtime_role_restrictions(
        {
            "rolname": "harborlight_app",
            "rolsuper": False,
            "rolbypassrls": False,
            "rolcreaterole": False,
            "rolcreatedb": False,
        }
    )
    assert ok["compliant"] is True
    assert ok["violations"] == []

    bad = verify_runtime_role_restrictions(
        {
            "rolname": "postgres",
            "rolsuper": True,
            "rolbypassrls": True,
            "rolcreaterole": False,
            "rolcreatedb": False,
        }
    )
    assert bad["compliant"] is False
    assert len(bad["violations"]) == 2


def test_audit_sqlite_tenant_ownership_compliant_and_violations():
    conn = sqlite3.connect(":memory:")
    cur = conn.cursor()
    cur.execute("CREATE TABLE organizations (id INTEGER PRIMARY KEY, name TEXT)")
    cur.execute("CREATE TABLE requests (id INTEGER PRIMARY KEY, name TEXT, org_id INTEGER NOT NULL)")
    cur.execute("INSERT INTO organizations (id, name) VALUES (1, 'Harborlight')")
    cur.execute("INSERT INTO requests (id, name, org_id) VALUES (1, 'Alice', 1)")
    conn.commit()

    clean = audit_sqlite_tenant_ownership(conn)
    assert clean["compliant"] is True
    assert clean["compliant_tenant_tables"] == ["requests"]
    assert clean["global_tables_present"] == ["organizations"]

    # Introduce violations: missing org_id column, orphan NULL row, unregistered table
    cur.execute("CREATE TABLE donors (id INTEGER PRIMARY KEY, name TEXT)")
    cur.execute("CREATE TABLE donations (id INTEGER PRIMARY KEY, org_id INTEGER)")
    cur.execute("INSERT INTO donations (id, org_id) VALUES (1, NULL)")
    cur.execute("CREATE TABLE shadow_table (id INTEGER PRIMARY KEY)")
    conn.commit()

    dirty = audit_sqlite_tenant_ownership(conn)
    assert dirty["compliant"] is False
    assert "donors" in dirty["missing_tenant_column"]
    assert dirty["orphan_row_counts"].get("donations") == 1
    assert "shadow_table" in dirty["unregistered_tables"]
    conn.close()


def test_tenant_ownership_router_mounted_and_auth_protected():
    mounted_paths = set(app.openapi()["paths"].keys())
    assert "/api/tenant-ownership/registry" in mounted_paths
    assert "/api/tenant-ownership/audit" in mounted_paths
    assert "/api/tenant-ownership/rls-sql" in mounted_paths
    assert "/api/tenant-ownership/verify-role" in mounted_paths
    assert "/api/tenant-ownership/verify-record" in mounted_paths

    main_client = TestClient(app)
    unauth = main_client.get("/api/tenant-ownership/registry")
    assert unauth.status_code == 401


def test_tenant_ownership_api_endpoints():
    test_app = FastAPI()
    test_app.include_router(tenant_ownership_router)
    client = TestClient(test_app)

    reg = client.get("/api/tenant-ownership/registry")
    assert reg.status_code == 200
    body = reg.json()
    assert body["tenant_column"] == "org_id"
    assert body["tenant_owned_count"] >= 15

    rls = client.get("/api/tenant-ownership/rls-sql", params={"table": "requests"})
    assert rls.status_code == 200
    assert "FORCE ROW LEVEL SECURITY" in rls.json()["sql"]

    bad_rls = client.get("/api/tenant-ownership/rls-sql", params={"table": "organizations"})
    assert bad_rls.status_code == 400

    role_ok = client.post(
        "/api/tenant-ownership/verify-role",
        json={"rolname": "harborlight_app", "rolsuper": False, "rolbypassrls": False},
    )
    assert role_ok.status_code == 200
    assert role_ok.json()["compliant"] is True

    role_bad = client.post(
        "/api/tenant-ownership/verify-role",
        json={"rolname": "admin_role", "rolbypassrls": True},
    )
    assert role_bad.status_code == 200
    assert role_bad.json()["compliant"] is False

    rec_ok = client.post(
        "/api/tenant-ownership/verify-record",
        json={"active_org_id": 4, "record": {"id": 100, "org_id": 4}},
    )
    assert rec_ok.status_code == 200
    assert rec_ok.json()["verified"] is True

    rec_bad = client.post(
        "/api/tenant-ownership/verify-record",
        json={"active_org_id": 4, "record": {"id": 100, "org_id": 9}},
    )
    assert rec_bad.status_code == 403
