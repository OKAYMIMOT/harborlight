"""Pytest unit tests for PR 1.5 — Phase 5: Resource distribution and nonprofit network."""
import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def client(monkeypatch, tmp_path):
    db_file = tmp_path / "harborlight_phase5_test.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    for mod in list(sys.modules):
        if mod in {"main", "resource_network"}:
            sys.modules.pop(mod, None)
    import main
    monkeypatch.setattr(main, "DB", str(db_file))
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    main.init()
    return TestClient(main.app)


def test_universal_resource_engine_lots_assets_reserve_and_reconcile(client):
    # Create quantity-based lot
    lot_resp = client.post(
        "/api/network/resources",
        json={
            "name": "Canned Soup Cases",
            "category": "food",
            "tracking_mode": "lot",
            "unit": "cases",
            "storage_location": "Pantry A",
            "condition": "New",
            "expiration_date": "2027-06-30",
            "quantity_available": 20,
            "estimated_market_value": 400.0,
            "contribution_value": 350.0,
        },
    )
    assert lot_resp.status_code == 200, lot_resp.text
    lot = lot_resp.json()
    assert lot["tracking_mode"] == "lot"
    assert lot["quantity_available"] == 20

    # Individual asset requires serial_number
    bad_asset = client.post(
        "/api/network/resources",
        json={"name": "Refurbished Laptop", "category": "electronics", "tracking_mode": "asset"},
    )
    assert bad_asset.status_code == 400

    asset_resp = client.post(
        "/api/network/resources",
        json={
            "name": "Refurbished Laptop",
            "category": "electronics",
            "tracking_mode": "asset",
            "serial_number": "HL-LAP-001",
            "condition": "Good",
            "estimated_market_value": 250.0,
        },
    )
    assert asset_resp.status_code == 200
    assert asset_resp.json()["serial_number"] == "HL-LAP-001"
    assert asset_resp.json()["quantity_available"] == 1

    # Reserve and reconcile
    res = client.post(f"/api/network/resources/{lot['id']}/reserve", json={"quantity": 5})
    assert res.status_code == 200
    assert res.json()["quantity_available"] == 15
    assert res.json()["quantity_reserved"] == 5

    # Over-reserve rejected
    over = client.post(f"/api/network/resources/{lot['id']}/reserve", json={"quantity": 99})
    assert over.status_code == 409

    # Reconcile physical count
    rec = client.post(f"/api/network/resources/{lot['id']}/reconcile", json={"counted_quantity": 14})
    assert rec.status_code == 200
    assert rec.json()["reconciliation_delta"] == -1
    assert rec.json()["asset"]["quantity_available"] == 14


def test_resource_matching_engine_and_human_approval_gate(client):
    import main
    with main.connect() as c:
        row = c.execute(
            """INSERT INTO requests(ref,name,household,need,urgency,status,created_at,updated_at,org_id)
               VALUES('REQ-P5-1','Fictional Family',4,'Emergency food and winter clothing','Urgent','New',?,?,?) RETURNING id""",
            (main.stamp(), main.stamp(), main.DEFAULT_ORG_ID),
        ).fetchone()
        req_id = row["id"]

    asset = client.post(
        "/api/network/resources",
        json={
            "name": "Winter Clothing Bundle",
            "category": "clothing",
            "quantity_available": 6,
            "condition": "New",
        },
    ).json()

    match_resp = client.get(f"/api/network/match/{req_id}")
    assert match_resp.status_code == 200
    data = match_resp.json()
    assert data["requires_human_approval"] is True
    assert len(data["recommendations"]) == 1
    assert data["recommendations"][0]["asset_id"] == asset["id"]
    assert "clothing" in data["recommendations"][0]["explanation"].lower()

    # Allocation without human_approved=true must fail
    unapproved = client.post(
        f"/api/network/match/{req_id}/approve",
        json={"asset_id": asset["id"], "quantity": 2, "human_approved": False},
    )
    assert unapproved.status_code == 400

    # Approved allocation succeeds and reserves stock
    approved = client.post(
        f"/api/network/match/{req_id}/approve",
        json={"asset_id": asset["id"], "quantity": 2, "human_approved": True},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "Allocated"
    assert approved.json()["allocated_quantity"] == 2


def test_partner_network_permissions_transfers_logistics_and_impact_report(client):
    asset = client.post(
        "/api/network/resources",
        json={
            "name": "Hygiene Kits",
            "category": "hygiene supplies",
            "quantity_available": 30,
            "estimated_market_value": 600.0,
            "contribution_value": 500.0,
        },
    ).json()

    # Create Pending partner without offer permission
    partner = client.post(
        "/api/network/partners",
        json={
            "name": "Bayview Community Aid",
            "partner_org_slug": "bayview-aid",
            "relationship_status": "Pending",
            "share_inventory_offers": False,
            "share_requests": False,
        },
    ).json()

    # Transfer blocked while Pending
    blocked = client.post(
        "/api/network/transfers",
        json={"partner_id": partner["id"], "asset_id": asset["id"], "direction": "Offer", "quantity": 10},
    )
    assert blocked.status_code == 403

    # Activate partner and enable inventory offers
    client.patch(
        f"/api/network/partners/{partner['id']}",
        json={"relationship_status": "Active", "share_inventory_offers": True},
    )

    transfer = client.post(
        "/api/network/transfers",
        json={"partner_id": partner["id"], "asset_id": asset["id"], "direction": "Offer", "quantity": 10},
    ).json()
    assert transfer["status"] == "Proposed"

    # Approve and confirm receipt
    approved = client.post(f"/api/network/transfers/{transfer['id']}/approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "Approved"

    received = client.post(
        f"/api/network/transfers/{transfer['id']}/receive",
        json={"receipt_note": "Signed by Bayview coordinator"},
    )
    assert received.status_code == 200
    assert received.json()["status"] == "Received"

    # Schedule delivery logistics, test POD requirement, then mark Delivered
    delivery = client.post(
        "/api/network/logistics",
        json={
            "transfer_id": transfer["id"],
            "operation_type": "Delivery",
            "assigned_to": "Volunteer Driver A",
            "scheduled_date": "2026-12-20",
            "time_window": "09:00-12:00",
            "address": "100 Harbor Way",
            "manifest": [{"item": "Hygiene Kits", "qty": 10}],
        },
    ).json()
    assert delivery["status"] == "Scheduled"

    no_pod = client.post(f"/api/network/logistics/{delivery['id']}/status", json={"status": "Delivered"})
    assert no_pod.status_code == 400

    delivered = client.post(
        f"/api/network/logistics/{delivery['id']}/status",
        json={"status": "Delivered", "proof_of_delivery": "Signed manifest #442"},
    )
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "Delivered"

    # Verify reconciled Donation & Impact Report
    report = client.get("/api/network/impact-report")
    assert report.status_code == 200
    body = report.json()
    assert body["valuation_distinction"]["estimated_market_value"] == 600.0
    assert body["valuation_distinction"]["recorded_contribution_value"] == 500.0
    assert body["valuation_distinction"]["actual_financial_transactions"] == 0.0
    assert body["resources"]["units_remaining"] == 20
    assert body["network_distribution"]["completed_transfers"] == 1
    assert body["network_distribution"]["units_distributed_to_partners"] == 10
    assert body["network_distribution"]["organizations_supported"] == 1
    assert body["logistics"]["collection_efficiency_pct"] == 100.0
