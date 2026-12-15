"""Pytest suite for PR 1.4 — Phase 4: MovingOn Integration & Donation Lifecycle."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Isolated SQLite database + TestClient with AUTH_DISABLED=true for API lifecycle tests."""
    db_file = tmp_path / "test_movingon.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")

    import main as m
    import movingon_integration as mi

    monkeypatch.setattr(m, "DB", str(db_file))
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    mi._webhook_rate_buckets.clear()
    m.init()
    mi.ensure_movingon_tables()

    with TestClient(m.app) as c:
        yield c


def _signed_headers(key_id: str, secret: str, body: bytes, ts: int | None = None) -> dict:
    import movingon_integration as mi

    ts_str = str(ts if ts is not None else int(time.time()))
    sig = mi.compute_webhook_signature(secret, ts_str, body)
    return {
        "Content-Type": "application/json",
        "X-Harborlight-Key-Id": key_id,
        "X-Harborlight-Timestamp": ts_str,
        "X-Harborlight-Signature": sig,
    }


def test_credential_lifecycle_and_rotation(client):
    # Initially unconfigured
    health0 = client.get("/api/integrations/health").json()
    assert health0["status"] == "unconfigured"
    assert health0["active_credentials"] == 0

    # Create credential
    resp = client.post("/api/integrations/credentials", json={"provider": "movingon"})
    assert resp.status_code == 200
    cred1 = resp.json()
    assert cred1["key_id"].startswith("hlk_")
    assert len(cred1["secret"]) >= 32
    assert cred1["status"] == "Active"

    # List masks secret
    listed = client.get("/api/integrations/credentials").json()["credentials"]
    assert len(listed) == 1
    assert "secret" not in listed[0]

    # Health is now healthy
    health1 = client.get("/api/integrations/health").json()
    assert health1["status"] == "healthy"
    assert health1["active_credentials"] == 1

    # Rotate credential
    rot = client.post(f"/api/integrations/credentials/{cred1['id']}/rotate")
    assert rot.status_code == 200
    cred2 = rot.json()
    assert cred2["rotated_from_id"] == cred1["id"]
    assert cred2["key_id"] != cred1["key_id"]

    # Old key must be rejected on webhook
    body = json.dumps({"event_id": "evt_revoked", "event_type": "donation.submitted", "payload": {}}).encode()
    bad_old = client.post(
        "/api/integrations/movingon/webhook",
        content=body,
        headers=_signed_headers(cred1["key_id"], cred1["secret"], body),
    )
    assert bad_old.status_code == 401


def test_webhook_security_idempotency_and_dead_letter(client):
    cred = client.post("/api/integrations/credentials", json={"provider": "movingon"}).json()

    envelope = {
        "event_id": "evt_mo_001",
        "event_type": "donation.submitted",
        "source": "movingon",
        "schema_version": "1.0",
        "payload": {
            "estate_ref": "EST-2026-01",
            "donor_name": "Fictional Estate of Jordan Reed",
            "representative_name": "Alex Reed",
            "authorization_ref": "AUTH-991",
            "pickup_required": True,
            "items": [
                {"name": "Oak Dining Table", "category": "Furniture", "quantity_offered": 1, "estimated_market_value": 350.0},
                {"name": "Dining Chairs", "category": "Furniture", "quantity_offered": 4, "estimated_market_value": 200.0},
            ],
        },
    }
    body = json.dumps(envelope).encode()

    # 1. Invalid signature -> 401
    bad_headers = _signed_headers(cred["key_id"], "wrong-secret", body)
    assert client.post("/api/integrations/movingon/webhook", content=body, headers=bad_headers).status_code == 401

    # 2. Expired timestamp (replay protection) -> 401
    old_headers = _signed_headers(cred["key_id"], cred["secret"], body, ts=int(time.time()) - 600)
    assert client.post("/api/integrations/movingon/webhook", content=body, headers=old_headers).status_code == 401

    # 3. Valid signed webhook -> Processed & creates donation
    ok_headers = _signed_headers(cred["key_id"], cred["secret"], body)
    r1 = client.post("/api/integrations/movingon/webhook", content=body, headers=ok_headers)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["duplicate"] is False
    assert d1["status"] == "Processed"
    assert d1["donation_id"] is not None

    # 4. Duplicate delivery -> idempotent, no second donation
    r2 = client.post("/api/integrations/movingon/webhook", content=body, headers=ok_headers)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["duplicate"] is True
    assert d2["donation_id"] == d1["donation_id"]
    assert len(client.get("/api/donations").json()["donations"]) == 1

    # 5. Unsupported event_type -> DeadLetter & degraded health
    bad_ev = json.dumps({"event_id": "evt_mo_bad", "event_type": "unknown.event", "payload": {}}).encode()
    r3 = client.post(
        "/api/integrations/movingon/webhook",
        content=bad_ev,
        headers=_signed_headers(cred["key_id"], cred["secret"], bad_ev),
    )
    assert r3.status_code == 200
    assert r3.json()["status"] == "DeadLetter"
    health = client.get("/api/integrations/health").json()
    assert health["status"] == "degraded"
    assert health["dead_letter_count"] == 1


