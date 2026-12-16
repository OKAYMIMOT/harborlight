"""Tests for PR 1.4 — 3.4 Food safety and recalls."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m
from food_safety_recalls import ensure_food_safety_tables


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_food_safety.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    m.init()
    ensure_food_safety_tables()
    with TestClient(m.app) as c:
        yield c


def _create_lot(client: TestClient, **overrides):
    payload = {
        "item_id": 101,
        "lot_number": "LOT-2026-A",
        "expiry_date": "2026-12-30",
        "storage_location": "Walk-in Cooler",
        "source_reference": "DON-1001",
        "quantity_on_hand": 20,
    }
    payload.update(overrides)
    r = client.post("/api/food-safety/lots", json=payload)
    assert r.status_code == 200, r.text
    return r.json()


def test_lot_traceability_and_unknown_metadata_representation(client: TestClient):
    known = _create_lot(client, lot_number="LOT-A1", expiry_date="2026-12-28")
    assert known["lot_unknown"] is False
    assert known["expiry_unknown"] is False
    assert known["lot_number"] == "LOT-A1"
    assert known["quantity_available"] == 20

    unknown = _create_lot(
        client,
        lot_number=None,
        expiry_date=None,
        unknown_reason="Bulk produce bin without packaging label",
    )
    assert unknown["lot_unknown"] is True
    assert unknown["expiry_unknown"] is True
    assert unknown["lot_number"] is None
    assert unknown["expiry_date"] is None
    assert "Bulk produce" in unknown["unknown_reason"]


def test_deterministic_fefo_ordering_and_exclusions(client: TestClient):
    lot_later = _create_lot(client, item_id=201, lot_number="L-LATER", expiry_date="2026-12-31", quantity_on_hand=10)
    lot_earliest = _create_lot(client, item_id=201, lot_number="L-EARLY", expiry_date="2026-12-20", quantity_on_hand=5)
    lot_undated = _create_lot(client, item_id=201, lot_number="L-UNDATED", expiry_date=None, quantity_on_hand=8)
    lot_expired = _create_lot(client, item_id=201, lot_number="L-EXP", expiry_date="2026-12-10", quantity_on_hand=12)
    lot_quarantined = _create_lot(
        client, item_id=201, lot_number="L-HOLD", expiry_date="2026-12-19", quantity_on_hand=6, status="quarantined"
    )

    r = client.get("/api/food-safety/fefo/201", params={"as_of_date": "2026-12-16"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "FEFO alone does not establish food safety" in data["advisory_note"]

    rec_ids = [lot["id"] for lot in data["recommended_lots"]]
    assert rec_ids == [lot_earliest["id"], lot_later["id"], lot_undated["id"]]

    excluded_ids = {lot["id"] for lot in data["excluded_lots"]}
    assert excluded_ids == {lot_expired["id"], lot_quarantined["id"]}


def test_quarantined_recalled_and_expired_stock_cannot_be_allocated(client: TestClient):
    # Past-expiry lot (status still 'available', but expiry_date < as_of_date)
    expired_lot = _create_lot(client, lot_number="L-PAST", expiry_date="2026-12-01", quantity_on_hand=10)
    r = client.post(
        f"/api/food-safety/lots/{expired_lot['id']}/reserve",
        json={"quantity": 2, "as_of_date": "2026-12-16"},
    )
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "LOT_NOT_ALLOCATABLE"
    assert r.json()["detail"]["effective_status"] == "expired"

    # Quarantined lot
    held_lot = _create_lot(client, lot_number="L-Q", expiry_date="2027-01-15", quantity_on_hand=10)
    r = client.post(
        f"/api/food-safety/lots/{held_lot['id']}/status",
        json={"status": "quarantined", "reason": "Damaged seal under inspection"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "quarantined"

    r = client.post(f"/api/food-safety/lots/{held_lot['id']}/reserve", json={"quantity": 1})
    assert r.status_code == 409
    assert r.json()["detail"]["effective_status"] == "quarantined"

    r = client.post(f"/api/food-safety/lots/{held_lot['id']}/distribute", json={"quantity": 1})
    assert r.status_code == 409


def test_reservation_release_and_distribution_flow(client: TestClient):
    lot = _create_lot(client, lot_number="L-FLOW", expiry_date="2027-01-10", quantity_on_hand=10)

    # Reserve 4
    r = client.post(
        f"/api/food-safety/lots/{lot['id']}/reserve",
        json={"quantity": 4, "request_id": 55, "as_of_date": "2026-12-16"},
    )
    assert r.status_code == 200
    res_id = r.json()["reservation"]["id"]
    assert r.json()["lot"]["quantity_reserved"] == 4
    assert r.json()["lot"]["quantity_available"] == 6

    # Over-reserve 7 should fail
    r = client.post(
        f"/api/food-safety/lots/{lot['id']}/reserve",
        json={"quantity": 7, "as_of_date": "2026-12-16"},
    )
    assert r.status_code == 409

    # Release reservation
    r = client.post(f"/api/food-safety/reservations/{res_id}/release")
    assert r.status_code == 200
    assert r.json()["status"] == "released"

    # Reserve 3 and distribute
    r = client.post(
        f"/api/food-safety/lots/{lot['id']}/reserve",
        json={"quantity": 3, "request_id": 56, "as_of_date": "2026-12-16"},
    )
    res2_id = r.json()["reservation"]["id"]
    r = client.post(
        f"/api/food-safety/lots/{lot['id']}/distribute",
        json={"quantity": 3, "reservation_id": res2_id, "as_of_date": "2026-12-16"},
    )
    assert r.status_code == 200
    assert r.json()["lot"]["quantity_on_hand"] == 7
    assert r.json()["lot"]["quantity_reserved"] == 0


def test_recall_simulation_and_execution_traceability(client: TestClient):
    lot_bad = _create_lot(client, item_id=301, lot_number="RECALL-99", expiry_date="2027-02-01", quantity_on_hand=15)
    lot_good = _create_lot(client, item_id=301, lot_number="SAFE-01", expiry_date="2027-02-01", quantity_on_hand=15)
    lot_unknown = _create_lot(
        client,
        item_id=301,
        lot_number=None,
        expiry_date="2027-02-01",
        quantity_on_hand=5,
        unknown_reason="Unlabeled donation box",
    )

    # Create one active reservation and one completed distribution on the recalled lot
    r_res = client.post(
        f"/api/food-safety/lots/{lot_bad['id']}/reserve",
        json={"quantity": 3, "request_id": 701, "as_of_date": "2026-12-16"},
    )
    assert r_res.status_code == 200
    r_dist = client.post(
        f"/api/food-safety/lots/{lot_bad['id']}/distribute",
        json={"quantity": 2, "request_id": 702, "as_of_date": "2026-12-16"},
    )
    assert r_dist.status_code == 200

    # Dry-run recall simulation
    sim = client.post(
        "/api/food-safety/recalls/simulate",
        json={"affected_lot_numbers": ["RECALL-99"], "affected_item_ids": [301]},
    )
    assert sim.status_code == 200, sim.text
    sim_data = sim.json()
    assert sim_data["simulation"] is True
    assert [l["id"] for l in sim_data["affected_lots"]] == [lot_bad["id"]]
    assert len(sim_data["affected_reservations"]) == 1
    assert len(sim_data["affected_distributions"]) == 1
    assert [u["lot_id"] for u in sim_data["unknown_lot_exceptions"]] == [lot_unknown["id"]]

    # Lot is still available after dry-run simulation
    assert client.get(f"/api/food-safety/lots/{lot_bad['id']}").json()["status"] == "available"

    # Execute real recall with auto_quarantine=True
    rec = client.post(
        "/api/food-safety/recalls",
        json={
            "recall_ref": "FDA-2026-042",
            "title": "Peanut Butter Lot Recall",
            "reason": "Potential allergen contamination",
            "affected_lot_numbers": ["RECALL-99"],
            "affected_item_ids": [301],
            "auto_quarantine": True,
        },
    )
    assert rec.status_code == 200, rec.text
    rec_data = rec.json()
    assert rec_data["affected_lots"][0]["status"] == "recalled"
    assert len(rec_data["affected_reservations"]) == 1
    assert len(rec_data["affected_distributions"]) == 1

    # Recalled lot is now blocked from allocation; safe lot remains allocatable
    r_block = client.post(
        f"/api/food-safety/lots/{lot_bad['id']}/reserve",
        json={"quantity": 1, "as_of_date": "2026-12-16"},
    )
    assert r_block.status_code == 409
    assert r_block.json()["detail"]["effective_status"] == "recalled"

    r_ok = client.post(
        f"/api/food-safety/lots/{lot_good['id']}/reserve",
        json={"quantity": 1, "as_of_date": "2026-12-16"},
    )
    assert r_ok.status_code == 200


def test_alerts_disposition_and_optional_inspection_logs(client: TestClient):
    _create_lot(client, lot_number="L-EXP-ALERT", expiry_date="2026-12-10", quantity_on_hand=4)
    _create_lot(client, lot_number="L-NEAR-ALERT", expiry_date="2026-12-20", quantity_on_hand=6)
    lot_disp = _create_lot(client, lot_number="L-DISP", expiry_date="2026-12-25", quantity_on_hand=5)

    alerts = client.get(
        "/api/food-safety/alerts",
        params={"near_expiry_days": 7, "as_of_date": "2026-12-16"},
    )
    assert alerts.status_code == 200
    a_data = alerts.json()
    assert len(a_data["expired_lots"]) == 1
    assert len(a_data["near_expiry_lots"]) == 1

    # Dispose lot and verify on-hand becomes 0 and audit event is recorded
    disp = client.post(
        f"/api/food-safety/lots/{lot_disp['id']}/status",
        json={
            "status": "disposed",
            "reason": "Packaging punctured during handling",
            "disposition_method": "discarded",
            "disposition_note": "Disposed in organic waste bin",
        },
    )
    assert disp.status_code == 200
    assert disp.json()["quantity_on_hand"] == 0
    detail = client.get(f"/api/food-safety/lots/{lot_disp['id']}").json()
    assert any(e["event_type"] == "status_disposed" for e in detail["events"])

    # Optional temperature/inspection log
    insp = client.post(
        "/api/food-safety/inspections",
        json={
            "storage_location": "Walk-in Cooler",
            "lot_id": lot_disp["id"],
            "temperature_f": 37.5,
            "condition": "acceptable",
            "passed": True,
            "notes": "Morning temp check",
        },
    )
    assert insp.status_code == 200
    assert insp.json()["temperature_f"] == 37.5
    logs = client.get("/api/food-safety/inspections", params={"storage_location": "Walk-in Cooler"}).json()
    assert logs["count"] == 1


def test_sweep_expired_lots_transitions_and_preserves_unknown_expiry(client: TestClient):
    """PR 1.19 (PR B4): Expired sweep marks past-due lots expired without fabricating unknown dates."""

    past_lot = client.post(
        "/api/food-safety/lots",
        json={"item_id": 601, "lot_number": "LOT-PAST", "expiry_date": "2026-01-10", "quantity_on_hand": 8},
    ).json()
    future_lot = client.post(
        "/api/food-safety/lots",
        json={"item_id": 601, "lot_number": "LOT-FUTURE", "expiry_date": "2026-08-01", "quantity_on_hand": 10},
    ).json()
    unknown_lot = client.post(
        "/api/food-safety/lots",
        json={
            "item_id": 601,
            "lot_number": "LOT-UNK-EXP",
            "expiry_unknown": True,
            "unknown_reason": "Label smudged",
            "quantity_on_hand": 4,
        },
    ).json()

    sweep = client.post(
        "/api/food-safety/lots/sweep-expired",
        json={"as_of_date": "2026-04-01"},
    )
    assert sweep.status_code == 200
    body = sweep.json()
    assert body["transitioned_count"] == 1
    assert body["transitioned_lots"][0]["id"] == past_lot["id"]
    assert body["transitioned_lots"][0]["status"] == "expired"
    assert unknown_lot["id"] in body["skipped_unknown_expiry_lot_ids"]

    # Future lot remains available; swept lot is blocked from reservation
    assert client.get(f"/api/food-safety/lots/{future_lot['id']}").json()["status"] == "available"
    blocked = client.post(
        f"/api/food-safety/lots/{past_lot['id']}/reserve",
        json={"quantity": 1, "as_of_date": "2026-04-01"},
    )
    assert blocked.status_code == 409


def test_recall_resolution_lifecycle(client: TestClient):
    """PR 1.19 (PR B4): Active recalls can be resolved once with staff attribution."""

    client.post(
        "/api/food-safety/lots",
        json={"item_id": 701, "lot_number": "REC-701", "expiry_date": "2026-12-01", "quantity_on_hand": 5},
    )
    created = client.post(
        "/api/food-safety/recalls",
        json={
            "recall_ref": "FDA-2026-701",
            "title": "Allergen recall",
            "reason": "Undeclared allergen",
            "affected_lot_numbers": ["REC-701"],
            "auto_quarantine": True,
        },
    )
    assert created.status_code == 200
    recall_id = created.json()["recall"]["id"]
    assert created.json()["recall"]["status"] == "active"

    resolved = client.post(
        f"/api/food-safety/recalls/{recall_id}/resolve",
        json={"resolution_notes": "All affected units disposed and verified."},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert "All affected units disposed" in resolved.json()["reason"]

    # Re-resolving an already resolved recall returns 409
    again = client.post(f"/api/food-safety/recalls/{recall_id}/resolve", json={})
    assert again.status_code == 409

    # Unknown recall returns 404
    missing = client.post("/api/food-safety/recalls/999999/resolve", json={})
    assert missing.status_code == 404


def test_food_safety_ui_route_renders_accessible_controls(client: TestClient):
    """PR 1.19 (PR B4): /food-safety UI view is mounted cleanly with accessible controls."""
    resp = client.get("/food-safety")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    html = resp.text
    assert "Expiry, Food Safety" in html
    assert "Skip to main content" in html
    assert "/api/food-safety/alerts" in html
    assert "/api/food-safety/recalls" in html
