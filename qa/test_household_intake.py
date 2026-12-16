"""Unit tests for PR 1.1 — 3.1 Household and intake operations."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m
import household_intake as hi


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_household_intake.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    m.init()
    hi.ensure_household_intake_tables()
    with TestClient(m.app) as c:
        yield c


def test_household_crud_search_and_audit_history(client):
    res = client.post(
        "/api/households",
        json={
            "primary_name": "Elena Alvarez",
            "household_size": 4,
            "phone": "(909) 555-0142",
            "email": "elena@example.org",
            "contact_preference": "sms",
            "preferred_language": "Spanish",
            "accessibility_needs": "Large print",
            "referral_source": "Big Bear Clinic",
        },
        headers={"X-Actor": "marcus@harborlight.demo"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["duplicate_warning"] is False
    assert body["auto_merged"] is False
    hh = body["household"]
    hh_id = hh["id"]
    assert hh["household_code"].startswith("HH-")
    assert hh["preferred_language"] == "Spanish"
    assert hh["contact_preference"] == "sms"

    # Authorized search & filter
    search = client.get("/api/households", params={"q": "Elena", "language": "Spanish", "min_size": 3})
    assert search.status_code == 200
    assert search.json()["count"] == 1
    assert search.json()["households"][0]["id"] == hh_id

    # Update with correction reason
    upd = client.patch(
        f"/api/households/{hh_id}",
        json={"household_size": 5, "reason": "Corrected after follow-up call"},
        headers={"X-Actor": "marcus@harborlight.demo"},
    )
    assert upd.status_code == 200
    assert upd.json()["household"]["household_size"] == 5
    assert upd.json()["changes"]["household_size"] == {"from": 4, "to": 5}

    # Audit history records creation and update
    hist = client.get(f"/api/households/{hh_id}/history")
    assert hist.status_code == 200
    actions = [h["action"] for h in hist.json()["history"]]
    assert actions == ["created", "updated"]
    assert hist.json()["history"][1]["reason"] == "Corrected after follow-up call"


def test_duplicate_detection_warns_without_silent_merge(client):
    first = client.post(
        "/api/households",
        json={"primary_name": "Samira Patel", "household_size": 3, "phone": "555-0199"},
    )
    assert first.status_code == 200
    first_id = first.json()["household"]["id"]

    # Second household with same phone number triggers duplicate warning, does not merge
    second = client.post(
        "/api/households",
        json={"primary_name": "Samira P.", "household_size": 3, "phone": "(555) 0199"},
    )
    assert second.status_code == 200
    body = second.json()
    assert body["duplicate_warning"] is True
    assert body["auto_merged"] is False
    assert body["household"]["id"] != first_id
    assert any(d["id"] == first_id for d in body["potential_duplicates"])


def test_separate_communication_consents(client):
    hh_id = client.post(
        "/api/households",
        json={"primary_name": "David Kim", "household_size": 2, "contact_preference": "phone"},
    ).json()["household"]["id"]

    c1 = client.post(
        f"/api/households/{hh_id}/consents",
        json={"channel": "sms", "purpose": "appointment_reminders", "status": "opted_in"},
    )
    assert c1.status_code == 200
    assert c1.json()["consent"]["status"] == "opted_in"

    # Update same channel/purpose to opted_out
    c2 = client.post(
        f"/api/households/{hh_id}/consents",
        json={
            "channel": "sms",
            "purpose": "appointment_reminders",
            "status": "opted_out",
            "reason": "Household requested stop",
        },
    )
    assert c2.status_code == 200
    assert c2.json()["consent"]["status"] == "opted_out"

    detail = client.get(f"/api/households/{hh_id}")
    assert detail.status_code == 200
    assert len(detail.json()["consents"]) == 1
    assert detail.json()["consents"][0]["status"] == "opted_out"


def test_intake_draft_resumption_and_transitions(client):
    # Save incomplete draft
    draft = client.post(
        "/api/intake/draft",
        json={
            "applicant_name": "Jordan Lee",
            "missing_information": ["requested_support", "household_size_verification"],
            "internal_notes": "Caller disconnected mid-call",
        },
    )
    assert draft.status_code == 200
    intake_id = draft.json()["intake"]["id"]
    assert draft.json()["intake"]["is_draft"] is True
    assert draft.json()["intake"]["status"] == "Draft"

    # Finalizing without requested_support fails validation
    bad_fin = client.patch(f"/api/intake/{intake_id}", json={"finalize_draft": True})
    assert bad_fin.status_code == 422

    # Resume and finalize draft
    fin = client.patch(
        f"/api/intake/{intake_id}",
        json={
            "requested_support": "Weekly pantry box and baby formula",
            "urgency": "Urgent",
            "urgency_indicators": ["infant_in_household"],
            "assigned_to": "marcus@harborlight.demo",
            "finalize_draft": True,
            "reason": "Completed on callback",
        },
    )
    assert fin.status_code == 200
    assert fin.json()["intake"]["is_draft"] is False
    assert fin.json()["intake"]["status"] == "Received"

    # Valid transition: Received -> Needs Review -> Closed
    t1 = client.post(f"/api/intake/{intake_id}/transition", json={"status": "Needs Review"})
    assert t1.status_code == 200
    assert t1.json()["intake"]["status"] == "Needs Review"

    t2 = client.post(
        f"/api/intake/{intake_id}/transition",
        json={"status": "Closed", "reason": "Duplicate of existing active case"},
    )
    assert t2.status_code == 200
    assert t2.json()["intake"]["status"] == "Closed"

    # Invalid transition from Closed -> Ready for Assessment
    bad_t = client.post(f"/api/intake/{intake_id}/transition", json={"status": "Ready for Assessment"})
    assert bad_t.status_code == 409

    # Reopen Closed -> Needs Review requires reason
    reopen_no_reason = client.post(f"/api/intake/{intake_id}/transition", json={"status": "Needs Review"})
    assert reopen_no_reason.status_code == 422

    reopen_ok = client.post(
        f"/api/intake/{intake_id}/transition",
        json={"status": "Needs Review", "reason": "New urgent need reported"},
    )
    assert reopen_ok.status_code == 200
    assert reopen_ok.json()["intake"]["status"] == "Needs Review"

    # Full audit history recorded
    hist = client.get(f"/api/intake/{intake_id}/history")
    assert hist.status_code == 200
    assert len(hist.json()["history"]) >= 4


def test_public_intake_anti_abuse_and_no_enumeration(client):
    # Create an existing household first
    client.post(
        "/api/households",
        json={"primary_name": "Private Household", "household_size": 3, "phone": "555-9999"},
    )

    disc = client.get("/api/public/intake/harborlight-default/disclosure")
    assert disc.status_code == 200
    assert disc.json()["eligibility_promised"] is False

    # Missing privacy acknowledgement rejected
    no_ack = client.post(
        "/api/public/intake/harborlight-default/household-request",
        json={
            "applicant_name": "Public User",
            "household_size": 2,
            "requested_support": "Groceries",
            "privacy_acknowledged": False,
        },
    )
    assert no_ack.status_code == 422

    # Honeypot spam rejected
    spam = client.post(
        "/api/public/intake/harborlight-default/household-request",
        json={
            "applicant_name": "Bot User",
            "household_size": 1,
            "requested_support": "Spam",
            "privacy_acknowledged": True,
            "website": "http://spam.example",
        },
    )
    assert spam.status_code == 400

    # Valid submission succeeds and never exposes private household records
    ok = client.post(
        "/api/public/intake/harborlight-default/household-request",
        json={
            "applicant_name": "Private Household",
            "household_size": 3,
            "requested_support": "Emergency food box",
            "urgency": "Urgent",
            "privacy_acknowledged": True,
        },
    )
    assert ok.status_code == 200, ok.text
    res_body = ok.json()
    assert res_body["ok"] is True
    assert res_body["reference"].startswith("INT-")
    assert res_body["eligibility_promised"] is False
    assert "households" not in res_body
    assert "potential_duplicates" not in res_body


def test_role_based_access_control(tmp_path, monkeypatch):
    db_file = tmp_path / "test_rbac.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", False)
    m.init()
    hi.ensure_household_intake_tables()

    with TestClient(m.app) as c:
        # Unauthenticated staff endpoint -> 401
        r_unauth = c.get("/api/households")
        assert r_unauth.status_code == 401

        # Public intake disclosure still accessible without auth
        r_pub = c.get("/api/public/intake/harborlight-default/disclosure")
        assert r_pub.status_code == 200