def test_outbox_to_inbox_and_full_donation_lifecycle(client):
    import main as m

    # Create credential so outbox signs event
    client.post("/api/integrations/credentials", json={"provider": "movingon"})

    # PR 20: Create durable outbox event
    outbox_resp = client.post(
        "/api/integrations/movingon/outbox",
        json={
            "event_id": "evt_outbox_100",
            "event_type": "donation.submitted",
            "estate_ref": "EST-100",
            "donation_ref": "MO-DON-100",
            "payload": {
                "estate_ref": "EST-100",
                "donor_name": "Fictional Donor Sam Taylor",
                "pickup_required": True,
                "items": [
                    {"name": "Winter Coats", "category": "Clothing", "quantity_offered": 10, "unit": "coats", "estimated_market_value": 400.0},
                    {"name": "Kitchen Pot Set", "category": "Household", "quantity_offered": 2, "unit": "sets", "estimated_market_value": 80.0},
                ],
            },
        },
    )
    assert outbox_resp.status_code == 200
    outbox_ev = outbox_resp.json()
    assert outbox_ev["status"] == "Pending"
    assert outbox_ev["signature"] != ""

    # Deliver outbox -> inbox -> donation created
    deliv = client.post(f"/api/integrations/movingon/outbox/{outbox_ev['id']}/deliver")
    assert deliv.status_code == 200
    donation_id = deliv.json()["inbox_result"]["donation_id"]

    # Non-negotiable rule: donation submission is NOT inventory receipt
    assert len(m.query("SELECT * FROM inventory WHERE name IN ('Winter Coats', 'Kitchen Pot Set')")) == 0

    # Attempting to convert before receiving & inspection must fail (409)
    early_conv = client.post(f"/api/donations/{donation_id}/convert-to-inventory", json={"location": "Main Warehouse"})
    assert early_conv.status_code == 409

    # PR 22: Partially accept donation (8 of 10 coats, 2 of 2 pot sets)
    don = client.get(f"/api/donations/{donation_id}").json()
    coats_id = don["items"][0]["id"]
    pots_id = don["items"][1]["id"]
    rev = client.post(
        f"/api/donations/{donation_id}/review",
        json={
            "action": "partially_accept",
            "notes": "Accepting 8 coats in good condition and both pot sets.",
            "item_decisions": [
                {"item_id": coats_id, "accepted_quantity": 8},
                {"item_id": pots_id, "accepted_quantity": 2},
            ],
        },
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "Partially Accepted"

    # PR 23: Schedule pickup, record failed attempt, reschedule, then collect
    pickup = client.post(
        f"/api/donations/{donation_id}/pickups",
        json={
            "address": "123 Fictional Oak St",
            "window_start": "2026-12-16T09:00:00Z",
            "window_end": "2026-12-16T12:00:00Z",
            "assigned_driver": "Volunteer Maya",
        },
    ).json()
    assert pickup["status"] == "Assigned"

    failed = client.patch(
        f"/api/donations/pickups/{pickup['id']}",
        json={"status": "Failed", "failure_reason": "Gate locked"},
    ).json()
    assert failed["status"] == "Failed"

    collected = client.patch(
        f"/api/donations/pickups/{pickup['id']}",
        json={"status": "Collected", "completion_evidence": "Signed handoff #442"},
    ).json()
    assert collected["status"] == "Collected"
    assert collected["collected_at"] != ""

    # PR 24: Receiving & inspection (7 coats received: 6 accepted, 1 damaged/rejected; 2 pot sets accepted)
    rec = client.post(
        f"/api/donations/{donation_id}/receive",
        json={
            "receiving_notes": "Checked in at dock B",
            "items": [
                {
                    "item_id": coats_id,
                    "quantity_received": 7,
                    "quantity_missing": 1,
                    "quantity_damaged": 1,
                    "quantity_accepted": 6,
                    "quantity_rejected": 1,
                    "notes": "1 coat torn zipper",
                },
                {
                    "item_id": pots_id,
                    "quantity_received": 2,
                    "quantity_accepted": 2,
                    "quantity_rejected": 0,
                    "notes": "Complete sets",
                },
            ],
        },
    )
    assert rec.status_code == 200
    assert rec.json()["status"] == "Received & Inspected"

    # PR 25: Convert physically received & accepted items to inventory
    conv1 = client.post(f"/api/donations/{donation_id}/convert-to-inventory", json={"location": "North Pantry"})
    assert conv1.status_code == 200
    c1 = conv1.json()
    assert c1["status"] == "Converted to Inventory"
    assert len(c1["converted"]) == 2
    assert c1["converted"][0]["quantity"] == 6
    assert c1["converted"][1]["quantity"] == 2

    # Verify inventory & movements rows created and linked
    inv_rows = m.query("SELECT * FROM inventory WHERE name IN ('Winter Coats', 'Kitchen Pot Set') ORDER BY name")
    assert len(inv_rows) == 2
    by_name = {r["name"]: r for r in inv_rows}
    assert by_name["Winter Coats"]["quantity"] == 6
    assert by_name["Kitchen Pot Set"]["quantity"] == 2
    mv_rows = m.query("SELECT * FROM movements WHERE reason='Donation Intake'")
    assert len(mv_rows) == 2
    assert f"donation_id={donation_id}" in mv_rows[0]["note"]

    # Duplicate conversion must be prevented
    conv2 = client.post(f"/api/donations/{donation_id}/convert-to-inventory", json={"location": "North Pantry"})
    assert conv2.status_code == 200
    c2 = conv2.json()
    assert len(c2["converted"]) == 0
    assert len(c2["skipped"]) == 2
    assert all(s["reason"] == "already_converted" for s in c2["skipped"])
