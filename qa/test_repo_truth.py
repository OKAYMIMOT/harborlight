"""Unit tests for PR 1.8 — Repository truth over assumptions."""
from __future__ import annotations

import gc
import json
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from repo_truth import CANONICAL_STATUSES


@pytest.fixture()
def truth_env(monkeypatch):
    tmp = tempfile.TemporaryDirectory(prefix="hl-pr18-", ignore_cleanup_errors=True)
    db_path = str(Path(tmp.name) / "pr18.db")

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", db_path)
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@harborlight.local")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123!")
    # Ensure external providers are unset so simulated/fallback truth is verified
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
        if mod in ("main", "repo_truth"):
            saved_modules[mod] = sys.modules.pop(mod)

    import main as hl

    client = TestClient(hl.app)
    try:
        yield hl, client
    finally:
        client.close()
        for mod in ("main", "repo_truth"):
            sys.modules.pop(mod, None)
        sys.modules.update(saved_modules)
        gc.collect()
        tmp.cleanup()


def _login_admin(client: TestClient) -> dict:
    resp = client.post(
        "/api/auth/login",
        json={"email": "admin@harborlight.local", "password": "AdminPass123!"},
    )
    assert resp.status_code == 200, resp.text
    return {"X-CSRF-Token": resp.json()["csrf_token"]}


def test_truth_endpoints_require_authentication(truth_env):
    _, client = truth_env
    assert client.get("/api/platform/truth").status_code == 401
    assert client.get("/api/platform/truth/defects").status_code == 401


def test_truth_endpoint_reports_accurate_runtime_and_capabilities(truth_env):
    _, client = truth_env
    _login_admin(client)

    resp = client.get("/api/platform/truth")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    runtime = body["runtime"]
    assert runtime["app_env"] == "test"
    assert runtime["database_backend"] == "sqlite"
    assert runtime["auth_enabled"] is True
    assert runtime["email_delivery_mode"] == "simulated"
    assert runtime["sms_delivery_mode"] == "simulated"
    assert runtime["ai_provider_mode"] == "deterministic_fallback"
    assert runtime["mounted_api_route_count"] > 10
    assert runtime["docs_truth_present"] is True

    capabilities = body["capabilities"]
    assert len(capabilities) >= 10
    by_id = {c["id"]: c for c in capabilities}
    for cap in capabilities:
        assert cap["status"] in CANONICAL_STATUSES

    # SMS and email must not be falsely reported as live or production_ready
    assert by_id["communications-sms"]["status"] == "simulated"
    assert by_id["communications-email"]["status"] == "simulated"
    assert by_id["production-certification"]["status"] == "blocked"
    assert by_id["repository-truth-registry"]["route_verified"] is True

    # Summary counts must reconcile with capabilities and defects
    assert body["summary"]["total_capabilities"] == len(capabilities)
    assert body["summary"]["open_defects"] == sum(1 for d in body["defects"] if d["status"] == "open")


def test_truth_endpoint_never_leaks_secrets(truth_env, monkeypatch):
    _, client = truth_env
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-gemini-key-999")
    _login_admin(client)

    resp = client.get("/api/platform/truth")
    assert resp.status_code == 200
    raw = json.dumps(resp.json())

    assert "super-secret-gemini-key-999" not in raw
    assert "AdminPass123!" not in raw
    assert resp.json()["runtime"]["ai_provider_mode"] == "configured"


def test_defects_endpoint_filters_by_severity_and_status(truth_env):
    _, client = truth_env
    _login_admin(client)

    all_resp = client.get("/api/platform/truth/defects")
    assert all_resp.status_code == 200
    all_body = all_resp.json()
    assert all_body["count"] == len(all_body["defects"])
    assert all_body["count"] >= 4

    high_resp = client.get("/api/platform/truth/defects?severity=high&status=open")
    assert high_resp.status_code == 200
    high_body = high_resp.json()
    assert high_body["count"] >= 1
    assert all(d["severity"] == "high" and d["status"] == "open" for d in high_body["defects"])
