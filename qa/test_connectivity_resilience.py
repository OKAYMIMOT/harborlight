"""PR 1.29 (PR D2) — Connectivity resilience and safe recovery tests."""
from __future__ import annotations

import hashlib
import httpx
import os
import secrets
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["AUTH_DISABLED"] = "true"
os.environ["APP_ENV"] = "test"

import main as app_main  # noqa: E402
import connectivity_resilience as cr  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(app_main, "AUTH_DISABLED", True)
    with TestClient(app_main.app) as c:
        yield c


def test_connectivity_status_and_retry_policy(client: TestClient):
    r = client.get("/api/resilience/status")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "online"
    assert data["database"]["connected"] is True
    assert data["idempotency_enabled"] is True
    assert data["inventory_authority"] == "server_authoritative"
    assert data["offline_writes_supported"] is False

    rp = client.get("/api/resilience/retry-policy")
    assert rp.status_code == 200
    policy = rp.json()
    assert policy["never_show_success_before_server_commit"] is True
    assert policy["offline_writes_supported"] is False
    assert 503 in policy["retryable_http_statuses"]
    assert 409 in policy["non_retryable_http_statuses"]


def test_workflow_online_confirmation_matrix(client: TestClient):
    r = client.get("/api/resilience/workflows")
    assert r.status_code == 200
    body = r.json()
    assert body["offline_writes_supported"] is False
    assert body["server_authoritative_inventory"] is True
    by_name = {w["workflow"]: w for w in body["workflows"]}
    assert by_name["assistance_request_intake"]["requires_online_confirmation"] is True
    assert by_name["donation_receiving"]["inventory_changing"] is True
    assert by_name["donation_receiving"]["server_authoritative"] is True
    assert by_name["distribution_fulfillment"]["inventory_changing"] is True
    assert by_name["authentication_and_mfa"]["preserve_unsent_form_input"] is False


def test_simulated_timeout_retry_does_not_duplicate_request(client: TestClient):
    key = f"req-timeout-{secrets.token_hex(6)}"
    payload = {
        "name": "Maya Rivera",
        "phone": "555-0199",
        "email": "maya@example.org",
        "household": 3,
        "need": "Food assistance",
        "urgency": "Standard",
        "notes": "Simulated client timeout retry test",
    }
    first = client.post("/api/requests", json=payload, headers={"Idempotency-Key": key})
    assert first.status_code == 200
    assert first.headers.get("X-Idempotency-Replayed") == "false"
    assert first.headers.get("X-Action-State") == "saved"
    first_data = first.json()

    # Client timed out before reading response and retries with the exact same Idempotency-Key
    retry = client.post("/api/requests", json=payload, headers={"Idempotency-Key": key})
    assert retry.status_code == 200
    assert retry.headers.get("X-Idempotency-Replayed") == "true"
    assert retry.headers.get("X-Action-State") == "saved"
    retry_data = retry.json()
    assert retry_data["id"] == first_data["id"]
    assert retry_data["ref"] == first_data["ref"]

    # Verify action state lookup reports saved & confirmed
    status_resp = client.get(f"/api/resilience/idempotency/{key}")
    assert status_resp.status_code == 200
    st = status_resp.json()
    assert st["action_state"] == "saved"
    assert st["confirmed"] is True
    assert st["status_code"] == 200


def test_simulated_timeout_retry_does_not_duplicate_donation_or_distribution(client: TestClient):
    # 1. Donation retry with Idempotency-Key (using /api/donation-receiving/receipts)
    don_key = f"don-timeout-{secrets.token_hex(6)}"
    don_payload = {
        "donor_name": "Harbor Bakery",
        "donation_type": "In-kind",
        "items": [{"item_name": "Bread Loaves", "category": "Food", "unit": "loaves", "quantity_pledged": 12}],
    }
    d1 = client.post("/api/donation-receiving/receipts", json=don_payload, headers={"Idempotency-Key": don_key})
    assert d1.status_code in (200, 201)
    assert d1.headers.get("X-Idempotency-Replayed") == "false"
    d2 = client.post("/api/donation-receiving/receipts", json=don_payload, headers={"Idempotency-Key": don_key})
    assert d2.status_code == d1.status_code
    assert d2.headers.get("X-Idempotency-Replayed") == "true"
    assert d2.json() == d1.json()

    # 2. Inventory item + Request allocation (distribution) retry with Idempotency-Key
    inv_items = client.get("/api/inventory").json()
    if not inv_items:
        created_item = client.post(
            "/api/inventory",
            json={"name": "Canned Beans", "category": "Food", "quantity": 50, "unit": "cans", "reorder": 5},
        ).json()
        item_id = created_item["id"]
    else:
        item_id = inv_items[0]["id"]

    req = client.post(
        "/api/requests",
        json={"name": "Sam Patel", "phone": "555-0144", "email": "", "household": 2, "need": "Food", "urgency": "Standard", "notes": "Allocation retry"},
    ).json()
    rid = req["id"]
    # Move request to In review -> Approved assessment -> Ready so allocation is permitted
    assert client.patch(f"/api/requests/{rid}", json={"status": "In review"}).status_code == 200
    assert client.post(f"/api/requests/{rid}/assessment", json={"result": "Approved", "notes": "Verified"}).status_code == 200
    assert client.patch(f"/api/requests/{rid}", json={"status": "Ready"}).status_code == 200

    before_inv = next(i for i in client.get("/api/inventory").json() if i["id"] == item_id)
    alloc_key = f"alloc-timeout-{secrets.token_hex(6)}"
    a1 = client.post(
        f"/api/requests/{rid}/allocations",
        json={"item_id": item_id, "quantity": 1},
        headers={"Idempotency-Key": alloc_key},
    )
    assert a1.status_code == 200
    assert a1.headers.get("X-Idempotency-Replayed") == "false"

    a2 = client.post(
        f"/api/requests/{rid}/allocations",
        json={"item_id": item_id, "quantity": 1},
        headers={"Idempotency-Key": alloc_key},
    )
    assert a2.status_code == 200
    assert a2.headers.get("X-Idempotency-Replayed") == "true"
    assert a2.json() == a1.json()

    after_inv = next(i for i in client.get("/api/inventory").json() if i["id"] == item_id)
    # Stock must only be reserved once, not twice
    assert before_inv["available_quantity"] - after_inv["available_quantity"] == 1


