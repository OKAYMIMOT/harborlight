"""PR 1.2 (Phase 2 — Security, reliability, and operations) pytest unit tests."""
from __future__ import annotations

import hashlib
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
from security_ops import PartnerTokenStore, partner_tokens


def test_partner_token_store_hash_only_and_single_use():
    store = PartnerTokenStore()
    issued = store.issue(organization_id=1, resource_id="req-101", issued_by="admin@harborlight.org", ttl_seconds=300)
    raw = issued["token"]
    assert len(raw) >= 32
    assert raw not in store._by_hash
    assert hashlib.sha256(raw.encode("utf-8")).hexdigest() in store._by_hash
    assert store.active_count() == 1

    redeemed = store.redeem(raw)
    assert redeemed["status"] == "redeemed"
    assert redeemed["organization_id"] == 1
    assert redeemed["resource_id"] == "req-101"
    assert store.active_count() == 0

    with pytest.raises(HTTPException) as exc:
        store.redeem(raw)
    assert exc.value.status_code == 409


def test_partner_token_store_expiration_and_invalid():
    store = PartnerTokenStore()
    issued = store.issue(organization_id=1, resource_id="req-102", issued_by="admin@harborlight.org", ttl_seconds=60)

    with pytest.raises(HTTPException) as exc_expired:
        store.redeem(issued["token"], now=time.time() + 120)
    assert exc_expired.value.status_code == 410

    with pytest.raises(HTTPException) as exc_invalid:
        store.redeem("not-a-real-token-value-1234567890")
    assert exc_invalid.value.status_code == 401


def test_partner_token_store_cross_tenant_revocation_denied():
    store = PartnerTokenStore()
    issued = store.issue(organization_id=1, resource_id="req-103", issued_by="admin@harborlight.org", ttl_seconds=300)

    # Organization 2 must not be able to revoke Organization 1's token
    with pytest.raises(HTTPException) as exc_other_org:
        store.revoke(issued["token_id"], organization_id=2)
    assert exc_other_org.value.status_code == 404

    # Organization 1 can revoke its own token
    revoked = store.revoke(issued["token_id"], organization_id=1)
    assert revoked["status"] == "revoked"

    # Redeeming a revoked token is rejected with 403
    with pytest.raises(HTTPException) as exc_revoked:
        store.redeem(issued["token"])
    assert exc_revoked.value.status_code == 403


def test_ops_readiness_endpoint(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(main, "AUTH_DISABLED", False)
    assert client.get("/api/ops/readiness").status_code == 401

    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    resp = client.get("/api/ops/readiness")
    assert resp.status_code == 200
    data = resp.json()
    assert data["service"] == "harborlight"
    assert data["status"] == "ok"
    assert data["database"]["ok"] is True
    assert isinstance(data["database"]["latency_ms"], (int, float))
    assert "partner_tokens_active" in data["security"]


def test_partner_token_endpoints_and_audit_checkpoint(monkeypatch):
    partner_tokens.clear()
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    client = TestClient(main.app)

    # Issue and redeem via HTTP API
    issue_resp = client.post("/api/security/partner-tokens", json={"resource_id": "handoff-42", "ttl_seconds": 300})
    assert issue_resp.status_code == 200
    body = issue_resp.json()
    assert body["resource_id"] == "handoff-42"

    redeem_resp = client.post("/api/security/partner-tokens/redeem", json={"token": body["token"]})
    assert redeem_resp.status_code == 200
    assert redeem_resp.json()["status"] == "redeemed"

    # Replay must fail with 409
    replay_resp = client.post("/api/security/partner-tokens/redeem", json={"token": body["token"]})
    assert replay_resp.status_code == 409

    # Issue and revoke via HTTP API
    issue2 = client.post("/api/security/partner-tokens", json={"resource_id": "handoff-43", "ttl_seconds": 300}).json()
    rev_resp = client.post(f"/api/security/partner-tokens/{issue2['token_id']}/revoke")
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "revoked"
    assert client.post("/api/security/partner-tokens/redeem", json={"token": issue2["token"]}).status_code == 403

    # Audit replication NDJSON export & checkpoint headers
    cp_resp = client.get("/api/admin/audit/checkpoint")
    assert cp_resp.status_code == 200
    cp = cp_resp.json()
    assert "last_id" in cp and "event_count" in cp

    exp_resp = client.get("/api/admin/audit/export-ndjson?since_id=0&limit=50")
    assert exp_resp.status_code == 200
    assert exp_resp.headers["x-audit-batch-sha256"] == hashlib.sha256(exp_resp.content).hexdigest()
    assert int(exp_resp.headers["x-audit-event-count"]) >= 0
