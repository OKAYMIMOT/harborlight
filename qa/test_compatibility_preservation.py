"""PR 1.9 tests: Preserve before replacing — API contracts, schema guard, and compatibility layer."""
import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    return TestClient(main.app)


def test_api_contracts_are_preserved(client):
    res = client.get("/api/compatibility/contracts")
    assert res.status_code == 200
    body = res.json()
    assert body["all_preserved"] is True
    assert body["missing_count"] == 0
    assert body["preserved_count"] == body["total_contracts"]
    paths = {(c["method"], c["path"]) for c in body["contracts"]}
    assert ("GET", "/api/health") in paths
    assert ("GET", "/api/requests") in paths
    assert ("GET", "/api/inventory") in paths


def test_schema_preservation_verifies_core_tables_and_tenant_columns(client):
    res = client.get("/api/compatibility/schema")
    assert res.status_code == 200
    body = res.json()
    assert body["all_preserved"] is True
    assert body["missing"] == []
    tables = {t["table"]: t for t in body["tables"]}
    assert tables["requests"]["preserved"] is True
    assert tables["inventory"]["preserved"] is True
    assert tables["audit_log"]["preserved"] is True


def test_compatibility_aliases_and_v1_endpoints(client):
    aliases_res = client.get("/api/compatibility/aliases")
    assert aliases_res.status_code == 200
    aliases = aliases_res.json()["aliases"]
    assert any(a["alias"] == "/api/v1/health" for a in aliases)

    v1_health = client.get("/api/v1/health")
    assert v1_health.status_code == 200
    assert v1_health.headers.get("X-Harborlight-Compat-Layer") == "preserved"
    assert v1_health.json()["status"] == "ok"

    v1_status = client.get("/api/v1/status")
    assert v1_status.status_code == 200
    assert v1_status.headers.get("X-Harborlight-Compat-Layer") == "preserved"
    status_body = v1_status.json()
    assert status_body["contracts_preserved"] is True
    assert status_body["schema_preserved"] is True


def test_migration_policy_blocks_unplanned_destructive_changes(client):
    # Rewrite from scratch is always prohibited
    rewrite = client.post(
        "/api/compatibility/check-migration",
        json={"operation": "rewrite_from_scratch", "target": "main.py"},
    )
    assert rewrite.status_code == 200
    assert rewrite.json()["allowed"] is False
    assert len(rewrite.json()["violations"]) >= 1

    # Unplanned drop_column without migration_plan_id or rollback_strategy is blocked
    unplanned = client.post(
        "/api/compatibility/check-migration",
        json={"operation": "drop_column", "target": "requests.notes"},
    )
    assert unplanned.status_code == 200
    assert unplanned.json()["allowed"] is False
    assert len(unplanned.json()["violations"]) == 2

    # Removing an endpoint without a compatibility layer is blocked even with a plan
    no_compat = client.post(
        "/api/compatibility/check-migration",
        json={
            "operation": "remove_endpoint",
            "target": "/api/donors",
            "migration_plan_id": "MIG-2026-09",
            "rollback_strategy": "Re-mount legacy router",
            "compatibility_layer": False,
        },
    )
    assert no_compat.status_code == 200
    assert no_compat.json()["allowed"] is False

    # Planned migration with rollback strategy and compatibility layer is allowed
    planned = client.post(
        "/api/compatibility/check-migration",
        json={
            "operation": "remove_endpoint",
            "target": "/api/donors",
            "migration_plan_id": "MIG-2026-09",
            "rollback_strategy": "Re-mount legacy router",
            "compatibility_layer": True,
        },
    )
    assert planned.status_code == 200
    assert planned.json()["allowed"] is True
    assert planned.json()["violations"] == []

    # Additive non-destructive change is allowed directly
    additive = client.post(
        "/api/compatibility/check-migration",
        json={"operation": "add_column", "target": "requests.priority_score"},
    )
    assert additive.status_code == 200
    assert additive.json()["allowed"] is True
