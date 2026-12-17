"""Tests for PR 1.7 — 3.7 Volunteer operations."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m
import volunteer_operations as vo


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import sys

    active_m = sys.modules.get("main", m)
    db_file = tmp_path / "test_volunteer_operations.db"
    for mod in {m, active_m}:
        monkeypatch.setattr(mod, "DB", db_file)
        monkeypatch.setattr(mod, "DATABASE_URL", "")
        monkeypatch.setattr(mod, "AUTH_DISABLED", True)
        monkeypatch.setattr(mod, "SEED_DEMO_DATA", False)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    active_m.init()
    vo.ensure_volunteer_operations_tables()
    with TestClient(active_m.app) as c:
        active_m.run("DELETE FROM volunteer_shift_assignments")
        active_m.run("DELETE FROM shifts")
        yield c


def _create_volunteer(client: TestClient, name: str = "Elena Cruz", **overrides):
    payload = {
        "display_name": name,
        "role_title": "Pantry Volunteer",
        "email": f"{name.lower().replace(' ', '.')}@harborlight.test",
        "phone": "555-0142",
        "preferred_contact": "sms",
        "emergency_contact_name": "Carlos Cruz",
        "emergency_contact_phone": "555-0199",
        "skills": ["Food Sorting", "Bilingual"],
        "availability": ["Wed AM", "Sat AM"],
        "availability_notes": "Prefers morning shifts",
    }
    payload.update(overrides)
    return client.post("/api/volunteers/profiles", json=payload)


def _create_shift(client: TestClient, **overrides):
    payload = {
        "title": "Saturday Morning Distribution",
        "shift_date": "2026-12-19",
        "start_time": "08:00",
        "end_time": "12:00",
        "location": "Big Bear Main Pantry",
        "capacity": 3,
        "min_staffing": 2,
        "required_skills": ["Food Sorting"],
    }
    payload.update(overrides)
    return client.post("/api/volunteers/shifts", json=payload)


def test_full_volunteer_shift_attendance_and_hours_workflow(client: TestClient):
    r_vol = _create_volunteer(client, "Elena Cruz")
    assert r_vol.status_code == 201, r_vol.text
    vol = r_vol.json()
    assert vol["pii_redacted"] is False
    assert vol["email"] == "elena.cruz@harborlight.test"
    assert "Food Sorting" in vol["skills"]

    r_shift = _create_shift(client)
    assert r_shift.status_code == 201, r_shift.text
    shift = r_shift.json()
    assert shift["duration_hours"] == 4.0
    assert shift["is_understaffed"] is True
    assert shift["shortfall"] == 2

    # Assign volunteer
    r_assign = client.post(
        f"/api/volunteers/shifts/{shift['id']}/assignments",
        json={"volunteer_id": vol["id"], "notes": "Assigned to produce table"},
    )
    assert r_assign.status_code == 201, r_assign.text
    aid = r_assign.json()["id"]
    assert r_assign.json()["status"] == "Assigned"

    # Confirm -> Checked in -> Completed
    assert (
        client.patch(f"/api/volunteers/assignments/{aid}", json={"status": "Confirmed"}).status_code
        == 200
    )
    r_in = client.patch(f"/api/volunteers/assignments/{aid}", json={"status": "Checked in"})
    assert r_in.status_code == 200
    assert r_in.json()["check_in_at"]

    r_done = client.patch(f"/api/volunteers/assignments/{aid}", json={"status": "Completed"})
    assert r_done.status_code == 200
    done = r_done.json()
    assert done["check_out_at"]
    assert done["hours_logged"] == 4.0

    # Invalid transition after terminal Completed state
    r_bad = client.patch(f"/api/volunteers/assignments/{aid}", json={"status": "Cancelled"})
    assert r_bad.status_code == 409

    # Hours summary
    r_hrs = client.get("/api/volunteers/hours?start_date=2026-12-01&end_date=2026-12-31")
    assert r_hrs.status_code == 200
    hrs = r_hrs.json()
    assert hrs["total_completed_shifts"] == 1
    assert hrs["total_hours_logged"] == 4.0
    assert hrs["volunteers"][0]["display_name"] == "Elena Cruz"


def test_capacity_duplicate_overlap_and_cancellation_release(client: TestClient):
    v1 = _create_volunteer(client, "Sam Rivera").json()
    v2 = _create_volunteer(client, "Priya Patel").json()
    v3 = _create_volunteer(client, "Jordan Lee", status="Inactive").json()

    # Shift with capacity 1
    s1 = _create_shift(client, title="Unload Delivery", capacity=1, min_staffing=1).json()
    # Overlapping shift on same date/time
    s2 = _create_shift(
        client,
        title="Intake Desk",
        shift_date="2026-12-19",
        start_time="10:00",
        end_time="13:00",
        capacity=2,
        min_staffing=1,
    ).json()

    # Inactive volunteer rejected
    r_inactive = client.post(
        f"/api/volunteers/shifts/{s1['id']}/assignments",
        json={"volunteer_id": v3["id"]},
    )
    assert r_inactive.status_code == 409

    # Assign v1 to s1
    r_a1 = client.post(
        f"/api/volunteers/shifts/{s1['id']}/assignments",
        json={"volunteer_id": v1["id"]},
    )
    assert r_a1.status_code == 201
    a1_id = r_a1.json()["id"]

    # Duplicate assignment rejected
    r_dup = client.post(
        f"/api/volunteers/shifts/{s1['id']}/assignments",
        json={"volunteer_id": v1["id"]},
    )
    assert r_dup.status_code == 409

    # Capacity reached -> v2 rejected
    r_cap = client.post(
        f"/api/volunteers/shifts/{s1['id']}/assignments",
        json={"volunteer_id": v2["id"]},
    )
    assert r_cap.status_code == 409

    # Overlapping shift for v1 rejected
    r_ov = client.post(
        f"/api/volunteers/shifts/{s2['id']}/assignments",
        json={"volunteer_id": v1["id"]},
    )
    assert r_ov.status_code == 409

    # Cancel v1's assignment -> frees capacity for v2
    r_cancel = client.patch(
        f"/api/volunteers/assignments/{a1_id}",
        json={"status": "Cancelled", "cancellation_reason": "Family conflict"},
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["cancelled_at"]
    assert r_cancel.json()["cancellation_reason"] == "Family conflict"

    r_v2 = client.post(
        f"/api/volunteers/shifts/{s1['id']}/assignments",
        json={"volunteer_id": v2["id"]},
    )
    assert r_v2.status_code == 201


def test_daily_roster_and_understaffed_indicators(client: TestClient):
    v1 = _create_volunteer(client, "Maya Lin").json()
    v2 = _create_volunteer(client, "Devon Brooks").json()

    s_under = _create_shift(
        client,
        title="Morning Packing",
        shift_date="2026-12-20",
        start_time="08:00",
        end_time="11:00",
        capacity=4,
        min_staffing=2,
    ).json()
    s_full = _create_shift(
        client,
        title="Afternoon Cleanup",
        shift_date="2026-12-20",
        start_time="13:00",
        end_time="15:00",
        capacity=2,
        min_staffing=1,
    ).json()

    client.post(f"/api/volunteers/shifts/{s_under['id']}/assignments", json={"volunteer_id": v1["id"]})
    client.post(f"/api/volunteers/shifts/{s_full['id']}/assignments", json={"volunteer_id": v2["id"]})

    # Understaffed endpoint returns only Morning Packing
    r_under = client.get("/api/volunteers/shifts/understaffed")
    assert r_under.status_code == 200
    under = r_under.json()
    assert under["count"] == 1
    assert under["understaffed_shifts"][0]["id"] == s_under["id"]
    assert under["understaffed_shifts"][0]["shortfall"] == 1

    # Daily roster summarizes both shifts
    r_roster = client.get("/api/volunteers/roster?date=2026-12-20")
    assert r_roster.status_code == 200
    roster = r_roster.json()
    assert roster["summary"]["total_shifts"] == 2
    assert roster["summary"]["understaffed_shifts"] == 1
    assert roster["summary"]["total_capacity"] == 6
    assert roster["summary"]["total_assigned"] == 2
    assert roster["shifts"][0]["assignments"][0]["display_name"] == "Maya Lin"


def test_privacy_rejects_sensitive_fields_and_restricts_pii_by_role(client: TestClient):
    # Unnecessary sensitive field rejected
    r_ssn = _create_volunteer(client, "Alex Kim", ssn="123-45-6789")
    assert r_ssn.status_code == 422
    assert "ssn" in r_ssn.text.lower()

    r_dob = _create_volunteer(client, "Alex Kim", date_of_birth="1990-01-01")
    assert r_dob.status_code == 422

    # Valid profile created by coordinator
    vol = _create_volunteer(client, "Alex Kim").json()
    shift = _create_shift(client, shift_date="2026-12-21").json()
    client.post(f"/api/volunteers/shifts/{shift['id']}/assignments", json={"volunteer_id": vol["id"]})

    # Unauthorized role cannot mutate
    r_forbid = client.post(
        "/api/volunteers/profiles",
        json={"display_name": "Unauthorized"},
        headers={"X-User-Role": "volunteer"},
    )
    assert r_forbid.status_code == 403

    # Unauthorized role gets redacted PII on profile and roster
    r_prof = client.get(
        f"/api/volunteers/profiles/{vol['id']}",
        headers={"X-User-Role": "volunteer"},
    )
    assert r_prof.status_code == 200
    prof = r_prof.json()
    assert prof["pii_redacted"] is True
    assert "email" not in prof
    assert "phone" not in prof
    assert "emergency_contact_name" not in prof

    r_roster = client.get(
        "/api/volunteers/roster?date=2026-12-21",
        headers={"X-User-Role": "viewer"},
    )
    assert r_roster.status_code == 200
    roster = r_roster.json()
    assert roster["pii_redacted"] is True
    entry = roster["shifts"][0]["assignments"][0]
    assert "email" not in entry
    assert "phone" not in entry


def test_dedicated_assignment_cancel_and_shift_cancellation_cascade(client):
    """PR 1.23 (PR B8): dedicated assignment cancel and shift cancellation release open slots."""
    v1 = _create_volunteer(client, "Priya Patel").json()
    s1 = _create_shift(
        client,
        title="Morning Receiving",
        shift_date="2026-12-22",
        start_time="08:00",
        end_time="11:00",
        capacity=1,
        min_staffing=1,
    ).json()
    s2 = _create_shift(
        client,
        title="Morning Pantry Prep",
        shift_date="2026-12-22",
        start_time="09:00",
        end_time="12:00",
        capacity=2,
        min_staffing=1,
    ).json()

    a1 = client.post(
        f"/api/volunteers/shifts/{s1['id']}/assignments",
        json={"volunteer_id": v1["id"]},
    ).json()

    # Unauthorized role cannot cancel
    r_forbid = client.post(
        f"/api/volunteers/assignments/{a1['id']}/cancel",
        json={"reason": "Not allowed"},
        headers={"X-User-Role": "viewer"},
    )
    assert r_forbid.status_code == 403

    # Dedicated cancel endpoint cancels assignment
    r_cancel = client.post(
        f"/api/volunteers/assignments/{a1['id']}/cancel",
        json={"reason": "Volunteer called out"},
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "Cancelled"

    # Volunteer can now be assigned to overlapping shift s2
    a2 = client.post(
        f"/api/volunteers/shifts/{s2['id']}/assignments",
        json={"volunteer_id": v1["id"]},
    )
    assert a2.status_code == 201

    # Cancelling shift s2 cascades to open assignments and frees volunteer for s3
    r_shift_cancel = client.patch(
        f"/api/volunteers/shifts/{s2['id']}",
        json={"status": "Cancelled"},
    )
    assert r_shift_cancel.status_code == 200
    assert r_shift_cancel.json()["status"] == "Cancelled"
    assert r_shift_cancel.json()["assigned_count"] == 0

    s3 = _create_shift(
        client,
        title="Emergency Restock",
        shift_date="2026-12-22",
        start_time="09:30",
        end_time="11:30",
        capacity=1,
        min_staffing=1,
    ).json()
    a3 = client.post(
        f"/api/volunteers/shifts/{s3['id']}/assignments",
        json={"volunteer_id": v1["id"]},
    )
    assert a3.status_code == 201


def test_volunteer_audit_endpoint_and_ui_view(client):
    """PR 1.23 (PR B8): operational audit JSON and /volunteers accessible UI view."""
    v1 = _create_volunteer(client, "Samira Chen").json()
    shift = _create_shift(
        client,
        title="Afternoon Distribution",
        shift_date="2026-12-23",
        start_time="13:00",
        end_time="16:00",
        capacity=3,
        min_staffing=2,
    ).json()
    client.post(
        f"/api/volunteers/shifts/{shift['id']}/assignments",
        json={"volunteer_id": v1["id"]},
    )

    # Audit endpoint
    r_audit = client.get("/api/volunteers/audit")
    assert r_audit.status_code == 200
    audit = r_audit.json()
    assert audit["pii_access_granted"] is True
    assert audit["profiles"]["active"] >= 1
    assert audit["shifts"]["understaffed"] >= 1
    assert audit["disallowed_sensitive_fields_enforced"] >= 10

    # UI view for coordinator
    r_ui = client.get("/volunteers?date=2026-12-23")
    assert r_ui.status_code == 200
    assert "text/html" in r_ui.headers["content-type"]
    body = r_ui.text
    assert "Volunteer Scheduling" in body
    assert "Afternoon Distribution" in body
    assert "Samira Chen" in body
    assert "Understaffed" in body
    assert "Authorized PII View" in body

    # UI view for limited role shows PII redacted badge
    r_ui_limited = client.get(
        "/volunteers?date=2026-12-23",
        headers={"X-User-Role": "viewer"},
    )
    assert r_ui_limited.status_code == 200
    assert "PII Redacted (Limited Role)" in r_ui_limited.text
