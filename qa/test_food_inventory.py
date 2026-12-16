"""Unit and integration tests for PR 1.3 — 3.3 Food inventory."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m
from food_inventory import FEFO_SAFETY_DISCLAIMER, ensure_food_inventory_tables


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_food_inventory.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    m.init()
    ensure_food_inventory_tables()
    with TestClient(m.app) as c:
        yield c


def test_create_item_and_canonical_quantities(client: TestClient):
    r = client.post(
        "/api/food-inventory/items",
        json={
            "name": "Canned Black Beans",
            "category": "Canned Goods",
            "description": "15oz low-sodium black beans",
            "unit": "cans",
            "location": "Dry Shelf A2",
            "quantity_on_hand": 24,
            "low_stock_threshold": 10,
            "lot_code": "LOT-BB-001",
            "expires_at": "2027-06-30",
            "donation_source": "Big Bear Community Drive",
            "received_at": "2026-12-15T10:00:00Z",
        },
    )
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["quantity_on_hand"] == 24
    assert item["reserved_quantity"] == 0
    assert item["available_quantity"] == 24
    assert item["is_low_stock"] is False
    assert len(item["lots"]) == 1
    assert item["lots"][0]["lot_code"] == "LOT-BB-001"


def test_receive_idempotency_and_reconciliation(client: TestClient):
    created = client.post(
        "/api/food-inventory/items",
        json={"name": "Rolled Oats", "category": "Grains", "unit": "boxes", "quantity_on_hand": 10},
    ).json()
    item_id = created["id"]

    r1 = client.post(
        f"/api/food-inventory/items/{item_id}/receive",
        json={
            "quantity": 15,
            "lot_code": "LOT-OATS-2",
            "expires_at": "2027-02-01",
            "donation_source": "Local Grocer",
            "idempotency_key": "recv-oats-001",
        },
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["item"]["quantity_on_hand"] == 25
    assert r1.json()["idempotent_replay"] is False

    # Replay same idempotency key — must not double-post
    r2 = client.post(
        f"/api/food-inventory/items/{item_id}/receive",
        json={
            "quantity": 15,
            "lot_code": "LOT-OATS-2",
            "idempotency_key": "recv-oats-001",
        },
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["item"]["quantity_on_hand"] == 25
    assert r2.json()["idempotent_replay"] is True

    rec = client.get("/api/food-inventory/reconcile").json()
    assert rec["reconciled"] is True
    assert rec["discrepancies"] == []


def test_adjustment_requires_reason_and_prevents_negative_stock(client: TestClient):
    item_id = client.post(
        "/api/food-inventory/items",
        json={"name": "Whole Wheat Pasta", "category": "Dry Goods", "unit": "packs", "quantity_on_hand": 8},
    ).json()["id"]

    # Invalid reason code rejected
    bad = client.post(
        f"/api/food-inventory/items/{item_id}/adjust",
        json={"delta": -2, "reason_code": "UNKNOWN_REASON"},
    )
    assert bad.status_code == 400

    # Negative stock rejected
    neg = client.post(
        f"/api/food-inventory/items/{item_id}/adjust",
        json={"delta": -20, "reason_code": "CYCLE_COUNT"},
    )
    assert neg.status_code == 409

    # Valid adjustment succeeds
    ok = client.post(
        f"/api/food-inventory/items/{item_id}/adjust",
        json={"delta": -3, "reason_code": "CYCLE_COUNT", "note": "Shelf recount"},
    )
    assert ok.status_code == 200
    assert ok.json()["item"]["quantity_on_hand"] == 5


def test_reserve_release_and_prevent_over_allocation(client: TestClient):
    item_id = client.post(
        "/api/food-inventory/items",
        json={"name": "Peanut Butter", "category": "Protein", "unit": "jars", "quantity_on_hand": 10},
    ).json()["id"]

    res = client.post(
        f"/api/food-inventory/items/{item_id}/reserve",
        json={"quantity": 7, "request_ref": "REQ-1001"},
    )
    assert res.status_code == 201, res.text
    assert res.json()["item"]["reserved_quantity"] == 7
    assert res.json()["item"]["available_quantity"] == 3

    # Over-allocation blocked
    over = client.post(
        f"/api/food-inventory/items/{item_id}/reserve",
        json={"quantity": 4, "request_ref": "REQ-1002"},
    )
    assert over.status_code == 409

    # Release restores available quantity
    res_id = res.json()["reservation"]["id"]
    rel = client.post(f"/api/food-inventory/reservations/{res_id}/release")
    assert rel.status_code == 200, rel.text
    assert rel.json()["item"]["reserved_quantity"] == 0
    assert rel.json()["item"]["available_quantity"] == 10
    assert rel.json()["reservation"]["status"] == "Released"

    # Releasing again is blocked
    rel2 = client.post(f"/api/food-inventory/reservations/{res_id}/release")
    assert rel2.status_code == 409


def test_partial_fulfillment_substitution_and_no_double_decrement(client: TestClient):
    primary_id = client.post(
        "/api/food-inventory/items",
        json={"name": "Canned Tuna", "category": "Protein", "unit": "cans", "quantity_on_hand": 10},
    ).json()["id"]
    sub_id = client.post(
        "/api/food-inventory/items",
        json={"name": "Canned Chicken", "category": "Protein", "unit": "cans", "quantity_on_hand": 6},
    ).json()["id"]

    res_id = client.post(
        f"/api/food-inventory/items/{primary_id}/reserve",
        json={"quantity": 5, "request_ref": "REQ-2001"},
    ).json()["reservation"]["id"]

    # Partial fulfillment of 3 + 2 substitute cans
    dist1 = client.post(
        f"/api/food-inventory/reservations/{res_id}/distribute",
        json={
            "quantity": 3,
            "substitute_item_id": sub_id,
            "substitute_quantity": 2,
            "note": "Substituted 2 cans of chicken",
        },
    )
    assert dist1.status_code == 200, dist1.text
    assert dist1.json()["reservation"]["status"] == "Partially Fulfilled"
    assert dist1.json()["item"]["quantity_on_hand"] == 7
    assert dist1.json()["item"]["reserved_quantity"] == 2
    assert dist1.json()["substitute_item"]["quantity_on_hand"] == 4

    # Distribute remaining 2
    dist2 = client.post(
        f"/api/food-inventory/reservations/{res_id}/distribute",
        json={"quantity": 2},
    )
    assert dist2.status_code == 200, dist2.text
    assert dist2.json()["reservation"]["status"] == "Fulfilled"
    assert dist2.json()["item"]["quantity_on_hand"] == 5
    assert dist2.json()["item"]["reserved_quantity"] == 0

    # Double decrement blocked
    dist3 = client.post(f"/api/food-inventory/reservations/{res_id}/distribute", json={"quantity": 1})
    assert dist3.status_code == 409

    rec = client.get("/api/food-inventory/reconcile").json()
    assert rec["reconciled"] is True


def test_write_off_and_fefo_ordering(client: TestClient):
    item_id = client.post(
        "/api/food-inventory/items",
        json={
            "name": "Fresh Milk",
            "category": "Dairy",
            "unit": "gallons",
            "quantity_on_hand": 5,
            "low_stock_threshold": 6,
            "lot_code": "LOT-LATER",
            "expires_at": "2026-12-28",
        },
    ).json()["id"]

    # Receive an earlier-expiring lot and an undated lot
    client.post(
        f"/api/food-inventory/items/{item_id}/receive",
        json={"quantity": 4, "lot_code": "LOT-SOONEST", "expires_at": "2026-12-20"},
    )
    client.post(
        f"/api/food-inventory/items/{item_id}/receive",
        json={"quantity": 3, "lot_code": "LOT-UNDATED"},
    )

    fefo = client.get(f"/api/food-inventory/fefo?item_id={item_id}")
    assert fefo.status_code == 200
    data = fefo.json()
    assert data["strategy"] == "FEFO"
    assert data["requires_staff_inspection"] is True
    assert data["safety_disclaimer"] == FEFO_SAFETY_DISCLAIMER
    codes = [lot["lot_code"] for lot in data["recommendations"]]
    assert codes == ["LOT-SOONEST", "LOT-LATER", "LOT-UNDATED"]

    # Write-off 2 gallons due to spoilage
    wo = client.post(
        f"/api/food-inventory/items/{item_id}/write-off",
        json={"quantity": 2, "reason_code": "SPOILAGE", "note": "Damaged seal"},
    )
    assert wo.status_code == 200
    assert wo.json()["item"]["quantity_on_hand"] == 10


def test_search_filters_alerts_export_and_ui(client: TestClient):
    client.post(
        "/api/food-inventory/items",
        json={
            "name": "Baby Formula",
            "category": "Infant",
            "unit": "tins",
            "location": "Cold Storage",
            "quantity_on_hand": 3,
            "low_stock_threshold": 5,
            "lot_code": "INF-99",
        },
    )
    client.post(
        "/api/food-inventory/items",
        json={
            "name": "Rice 5lb",
            "category": "Grains",
            "unit": "bags",
            "location": "Dry Shelf B1",
            "quantity_on_hand": 30,
            "low_stock_threshold": 10,
        },
    )

    # Search and filter
    res = client.get("/api/food-inventory/items?q=formula&location=Cold+Storage&low_stock_only=true")
    assert res.status_code == 200
    assert res.json()["count"] == 1
    assert res.json()["items"][0]["name"] == "Baby Formula"

    # Low-stock alerts
    alerts = client.get("/api/food-inventory/alerts/low-stock").json()
    assert alerts["count"] == 1
    assert alerts["alerts"][0]["name"] == "Baby Formula"

    # CSV and JSON export
    csv_resp = client.get("/api/food-inventory/export?fmt=csv")
    assert csv_resp.status_code == 200
    assert "Baby Formula" in csv_resp.text
    assert "quantity_on_hand" in csv_resp.text

    json_resp = client.get("/api/food-inventory/export?fmt=json")
    assert json_resp.status_code == 200
    assert json_resp.json()["count"] == 2

    # UI view renders cleanly
    ui = client.get("/food-inventory")
    assert ui.status_code == 200
    assert "Harborlight Food Inventory" in ui.text
    assert "FEFO" in ui.text


def test_unauthorized_blocked_when_auth_enabled(tmp_path, monkeypatch):
    db_file = tmp_path / "test_food_auth.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", False)
    m.init()
    ensure_food_inventory_tables()
    with TestClient(m.app) as c:
        r = c.get("/api/food-inventory/items")
        assert r.status_code in (401, 403)
