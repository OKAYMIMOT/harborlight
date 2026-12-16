"""Tests for PR 1.6 — 3.6 Distribution and fulfillment."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m
import food_inventory as fi
import distribution_fulfillment as df


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_distribution_fulfillment.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    m.init()
    fi.ensure_food_inventory_tables()
    df.ensure_distribution_tables()
    with TestClient(m.app) as c:
        yield c


def _seed_item(name: str, on_hand: float, unit: str = "cans") -> int:
    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO food_inventory_items
                (org_id, name, category, unit, location, quantity_on_hand, reserved_quantity, low_stock_threshold, created_at, updated_at)
            VALUES (?, ?, 'Pantry', ?, 'Shelf A', ?, 0, 5, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (m.DEFAULT_ORG_ID, name, unit, int(on_hand)),
        )
        c.commit()
        return int(cur.lastrowid)


def _get_item_qty(item_id: int) -> tuple[float, float]:
    with m.connect() as c:
        row = c.execute(
            "SELECT quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE id = ?",
            (item_id,),
        ).fetchone()
        return float(row["quantity_on_hand"]), float(row["reserved_quantity"])


def test_session_capacity_walkin_and_day_view(client: TestClient):
    beans_id = _seed_item("Black Beans", 50.0, "cans")
    rice_id = _seed_item("Brown Rice", 30.0, "bags")

    # Create session with capacity 2, walk-ins enabled
    r = client.post(
        "/api/distribution/sessions",
        json={
            "title": "Saturday Morning Pantry",
            "session_date": "2026-12-19",
            "start_time": "09:00",
            "end_time": "12:00",
            "location": "Big Bear Community Hall",
            "capacity": 2,
            "allow_walk_ins": True,
            "operating_hours_note": "Doors open 8:45 AM",
        },
    )
    assert r.status_code == 201, r.text
    sess = r.json()
    sid = sess["id"]
    assert sess["remaining_capacity"] == 2

    # Schedule 1 appointment + 1 walk-in
    r1 = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={
            "household_id": 101,
            "household_name": "Rivera Family",
            "household_size": 4,
            "request_id": 501,
            "entry_type": "appointment",
        },
    )
    assert r1.status_code == 201, r1.text
    appt1 = r1.json()
    assert appt1["status"] == "scheduled"

    r2 = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={
            "household_id": 102,
            "household_name": "Chen Household",
            "household_size": 2,
            "entry_type": "walk_in",
        },
    )
    assert r2.status_code == 201, r2.text
    appt2 = r2.json()
    assert appt2["status"] == "checked_in"
    assert appt2["entry_type"] == "walk_in"

    # Third booking must be rejected due to capacity=2
    r3 = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={"household_name": "Overflow Family", "household_size": 3, "entry_type": "appointment"},
    )
    assert r3.status_code == 409

    # Set package lines for both households
    client.put(
        f"/api/distribution/appointments/{appt1['id']}/package",
        json={
            "lines": [
                {"inventory_item_id": beans_id, "requested_qty": 4},
                {"inventory_item_id": rice_id, "requested_qty": 2},
            ],
            "reserve_immediately": True,
        },
    )
    client.put(
        f"/api/distribution/appointments/{appt2['id']}/package",
        json={
            "lines": [{"inventory_item_id": beans_id, "requested_qty": 2}],
            "reserve_immediately": True,
        },
    )

    # Operational day view aggregates expected households and required resources
    dv = client.get(f"/api/distribution/sessions/{sid}/day-view")
    assert dv.status_code == 200, dv.text
    body = dv.json()
    assert body["session"]["active_count"] == 2
    assert body["session"]["remaining_capacity"] == 0
    assert body["session"]["walk_in_count"] == 1
    assert len(body["expected_households"]) == 2
    res_map = {x["item_name"]: x for x in body["required_resources"]}
    assert res_map["Black Beans"]["total_requested"] == 6.0
    assert res_map["Black Beans"]["total_reserved"] == 6.0
    assert res_map["Brown Rice"]["total_requested"] == 2.0


def test_full_fulfillment_idempotency_and_no_double_decrement(client: TestClient):
    pasta_id = _seed_item("Whole Grain Pasta", 20.0, "boxes")
    sauce_id = _seed_item("Tomato Sauce", 15.0, "jars")

    # Create package template
    tr = client.post(
        "/api/distribution/templates",
        json={
            "name": "Family Box (3-5)",
            "min_household_size": 3,
            "max_household_size": 5,
            "items": [
                {"inventory_item_id": pasta_id, "quantity": 3},
                {"inventory_item_id": sauce_id, "quantity": 2},
            ],
        },
    )
    assert tr.status_code == 201, tr.text
    tmpl_id = tr.json()["id"]

    # Create session & book appointment using template
    sid = client.post(
        "/api/distribution/sessions",
        json={
            "title": "Midweek Distribution",
            "session_date": "2026-12-20",
            "start_time": "13:00",
            "end_time": "16:00",
            "capacity": 10,
        },
    ).json()["id"]

    appt = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={
            "household_id": 201,
            "household_name": "Patel Family",
            "household_size": 4,
            "request_id": 701,
            "template_id": tmpl_id,
        },
    ).json()
    aid = appt["id"]
    assert len(appt["package_lines"]) == 2

    # Check in and reserve stock
    ci = client.post(f"/api/distribution/appointments/{aid}/check-in")
    assert ci.status_code == 200
    assert ci.json()["status"] == "checked_in"

    res = client.post(f"/api/distribution/appointments/{aid}/reserve")
    assert res.status_code == 200
    assert _get_item_qty(pasta_id) == (20.0, 3.0)
    assert _get_item_qty(sauce_id) == (15.0, 2.0)

    lines = res.json()["package_lines"]
    fulfill_payload = {
        "idempotency_key": "fulfill-patel-2026-12-20",
        "lines": [
            {"line_id": lines[0]["id"], "distributed_qty": 3},
            {"line_id": lines[1]["id"], "distributed_qty": 2},
        ],
    }

    # First fulfillment decrements stock once and creates completion record
    f1 = client.post(f"/api/distribution/appointments/{aid}/fulfill", json=fulfill_payload)
    assert f1.status_code == 200, f1.text
    d1 = f1.json()
    assert d1["status"] == "fulfilled"
    assert d1["idempotent_replay"] is False
    assert d1["completion"]["completion_number"].startswith("DIST-")
    assert _get_item_qty(pasta_id) == (17.0, 0.0)
    assert _get_item_qty(sauce_id) == (13.0, 0.0)

    # Replay with same idempotency key must NOT double-decrement
    f2 = client.post(f"/api/distribution/appointments/{aid}/fulfill", json=fulfill_payload)
    assert f2.status_code == 200
    assert f2.json()["idempotent_replay"] is True
    assert _get_item_qty(pasta_id) == (17.0, 0.0)
    assert _get_item_qty(sauce_id) == (13.0, 0.0)

    # Second submission without idempotency key must fail with 409
    f3 = client.post(
        f"/api/distribution/appointments/{aid}/fulfill",
        json={"lines": fulfill_payload["lines"]},
    )
    assert f3.status_code == 409

    # Household history records the lifecycle
    hist = client.get("/api/distribution/history", params={"household_id": 201, "request_id": 701})
    assert hist.status_code == 200
    events = [h["event_type"] for h in hist.json()["history"]]
    assert "appointment_scheduled" in events
    assert "checked_in" in events
    assert "fulfilled" in events


def test_partial_fulfillment_substitutions_unavailable_and_followup(client: TestClient):
    milk_id = _seed_item("Shelf-Stable Milk", 10.0, "cartons")
    oat_id = _seed_item("Oat Milk", 10.0, "cartons")

    sid = client.post(
        "/api/distribution/sessions",
        json={
            "title": "Afternoon Pickup",
            "session_date": "2026-12-21",
            "start_time": "14:00",
            "end_time": "17:00",
            "capacity": 5,
        },
    ).json()["id"]

    aid = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={"household_id": 301, "household_name": "Gomez Family", "household_size": 3},
    ).json()["id"]

    pkg = client.put(
        f"/api/distribution/appointments/{aid}/package",
        json={
            "lines": [
                {"inventory_item_id": milk_id, "requested_qty": 4},
                {"inventory_item_id": oat_id, "requested_qty": 2, "substituted_for": "Dairy Milk"},
            ],
            "reserve_immediately": True,
        },
    ).json()
    l1, l2 = pkg["package_lines"][0]["id"], pkg["package_lines"][1]["id"]

    # Mark milk unavailable and distribute 2 oat milk with follow-up
    res = client.post(
        f"/api/distribution/appointments/{aid}/fulfill",
        json={
            "lines": [
                {"line_id": l1, "distributed_qty": 0, "unavailable": True, "unavailable_reason": "Damaged pallet"},
                {"line_id": l2, "distributed_qty": 2, "substituted_for": "Dairy Milk"},
            ],
            "follow_up_needed": True,
            "follow_up_notes": "Call household when fresh milk arrives Tuesday",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "partially_fulfilled"
    assert body["follow_up_needed"] is True
    assert body["completion"]["unavailable_count"] == 1
    assert body["completion"]["substitutions_count"] == 1
    assert body["completion"]["total_distributed_qty"] == 2.0
    # Milk reservation released without decrement; oat milk decremented by 2
    assert _get_item_qty(milk_id) == (10.0, 0.0)
    assert _get_item_qty(oat_id) == (8.0, 0.0)


def test_cancel_no_show_and_reschedule_release_reservations(client: TestClient):
    soup_id = _seed_item("Vegetable Soup", 12.0, "cans")

    s1 = client.post(
        "/api/distribution/sessions",
        json={
            "title": "Session 1",
            "session_date": "2026-12-22",
            "start_time": "09:00",
            "end_time": "11:00",
            "capacity": 5,
            "allow_walk_ins": False,
        },
    ).json()["id"]
    s2 = client.post(
        "/api/distribution/sessions",
        json={
            "title": "Session 2",
            "session_date": "2026-12-23",
            "start_time": "09:00",
            "end_time": "11:00",
            "capacity": 5,
        },
    ).json()["id"]

    # Walk-in rejected when allow_walk_ins=False
    wi = client.post(
        f"/api/distribution/sessions/{s1}/appointments",
        json={"household_name": "Walkin Rejected", "entry_type": "walk_in"},
    )
    assert wi.status_code == 400

    # Schedule, reserve, then cancel -> reservation released
    a1 = client.post(
        f"/api/distribution/sessions/{s1}/appointments",
        json={"household_name": "Cancel Family"},
    ).json()["id"]
    client.put(
        f"/api/distribution/appointments/{a1}/package",
        json={"lines": [{"inventory_item_id": soup_id, "requested_qty": 4}], "reserve_immediately": True},
    )
    assert _get_item_qty(soup_id) == (12.0, 4.0)

    c_resp = client.post(
        f"/api/distribution/appointments/{a1}/cancel",
        json={"reason": "Transportation issue", "follow_up_needed": True, "follow_up_notes": "Offer delivery"},
    )
    assert c_resp.status_code == 200
    assert c_resp.json()["status"] == "cancelled"
    assert c_resp.json()["released_qty"] == 4.0
    assert _get_item_qty(soup_id) == (12.0, 0.0)

    # Schedule, reserve, reschedule to s2, then mark no-show -> reservation released
    a2 = client.post(
        f"/api/distribution/sessions/{s1}/appointments",
        json={"household_name": "Reschedule Family"},
    ).json()["id"]
    client.put(
        f"/api/distribution/appointments/{a2}/package",
        json={"lines": [{"inventory_item_id": soup_id, "requested_qty": 3}], "reserve_immediately": True},
    )
    rs = client.post(
        f"/api/distribution/appointments/{a2}/reschedule",
        json={"target_session_id": s2, "reason": "Preferred next day"},
    )
    assert rs.status_code == 200
    assert rs.json()["session_id"] == s2

    ns = client.post(
        f"/api/distribution/appointments/{a2}/no-show",
        json={"reason": "Did not arrive", "follow_up_needed": True, "follow_up_notes": "Wellness check"},
    )
    assert ns.status_code == 200
    assert ns.json()["status"] == "no_show"
    assert ns.json()["released_qty"] == 3.0
    assert _get_item_qty(soup_id) == (12.0, 0.0)


def test_b7_allocation_rules_and_transparent_package_suggestions(client):
    """PR 1.22 (PR B7): Configurable allocation rules & transparent household-size/need-based suggestions."""
    rice_id = _seed_item("Brown Rice", 20.0, "bags")
    formula_id = _seed_item("Infant Formula", 5.0, "cans")
    beans_id = _seed_item("Black Beans", 3.0, "cans")

    # 1. Create configurable rules
    r1 = client.post(
        "/api/distribution/allocation-rules",
        json={
            "name": "Staple Grains per Household",
            "inventory_item_id": rice_id,
            "base_qty": 1,
            "per_person_qty": 0.5,
            "max_qty": 6,
            "priority": 10,
        },
    )
    assert r1.status_code == 201
    rule1_id = r1.json()["id"]

    r2 = client.post(
        "/api/distribution/allocation-rules",
        json={
            "name": "Infant Formula Need Rule",
            "inventory_item_id": formula_id,
            "base_qty": 2,
            "per_person_qty": 0,
            "need_tags": ["infant"],
            "priority": 20,
        },
    )
    assert r2.status_code == 201

    r3 = client.post(
        "/api/distribution/allocation-rules",
        json={
            "name": "Canned Protein (Stock-Capped)",
            "inventory_item_id": beans_id,
            "base_qty": 1,
            "per_person_qty": 1,
            "priority": 30,
        },
    )
    assert r3.status_code == 201
    rule3_id = r3.json()["id"]

    # List & update rule
    listed = client.get("/api/distribution/allocation-rules")
    assert listed.status_code == 200
    assert len(listed.json()["rules"]) >= 3

    upd = client.put(f"/api/distribution/allocation-rules/{rule1_id}", json={"notes": "Updated pantry policy"})
    assert upd.status_code == 200
    assert upd.json()["notes"] == "Updated pantry policy"

    # 2. Suggest package WITHOUT infant tag (size=4)
    s_no_infant = client.post(
        "/api/distribution/suggest-package",
        json={"household_size": 4, "need_tags": []},
    )
    assert s_no_infant.status_code == 200
    items_no_infant = {s["inventory_item_id"]: s for s in s_no_infant.json()["suggestions"]}
    assert rice_id in items_no_infant
    assert items_no_infant[rice_id]["suggested_qty"] == 3.0  # 1 + 0.5 * 4
    assert "Rule 'Staple Grains per Household'" in items_no_infant[rice_id]["explanation"]
    assert formula_id not in items_no_infant  # infant need tag not present
    assert items_no_infant[beans_id]["ideal_qty"] == 5.0
    assert items_no_infant[beans_id]["suggested_qty"] == 3.0  # capped by available stock
    assert items_no_infant[beans_id]["stock_constrained"] is True
    assert items_no_infant[beans_id]["shortfall_qty"] == 2.0

    # 3. Suggest & apply to an appointment WITH infant tag and reserve_immediately=True
    sess_id = client.post(
        "/api/distribution/sessions",
        json={"title": "B7 Suggestion Session", "session_date": "2026-06-15", "start_time": "09:00", "end_time": "12:00"},
    ).json()["id"]
    appt_id = client.post(
        f"/api/distribution/sessions/{sess_id}/appointments",
        json={"household_name": "Garcia Family", "household_size": 4},
    ).json()["id"]

    applied = client.post(
        f"/api/distribution/appointments/{appt_id}/suggest-package",
        json={"household_size": 4, "need_tags": ["infant"], "apply_to_appointment": True, "reserve_immediately": True},
    )
    assert applied.status_code == 200
    app_data = applied.json()
    suggested_ids = {s["inventory_item_id"] for s in app_data["suggestions"]}
    assert formula_id in suggested_ids
    assert len(app_data["appointment"]["package_lines"]) == 3
    # Verify atomic reservations took effect
    assert _get_item_qty(rice_id) == (20.0, 3.0)
    assert _get_item_qty(formula_id) == (5.0, 2.0)
    assert _get_item_qty(beans_id) == (3.0, 3.0)

    # Delete rule
    dl = client.delete(f"/api/distribution/allocation-rules/{rule3_id}")
    assert dl.status_code == 200
    assert dl.json()["deleted"] is True


def test_b7_reconciliation_before_after_and_omitted_line_release(client):
    """PR 1.22 (PR B7): Stock balances reconcile before/after distribution & omitted lines release reservations."""
    pasta_id = _seed_item("Whole Wheat Pasta", 15.0, "boxes")
    milk_id = _seed_item("Oat Milk", 10.0, "cartons")

    sess_id = client.post(
        "/api/distribution/sessions",
        json={"title": "B7 Recon Session", "session_date": "2026-06-16", "start_time": "10:00", "end_time": "13:00"},
    ).json()["id"]
    appt_id = client.post(
        f"/api/distribution/sessions/{sess_id}/appointments",
        json={"household_name": "Kim Family", "household_size": 3},
    ).json()["id"]

    pkg = client.put(
        f"/api/distribution/appointments/{appt_id}/package",
        json={
            "lines": [
                {"inventory_item_id": pasta_id, "requested_qty": 4, "substituted_for": "White Pasta"},
                {"inventory_item_id": milk_id, "requested_qty": 2},
            ],
            "reserve_immediately": True,
        },
    ).json()
    pasta_line_id = pkg["package_lines"][0]["id"]
    assert _get_item_qty(pasta_id) == (15.0, 4.0)
    assert _get_item_qty(milk_id) == (10.0, 2.0)

    # Fulfill only the pasta line (3 of 4 distributed); omit milk line at checkout
    ful = client.post(
        f"/api/distribution/appointments/{appt_id}/fulfill",
        json={
            "idempotency_key": "b7-recon-001",
            "lines": [{"line_id": pasta_line_id, "distributed_qty": 3, "substituted_for": "White Pasta"}],
            "follow_up_needed": True,
            "follow_up_notes": "Deliver milk next visit",
        },
    )
    assert ful.status_code == 200
    assert ful.json()["status"] == "partially_fulfilled"

    # Stock balances: pasta 15 - 3 = 12 (reserved 0); milk 10 - 0 = 10 (reserved 0, not leaked!)
    assert _get_item_qty(pasta_id) == (12.0, 0.0)
    assert _get_item_qty(milk_id) == (10.0, 0.0)

    # Reconciliation endpoint confirms requested, reserved, substituted, distributed, unmet & before/after balances
    rec = client.get(f"/api/distribution/appointments/{appt_id}/reconciliation")
    assert rec.status_code == 200
    rdata = rec.json()
    assert rdata["all_reconciled"] is True
    assert rdata["status"] == "partially_fulfilled"
    by_item = {r["inventory_item_id"]: r for r in rdata["requested_vs_distributed"]}
    assert by_item[pasta_id]["requested_qty"] == 4.0
    assert by_item[pasta_id]["reserved_qty"] == 4.0
    assert by_item[pasta_id]["substituted_for"] == "White Pasta"
    assert by_item[pasta_id]["distributed_qty"] == 3.0
    assert by_item[pasta_id]["unmet_qty"] == 1.0
    assert by_item[milk_id]["distributed_qty"] == 0.0
    assert by_item[milk_id]["unmet_qty"] == 2.0
    assert by_item[milk_id]["unavailable"] is True

    stock_by_item = {s["inventory_item_id"]: s for s in rdata["stock_reconciliation"]}
    assert stock_by_item[pasta_id]["before_on_hand"] == 15
    assert stock_by_item[pasta_id]["after_on_hand"] == 12
    assert stock_by_item[pasta_id]["reconciled"] is True
    assert stock_by_item[milk_id]["before_on_hand"] == 10
    assert stock_by_item[milk_id]["after_on_hand"] == 10
    assert stock_by_item[milk_id]["reconciled"] is True
    assert len(rdata["ledger_entries"]) >= 3


def test_b7_distribution_ui_view(client):
    """PR 1.22 (PR B7): /distribution UI route renders Food Package Allocation & Fulfillment Console."""
    resp = client.get("/distribution")
    assert resp.status_code == 200
    assert "Food Package Allocation" in resp.text
    assert "/api/distribution/suggest-package" in resp.text
