"""Tests for PR 1.15 — Integration design."""
from __future__ import annotations

import time
import pytest
from fastapi.testclient import TestClient

import integration_design as idg
import main as m
from main import app


SECRET = "test-integration-signing-secret"


def _make_signed_envelope(
    event_id: str = "evt-001",
    *,
    schema_version: str = "1.0",
    source: str = "movingon",
    event_type: str = "donation.submitted",
    timestamp: int | None = None,
    sequence_num: int = 1,
    stream_key: str = "estate-42",
    payload: dict | None = None,
    secret: str = SECRET,
) -> idg.EventEnvelope:
    env = idg.EventEnvelope(
        event_id=event_id,
        schema_version=schema_version,
        source=source,
        event_type=event_type,
        timestamp=int(time.time()) if timestamp is None else timestamp,
        sequence_num=sequence_num,
        stream_key=stream_key,
        payload=payload or {"donation_id": "don-100", "items": 3},
    )
    env.signature = idg.sign_event_envelope(env, secret)
    return env


# ---------------------------------------------------------------------------
# 1. Signing, Schema Version & Replay Protection
# ---------------------------------------------------------------------------

def test_valid_signed_envelope_verifies():
    now = 1_700_000_000
    env = _make_signed_envelope(timestamp=now)
    ok, err = idg.verify_event_envelope(env, SECRET, now=now + 10)
    assert ok is True
    assert err is None


def test_tampered_payload_fails_signature():
    now = 1_700_000_000
    env = _make_signed_envelope(timestamp=now)
    env.payload["items"] = 999
    ok, err = idg.verify_event_envelope(env, SECRET, now=now)
    assert ok is False
    assert "Invalid event signature" in (err or "")


def test_unsupported_schema_version_rejected():
    now = 1_700_000_000
    env = _make_signed_envelope(schema_version="9.9", timestamp=now)
    ok, err = idg.verify_event_envelope(env, SECRET, now=now)
    assert ok is False
    assert "Unsupported schema_version" in (err or "")


def test_stale_timestamp_rejected_for_replay_protection():
    now = 1_700_000_000
    env = _make_signed_envelope(timestamp=now - 600)
    ok, err = idg.verify_event_envelope(env, SECRET, now=now, replay_window_seconds=300)
    assert ok is False
    assert "replay window" in (err or "")


# ---------------------------------------------------------------------------
# 2. Idempotency, Reordering, Retry, DLQ & Manual Reconciliation
# ---------------------------------------------------------------------------

def test_idempotent_duplicate_event_ignored():
    proc = idg.IntegrationEventProcessor()
    now = 1_700_000_000
    calls = []
    env = _make_signed_envelope("evt-dup-1", timestamp=now, sequence_num=1)

    res1 = proc.ingest(env, SECRET, handler=lambda e: calls.append(e.event_id), now=now)
    res2 = proc.ingest(env, SECRET, handler=lambda e: calls.append(e.event_id), now=now + 1)

    assert res1["status"] == "processed"
    assert res2["status"] == "duplicate"
    assert res2["idempotent"] is True
    assert len(calls) == 1
    assert proc.metrics()["duplicate_hits"] == 1


def test_reordered_event_detected_and_not_overwriting():
    proc = idg.IntegrationEventProcessor()
    now = 1_700_000_000
    env_new = _make_signed_envelope("evt-seq-5", timestamp=now, sequence_num=5)
    env_old = _make_signed_envelope("evt-seq-3", timestamp=now, sequence_num=3)

    res_new = proc.ingest(env_new, SECRET, now=now)
    res_old = proc.ingest(env_old, SECRET, now=now + 1)

    assert res_new["status"] == "processed"
    assert res_old["status"] == "reordered"
    assert "Out-of-order" in (res_old["last_error"] or "")


def test_retry_backoff_and_dead_letter_queue():
    proc = idg.IntegrationEventProcessor(max_retries=2, base_backoff_seconds=10)
    now = 1_700_000_000
    env = _make_signed_envelope("evt-fail-1", timestamp=now, sequence_num=1)

    def _boom(_e):
        raise RuntimeError("transient network timeout")

    # Attempt 1 -> retrying with backoff
    r1 = proc.ingest(env, SECRET, handler=_boom, now=now)
    assert r1["status"] == "retrying"
    assert r1["attempt_count"] == 1
    assert r1["next_retry_at"] == now + 10

    # Attempt 2 -> exhausted -> dead_letter
    r2 = proc.retry_event("evt-fail-1", handler=_boom, now=now + 10)
    assert r2["status"] == "dead_letter"
    assert r2["attempt_count"] == 2
    assert len(proc.list_dlq()) == 1


