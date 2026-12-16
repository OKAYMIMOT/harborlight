"""PR 1.18 (PR B3) — Inventory ledger and stock integrity test suite.

Covers all PR B3 acceptance criteria:
1. Concurrent allocation tests cannot over-reserve inventory.
2. Every quantity change has a traceable transaction (receive, adjust, reserve,
   release, distribute, write-off, correction).
3. Available stock is calculated consistently across all endpoints.
4. Unauthorized users cannot change inventory.
5. Reconciliation tests prove ledger totals and open reservations match displayed balances.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import main as m


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "b3_inventory_integrity.db"
    monkeypatch.setattr(m, "DB", db_path)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    m.init()
    with TestClient(m.app) as c:
        yield c


def test_concurrent_reservations_cannot_over_allocate(client: TestClient):
    """AC1: Concurrent allocation threads cannot over-reserve available stock."""
    created = client.post(
        "/api/food-inventory/items",
        json={
            "name": "Canned Black Beans",
            "category": "Canned Goods",
            "unit": "cans",
            "location": "Dry Shelf A1",
            "quantity_on_hand": 10,
            "low_stock_threshold": 3,
            "lot_code": "LOT-BEANS-01",
            "expires_at": "2027-06-01",
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    # 8 concurrent threads each try to reserve 3 cans from 10 available.
    # At most 3 reservations (9 cans) can succeed; at least 5 must be rejected (409).
    def attempt_reserve(idx: int) -> int:
        res = client.post(
            f"/api/food-inventory/items/{item_id}/reserve",
            json={
                "quantity": 3,
                "request_ref": f"CONC-REQ-{idx}",
                "idempotency_key": f"conc-key-{idx}",
            },
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(attempt_reserve, range(8)))

    succeeded = statuses.count(201)
    conflicts = statuses.count(409)
    assert succeeded <= 3
    assert succeeded >= 1
    assert succeeded + conflicts == 8

    item = client.get(f"/api/food-inventory/items/{item_id}").json()
    assert item["quantity_on_hand"] == 10
    assert item["reserved_quantity"] == succeeded * 3
    assert item["available_quantity"] == 10 - (succeeded * 3)
    assert item["available_quantity"] >= 0

    rec = client.get("/api/food-inventory/reconcile").json()
    assert rec["reconciled"] is True
    assert rec["discrepancies"] == []


def test_correction_transaction_and_full_traceability(client: TestClient):
    """AC2: Every quantity change including CORRECTION has a traceable ledger transaction."""
    created = client.post(
        "/api/food-inventory/items",
        json={
            "name": "Brown Rice 2lb",
            "category": "Grains",
            "unit": "bags",
            "location": "Rack B2",
            "quantity_on_hand": 20,
            "low_stock_threshold": 5,
            "lot_code": "RICE-2026A",
            "expires_at": "2027-12-31",
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    # Receive +10
    r_rec = client.post(
        f"/api/food-inventory/items/{item_id}/receive",
        json={"quantity": 10, "lot_code": "RICE-2026B", "idempotency_key": "b3-rec-1"},
    )
    assert r_rec.status_code == 200
    rec_ledger_id = r_rec.json()["ledger_entry"]["id"]

    # Correction: -2 referencing the receive ledger entry
    r_corr = client.post(
        f"/api/food-inventory/items/{item_id}/correct",
        json={
            "delta_on_hand": -2,
            "reason_code": "DATA_ENTRY_ERROR",
            "reference_ledger_id": rec_ledger_id,
            "note": "Counted 8 bags instead of 10 on pallet",
            "idempotency_key": "b3-corr-1",
        },
    )
    assert r_corr.status_code == 200
    corr_data = r_corr.json()
    assert corr_data["idempotent_replay"] is False
    assert corr_data["item"]["quantity_on_hand"] == 28
    assert corr_data["ledger_entry"]["tx_type"] == "CORRECTION"
    assert corr_data["ledger_entry"]["reason_code"] == "DATA_ENTRY_ERROR"
    assert f"[ref_ledger_id={rec_ledger_id}]" in corr_data["ledger_entry"]["note"]

    # Idempotent replay on correction prevents duplicate posting
    r_corr_dup = client.post(
        f"/api/food-inventory/items/{item_id}/correct",
        json={
            "delta_on_hand": -2,
            "reason_code": "DATA_ENTRY_ERROR",
            "reference_ledger_id": rec_ledger_id,
            "note": "Counted 8 bags instead of 10 on pallet",
            "idempotency_key": "b3-corr-1",
        },
    )
    assert r_corr_dup.status_code == 200
    assert r_corr_dup.json()["idempotent_replay"] is True
    assert r_corr_dup.json()["item"]["quantity_on_hand"] == 28

    # Invalid reason code and zero delta are rejected
    assert (
        client.post(
            f"/api/food-inventory/items/{item_id}/correct",
            json={"delta_on_hand": 0, "reason_code": "CORRECTION"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/food-inventory/items/{item_id}/correct",
            json={"delta_on_hand": -1, "reason_code": "BOGUS_REASON"},
        ).status_code
        == 400
    )

    # Reserve 10, then try correction that would dip below reserved -> 409
    r_res = client.post(
        f"/api/food-inventory/items/{item_id}/reserve",
        json={"quantity": 10, "request_ref": "HH-100"},
    )
    assert r_res.status_code == 201
    res_id = r_res.json()["reservation"]["id"]

    assert (
        client.post(
            f"/api/food-inventory/items/{item_id}/correct",
            json={"delta_on_hand": -20, "reason_code": "AUDIT_CORRECTION"},
        ).status_code
        == 409
    )

    # Adjust (-3), Distribute (6 of 10), Release (remaining 4), Write-off (2)
    assert (
        client.post(
            f"/api/food-inventory/items/{item_id}/adjust",
            json={"delta": -3, "reason_code": "CYCLE_COUNT"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/food-inventory/reservations/{res_id}/distribute",
            json={"quantity": 6, "idempotency_key": "b3-dist-1"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/food-inventory/reservations/{res_id}/release").status_code == 200
    assert (
        client.post(
            f"/api/food-inventory/items/{item_id}/write-off",
            json={"quantity": 2, "reason_code": "DAMAGE"},
        ).status_code
        == 200
    )

    # Global ledger history contains all 7 transaction types
    ledger = client.get("/api/food-inventory/ledger", params={"item_id": item_id}).json()
    tx_types = {e["tx_type"] for e in ledger["entries"]}
    assert {"RECEIVE", "CORRECTION", "RESERVE", "ADJUST", "DISTRIBUTE", "RELEASE", "WRITE_OFF"}.issubset(tx_types)

    # Filter global ledger by tx_type=CORRECTION
    corr_only = client.get("/api/food-inventory/ledger", params={"tx_type": "CORRECTION"}).json()
    assert corr_only["count"] == 1
    assert corr_only["entries"][0]["tx_type"] == "CORRECTION"
    assert corr_only["entries"][0]["item_name"] == "Brown Rice 2lb"


def test_available_stock_consistency_and_reconciliation_tamper_detection(client: TestClient):
    """AC3 & AC5: Available stock is consistent and reconciliation detects any balance drift."""
    created = client.post(
        "/api/food-inventory/items",
        json={
            "name": "Peanut Butter 16oz",
            "category": "Protein",
            "unit": "jars",
            "location": "Shelf C3",
            "quantity_on_hand": 15,
            "low_stock_threshold": 10,
        },
    )
    item_id = created.json()["id"]
    client.post(f"/api/food-inventory/items/{item_id}/reserve", json={"quantity": 6})

    # Verify available_quantity == on_hand - reserved (9) across all endpoints
    item_get = client.get(f"/api/food-inventory/items/{item_id}").json()
    item_list = client.get("/api/food-inventory/items").json()["items"][0]
    alerts = client.get("/api/food-inventory/alerts/low-stock").json()["alerts"]
    export_json = client.get("/api/food-inventory/export", params={"fmt": "json"}).json()["items"][0]
    rec = client.get("/api/food-inventory/reconcile").json()

    for view in (item_get, item_list, alerts[0], export_json):
        assert view["quantity_on_hand"] == 15
        assert view["reserved_quantity"] == 6
        assert view["available_quantity"] == 9
        assert view["is_low_stock"] is True

    assert rec["reconciled"] is True
    assert rec["total_on_hand"] == 15
    assert rec["total_reserved"] == 6
    assert rec["total_available"] == 9
    assert rec["total_ledger_entries"] == 2

    # Simulate direct DB drift (bypassing ledger) and verify reconcile catches it
    with m.connect() as c:
        c.execute("UPDATE food_inventory_items SET quantity_on_hand = 99 WHERE id = ?", (item_id,))
        c.commit()

    rec_after = client.get("/api/food-inventory/reconcile").json()
    assert rec_after["reconciled"] is False
    assert len(rec_after["discrepancies"]) == 1
    assert rec_after["discrepancies"][0]["displayed_on_hand"] == 99
    assert rec_after["discrepancies"][0]["ledger_on_hand"] == 15


def test_unauthorized_users_cannot_change_or_read_inventory(tmp_path, monkeypatch):
    """AC4: Unauthorized users cannot change inventory when auth is enabled."""
    db_path = tmp_path / "b3_auth.db"
    monkeypatch.setattr(m, "DB", db_path)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", False)
    m.init()

    with TestClient(m.app) as c:
        for method, path, body in [
            ("GET", "/api/food-inventory/items", None),
            ("GET", "/api/food-inventory/ledger", None),
            ("GET", "/api/food-inventory/reconcile", None),
            ("POST", "/api/food-inventory/items", {"name": "Unauthorized Item"}),
            ("POST", "/api/food-inventory/items/1/receive", {"quantity": 5}),
            ("POST", "/api/food-inventory/items/1/adjust", {"delta": 1, "reason_code": "CYCLE_COUNT"}),
            ("POST", "/api/food-inventory/items/1/correct", {"delta_on_hand": 1, "reason_code": "CORRECTION"}),
            ("POST", "/api/food-inventory/items/1/reserve", {"quantity": 1}),
            ("POST", "/api/food-inventory/items/1/write-off", {"quantity": 1, "reason_code": "DAMAGE"}),
        ]:
            resp = c.request(method, path, json=body)
            assert resp.status_code in (401, 403), f"Expected 401/403 for {method} {path}, got {resp.status_code}"


def test_food_inventory_ui_includes_reconciliation_and_transaction_history(client: TestClient):
    """UI view at /food-inventory renders stock balances, reconciliation, and transaction history."""
    resp = client.get("/food-inventory")
    assert resp.status_code == 200
    html = resp.text
    assert "Stock Balances (On-Hand / Reserved / Available)" in html
    assert "Ledger Reconciliation" in html
    assert "Recent Transaction History" in html
    assert "/api/food-inventory/reconcile" in html
    assert "/api/food-inventory/ledger" in html
