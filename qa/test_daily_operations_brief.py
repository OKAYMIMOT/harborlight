"""Tests for PR 1.27 (PR C3) — Daily operations brief and exception queue."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_daily_operations_brief.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    m.init()
    with TestClient(m.app) as c:
        yield c


def _seed_operational_records(target_date: str = "2026-12-16"):
    """Seed real records across all 7 brief categories."""
    with m.connect() as conn:
        # 1. Distribution appointment today
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL DEFAULT 1,
                appointment_date TEXT,
                scheduled_date TEXT,
                status TEXT DEFAULT 'scheduled',
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO distribution_appointments (org_id, appointment_date, status, created_at)
            VALUES (1, ?, 'scheduled', '2026-12-16T08:00:00Z')
            """,
            (target_date,),
        )

        # 2. Unresolved urgent request
        conn.execute(
            """
            INSERT INTO requests (org_id, ref, name, need, urgency, status, created_at)
            VALUES (1, 'REQ-1001', 'Household Alpha', 'Emergency Food Box', 'urgent', 'open', '2026-12-15T10:00:00Z')
            """
        )

        # 3. Low stock item
        conn.execute(
            """
            INSERT INTO inventory (org_id, name, category, quantity, unit, reorder_at, updated_at)
            VALUES (1, 'Canned Beans', 'Pantry', 2, 'cans', 10, '2026-12-16T07:00:00Z')
            """
        )

        # 4. Near-expiry / held stock lot
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS food_safety_lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL DEFAULT 1,
                lot_number TEXT,
                item_name TEXT,
                status TEXT,
                expiry_date TEXT,
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO food_safety_lots (org_id, lot_number, item_name, status, expiry_date, created_at)
            VALUES (1, 'LOT-901', 'Whole Milk', 'quarantined', '2026-12-18', '2026-12-15T12:00:00Z')
            """
        )

        # 5. Understaffed volunteer shift today
        conn.execute(
            """
            INSERT INTO shifts (org_id, title, shift_date, capacity, status)
            VALUES (1, 'Morning Pantry Packing', ?, 3, 'Scheduled')
            """,
            (target_date,),
        )

        # 6. Overdue referral follow-up
        prov_cur = conn.execute(
            """
            INSERT INTO providers (org_id, name, services, created_at, updated_at)
            VALUES (1, 'Harbor Clinic', 'Health', '2026-12-01T10:00:00Z', '2026-12-01T10:00:00Z')
            """
        )
        provider_id = int(prov_cur.lastrowid)
        conn.execute(
            """
            INSERT INTO referrals (org_id, request_id, provider_id, status, follow_up_at, created_at, updated_at)
            VALUES (1, 1, ?, 'Sent', '2026-12-10', '2026-12-01T10:00:00Z', '2026-12-01T10:00:00Z')
            """,
            (provider_id,),
        )

        # 7. Failed communication delivery attempt
        msg_cur = conn.execute(
            """
            INSERT INTO messages (org_id, kind, recipient, subject, body, status, created_at)
            VALUES (1, 'sms', '+15550001111', 'Appointment Reminder', 'Pickup at 10am', 'failed', '2026-12-16T06:00:00Z')
            """
        )
        msg_id = int(msg_cur.lastrowid)
        conn.execute(
            """
            INSERT INTO message_delivery_attempts (org_id, message_id, recipient_hash, channel, provider, status, error_code, attempted_at)
            VALUES (1, ?, 'hash_recipient_42', 'sms', 'twilio', 'Failed', 'CARRIER_BOUNCE', '2026-12-16T06:30:00Z')
            """,
            (msg_id,),
        )
        conn.commit()


def test_deterministic_daily_brief_covers_all_categories_without_ai(client):
    _seed_operational_records("2026-12-16")
    resp = client.get(
        "/api/operations-brief/daily",
        params={"brief_date": "2026-12-16", "include_ai_summary": "false"},
        headers={"X-User-Role": "coordinator", "X-Actor": "coord@harborlight.local"},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["deterministic"] is True
    assert data["brief_available_without_ai"] is True
    assert data["ai_summary"] is None
    assert data["ai_status"] == "disabled"
    assert data["omitted_categories"] == []

    expected_cats = {
        "appointments_distributions",
        "urgent_requests",
        "low_stock",
        "near_expiry_held_stock",
        "volunteer_gaps",
        "overdue_followups",
        "failed_communications",
    }
    assert set(data["sections"].keys()) == expected_cats
    for cat in expected_cats:
        assert data["counts"][cat] == len(data["sections"][cat])
        assert data["counts"][cat] >= 1, f"Expected at least 1 item in {cat}"
        for item in data["sections"][cat]:
            assert item["source_link"].startswith("/")
            assert item["source_type"]
            assert item["source_id"]
            assert item["next_action"]

    assert data["total_items"] == sum(data["counts"].values())


def test_brief_available_when_ai_unavailable_and_grounded_when_enabled(client):
    _seed_operational_records("2026-12-16")

    # AI requested but unavailable -> deterministic brief still returned cleanly
    r_unavail = client.get(
        "/api/operations-brief/daily",
        params={"brief_date": "2026-12-16", "include_ai_summary": "true", "ai_available": "false"},
        headers={"X-User-Role": "admin"},
    )
    assert r_unavail.status_code == 200
    d_unavail = r_unavail.json()
    assert d_unavail["brief_available_without_ai"] is True
    assert d_unavail["ai_summary"] is None
    assert d_unavail["ai_status"] == "unavailable_deterministic_fallback"
    assert d_unavail["total_items"] >= 7

    # AI enabled -> strictly grounded counts and all source links preserved
    r_ai = client.get(
        "/api/operations-brief/daily",
        params={"brief_date": "2026-12-16", "include_ai_summary": "true", "ai_available": "true"},
        headers={"X-User-Role": "admin"},
    )
    assert r_ai.status_code == 200
    d_ai = r_ai.json()
    ai = d_ai["ai_summary"]
    assert ai is not None
    assert ai["ai_generated"] is True
    assert ai["grounded_counts"] == d_ai["counts"]
    assert ai["grounded_total_items"] == d_ai["total_items"]
    assert ai["source_links"] == d_ai["source_links"]
    assert len(ai["source_links"]) >= 1


def test_role_authorization_omits_restricted_categories_for_volunteer(client):
    _seed_operational_records("2026-12-16")
    resp = client.get(
        "/api/operations-brief/daily",
        params={"brief_date": "2026-12-16"},
        headers={"X-User-Role": "volunteer", "X-Actor": "vol@harborlight.local"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["authorized_only"] is True
    # Volunteer cannot see household-sensitive categories
    for restricted in ("urgent_requests", "overdue_followups", "failed_communications"):
        assert restricted in data["omitted_categories"]
        assert restricted not in data["sections"]
    # Volunteer can see operational categories
    for allowed in ("appointments_distributions", "low_stock", "near_expiry_held_stock", "volunteer_gaps"):
        assert allowed in data["sections"]


def test_exception_queue_sync_assign_resolve_reopen_and_audit(client):
    _seed_operational_records("2026-12-16")
    staff_headers = {"X-User-Role": "coordinator", "X-Actor": "coord@harborlight.local"}

    # Sync from deterministic brief (idempotent)
    r_sync1 = client.post(
        "/api/operations-brief/exceptions/sync",
        params={"brief_date": "2026-12-16"},
        headers=staff_headers,
    )
    assert r_sync1.status_code == 200
    sync1 = r_sync1.json()
    assert sync1["created_count"] >= 7

    r_sync2 = client.post(
        "/api/operations-brief/exceptions/sync",
        params={"brief_date": "2026-12-16"},
        headers=staff_headers,
    )
    assert r_sync2.status_code == 200
    assert r_sync2.json()["created_count"] == 0
    assert r_sync2.json()["skipped_existing"] >= 7

    # List exceptions and verify owner, age, severity, next_action, source_link
    r_list = client.get("/api/operations-brief/exceptions", headers=staff_headers)
    assert r_list.status_code == 200
    items = r_list.json()["items"]
    assert len(items) >= 7
    exc = items[0]
    exc_id = exc["id"]
    assert "age_hours" in exc and "age_label" in exc
    assert exc["severity"] in {"critical", "high", "medium", "low"}
    assert exc["next_action"]
    assert exc["source_link"].startswith("/")

    # Assign exception
    r_assign = client.post(
        f"/api/operations-brief/exceptions/{exc_id}/assign",
        json={"owner": "caseworker@harborlight.local", "note": "Taking ownership"},
        headers=staff_headers,
    )
    assert r_assign.status_code == 200
    assert r_assign.json()["owner"] == "caseworker@harborlight.local"
    assert r_assign.json()["status"] == "assigned"

    # Resolve exception
    r_resolve = client.post(
        f"/api/operations-brief/exceptions/{exc_id}/resolve",
        json={"resolution_note": "Verified and completed follow-up action"},
        headers=staff_headers,
    )
    assert r_resolve.status_code == 200
    assert r_resolve.json()["status"] == "resolved"
    assert r_resolve.json()["resolved_by"] == "coord@harborlight.local"

    # Reopen exception
    r_reopen = client.post(
        f"/api/operations-brief/exceptions/{exc_id}/reopen",
        json={"reason": "Additional verification needed"},
        headers=staff_headers,
    )
    assert r_reopen.status_code == 200
    assert r_reopen.json()["status"] == "open"

    # Audit trail records created -> assigned -> resolved -> reopened
    r_audit = client.get(f"/api/operations-brief/exceptions/{exc_id}/audit", headers=staff_headers)
    assert r_audit.status_code == 200
    actions = [ev["action"] for ev in r_audit.json()["events"]]
    assert actions == ["created", "assigned", "resolved", "reopened"]


def test_exception_mutations_blocked_for_unauthorized_role(client):
    vol_headers = {"X-User-Role": "volunteer", "X-Actor": "vol@harborlight.local"}
    r = client.post(
        "/api/operations-brief/exceptions",
        json={
            "category": "low_stock",
            "title": "Unauthorized manual exception",
            "severity": "high",
            "next_action": "Restock",
            "source_type": "inventory_item",
            "source_id": "1",
            "source_link": "/food-inventory",
        },
        headers=vol_headers,
    )
    assert r.status_code == 403


def test_operations_brief_ui_renders_cleanly(client):
    _seed_operational_records("2026-12-16")
    resp = client.get(
        "/operations-brief",
        params={"brief_date": "2026-12-16", "include_ai_summary": "true"},
        headers={"X-User-Role": "coordinator"},
    )
    assert resp.status_code == 200
    html_body = resp.text
    assert "Daily Operations Brief" in html_body
    assert "Deterministic Brief" in html_body
    assert "Always Available Without AI" in html_body
    assert "Exception Queue" in html_body
    assert "AI-Generated Operational Summary" in html_body
