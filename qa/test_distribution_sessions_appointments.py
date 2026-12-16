"""Tests for PR 1.21 — PR B6: Distribution sessions and appointments."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m
import food_inventory as fi
import distribution_fulfillment as df


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_distribution_b6.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    m.init()
    fi.ensure_food_inventory_tables()
    df.ensure_distribution_tables()
    with TestClient(m.app) as c:
        yield c


def _seed_item(name: str, on_hand: int, unit: str = "cans") -> int:
    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO food_inventory_items
                (org_id, name, category, unit, location, quantity_on_hand, reserved_quantity, low_stock_threshold, created_at, updated_at)
            VALUES (?, ?, 'Pantry', ?, 'Shelf A', ?, 0, 5, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (m.DEFAULT_ORG_ID, name, unit, on_hand),
        )
        c.commit()
        return int(cur.lastrowid)


def test_configurable_operating_hours_capacity_and_distribution_mode(client: TestClient):
    # Default config
    r_def = client.get("/api/distribution/config")
    assert r_def.status_code == 200
    assert r_def.json()["distribution_mode"] == "both"
    assert r_def.json()["default_capacity"] == 25

    # Configure operating hours, default capacity=4, appointments_only, director confirmation
    r_cfg = client.put(
        "/api/distribution/config",
        json={
            "distribution_mode": "appointments_only",
            "default_capacity": 4,
            "require_walk_in_authorization": False,
            "director_confirmed_by": "Director Elena",
            "operating_hours": [
                {"day_of_week": "Saturday", "start_time": "09:00", "end_time": "12:00", "enabled": True, "default_capacity": 4},
                {"day_of_week": "Wednesday", "start_time": "14:00", "end_time": "17:00", "enabled": True, "default_capacity": 6},
            ],
        },
    )
    assert r_cfg.status_code == 200, r_cfg.text
    cfg = r_cfg.json()
    assert cfg["default_capacity"] == 4
    assert cfg["distribution_mode"] == "appointments_only"
    assert cfg["director_confirmed_by"] == "Director Elena"
    assert len(cfg["operating_hours"]) == 2

    # Invalid time window rejected
    r_bad_time = client.post(
        "/api/distribution/sessions",
        json={"title": "Bad Window", "session_date": "2026-12-20", "start_time": "14:00", "end_time": "12:00"},
    )
    assert r_bad_time.status_code == 400

    # Session created without explicit capacity/allow_walk_ins inherits org defaults
    r_sess = client.post(
        "/api/distribution/sessions",
        json={"title": "Saturday Distribution", "session_date": "2026-12-19", "start_time": "09:00", "end_time": "12:00"},
    )
    assert r_sess.status_code == 201, r_sess.text
    sess = r_sess.json()
    assert sess["capacity"] == 4
    assert sess["allow_walk_ins"] is False

    # Walk-in rejected under appointments_only mode
    r_wi = client.post(
        f"/api/distribution/sessions/{sess['id']}/appointments",
        json={"household_name": "Walk-In Guest", "entry_type": "walk_in"},
    )
    assert r_wi.status_code == 400

    # Book 2 appointments, then verify capacity cannot be shrunk below 2
    for name in ("Family A", "Family B"):
        r_a = client.post(
            f"/api/distribution/sessions/{sess['id']}/appointments",
            json={"household_name": name, "entry_type": "appointment"},
        )
        assert r_a.status_code == 201

    r_shrink = client.patch(f"/api/distribution/sessions/{sess['id']}", json={"capacity": 1})
    assert r_shrink.status_code == 409

    r_resize = client.patch(f"/api/distribution/sessions/{sess['id']}", json={"capacity": 3, "end_time": "13:00"})
    assert r_resize.status_code == 200
    assert r_resize.json()["capacity"] == 3
    assert r_resize.json()["remaining_capacity"] == 1


def test_staff_roster_and_unified_operational_day_view(client: TestClient):
    r_sess = client.post(
        "/api/distribution/sessions",
        json={
            "title": "Wednesday Pantry",
            "session_date": "2026-12-23",
            "start_time": "13:00",
            "end_time": "16:00",
            "capacity": 10,
            "allow_walk_ins": True,
        },
    )
    assert r_sess.status_code == 201
    sid = r_sess.json()["id"]

    # Add lead + check-in staff to roster
    r_s1 = client.post(
        f"/api/distribution/sessions/{sid}/roster",
        json={"staff_name": "Maya Lin", "staff_email": "maya@harborlight.org", "role": "lead"},
    )
    assert r_s1.status_code == 201
    roster1 = r_s1.json()
    assert roster1["shift_start"] == "13:00"
    assert roster1["shift_end"] == "16:00"

    r_s2 = client.post(
        f"/api/distribution/sessions/{sid}/roster",
        json={"staff_name": "Carlos Vega", "role": "check_in", "shift_start": "12:45", "shift_end": "16:15"},
    )
    assert r_s2.status_code == 201
    roster2 = r_s2.json()

    # Check in staff member
    r_upd = client.patch(
        f"/api/distribution/sessions/{sid}/roster/{roster2['id']}",
        json={"status": "checked_in", "notes": "Front desk ready"},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["status"] == "checked_in"

    # Schedule a household and verify unified day-view contains session, config, staff_roster, expected_households
    r_appt = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={"household_name": "Lopez Family", "household_size": 3, "entry_type": "appointment"},
    )
    assert r_appt.status_code == 201

    r_dv = client.get(f"/api/distribution/sessions/{sid}/day-view")
    assert r_dv.status_code == 200
    dv = r_dv.json()
    assert dv["session"]["id"] == sid
    assert "operating_config" in dv
    assert len(dv["staff_roster"]) == 2
    assert dv["staff_roster"][0]["role"] == "lead"
    assert len(dv["expected_households"]) == 1
    assert dv["expected_households"][0]["household_name"] == "Lopez Family"

    # Remove one staff member
    r_del = client.delete(f"/api/distribution/sessions/{sid}/roster/{roster2['id']}")
    assert r_del.status_code == 200
    r_list = client.get(f"/api/distribution/sessions/{sid}/roster")
    assert len(r_list.json()["staff_roster"]) == 1


def test_authorized_walk_in_and_resource_availability_guard(client: TestClient):
    # Enable walk-in authorization requirement
    r_cfg = client.put(
        "/api/distribution/config",
        json={
            "distribution_mode": "both",
            "default_capacity": 5,
            "require_walk_in_authorization": True,
            "director_confirmed_by": "Director Elena",
        },
    )
    assert r_cfg.status_code == 200

    oats_id = _seed_item("Rolled Oats", 4, "boxes")
    r_tmpl = client.post(
        "/api/distribution/templates",
        json={
            "name": "Standard Family Box",
            "min_household_size": 1,
            "max_household_size": 6,
            "items": [{"inventory_item_id": oats_id, "quantity": 3}],
        },
    )
    assert r_tmpl.status_code == 201
    tmpl_id = r_tmpl.json()["id"]

    r_sess = client.post(
        "/api/distribution/sessions",
        json={"title": "Friday Pantry", "session_date": "2026-12-25", "start_time": "10:00", "end_time": "12:00"},
    )
    sid = r_sess.json()["id"]

    # Unauthorized walk-in must be rejected with 403
    r_unauth = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={"household_name": "Unauth Walk-In", "entry_type": "walk_in"},
    )
    assert r_unauth.status_code == 403

    # Authorized walk-in with template succeeds (uses 3 of 4 available boxes)
    r_auth = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={
            "household_name": "Authorized Walk-In",
            "entry_type": "walk_in",
            "template_id": tmpl_id,
            "authorized_by": "Shift Lead Maya",
            "authorization_reason": "Emergency same-day referral",
        },
    )
    assert r_auth.status_code == 201, r_auth.text
    appt1 = r_auth.json()
    assert appt1["status"] == "checked_in"
    assert appt1["authorized_by"] == "Shift Lead Maya"

    # Second household requesting same template (3 boxes) when only 1 remains must be rejected (409)
    r_over = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={"household_name": "Second Household", "entry_type": "appointment", "template_id": tmpl_id},
    )
    assert r_over.status_code == 409
    assert "cannot promise unavailable resources" in r_over.json()["detail"].lower()

    # Cancelling the first appointment frees the promised stock so the second household can now be scheduled
    r_cancel = client.post(f"/api/distribution/appointments/{appt1['id']}/cancel", json={"reason": "Left early"})
    assert r_cancel.status_code == 200

    r_ok = client.post(
        f"/api/distribution/sessions/{sid}/appointments",
        json={"household_name": "Second Household", "entry_type": "appointment", "template_id": tmpl_id},
    )
    assert r_ok.status_code == 201, r_ok.text