def test_idempotency_key_conflict_pending_and_failed_recovery(client: TestClient):
    key = f"conflict-key-{secrets.token_hex(6)}"
    p1 = {"name": "Alex One", "phone": "555-0101", "email": "", "household": 1, "need": "Food", "urgency": "Standard", "notes": "First"}
    p2 = {"name": "Alex Two", "phone": "555-0102", "email": "", "household": 2, "need": "Food", "urgency": "Urgent", "notes": "Different"}

    r1 = client.post("/api/requests", json=p1, headers={"Idempotency-Key": key})
    assert r1.status_code == 200

    # Reusing same key with different payload -> 409 Conflict
    r_conflict = client.post("/api/requests", json=p2, headers={"Idempotency-Key": key})
    assert r_conflict.status_code == 409
    assert r_conflict.json()["action_state"] == "failed"

    # Invalid Idempotency-Key format -> 400
    r_bad = client.post("/api/requests", json=p1, headers={"Idempotency-Key": "bad"})
    assert r_bad.status_code == 400

    # Unknown key -> not_found
    unknown = client.get(f"/api/resilience/idempotency/unknown-{secrets.token_hex(6)}")
    assert unknown.status_code == 200
    assert unknown.json()["action_state"] == "not_found"

    # Use the unsaved second payload to exercise recovery without duplicating the already recorded first household.
    # Simulate an in-progress (pending) record and verify 409 Retry-After + status lookup
    pending_key = f"pending-key-{secrets.token_hex(6)}"
    org_id = str(app_main.DEFAULT_ORG_ID or "default")
    body = httpx.Request("POST", "https://example.test", json=p2).content
    digest = hashlib.sha256(b"\x00" + body).hexdigest()
    cr._begin_idempotent(org_id, "POST", "/api/requests", pending_key, "local:development:" + digest)
    st_pending = client.get(f"/api/resilience/idempotency/{pending_key}").json()
    assert st_pending["action_state"] == "pending"
    assert st_pending["confirmed"] is False

    # Mark failed and verify status lookup reports failed and allows retry
    cr._mark_failed_idempotent(org_id, "POST", "/api/requests", pending_key)
    st_failed = client.get(f"/api/resilience/idempotency/{pending_key}").json()
    assert st_failed["action_state"] == "failed"
    assert st_failed["confirmed"] is False

    r_recovered = client.post("/api/requests", json=p2, headers={"Idempotency-Key": pending_key})
    assert r_recovered.status_code == 200
    assert r_recovered.headers.get("X-Action-State") == "saved"


def test_inventory_operations_remain_server_authoritative(client: TestClient):
    r = client.post(
        "/api/inventory",
        json={"name": "Offline Item", "category": "Food", "quantity": 10, "unit": "boxes", "offline_override": True},
    )
    assert r.status_code == 400
    body = r.json()
    assert body["server_authoritative"] is True
    assert body["action_state"] == "failed"


def test_resilience_ui_and_frontend_assets(client: TestClient):
    page = client.get("/resilience")
    assert page.status_code == 200
    assert "Connectivity Resilience &amp; Safe Recovery" in page.text
    assert "/api/resilience/status" in page.text
    assert "/api/resilience/idempotency/" in page.text

    index_html = Path("static/index.html").read_text(encoding="utf-8")
    assert 'id="sidebar-connection-status"' in index_html

    app_js = Path("static/app.js").read_text(encoding="utf-8")
    assert 'href="/resilience"' in app_js
    assert "Idempotency-Key" in app_js
    assert "Pending" in app_js
    assert "Failed" in app_js
    assert "saveSafeDraft" in app_js
