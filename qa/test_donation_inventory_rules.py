"""Tests for PR 1.16 — Donation and inventory rules."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m
from donation_inventory_rules import ensure_donation_inventory_rules_tables


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_donation_rules.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    m.init()
    ensure_donation_inventory_rules_tables()
    with TestClient(m.app) as c:
        yield c


def _create_and_convert_donation(client: TestClient):
    """Helper to run a donation through submit -> accept -> pickup -> collect -> receive/inspect -> convert."""
    r = client.post(
        "/api/donations",
        json={
            "source": "MovingOn",
            "donor_name": "Fictional Estate Donor",
            "donor_email": "donor@example.test",
            "items": [
                {
                    "name": "Winter Coat",
                    "category": "Clothing",
                    "quantity_offered": 10,
                    "unit": "ea",
                    "condition": "Good",
                    "estimated_market_value": 250.0,
                }
            ],
        },
    )
    assert r.status_code == 200, r.text
    don = r.json()
    don_id = don["id"]
    item_id = don["items"][0]["id"]

    # Review & accept
    r = client.post(f"/api/donations/{don_id}/review", json={"action": "accept", "notes": "Looks good"})
    assert r.status_code == 200, r.text

    # Schedule pickup & confirm collection
    r = client.post(
        f"/api/donations/{don_id}/pickups",
        json={"address": "100 Harbor Way", "window_start": "2026-12-16T09:00Z", "window_end": "2026-12-16T11:00Z", "assigned_driver": "Alex"},
    )
    assert r.status_code == 200, r.text
    pickup_id = r.json()["id"]

    r = client.patch(
        f"/api/donations/pickups/{pickup_id}",
        json={"status": "Collected", "completion_evidence": "Signed pickup manifest #42"},
    )
    assert r.status_code == 200, r.text

    # Receive & inspect: 10 submitted -> 9 received (1 missing), 6 accepted, 2 rejected, 1 damaged
    r = client.post(
        f"/api/donations/{don_id}/receive",
        json={
            "receiving_notes": "Checked at warehouse dock",
            "items": [
                {
                    "item_id": item_id,
                    "quantity_received": 9,
                    "quantity_accepted": 6,
                    "quantity_rejected": 2,
                    "quantity_damaged": 1,
                    "quantity_missing": 1,
                    "notes": "Partial acceptance after inspection",
                }
            ],
        },
    )
    assert r.status_code == 200, r.text

    return don_id, item_id


def test_policy_endpoint_lists_all_five_rules(client: TestClient):
    r = client.get("/api/rules/donation-inventory/policy")
    assert r.status_code == 200
    data = r.json()
    codes = {rule["code"] for rule in data["rules"]}
    assert codes == {
        "SUBMITTED_NOT_STOCK",
        "PLANNED_PICKUP_NOT_COLLECTED",
        "COLLECTED_NOT_ACCEPTED",
        "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY",
        "ITEM_LEVEL_HISTORY_PRESERVED",
    }


def test_validate_transition_enforces_all_invariants(client: TestClient):
    # 1. Submitted donation is not stock
    r = client.post(
        "/api/rules/donation-inventory/validate-transition",
        json={"donation_status": "Submitted", "quantity_received": 0, "quantity_accepted": 0},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["allowed"] is False
    assert "SUBMITTED_NOT_STOCK" in body["violated_rules"]

    # 2. Planned pickup is not completed collection
    r = client.post(
        "/api/rules/donation-inventory/validate-transition",
        json={
            "donation_status": "Pickup Scheduled",
            "pickup_status": "Scheduled",
            "pickup_collected_at": "",
            "quantity_received": 0,
            "quantity_accepted": 0,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["allowed"] is False
    assert "PLANNED_PICKUP_NOT_COLLECTED" in body["violated_rules"]

    # 3. Collected item is not necessarily accepted
    r = client.post(
        "/api/rules/donation-inventory/validate-transition",
        json={
            "donation_status": "Collected",
            "pickup_status": "Collected",
            "pickup_collected_at": "2026-12-16T10:00Z",
            "inspected_at": "",
            "quantity_received": 5,
            "quantity_accepted": 0,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["allowed"] is False
    assert "COLLECTED_NOT_ACCEPTED" in body["violated_rules"]
    assert "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY" in body["violated_rules"]

    # 4. Valid received & inspected item is allowed
    r = client.post(
        "/api/rules/donation-inventory/validate-transition",
        json={
            "donation_status": "Received & Inspected",
            "pickup_status": "Collected",
            "pickup_collected_at": "2026-12-16T10:00Z",
            "inspected_at": "2026-12-16T11:30Z",
            "quantity_received": 10,
            "quantity_accepted": 7,
            "quantity_rejected": 2,
            "quantity_damaged": 1,
            "already_converted": False,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["allowed"] is True
    assert body["violated_rules"] == []


def test_item_lifecycle_history_and_quantity_conservation(client: TestClient):
    don_id, item_id = _create_and_convert_donation(client)

    # Distribution before conversion to inventory must be blocked (409)
    r = client.post(
        f"/api/rules/donation-inventory/items/{item_id}/events",
        json={"event_type": "DISTRIBUTION", "quantity": 1, "reason": "Premature handoff"},
    )
    assert r.status_code == 409

    # Convert physically received & accepted items (6 coats) into inventory
    r = client.post(
        f"/api/donations/{don_id}/convert-to-inventory",
        json={"location": "Main Warehouse"},
    )
    assert r.status_code == 200, r.text

    # Record post-conversion damage (1), transfer out (2), and distribution (2) -> 1 remaining
    r = client.post(
        f"/api/rules/donation-inventory/items/{item_id}/events",
        json={"event_type": "DAMAGE_RECORDED", "quantity": 1, "reason": "Zipper broken on shelf"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["remaining_available"] == 5

    r = client.post(
        f"/api/rules/donation-inventory/items/{item_id}/events",
        json={"event_type": "TRANSFER_OUT", "quantity": 2, "reason": "Transferred to Partner Org B", "reference_id": "TRF-001"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["remaining_available"] == 3

    r = client.post(
        f"/api/rules/donation-inventory/items/{item_id}/events",
        json={"event_type": "DISTRIBUTION", "quantity": 2, "reason": "Distributed to household", "reference_id": "DIST-001"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["remaining_available"] == 1

    # Attempting to distribute 2 when only 1 remains must fail (409)
    r = client.post(
        f"/api/rules/donation-inventory/items/{item_id}/events",
        json={"event_type": "DISTRIBUTION", "quantity": 2, "reason": "Over-distribution attempt"},
    )
    assert r.status_code == 409

    # Full history endpoint reconciles everything
    r = client.get(f"/api/rules/donation-inventory/items/{item_id}/history")
    assert r.status_code == 200, r.text
    hist = r.json()
    summary = hist["summary"]
    assert summary["submitted"] == 10
    assert summary["received"] == 9
    assert summary["accepted_at_inspection"] == 6
    assert summary["rejected_total"] == 2
    assert summary["damaged_total"] == 2  # 1 at inspection + 1 post-conversion
    assert summary["missing"] == 1
    assert summary["transferred_out"] == 2
    assert summary["distributed"] == 2
    assert summary["remaining_available"] == 1
    assert len(hist["lifecycle_ledger"]) == 3
    assert len(hist["inventory_movements"]) >= 4  # initial intake + 3 ledger adjustments


def test_audit_endpoint_detects_clean_and_violated_states(client: TestClient):
    don_id, item_id = _create_and_convert_donation(client)
    r = client.post(f"/api/donations/{don_id}/convert-to-inventory", json={"location": "Main Warehouse"})
    assert r.status_code == 200

    # Clean state -> compliant
    r = client.get("/api/rules/donation-inventory/audit")
    assert r.status_code == 200
    audit = r.json()
    assert audit["compliant"] is True
    assert audit["violation_count"] == 0

    # Simulate a corrupted/prematurely converted item without inspection
    m.run(
        "UPDATE donation_items SET inspected_at='', quantity_accepted_inspection=0 WHERE id=?",
        (item_id,),
    )
    r = client.get("/api/rules/donation-inventory/audit")
    assert r.status_code == 200
    audit = r.json()
    assert audit["compliant"] is False
    violated = {v["rule"] for v in audit["violations"]}
    assert "COLLECTED_NOT_ACCEPTED" in violated
    assert "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY" in violated
