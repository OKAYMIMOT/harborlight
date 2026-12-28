"""PR 1.2 — 3.2 Assessment and Case Workflow tests.

Covers:
- State machine metadata & permitted transitions
- Full lifecycle transitions (New -> In review -> Information needed -> Assessed -> Ready -> In progress -> Partially fulfilled -> Fulfilled -> Closed)
- Invalid transition rejection & assessment prerequisite for Ready
- Mandatory reason enforcement on sensitive decisions
- AI advisory guardrail (blocking AI auto-approval/decline/reopen)
- Role permission matrix (viewer, volunteer, staff, admin)
- Auditable reopening of terminal cases
- Operational queues (unassigned, overdue, urgent, waiting_for_info, needs_review, ready), search, and pagination
"""

from __future__ import annotations

import importlib
from itertools import count
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client_and_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "harborlight_case_workflow.db"
    monkeypatch.setenv("HARBORLIGHT_DB", str(db_file))
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    saved_main = sys.modules.pop("main", None)
    saved_wf = sys.modules.pop("assessment_case_workflow", None)
    try:
        import main as m

        importlib.reload(m)
        client = TestClient(m.app)
        yield client, m
    finally:
        if saved_main is not None:
            sys.modules["main"] = saved_main
        else:
            sys.modules.pop("main", None)
        if saved_wf is not None:
            sys.modules["assessment_case_workflow"] = saved_wf
        else:
            sys.modules.pop("assessment_case_workflow", None)


# Each new case must have its own synthetic contact under the duplicate-phone guard.
_CASE_CONTACTS = count(200)


