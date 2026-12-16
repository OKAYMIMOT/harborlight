"""Unit & regression tests for PR 1.15 (PR A2) — Repository capability and regression audit."""
from __future__ import annotations

import gc
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from capability_audit import AUDIT_STATUSES, REPO_ROOT, REQUIRED_AUDIT_DOMAINS


@pytest.fixture()
def audit_env(monkeypatch):
    tmp = tempfile.TemporaryDirectory(prefix="hl-pr115-", ignore_cleanup_errors=True)
    db_path = str(Path(tmp.name) / "pr115.db")

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", db_path)
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@harborlight.local")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123!")

    # Ensure external provider credentials are unset so partial/simulated status is accurately verified
    for env_key in (
        "SMTP_HOST",
        "RESEND_API_KEY",
        "POSTMARK_API_TOKEN",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_FROM_NUMBER",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(env_key, raising=False)

    saved_modules = {}
    for mod in list(sys.modules):
        if mod in ("main", "capability_audit"):
            saved_modules[mod] = sys.modules.pop(mod)

    import main as hl

    client = TestClient(hl.app)
    try:
        yield hl, client
    finally:
        client.close()
        for mod in ("main", "capability_audit"):
            sys.modules.pop(mod, None)
        sys.modules.update(saved_modules)
        gc.collect()
        tmp.cleanup()


def _login_admin(client: TestClient) -> dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"email": "admin@harborlight.local", "password": "AdminPass123!"},
    )
    assert resp.status_code == 200, resp.text
    return {"X-CSRF-Token": resp.json()["csrf_token"]}


def test_audit_endpoints_require_authentication(audit_env):
    _, client = audit_env
    assert client.get("/api/audit/capabilities").status_code == 401
    assert client.get("/api/audit/limitations").status_code == 401
    assert client.get("/api/audit/demo-readiness").status_code == 401


def test_capability_matrix_covers_all_required_domains_and_fields(audit_env):
    _, client = audit_env
    _login_admin(client)

    resp = client.get("/api/audit/capabilities")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["pr"] == "PR 1.15 (PR A2)"
    assert body["total_domains"] >= len(REQUIRED_AUDIT_DOMAINS)
    assert body["mounted_api_route_count"] > 20

    caps = body["capabilities"]
    by_id = {c["id"]: c for c in caps}

    for domain_id in REQUIRED_AUDIT_DOMAINS:
        assert domain_id in by_id, f"Missing required audit domain: {domain_id}"

    required_keys = {
        "id",
        "name",
        "workflow",
        "ui_route",
        "api_routes",
        "db_tables",
        "roles",
        "integrations",
        "automated_tests",
        "manual_steps",
        "status",
        "evidence",
    }
    for cap in caps:
        assert required_keys.issubset(cap.keys())
        assert cap["status"] in AUDIT_STATUSES
        assert cap["evidence"]["files_present"] is True, f"Missing evidence files for {cap['id']}"
        assert len(cap["manual_steps"]) >= 1
        assert len(cap["automated_tests"]) >= 1

    # Simulated / unconfigured external dependencies must NOT be falsely marked verified
    assert by_id["communications_consent"]["status"] == "partial"
    assert by_id["ai_functions"]["status"] == "partial"
    assert by_id["database_migrations_backup_storage"]["status"] == "partial"


def test_limitations_register_tracks_reproducible_steps_and_duplicates(audit_env):
    _, client = audit_env
    _login_admin(client)

    resp = client.get("/api/audit/limitations")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["limitation_count"] >= 4
    assert body["duplicate_area_count"] >= 5

    for lim in body["limitations"]:
        assert lim["id"].startswith("LIM-")
        assert len(lim["reproducible_steps"]) >= 1

    dup_areas = {d["area"] for d in body["duplicate_implementations"]}
    assert "Intake & Households" in dup_areas
    assert "Fulfillment & Distribution" in dup_areas
    assert "Communications" in dup_areas


def test_demo_readiness_and_required_docs_present(audit_env):
    _, client = audit_env
    _login_admin(client)

    resp = client.get("/api/audit/demo-readiness")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["verdict"] == "ready_for_local_demo"
    assert body["production_certified"] is False
    assert body["runtime"]["database_backend"] == "sqlite"
    assert body["runtime"]["email_delivery_mode"] == "simulated"
    assert body["runtime"]["sms_delivery_mode"] == "simulated"
    assert body["runtime"]["ai_provider_mode"] == "deterministic_fallback"
    assert set(body["simulated_integrations"]) == {"email", "sms", "ai_llm"}
    assert all(body["docs_present"].values())

    for doc_rel in (
        "docs/CAPABILITY_MATRIX.md",
        "docs/KNOWN_LIMITATIONS.md",
        "docs/DEMO_READINESS.md",
    ):
        doc_path = REPO_ROOT / doc_rel
        assert doc_path.exists(), f"Missing required doc: {doc_rel}"
        assert len(doc_path.read_text(encoding="utf-8")) > 200


def test_core_regression_smoke_checks(audit_env):
    """Regression coverage for core existing capabilities (health, auth, intake, inventory, reports)."""
    _, client = audit_env
    assert client.get("/api/health").status_code == 200

    headers = _login_admin(client)
    assert client.get("/api/auth/me").status_code == 200

    req_resp = client.post(
        "/api/requests",
        json={"name": "Audit Regression Household", "need": "Groceries", "household": 3},
        headers=headers,
    )
    assert req_resp.status_code == 200, req_resp.text

    inv_resp = client.post(
        "/api/inventory",
        json={"name": "Audit Oats", "category": "Dry goods", "quantity": 10, "unit": "boxes", "reorder_at": 2},
        headers=headers,
    )
    assert inv_resp.status_code == 200, inv_resp.text

    rep_resp = client.get("/api/report")
    assert rep_resp.status_code == 200, rep_resp.text
