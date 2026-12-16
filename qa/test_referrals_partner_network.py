"""Tests for PR 1.8 — 3.8 Referrals and partner network."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import main as m
import referrals_partner_network as rpn


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_referrals_partner_network.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    m.init()
    rpn.ensure_referrals_partner_tables()
    with TestClient(m.app) as c:
        yield c


def _iso_days_ago(days: int) -> str:
    return (
        (datetime.now(timezone.utc) - timedelta(days=days))
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def test_partner_directory_crud_and_stale_reminders(client: TestClient):
    # Create a partner with an old verification date (120 days ago, threshold 90)
    r = client.post(
        "/api/referrals-network/partners",
        json={
            "name": "Big Bear Utility Relief",
            "service_categories": ["Utility assistance", "Emergency heating"],
            "service_area": "Big Bear Valley",
            "contact_name": "Jordan Lee",
            "contact_method": "Email",
            "contact_email": "intake@bb-utility.demo",
            "phone": "555-0190",
            "operating_hours": "Mon-Fri 9:00-16:00",
            "eligibility_notes": "Households with past-due electric or gas bill.",
            "requires_consent": True,
            "last_verified_at": _iso_days_ago(120),
            "stale_after_days": 90,
        },
    )
    assert r.status_code == 201, r.text
    partner = r.json()
    pid = partner["id"]
    assert partner["is_stale"] is True
    assert partner["stale_reason"] == "overdue"
    assert partner["days_since_verified"] >= 119

    # Create a never-verified partner
    r2 = client.post(
        "/api/referrals-network/partners",
        json={
            "name": "Mountain Legal Aid",
            "service_categories": ["Legal aid", "Housing"],
            "service_area": "San Bernardino County",
            "contact_method": "Phone",
            "phone": "555-0199",
        },
    )
    assert r2.status_code == 201
    p2 = r2.json()
    assert p2["is_stale"] is True
    assert p2["stale_reason"] == "never_verified"

    # Filter by category & area
    r_list = client.get(
        "/api/referrals-network/partners",
        params={"service_category": "Utility", "service_area": "Big Bear"},
    )
    assert r_list.status_code == 200
    assert r_list.json()["count"] == 1
    assert r_list.json()["partners"][0]["id"] == pid

    # Stale reminders should list both
    r_stale = client.get("/api/referrals-network/partners/stale")
    assert r_stale.status_code == 200
    assert r_stale.json()["count"] == 2
    levels = {item["partner_id"]: item["reminder_level"] for item in r_stale.json()["reminders"]}
    assert levels[pid] == "overdue"
    assert levels[p2["id"]] == "never_verified"

    # Update partner hours and verify directory entry
    r_upd = client.patch(
        f"/api/referrals-network/partners/{pid}",
        json={"operating_hours": "Mon-Thu 8:30-17:00"},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["operating_hours"] == "Mon-Thu 8:30-17:00"

    r_ver = client.post(
        f"/api/referrals-network/partners/{pid}/verify",
        json={"notes": "Confirmed phone and hours with intake desk."},
    )
    assert r_ver.status_code == 200
    assert r_ver.json()["is_stale"] is False
    assert r_ver.json()["stale_reason"] == "current"

    # Only p2 remains stale
    r_stale2 = client.get("/api/referrals-network/partners/stale")
    assert r_stale2.json()["count"] == 1
    assert r_stale2.json()["reminders"][0]["partner_id"] == p2["id"]


def test_referral_consent_gate_lifecycle_and_audit_trail(client: TestClient):
    partner = client.post(
        "/api/referrals-network/partners",
        json={
            "name": "SafeHarbor Housing Clinic",
            "service_categories": ["Housing", "Rent assistance"],
            "service_area": "Big Bear Valley",
            "contact_method": "Portal",
            "requires_consent": True,
            "last_verified_at": _iso_days_ago(5),
        },
    ).json()

    # Create draft referral without consent granted
    r = client.post(
        "/api/referrals-network/referrals",
        json={
            "partner_id": partner["id"],
            "household_name": "Elena Morales",
            "service_category": "Rent assistance",
            "follow_up_date": _iso_days_ago(2),  # overdue follow-up
            "notes": "Household facing 3-day notice.",
        },
    )
    assert r.status_code == 201, r.text
    ref = r.json()
    rid = ref["id"]
    assert ref["status"] == "Draft"
    assert ref["consent_required"] is True
    assert ref["consent_granted"] is False
    assert ref["referral_sent"] is False
    assert ref["service_delivery_confirmed"] is False

    # Attempting to send without consent must fail
    r_block = client.post(
        f"/api/referrals-network/referrals/{rid}/transition",
        json={"status": "Sent", "reason": "Sending to housing clinic"},
    )
    assert r_block.status_code == 400
    assert "consent" in r_block.json()["detail"].lower()

    # Record explicit consent
    r_cons = client.post(
        f"/api/referrals-network/referrals/{rid}/consent",
        json={
            "consent_granted": True,
            "consent_method": "Written",
            "consent_notes": "Signed release form at intake desk.",
        },
    )
    assert r_cons.status_code == 200
    assert r_cons.json()["consent_granted"] is True
    assert r_cons.json()["consent_recorded_at"] is not None

    # Now sending succeeds
    r_sent = client.post(
        f"/api/referrals-network/referrals/{rid}/transition",
        json={"status": "Sent", "reason": "Submitted via partner portal"},
    )
    assert r_sent.status_code == 200
    sent_ref = r_sent.json()
    assert sent_ref["status"] == "Sent"
    assert sent_ref["referral_sent"] is True
    assert sent_ref["service_delivery_confirmed"] is False

    # Overdue follow-ups queue includes this open referral
    r_fu = client.get("/api/referrals-network/referrals/follow-ups", params={"overdue_only": True})
    assert r_fu.status_code == 200
    assert r_fu.json()["count"] == 1
    assert r_fu.json()["follow_ups"][0]["id"] == rid

    # Transition Sent -> Accepted -> Service Confirmed with outcome
    r_acc = client.post(
        f"/api/referrals-network/referrals/{rid}/transition",
        json={"status": "Accepted", "reason": "Partner scheduled intake appointment"},
    )
    assert r_acc.status_code == 200
    assert r_acc.json()["service_delivery_confirmed"] is False

    r_conf = client.post(
        f"/api/referrals-network/referrals/{rid}/transition",
        json={
            "status": "Service Confirmed",
            "reason": "Partner confirmed rent check issued",
            "outcome": "One month rent assistance disbursed directly to landlord.",
        },
    )
    assert r_conf.status_code == 200
    conf_ref = r_conf.json()
    assert conf_ref["status"] == "Service Confirmed"
    assert conf_ref["service_delivery_confirmed"] is True
    assert conf_ref["outcome_recorded_at"] is not None

    # Terminal state rejects further transitions
    r_bad = client.post(
        f"/api/referrals-network/referrals/{rid}/transition",
        json={"status": "Sent"},
    )
    assert r_bad.status_code == 400

    # Audit trail has all 5 events (created, consent_updated, Sent, Accepted, Service Confirmed)
    r_audit = client.get(f"/api/referrals-network/referrals/{rid}/audit")
    assert r_audit.status_code == 200
    events = r_audit.json()["events"]
    assert len(events) == 5
    assert [e["event_type"] for e in events] == [
        "created",
        "consent_updated",
        "status_transition",
        "status_transition",
        "status_transition",
    ]
    assert events[-1]["to_status"] == "Service Confirmed"


def test_summary_never_counts_unconfirmed_referrals_as_completed_services(client: TestClient):
    partner = client.post(
        "/api/referrals-network/partners",
        json={
            "name": "Valley Food & SNAP Navigators",
            "service_categories": ["SNAP/WIC"],
            "service_area": "Big Bear Valley",
            "contact_method": "Phone",
            "requires_consent": False,
            "last_verified_at": _iso_days_ago(1),
        },
    ).json()

    # 1. Draft referral
    client.post(
        "/api/referrals-network/referrals",
        json={"partner_id": partner["id"], "service_category": "SNAP/WIC"},
    )

    # 2. Sent referral (unconfirmed)
    r2 = client.post(
        "/api/referrals-network/referrals",
        json={"partner_id": partner["id"], "service_category": "SNAP/WIC"},
    ).json()
    client.post(f"/api/referrals-network/referrals/{r2['id']}/transition", json={"status": "Sent"})

    # 3. Accepted referral (still unconfirmed service delivery!)
    r3 = client.post(
        "/api/referrals-network/referrals",
        json={"partner_id": partner["id"], "service_category": "SNAP/WIC"},
    ).json()
    client.post(f"/api/referrals-network/referrals/{r3['id']}/transition", json={"status": "Sent"})
    client.post(f"/api/referrals-network/referrals/{r3['id']}/transition", json={"status": "Accepted"})

    # 4. Confirmed service delivery
    r4 = client.post(
        "/api/referrals-network/referrals",
        json={"partner_id": partner["id"], "service_category": "SNAP/WIC"},
    ).json()
    client.post(f"/api/referrals-network/referrals/{r4['id']}/transition", json={"status": "Sent"})
    client.post(
        f"/api/referrals-network/referrals/{r4['id']}/transition",
        json={"status": "Service Confirmed", "outcome": "SNAP benefits activated."},
    )

    summary = client.get("/api/referrals-network/summary").json()
    assert summary["total_referrals"] == 4
    assert summary["referrals_sent"] == 3
    assert summary["confirmed_services_delivered"] == 1
    assert summary["unconfirmed_sent_referrals"] == 2
    assert "confirmed_services_delivered" in summary["metric_definitions"]


def test_role_boundaries_enforced_when_auth_enabled(tmp_path, monkeypatch):
    db_file = tmp_path / "test_referrals_auth.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", False)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    m.init()
    rpn.ensure_referrals_partner_tables()

    with TestClient(m.app) as c:
        # Unauthenticated request is rejected
        r_unauth = c.get("/api/referrals-network/partners")
        assert r_unauth.status_code == 401


def test_dedicated_outcome_endpoint_and_audit_trail(client):
    partner = client.post(
        "/api/referrals-network/partners",
        json={
            "name": "Metro Housing Coalition",
            "service_categories": ["Housing"],
            "service_area": "Metro Area",
            "requires_consent": False,
        },
    ).json()

    ref = client.post(
        "/api/referrals-network/referrals",
        json={
            "partner_id": partner["id"],
            "household_name": "Rivera Household",
            "service_category": "Housing",
        },
    ).json()

    # Cannot confirm service delivery before referral has been sent
    r_premature = client.post(
        f"/api/referrals-network/referrals/{ref['id']}/outcome",
        json={
            "outcome": "Emergency voucher issued",
            "confirm_service_delivered": True,
        },
    )
    assert r_premature.status_code == 409

    # Send referral first
    r_sent = client.post(
        f"/api/referrals-network/referrals/{ref['id']}/transition",
        json={"status": "Sent"},
    )
    assert r_sent.status_code == 200

    # Record interim outcome without confirming service delivery
    r_interim = client.post(
        f"/api/referrals-network/referrals/{ref['id']}/outcome",
        json={
            "outcome": "Intake appointment scheduled for Friday",
            "confirm_service_delivered": False,
            "reason": "Partner callback",
        },
    )
    assert r_interim.status_code == 200
    interim_data = r_interim.json()
    assert interim_data["status"] == "Sent"
    assert interim_data["service_delivery_confirmed"] is False
    assert interim_data["outcome"] == "Intake appointment scheduled for Friday"

    # Confirm service delivery via outcome endpoint
    r_confirm = client.post(
        f"/api/referrals-network/referrals/{ref['id']}/outcome",
        json={
            "outcome": "Emergency rental assistance paid",
            "confirm_service_delivered": True,
            "reason": "Partner confirmation email",
        },
    )
    assert r_confirm.status_code == 200
    confirmed_data = r_confirm.json()
    assert confirmed_data["status"] == "Service Confirmed"
    assert confirmed_data["service_delivery_confirmed"] is True
    assert confirmed_data["outcome"] == "Emergency rental assistance paid"

    # Verify immutable audit log captures both outcome_recorded events
    audit = client.get(f"/api/referrals-network/referrals/{ref['id']}/audit").json()
    outcome_events = [e for e in audit["events"] if e["event_type"] == "outcome_recorded"]
    assert len(outcome_events) == 2
    assert outcome_events[0]["to_status"] == "Sent"
    assert outcome_events[1]["to_status"] == "Service Confirmed"


def test_referrals_ui_view_renders_accessible_workspace(client):
    r = client.get("/referrals")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    html = r.text
    assert "Community Partner Referrals" in html
    assert 'aria-live="polite"' in html
    assert "Skip to main content" in html
    assert "Stale-Directory Reminders" in html
    assert "Reporting Integrity:" in html
    assert "/api/referrals-network/summary" in html


def test_director_reporting_excludes_unconfirmed_partner_referrals(client):
    partner = client.post(
        "/api/referrals-network/partners",
        json={
            "name": "Eastside Utility Relief",
            "service_categories": ["Utilities"],
            "requires_consent": False,
        },
    ).json()

    # Create 2 sent/unconfirmed referrals and 1 confirmed referral
    for _ in range(2):
        ref = client.post(
            "/api/referrals-network/referrals",
            json={"partner_id": partner["id"], "service_category": "Utilities"},
        ).json()
        client.post(f"/api/referrals-network/referrals/{ref['id']}/transition", json={"status": "Sent"})

    confirmed_ref = client.post(
        "/api/referrals-network/referrals",
        json={"partner_id": partner["id"], "service_category": "Utilities"},
    ).json()
    client.post(f"/api/referrals-network/referrals/{confirmed_ref['id']}/transition", json={"status": "Sent"})
    client.post(
        f"/api/referrals-network/referrals/{confirmed_ref['id']}/outcome",
        json={"outcome": "Utility bill credit applied", "confirm_service_delivered": True},
    )

    report = client.get("/api/director-reporting/dashboard")
    assert report.status_code == 200
    refs_section = report.json()["referrals"]
    assert refs_section["total_count"] >= 3
    assert refs_section["sent_unconfirmed_count"] >= 2
    assert refs_section["confirmed_service_count"] == 1