def _create_case(client: TestClient, *, name=None, need="Groceries", urgency="Standard") -> int:
    case_number = next(_CASE_CONTACTS)
    name = name or f"QA Case {case_number}"
    resp = client.post(
        "/api/requests",
        json={"name": name, "phone": f"555-{case_number:04d}", "household": 3, "need": need, "urgency": urgency},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_state_machine_metadata(client_and_main):
    client, _ = client_and_main
    resp = client.get("/api/cases/state-machine")
    assert resp.status_code == 200
    data = resp.json()
    assert "New" in data["statuses"]
    assert "Information needed" in data["statuses"]
    assert "Assessed" in data["statuses"]
    assert "Partially fulfilled" in data["statuses"]
    assert "Closed" in data["statuses"]
    assert "Declined" in data["statuses"]
    assert data["ai_policy"] == "advisory_only_human_decision_required"
    assert "reopen" in data["role_permissions"]["admin"]
    assert "reopen" not in data["role_permissions"]["volunteer"]


def test_full_case_lifecycle_and_audit_history(client_and_main):
    client, _ = client_and_main
    rid = _create_case(client, name="Maria Alvarez", urgency="Urgent")

    # New -> In review
    r = client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"})
    assert r.status_code == 200
    assert r.json()["case"]["status"] == "In review"

    # In review -> Information needed (requires reason)
    r_bad = client.post(f"/api/cases/{rid}/transition", json={"target_status": "Information needed"})
    assert r_bad.status_code == 400
    r = client.post(
        f"/api/cases/{rid}/transition",
        json={"target_status": "Information needed", "reason": "Need proof of Big Bear address"},
    )
    assert r.status_code == 200
    assert r.json()["case"]["status"] == "Information needed"

    # Information needed -> In review
    r = client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"})
    assert r.status_code == 200

    # Record assessment -> Assessed
    r = client.post(
        f"/api/cases/{rid}/assess",
        json={"decision": "Assessed", "reason": "Verified household of 3"},
    )
    assert r.status_code == 200
    assert r.json()["case"]["status"] == "Assessed"

    # Assessed -> Ready (Approve with reason)
    r = client.post(
        f"/api/cases/{rid}/assess",
        json={"decision": "Approved", "reason": "Meets pantry eligibility criteria"},
    )
    assert r.status_code == 200
    assert r.json()["case"]["status"] == "Ready"

    # Ready -> In progress -> Partially fulfilled -> Fulfilled -> Closed
    for target, reason in [
        ("In progress", ""),
        ("Partially fulfilled", ""),
        ("Fulfilled", ""),
        ("Closed", "Household confirmed receipt of all items"),
    ]:
        payload = {"target_status": target}
        if reason:
            payload["reason"] = reason
        r = client.post(f"/api/cases/{rid}/transition", json=payload)
        assert r.status_code == 200, f"Failed transitioning to {target}: {r.text}"
        assert r.json()["case"]["status"] == target

    # Verify full audit history is preserved
    detail = client.get(f"/api/cases/{rid}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["case"]["status"] == "Closed"
    assert len(body["assessments"]) >= 2
    assert len(body["history"]) >= 7
    assert body["can_reopen"] is True


def test_invalid_transitions_and_assessment_prerequisite(client_and_main):
    client, _ = client_and_main
    rid = _create_case(client)

    # Cannot jump from New directly to Fulfilled or Ready
    assert client.post(f"/api/cases/{rid}/transition", json={"target_status": "Fulfilled"}).status_code == 409
    assert (
        client.post(
            f"/api/cases/{rid}/transition",
            json={"target_status": "Ready", "reason": "Skipping review"},
        ).status_code
        == 409
    )

    # Move to In review, try Ready without approved assessment -> 409
    client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"})
    r = client.post(
        f"/api/cases/{rid}/transition",
        json={"target_status": "Ready", "reason": "Trying to bypass assessment"},
    )
    assert r.status_code == 409


def test_ai_advisory_guardrail_blocks_auto_decisions(client_and_main):
    client, _ = client_and_main
    rid = _create_case(client)
    client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"})

    # AI cannot approve via /assess
    r1 = client.post(
        f"/api/cases/{rid}/assess",
        json={"decision": "Approved", "reason": "AI score 0.99", "source": "ai"},
    )
    assert r1.status_code == 403

    # AI cannot decline via /transition
    r2 = client.post(
        f"/api/cases/{rid}/transition",
        json={"target_status": "Declined", "reason": "AI declined", "ai_auto_decision": True},
    )
    assert r2.status_code == 403


def test_role_matrix_and_auditable_reopen(client_and_main, monkeypatch: pytest.MonkeyPatch):
    client, m = client_and_main
    import assessment_case_workflow as wf

    rid = _create_case(client)

    # Volunteer cannot move New -> In review or approve/decline
    monkeypatch.setattr(wf, "_actor_and_role", lambda req: ("vol@pantry.org", "volunteer"))
    assert client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"}).status_code == 403
    assert client.post(f"/api/cases/{rid}/assign", json={"person_id": None}).status_code == 403

    # Staff can review and decline with reason, but cannot reopen
    monkeypatch.setattr(wf, "_actor_and_role", lambda req: ("staff@pantry.org", "staff"))
    assert client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"}).status_code == 200
    assert (
        client.post(
            f"/api/cases/{rid}/assess",
            json={"decision": "Declined", "reason": "Outside service area"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/cases/{rid}/reopen", json={"reason": "Staff trying to reopen"}).status_code == 403

    # Admin can reopen declined case with mandatory reason
    monkeypatch.setattr(wf, "_actor_and_role", lambda req: ("admin@pantry.org", "admin"))
    assert client.post(f"/api/cases/{rid}/reopen", json={"reason": ""}).status_code == 400
    reopened = client.post(
        f"/api/cases/{rid}/reopen",
        json={"reason": "Household relocated into Big Bear service boundary"},
    )
    assert reopened.status_code == 200
    assert reopened.json()["case"]["status"] == "In review"
    assert reopened.json()["reopened_from"] == "Declined"


def test_queues_filtering_search_and_pagination(client_and_main):
    client, m = client_and_main
    r_urgent = _create_case(client, name="Urgent Family", need="Baby formula", urgency="Urgent")
    r_info = _create_case(client, name="Info Family", need="Dry goods", urgency="Standard")
    r_old = _create_case(client, name="Overdue Family", need="Produce box", urgency="Standard")

    # Move r_info to Information needed
    client.post(f"/api/cases/{r_info}/transition", json={"target_status": "In review"})
    client.post(
        f"/api/cases/{r_info}/transition",
        json={"target_status": "Information needed", "reason": "Missing phone confirmation"},
    )

    # Backdate r_old by 72 hours so it appears in overdue queue
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat().replace("+00:00", "Z")
    with m.connect() as c:
        c.execute("UPDATE requests SET created_at=?, updated_at=? WHERE id=?", (old_ts, old_ts, r_old))

    # Urgent queue
    q_urgent = client.get("/api/cases/queues?queue=urgent").json()
    urgent_ids = {item["id"] for item in q_urgent["items"]}
    assert r_urgent in urgent_ids
    assert all("next_action" in item for item in q_urgent["items"])

    # Waiting for info queue
    q_info = client.get("/api/cases/queues?queue=waiting_for_info").json()
    assert r_info in {item["id"] for item in q_info["items"]}

    # Overdue queue
    q_overdue = client.get("/api/cases/queues?queue=overdue&overdue_hours=48").json()
    overdue_ids = {item["id"] for item in q_overdue["items"]}
    assert r_old in overdue_ids
    assert all(item["overdue"] is True for item in q_overdue["items"])

    # Search & pagination
    q_search = client.get("/api/cases/queues?queue=all&q=formula").json()
    assert r_urgent in {item["id"] for item in q_search["items"]}

    q_page = client.get("/api/cases/queues?queue=all&page=1&page_size=2").json()
    assert q_page["total"] >= 3
    assert len(q_page["items"]) == 2


def test_pr_b2_dedicated_lifecycle_action_endpoints(client_and_main):
    """PR 1.17 (PR B2): Dedicated request-info, approve, decline, fulfill, and close flows."""
    client, _ = client_and_main
    rid = _create_case(client, name="Lifecycle Family", need="Pantry staples")

    # Start review
    assert client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"}).status_code == 200

    # Request info requires reason
    assert client.post(f"/api/cases/{rid}/request-info", json={}).status_code == 400
    r_info = client.post(
        f"/api/cases/{rid}/request-info",
        json={"reason": "Confirm household size", "notes": "Left voicemail"},
    )
    assert r_info.status_code == 200
    assert r_info.json()["case"]["status"] == "Information needed"

    # Return to In review, assess, and approve via /approve
    assert client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"}).status_code == 200
    assert client.post(
        f"/api/cases/{rid}/assess",
        json={"decision": "Assessed", "reason": "Verified local address", "notes": "Eligible household"},
    ).status_code == 200

    # AI auto-approval blocked on /approve
    ai_approve = client.post(
        f"/api/cases/{rid}/approve",
        json={"reason": "AI auto-approved", "ai_initiated": True},
    )
    assert ai_approve.status_code == 403

    # Human approval succeeds
    r_app = client.post(
        f"/api/cases/{rid}/approve",
        json={"reason": "Meets pantry guidelines", "notes": "Approved for pickup"},
    )
    assert r_app.status_code == 200
    assert r_app.json()["case"]["status"] == "Ready"

    # Partial fulfillment then full fulfillment via /fulfill, then /close
    r_part = client.post(f"/api/cases/{rid}/fulfill", json={"partial": True, "notes": "Produce pending"})
    assert r_part.status_code == 200
    assert r_part.json()["case"]["status"] == "Partially fulfilled"

    r_full = client.post(f"/api/cases/{rid}/fulfill", json={"partial": False, "notes": "All items delivered"})
    assert r_full.status_code == 200
    assert r_full.json()["case"]["status"] == "Fulfilled"

    r_close = client.post(f"/api/cases/{rid}/close", json={"reason": "Distribution complete"})
    assert r_close.status_code == 200
    assert r_close.json()["case"]["status"] == "Closed"

    # Verify decline flow & AI auto-decline rejection on a second case
    rid2 = _create_case(client, name="Decline Family", need="Non-food item")
    assert client.post(f"/api/cases/{rid2}/transition", json={"target_status": "In review"}).status_code == 200
    ai_dec = client.post(
        f"/api/cases/{rid2}/decline",
        json={"reason": "AI declined", "ai_auto_decision": True},
    )
    assert ai_dec.status_code == 403

    r_dec = client.post(
        f"/api/cases/{rid2}/decline",
        json={"reason": "Outside service area", "notes": "Referred to partner pantry"},
    )
    assert r_dec.status_code == 200
    assert r_dec.json()["case"]["status"] == "Declined"

    # History is complete and visible to authorized users
    detail = client.get(f"/api/cases/{rid}").json()
    assert len(detail["history"]) >= 5
    assert detail["can_reopen"] is True


def test_pr_b2_role_matrix_enforcement(client_and_main, monkeypatch: pytest.MonkeyPatch):
    """PR 1.17 (PR B2): Unauthorized roles are blocked from sensitive actions."""
    client, _ = client_and_main
    import assessment_case_workflow as wf

    rid = _create_case(client, name="Role Matrix Family", need="Weekly box")

    # Donor cannot view queues or case details
    monkeypatch.setattr(wf, "_actor_and_role", lambda req: ("donor@pantry.org", "donor"))
    assert client.get("/api/cases/queues").status_code == 403
    assert client.get(f"/api/cases/{rid}").status_code == 403

    # Viewer can view, but cannot review, assess, assign, approve, or decline
    monkeypatch.setattr(wf, "_actor_and_role", lambda req: ("viewer@pantry.org", "viewer"))
    assert client.get(f"/api/cases/{rid}").status_code == 200
    assert client.post(f"/api/cases/{rid}/assign", json={"person_id": None}).status_code == 403
    assert client.post(
        f"/api/cases/{rid}/assess",
        json={"decision": "Assessed", "reason": "Unauthorized"},
    ).status_code == 403

    # Volunteer cannot decline
    monkeypatch.setattr(wf, "_actor_and_role", lambda req: ("admin@pantry.org", "admin"))
    assert client.post(f"/api/cases/{rid}/transition", json={"target_status": "In review"}).status_code == 200
    monkeypatch.setattr(wf, "_actor_and_role", lambda req: ("vol@pantry.org", "volunteer"))
    assert client.post(
        f"/api/cases/{rid}/decline",
        json={"reason": "Attempted by volunteer"},
    ).status_code == 403