def test_manual_reconciliation_replay_and_resolve():
    proc = idg.IntegrationEventProcessor(max_retries=1)
    now = 1_700_000_000
    env1 = _make_signed_envelope("evt-dlq-replay", timestamp=now, sequence_num=1)
    env2 = _make_signed_envelope("evt-dlq-resolve", timestamp=now, sequence_num=2)

    proc.ingest(env1, SECRET, handler=lambda _e: (_ for _ in ()).throw(RuntimeError("down")), now=now)
    proc.ingest(env2, SECRET, handler=lambda _e: (_ for _ in ()).throw(RuntimeError("down")), now=now)
    assert len(proc.list_dlq()) == 2

    # Replay succeeds
    replayed = proc.reconcile(
        "evt-dlq-replay",
        resolution="replay",
        actor="ops@harborlight.org",
        notes="Downstream recovered",
        handler=lambda _e: None,
        now=now + 60,
    )
    assert replayed["status"] == "processed"
    assert replayed["reconciled_by"] == "ops@harborlight.org"

    # Manual resolve marks reconciled
    resolved = proc.reconcile(
        "evt-dlq-resolve",
        resolution="resolve",
        actor="ops@harborlight.org",
        notes="Reconciled out-of-band with MovingOn",
        now=now + 65,
    )
    assert resolved["status"] == "reconciled"
    assert len(proc.list_dlq()) == 0


# ---------------------------------------------------------------------------
# 3. MovingOn / Harborlight Credential & Datastore Isolation
# ---------------------------------------------------------------------------

def test_isolation_check_compliant():
    report = idg.validate_integration_isolation(
        idg.IsolationCheckRequest(
            harborlight_db_url="postgresql://hl_app:pw1@hl-db.internal:5432/harborlight",
            movingon_db_url="postgresql://mo_app:pw2@mo-db.internal:5432/movingon",
            movingon_integration_endpoint="https://movingon.example.org/api/v1/webhooks",
        )
    )
    assert report["compliant"] is True
    assert report["violations"] == []


def test_isolation_check_rejects_shared_db_and_direct_mutation():
    report = idg.validate_integration_isolation(
        idg.IsolationCheckRequest(
            harborlight_db_url="postgresql://shared_user:pw@db.internal:5432/shared_db",
            movingon_db_url="postgresql://shared_user:pw@db.internal:5432/shared_db",
            movingon_integration_endpoint="postgresql://shared_user:pw@db.internal:5432/shared_db",
            shared_credentials_detected=True,
            direct_db_mutation_enabled=True,
        )
    )
    assert report["compliant"] is False
    assert len(report["violations"]) == 4


# ---------------------------------------------------------------------------
# 4. FastAPI Router End-to-End Tests
# ---------------------------------------------------------------------------

def test_integration_design_api_endpoints(monkeypatch):
    monkeypatch.setenv("HARBORLIGHT_INTEGRATION_SECRET", SECRET)
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    idg.processor.reset()
    client = TestClient(app)

    # Status endpoint
    resp = client.get("/api/v1/integration-design/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "1.0" in data["supported_schema_versions"]
    assert data["isolation"]["compliant"] is True

    # Ingest valid signed event
    env = _make_signed_envelope("evt-api-1", sequence_num=1)
    r_ok = client.post(
        "/api/v1/integration-design/events/ingest",
        json={"envelope": env.model_dump()},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "processed"

    # Ingest failing permanent event -> DLQ -> reconcile
    env_fail = _make_signed_envelope("evt-api-fail", sequence_num=2)
    r_fail = client.post(
        "/api/v1/integration-design/events/ingest",
        json={
            "envelope": env_fail.model_dump(),
            "simulate_failure": True,
            "permanent_error": True,
        },
    )
    assert r_fail.status_code == 200
    assert r_fail.json()["status"] == "dead_letter"

    r_dlq = client.get("/api/v1/integration-design/dlq")
    assert r_dlq.status_code == 200
    assert r_dlq.json()["count"] == 1

    r_rec = client.post(
        "/api/v1/integration-design/events/evt-api-fail/reconcile",
        json={"resolution": "resolve", "actor": "admin@harborlight.org", "notes": "verified"},
    )
    assert r_rec.status_code == 200
    assert r_rec.json()["status"] == "reconciled"

    # Isolation check endpoint
    r_iso = client.post(
        "/api/v1/integration-design/isolation/check",
        json={
            "harborlight_db_url": "postgresql://hl:a@h1/hl",
            "movingon_db_url": "postgresql://mo:b@h2/mo",
            "movingon_integration_endpoint": "https://movingon.example.org/events",
        },
    )
    assert r_iso.status_code == 200
    assert r_iso.json()["compliant"] is True
