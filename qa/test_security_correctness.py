"""PR 1.10 — Security is part of correctness tests."""
from __future__ import annotations

import logging
import os
import sys

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("HARBORLIGHT_AUTH_DISABLED", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main
from security_correctness import (
    REDACTED,
    SecretRedactingFilter,
    cross_tenant_guard,
    hash_secret,
    is_log_redaction_installed,
    redact_sensitive_data,
    redact_text,
)

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def _reset_guard():
    cross_tenant_guard.reset()
    yield
    cross_tenant_guard.reset()


def test_redact_text_strips_bearer_tokens_credentials_and_ssn():
    raw = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.supersecret "
        "X-CSRF-Token=csrf12345 api_key=sk_live_987654 ssn 123-45-6789"
    )
    sanitized = redact_text(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in sanitized
    assert "csrf12345" not in sanitized
    assert "sk_live_987654" not in sanitized
    assert "123-45-6789" not in sanitized
    assert REDACTED in sanitized


def test_redact_sensitive_data_nested_structures():
    payload = {
        "org_id": 1,
        "authorization": "Bearer secret-jwt-token",
        "nested": {
            "webhook_secret": "whsec_12345",
            "note": "Sent with Bearer abc.def.ghi",
            "safe_field": "Harborlight Pantry",
        },
    }
    sanitized = redact_sensitive_data(payload)
    assert sanitized["org_id"] == 1
    assert sanitized["authorization"] == REDACTED
    assert sanitized["nested"]["webhook_secret"] == REDACTED
    assert "abc.def.ghi" not in sanitized["nested"]["note"]
    assert sanitized["nested"]["safe_field"] == "Harborlight Pantry"


def test_logging_filter_redacts_bearer_tokens_in_records():
    assert is_log_redaction_installed() is True
    filt = SecretRedactingFilter()
    record = logging.LogRecord(
        name="harborlight.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Upstream call failed with header Bearer tok_secret_xyz123 and password=hunter2",
        args=(),
        exc_info=None,
    )
    assert filt.filter(record) is True
    assert "tok_secret_xyz123" not in record.getMessage()
    assert "hunter2" not in record.getMessage()
    assert REDACTED in record.getMessage()


def test_hash_secret_produces_sha256_not_plaintext():
    raw = "hl_partner_token_super_secret"
    digest = hash_secret(raw)
    assert digest != raw
    assert len(digest) == 64
    assert digest == hash_secret(raw)


def test_security_invariants_endpoint(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", False)
    assert client.get("/api/security/invariants").status_code == 401

    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    res = client.get("/api/security/invariants")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["checks"]["log_secret_redaction_installed"] is True
    assert body["checks"]["cross_tenant_default_deny"] is True
    assert body["checks"]["wildcard_grants_prohibited"] is True
    assert body["checks"]["external_tokens_hashed_sha256"] is True


def test_cross_tenant_default_deny_and_narrow_grant_lifecycle(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    # Same-tenant access is allowed
    same = client.post(
        "/api/security/cross-tenant/authorize",
        json={
            "requesting_org_id": 1,
            "owner_org_id": 1,
            "resource_type": "donation",
            "resource_id": "don-100",
            "scope": "read",
        },
    )
    assert same.status_code == 200
    assert same.json()["mode"] == "same_tenant"

    # Cross-tenant access without grant is denied by default
    denied = client.post(
        "/api/security/cross-tenant/authorize",
        json={
            "requesting_org_id": 2,
            "owner_org_id": 1,
            "resource_type": "donation",
            "resource_id": "don-100",
            "scope": "read",
        },
    )
    assert denied.status_code == 403

    # Wildcard grant is rejected
    wildcard = client.post(
        "/api/security/cross-tenant/grants",
        json={
            "owner_org_id": 1,
            "grantee_org_id": 2,
            "resource_type": "donation",
            "resource_id": "*",
            "scope": "read",
            "reason": "Too broad",
        },
    )
    assert wildcard.status_code == 400

    # Create narrow grant for exact resource and scope
    created = client.post(
        "/api/security/cross-tenant/grants",
        json={
            "owner_org_id": 1,
            "grantee_org_id": 2,
            "resource_type": "donation",
            "resource_id": "don-100",
            "scope": "handoff",
            "reason": "Partner pickup handoff with Bearer leaked_token_123",
            "ttl_seconds": 600,
        },
    )
    assert created.status_code == 200
    grant = created.json()
    assert "leaked_token_123" not in grant["reason"]

    # Matching resource & scope is now allowed
    allowed = client.post(
        "/api/security/cross-tenant/authorize",
        json={
            "requesting_org_id": 2,
            "owner_org_id": 1,
            "resource_type": "donation",
            "resource_id": "don-100",
            "scope": "handoff",
        },
    )
    assert allowed.status_code == 200
    assert allowed.json()["mode"] == "explicit_grant"
    assert allowed.json()["grant_id"] == grant["grant_id"]

    # Different resource or different scope remains denied
    wrong_scope = client.post(
        "/api/security/cross-tenant/authorize",
        json={
            "requesting_org_id": 2,
            "owner_org_id": 1,
            "resource_type": "donation",
            "resource_id": "don-100",
            "scope": "transfer",
        },
    )
    assert wrong_scope.status_code == 403

    # Non-owner cannot revoke grant
    bad_revoke = client.post(
        f"/api/security/cross-tenant/grants/{grant['grant_id']}/revoke",
        json={"actor_org_id": 2},
    )
    assert bad_revoke.status_code == 403

    # Owner revokes grant -> access immediately denied
    revoked = client.post(
        f"/api/security/cross-tenant/grants/{grant['grant_id']}/revoke",
        json={"actor_org_id": 1},
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"

    after_revoke = client.post(
        "/api/security/cross-tenant/authorize",
        json={
            "requesting_org_id": 2,
            "owner_org_id": 1,
            "resource_type": "donation",
            "resource_id": "don-100",
            "scope": "handoff",
        },
    )
    assert after_revoke.status_code == 403

    # Audit events recorded and scoped
    audit = client.get("/api/security/audit-events", params={"org_id": 2})
    assert audit.status_code == 200
    assert audit.json()["count"] >= 3


def test_redact_preview_endpoint(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    res = client.post(
        "/api/security/redact-preview",
        json={"payload": {"token": "tok_abc", "msg": "Bearer secret999"}},
    )
    assert res.status_code == 200
    sanitized = res.json()["sanitized"]
    assert sanitized["token"] == REDACTED
    assert "secret999" not in sanitized["msg"]
