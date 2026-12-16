"""Tests for PR 1.30 (PR D3) — Production observability and configuration."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import main
import production_observability as obs


def _get_client() -> TestClient:
    return TestClient(main.app)


def _login_admin(client: TestClient) -> dict[str, str]:
    """Authenticate as admin (using demo login in dev mode) and return CSRF headers."""
    r = client.post("/api/auth/demo-login")
    if r.status_code == 200:
        data = r.json()
        csrf = data.get("csrf_token") or data.get("csrf") or ""
        if not csrf:
            me = client.get("/api/auth/me")
            if me.status_code == 200:
                me_data = me.json()
                csrf = me_data.get("csrf_token") or me_data.get("csrf") or ""
        return {"X-CSRF-Token": csrf} if csrf else {}
    return {}


def test_liveness_and_readiness_distinction():
    client = _get_client()

    live = client.get("/api/health/live")
    assert live.status_code == 200
    live_body = live.json()
    assert live_body["status"] == "live"
    assert live_body["service"] == "harborlight"
    assert isinstance(live_body["uptime_seconds"], (int, float))

    ready = client.get("/api/health/ready")
    assert ready.status_code == 200
    ready_body = ready.json()
    assert ready_body["status"] == "ready"
    assert ready_body["checks"]["database"]["connected"] is True
    assert ready_body["checks"]["migrations"]["status"] == "ok"
    assert ready_body["checks"]["migrations"]["missing_tables"] == []
    assert ready_body["checks"]["configuration"]["status"] == "ok"


def test_live_stays_200_when_database_fails_but_ready_returns_503():
    client = _get_client()

    with patch.object(main, "connect", side_effect=RuntimeError("database unreachable")):
        live = client.get("/api/health/live")
        assert live.status_code == 200
        assert live.json()["status"] == "live"

        ready = client.get("/api/health/ready")
        assert ready.status_code == 503
        body = ready.json()
        assert body["status"] == "not_ready"
        assert body["checks"]["database"]["connected"] is False
        assert body["checks"]["migrations"]["status"] == "unhealthy"


def test_readiness_fails_when_required_migration_tables_missing():
    client = _get_client()

    fake_missing = {
        "status": "unhealthy",
        "engine": "SQLite",
        "required_tables_count": len(obs.REQUIRED_CORE_TABLES),
        "present_tables_count": len(obs.REQUIRED_CORE_TABLES) - 1,
        "missing_tables": ["audit_log"],
    }
    with patch.object(obs, "check_migration_health", return_value=fake_missing):
        ready = client.get("/api/health/ready")
        assert ready.status_code == 503
        body = ready.json()
        assert body["status"] == "not_ready"
        assert body["checks"]["migrations"]["missing_tables"] == ["audit_log"]


def test_startup_config_validation_dev_and_production():
    dev_result = obs.validate_startup_config({"APP_ENV": "development"})
    assert dev_result["valid"] is True
    assert dev_result["environment"] == "development"
    assert dev_result["errors"] == []

    bad_prod = obs.validate_startup_config({
        "APP_ENV": "production",
        "AUTH_DISABLED": "true",
        "SEED_DEMO_DATA": "true",
    })
    assert bad_prod["valid"] is False
    assert len(bad_prod["errors"]) >= 6

    fernet_key = Fernet.generate_key().decode("ascii")
    good_prod = obs.validate_startup_config({
        "APP_ENV": "production",
        "DATABASE_URL": "postgresql://harborlight_runtime:super-secret-pass@db.example.org:5432/harborlight",
        "AUTH_DISABLED": "false",
        "COOKIE_SECURE": "true",
        "MFA_REQUIRED_FOR_ADMINS": "true",
        "SEED_DEMO_DATA": "false",
        "LOGIN_RATE_LIMIT_SECRET": "a" * 40,
        "PUBLIC_INTAKE_RATE_LIMIT_SECRET": "b" * 40,
        "MFA_ENCRYPTION_KEY": fernet_key,
        "SMTP_HOST": "smtp.example.org",
        "SMTP_FROM": "noreply@example.org",
        "APP_BASE_URL": "https://harborlight.example.org",
        "ALERT_WEBHOOK_URL": "https://hooks.example.org/alerts",
    })
    assert good_prod["valid"] is True
    assert good_prod["errors"] == []

    # Verify no raw secret values appear in validation output
    serialized = json.dumps(good_prod)
    assert "super-secret-pass" not in serialized
    assert fernet_key not in serialized
    assert ("a" * 40) not in serialized


def test_correlation_id_propagation_and_sanitization():
    client = _get_client()

    # Valid incoming correlation ID is echoed back
    resp = client.get("/api/health/live", headers={"X-Correlation-ID": "trace-abc-123"})
    assert resp.status_code == 200
    assert resp.headers.get("X-Correlation-ID") == "trace-abc-123"

    # Invalid characters in incoming header are replaced with a fresh UUID hex
    resp2 = client.get("/api/health/live", headers={"X-Correlation-ID": "bad\r\nid with spaces!"})
    assert resp2.status_code == 200
    cid = resp2.headers.get("X-Correlation-ID", "")
    assert len(cid) == 32
    assert cid.isalnum()


def test_structured_json_formatter_and_redaction():
    formatter = obs.StructuredJsonFormatter()
    record = logging.LogRecord(
        name="harborlight.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed auth for alice@example.org with Bearer my-secret-bearer-token and postgresql://user:dbpass123@host/db",
        args=(),
        exc_info=None,
    )
    record.correlation_id = "corr-999"
    record.structured_fields = {
        "password": "plain-password",
        "api_key": "sk-1234567890abcdef1234567890",
        "nested": {"ssn": "123-45-6789", "safe_count": 42},
        "note": "Contact bob@example.org or use AIzaSyA123456789012345678901234",
    }
    formatted = formatter.format(record)
    parsed = json.loads(formatted)

    assert parsed["correlation_id"] == "corr-999"
    assert parsed["password"] == "[REDACTED]"
    assert parsed["api_key"] == "[REDACTED]"
    assert parsed["nested"]["ssn"] == "[REDACTED]"
    assert parsed["nested"]["safe_count"] == 42

    # Ensure raw secrets and PII never appear in formatted log output
    for forbidden in (
        "plain-password",
        "my-secret-bearer-token",
        "dbpass123",
        "sk-1234567890abcdef1234567890",
        "123-45-6789",
        "alice@example.org",
        "bob@example.org",
        "AIzaSyA123456789012345678901234",
    ):
        assert forbidden not in formatted


def test_error_tracker_and_alert_dry_run():
    obs.error_tracker.clear()
    entry = obs.error_tracker.record(
        error_type="RuntimeError",
        message="Connection failed for postgresql://app:topsecret@db/hl",
        path="/api/requests",
        method="GET",
        status_code=500,
        correlation_id="err-cid-1",
    )
    assert entry["correlation_id"] == "err-cid-1"
    assert "topsecret" not in entry["message"]
    assert obs.error_tracker.summary()["total_recorded"] == 1

    alert_res = obs.dispatch_operational_alert(
        title="DB latency spike",
        severity="warning",
        details={"password": "must-not-leak", "latency_ms": 420},
        dry_run=True,
    )
    assert alert_res["mode"] == "dry_run"
    assert alert_res["payload"]["details"]["password"] == "[REDACTED]"
    assert alert_res["payload"]["details"]["latency_ms"] == 420


def test_admin_observability_endpoints_and_secret_hygiene(monkeypatch):
    client = _get_client()

    # Unauthenticated access is rejected when auth is enabled
    if not main.AUTH_DISABLED:
        unauth = client.get("/api/admin/observability/diagnostics")
        assert unauth.status_code == 401

    csrf_headers = _login_admin(client)
    monkeypatch.setenv("LOGIN_RATE_LIMIT_SECRET", "super-secret-login-rate-limit-value-123456")
    monkeypatch.setenv("SMTP_USERNAME", "smtp-user")
    monkeypatch.setenv("SMTP_PASSWORD", "super-secret-smtp-password")

    diag = client.get("/api/admin/observability/diagnostics")
    assert diag.status_code == 200
    diag_body = diag.json()
    assert diag_body["ready"] is True
    assert diag_body["liveness"]["status"] == "live"
    assert diag_body["secret_hygiene"]["env_file_ignored"] is True

    # Ensure secrets are never returned in diagnostics
    serialized_diag = json.dumps(diag_body)
    assert "super-secret-login-rate-limit-value-123456" not in serialized_diag
    assert "super-secret-smtp-password" not in serialized_diag

    deps = client.get("/api/admin/observability/dependencies")
    assert deps.status_code == 200
    dep_names = {d["name"] for d in deps.json()["dependencies"]}
    assert {"primary_database", "smtp_email", "ai_assistant", "s3_backups", "alert_webhook"}.issubset(dep_names)

    errs = client.get("/api/admin/observability/errors")
    assert errs.status_code == 200
    assert "summary" in errs.json()

    alert = client.post("/api/admin/observability/alerts/test?dry_run=true", headers=csrf_headers)
    assert alert.status_code == 200
    assert alert.json()["mode"] == "dry_run"


def test_observability_documentation_exists():
    doc_path = Path(__file__).resolve().parent.parent / "docs" / "PRODUCTION_OBSERVABILITY.md"
    assert doc_path.exists()
    content = doc_path.read_text(encoding="utf-8")
    assert "/api/health/live" in content
    assert "/api/health/ready" in content
    assert "Degraded-Mode" in content
    assert "X-Correlation-ID" in content
