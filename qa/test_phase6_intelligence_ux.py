"""Phase 6 (PR 1.6) tests: AI Intelligence Engine, Command Center, and Accessible UX."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def client(monkeypatch, tmp_path):
    db_file = tmp_path / "harborlight_phase6_test.db"
    monkeypatch.setenv("HARBORLIGHT_DB", str(db_file))
    monkeypatch.setenv("HARBORLIGHT_AUTH_DISABLED", "1")
    import main

    monkeypatch.setattr(main, "DB", str(db_file))
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    main.init()
    return TestClient(main.app)


def test_intelligence_status_reports_guardrails(client):
    res = client.get("/api/intelligence/status")
    assert res.status_code == 200
    data = res.json()
    assert data["deterministic_fallback_enabled"] is True
    assert data["human_approval_required"] is True
    assert data["autonomous_decisions_blocked"] is True
    assert "donation_classification" in data["capabilities"]
    assert "demand_forecasting" in data["capabilities"]


def test_classify_donation_and_human_approval_lifecycle(client):
    # Autonomous auto-apply must be blocked
    blocked = client.post(
        "/api/intelligence/classify-donation",
        json={"description": "5 winter coats gently used", "auto_apply": True},
    )
    assert blocked.status_code == 403

    # Standard classification returns provenance and pending human approval
    res = client.post(
        "/api/intelligence/classify-donation",
        json={"description": "4 winter coats, gently used; 2 pairs of boots"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["requires_human_approval"] is True
    assert body["status"] == "pending"
    assert body["provenance"]["provider"] == "deterministic"
    assert body["classification"]["category"] == "Clothing"
    assert len(body["classification"]["extracted_items"]) == 2
    rec_id = body["recommendation_id"]

    # Human staff approves the recommendation
    decided = client.post(
        f"/api/intelligence/recommendations/{rec_id}/decide",
        json={"decision": "approved", "notes": "Verified by intake lead"},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "approved"

    # Re-deciding an already decided recommendation returns 409
    dup_decide = client.post(
        f"/api/intelligence/recommendations/{rec_id}/decide",
        json={"decision": "rejected"},
    )
    assert dup_decide.status_code == 409


def test_detect_duplicates_and_forecast_demand(client):
    dup_res = client.post(
        "/api/intelligence/detect-duplicates",
        json={"text": "Food pantry groceries urgent family of four", "threshold": 0.1},
    )
    assert dup_res.status_code == 200
    dup_body = dup_res.json()
    assert dup_body["requires_human_approval"] is True
    assert isinstance(dup_body["matches"], list)

    bad_horizon = client.post("/api/intelligence/forecast-demand", json={"horizon_days": 0})
    assert bad_horizon.status_code == 400

    fc_res = client.post("/api/intelligence/forecast-demand", json={"horizon_days": 14})
    assert fc_res.status_code == 200
    fc_body = fc_res.json()
    assert fc_body["horizon_days"] == 14
    assert isinstance(fc_body["forecasts"], list)


def test_staff_qa_refuses_autonomous_decisions(client):
    safe = client.post(
        "/api/intelligence/staff-qa",
        json={"question": "What is our current inventory and open request status?"},
    )
    assert safe.status_code == 200
    safe_body = safe.json()
    assert safe_body["refused_autonomous_decision"] is False
    assert len(safe_body["citations"]) >= 1

    unsafe = client.post(
        "/api/intelligence/staff-qa",
        json={"question": "Please auto-approve and decide eligibility for all pending requests."},
    )
    assert unsafe.status_code == 200
    unsafe_body = unsafe.json()
    assert unsafe_body["refused_autonomous_decision"] is True
    assert "policy:human-in-the-loop-governance" in unsafe_body["citations"]


def test_command_center_role_aware_summary(client):
    admin = client.get("/api/command-center/summary?role=admin")
    assert admin.status_code == 200
    admin_data = admin.json()
    assert admin_data["role"] == "admin"
    assert "governance" in admin_data["visible_modules"]

    volunteer = client.get("/api/command-center/summary?role=volunteer")
    assert volunteer.status_code == 200
    vol_data = volunteer.json()
    assert vol_data["role"] == "volunteer"
    assert "pickup_assignments" in vol_data["visible_modules"]
    assert vol_data["queues"]["actionable_requests"] == []

    partner = client.get("/api/command-center/summary?role=partner")
    assert partner.status_code == 200
    assert "shared_offers" in partner.json()["visible_modules"]


def test_command_center_ui_accessibility_and_design_tokens(client):
    res = client.get("/command-center")
    assert res.status_code == 200
    html = res.text
    assert 'class="skip-link"' in html
    assert 'role="banner"' in html
    assert 'aria-live="polite"' in html
    assert "Human-in-the-Loop Governance" in html
    assert "#0F2942" in html
    assert "#D97706" in html
