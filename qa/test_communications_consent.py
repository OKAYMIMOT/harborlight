"""PR 1.9 — 3.9 Communications and Consent pytest suite.

Verifies:
- Separate, explicit consent per channel and purpose (never inferred from contact info).
- Staff-reviewed template lifecycle (draft -> approved) and variable validation.
- Human-only send guardrail (AI cannot send messages).
- Delivery status, failure handling, retry, duplicate-send prevention, and audit trail.
- Immediate enforcement of opt-out and do-not-contact preference changes.
- Role-based access control and PII-safe storage (hashed/masked recipients).
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def env_client(tmp_path, monkeypatch):
    db_path = tmp_path / "comms_consent.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("ADMIN_EMAIL", "comms-admin@harborlight.test")
    monkeypatch.setenv("ADMIN_PASSWORD", "Comms-Test-Pass-2026!")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")

    import main as m
    import communications_consent as cc

    importlib.reload(m)
    importlib.reload(cc)
    cc.set_transport_hook(None)

    client = TestClient(m.app)
    login = client.post(
        "/api/auth/login",
        json={
            "email": "comms-admin@harborlight.test",
            "password": "Comms-Test-Pass-2026!",
        },
    )
    assert login.status_code == 200, login.text
    headers = {"X-CSRF-Token": login.json()["csrf_token"]}
    yield client, headers, m, cc
    cc.set_transport_hook(None)


def test_consent_per_channel_and_purpose_never_inferred(env_client):
    client, headers, m, _ = env_client
    email = "resident@example.test"

    # Without explicit consent, check returns allowed=False (never inferred from email)
    chk = client.get(
        "/api/communications/consents/check",
        headers=headers,
        params={"recipient": email, "channel": "email", "purpose": "appointment_reminders"},
    )
    assert chk.status_code == 200
    assert chk.json()["allowed"] is False

    # Unverified opt-in must be rejected
    bad = client.post(
        "/api/communications/consents",
        headers=headers,
        json={
            "recipient": email,
            "channel": "email",
            "purpose": "appointment_reminders",
            "status": "opted_in",
            "verified": False,
            "consent_source": "Intake form",
        },
    )
    assert bad.status_code == 400

    # Grant verified opt-in for email + appointment_reminders ONLY
    ok = client.post(
        "/api/communications/consents",
        headers=headers,
        json={
            "recipient": email,
            "channel": "email",
            "purpose": "appointment_reminders",
            "status": "opted_in",
            "verified": True,
            "consent_source": "Signed intake form #101",
        },
    )
    assert ok.status_code == 200, ok.text
    # Raw email must not be stored in consent table
    rows = m.query("SELECT * FROM comms_channel_consents")
    assert email not in str(rows)

    # Allowed for appointment_reminders, still blocked for general_updates
    chk_allowed = client.get(
        "/api/communications/consents/check",
        headers=headers,
        params={"recipient": email, "channel": "email", "purpose": "appointment_reminders"},
    )
    assert chk_allowed.json()["allowed"] is True

    chk_other_purpose = client.get(
        "/api/communications/consents/check",
        headers=headers,
        params={"recipient": email, "channel": "email", "purpose": "general_updates"},
    )
    assert chk_other_purpose.json()["allowed"] is False


def test_staff_reviewed_templates_and_variable_validation(env_client):
    client, headers, _, _ = env_client

    # Create draft template
    tpl = client.post(
        "/api/communications/templates",
        headers=headers,
        json={
            "code": "appt_reminder_v1",
            "name": "Appointment Reminder",
            "channel": "sms",
            "purpose": "appointment_reminders",
            "body_template": "Hi {{household_name}}, your pickup is on {{pickup_date}}.",
            "ai_generated": True,
        },
    )
    assert tpl.status_code == 200, tpl.text
    tid = tpl.json()["id"]
    assert tpl.json()["status"] == "draft"

    # Using unapproved draft template must fail (409)
    blocked_draft = client.post(
        "/api/communications/messages/drafts",
        headers=headers,
        json={
            "template_id": tid,
            "template_variables": {"household_name": "Rivera", "pickup_date": "Friday 10am"},
            "channel": "sms",
            "purpose": "appointment_reminders",
            "recipient": "+15551234567",
        },
    )
    assert blocked_draft.status_code == 409

    # Staff approves template
    approved = client.post(f"/api/communications/templates/{tid}/approve", headers=headers)
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    # Missing template variable must fail (400)
    missing_var = client.post(
        "/api/communications/messages/drafts",
        headers=headers,
        json={
            "template_id": tid,
            "template_variables": {"household_name": "Rivera"},
            "channel": "sms",
            "purpose": "appointment_reminders",
            "recipient": "+15551234567",
        },
    )
    assert missing_var.status_code == 400

    # Valid variables render cleanly
    draft = client.post(
        "/api/communications/messages/drafts",
        headers=headers,
        json={
            "template_id": tid,
            "template_variables": {"household_name": "Rivera", "pickup_date": "Friday 10am"},
            "channel": "sms",
            "purpose": "appointment_reminders",
            "recipient": "+15551234567",
        },
    )
    assert draft.status_code == 200, draft.text
    assert draft.json()["body"] == "Hi Rivera, your pickup is on Friday 10am."


def test_ai_guardrail_blocks_automated_ai_sends(env_client):
    client, headers, _, _ = env_client
    phone = "+15552223333"

    client.post(
        "/api/communications/consents",
        headers=headers,
        json={
            "recipient": phone,
            "channel": "sms",
            "purpose": "intake_follow_up",
            "status": "opted_in",
            "verified": True,
            "consent_source": "Verbal staff-verified consent",
        },
    )
    draft = client.post(
        "/api/communications/messages/drafts",
        headers=headers,
        json={
            "channel": "sms",
            "purpose": "intake_follow_up",
            "recipient": phone,
            "body": "Please reply with your household size.",
            "ai_recommended": True,
        },
    )
    mid = draft.json()["id"]
    client.post(f"/api/communications/messages/{mid}/approve", headers=headers)

    # AI-initiated send must be blocked with 403
    ai_send = client.post(
        f"/api/communications/messages/{mid}/send",
        headers=headers,
        json={"recipient": phone, "initiated_by_ai": True, "actor_type": "ai", "source": "ai_recommendation"},
    )
    assert ai_send.status_code == 403

    # Audit log records the AI guardrail block
    audits = client.get(
        "/api/communications/audit",
        headers=headers,
        params={"event_type": "send_blocked_ai_guardrail"},
    )
    assert audits.status_code == 200
    assert len(audits.json()) >= 1


def test_delivery_failure_retry_and_duplicate_send_prevention(env_client):
    client, headers, _, cc = env_client
    email = "delivery-test@example.test"

    client.post(
        "/api/communications/consents",
        headers=headers,
        json={
            "recipient": email,
            "channel": "email",
            "purpose": "referral_updates",
            "status": "opted_in",
            "verified": True,
            "consent_source": "Signed referral release",
        },
    )
    draft = client.post(
        "/api/communications/messages/drafts",
        headers=headers,
        json={
            "channel": "email",
            "purpose": "referral_updates",
            "recipient": email,
            "subject": "Partner Referral Update",
            "body": "Your referral has been submitted.",
        },
    )
    mid = draft.json()["id"]

    # Cannot send unapproved draft
    unapproved = client.post(
        f"/api/communications/messages/{mid}/send",
        headers=headers,
        json={"recipient": email},
    )
    assert unapproved.status_code == 409

    client.post(f"/api/communications/messages/{mid}/approve", headers=headers)

    # Simulate transient provider failure on attempt 1
    state = {"fail": True}

    def fake_transport(channel, recipient, subject, body, metadata):
        if state["fail"]:
            raise RuntimeError("Upstream SMTP timeout")
        return {"provider": "mock_smtp", "provider_message_id": "smtp-999", "status": "accepted"}

    cc.set_transport_hook(fake_transport)
    failed = client.post(
        f"/api/communications/messages/{mid}/send",
        headers=headers,
        json={"recipient": email},
    )
    assert failed.status_code == 502

    # Retry succeeds on attempt 2
    state["fail"] = False
    sent = client.post(
        f"/api/communications/messages/{mid}/send",
        headers=headers,
        json={"recipient": email},
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "accepted"
    assert sent.json()["attempt_count"] == 2

    # Duplicate send is blocked (409)
    dup = client.post(
        f"/api/communications/messages/{mid}/send",
        headers=headers,
        json={"recipient": email},
    )
    assert dup.status_code == 409

    # Delivery attempts recorded both failure and success
    attempts = client.get(f"/api/communications/messages/{mid}/attempts", headers=headers)
    assert attempts.status_code == 200
    assert [a["status"] for a in attempts.json()] == ["failed", "accepted"]


def test_opt_out_and_do_not_contact_immediately_block_sends(env_client):
    client, headers, _, _ = env_client
    phone = "+15559990000"

    # Opt in first
    client.post(
        "/api/communications/consents",
        headers=headers,
        json={
            "recipient": phone,
            "channel": "sms",
            "purpose": "urgent_alerts",
            "status": "opted_in",
            "verified": True,
            "consent_source": "Intake form",
        },
    )
    draft = client.post(
        "/api/communications/messages/drafts",
        headers=headers,
        json={
            "channel": "sms",
            "purpose": "urgent_alerts",
            "recipient": phone,
            "body": "Pantry closes early due to snow.",
        },
    )
    mid = draft.json()["id"]
    client.post(f"/api/communications/messages/{mid}/approve", headers=headers)

    # Recipient texts STOP -> immediately opted out
    opt_out = client.post(
        "/api/communications/opt-out",
        headers=headers,
        json={"recipient": phone, "channel": "sms", "purpose": "all", "keyword": "STOP"},
    )
    assert opt_out.status_code == 200

    # Previously approved message is now blocked
    blocked = client.post(
        f"/api/communications/messages/{mid}/send",
        headers=headers,
        json={"recipient": phone},
    )
    assert blocked.status_code == 409

    # Test do_not_contact preference blocks even when opted_in
    email = "dnc@example.test"
    client.post(
        "/api/communications/consents",
        headers=headers,
        json={
            "recipient": email,
            "channel": "email",
            "purpose": "general_updates",
            "status": "opted_in",
            "verified": True,
            "consent_source": "Web form",
        },
    )
    pref = client.post(
        "/api/communications/preferences",
        headers=headers,
        json={
            "recipient": email,
            "channel": "email",
            "preferred_channel": "email",
            "preferred_language": "es",
            "do_not_contact": True,
        },
    )
    assert pref.status_code == 200

    chk = client.get(
        "/api/communications/consents/check",
        headers=headers,
        params={"recipient": email, "channel": "email", "purpose": "general_updates"},
    )
    assert chk.json()["allowed"] is False


def test_unauthenticated_access_blocked(env_client):
    _, _, m, _ = env_client
    anon = TestClient(m.app)
    resp = anon.get("/api/communications/templates")
    assert resp.status_code == 401
