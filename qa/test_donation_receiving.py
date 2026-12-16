"""Tests for PR 1.5 — 3.5 Donation receiving and inventory traceability."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m
import donation_receiving as dr


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_donation_receiving.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    m.init()
    dr.ensure_donation_receiving_tables()
    with TestClient(m.app) as c:
        yield c


def test_full_in_kind_lifecycle_creates_stock_once_and_traces_lot(client: TestClient):
    # 1. Create pledged in-kind donation
    r = client.post(
        "/api/donation-receiving/receipts",
        json={
            "donor_name": "Harbor Community Bakery",
            "donor_email": "donations@harborbakery.test",
            "donation_type": "In-kind",
            "restrictions": "Distribute within 48 hours",
            "items": [
                {
                    "item_name": "Whole Wheat Loaves",
                    "category": "Bakery",
                    "unit": "loaves",
                    "location": "Pantry Shelf A",
                    "quantity_pledged": 24,
                    "condition": "Fresh",
                    "expiry_date": "2026-12-20",
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    rec = r.json()
    rid = rec["id"]
    item_id = rec["items"][0]["id"]
    assert rec["status"] == "Pledged"

    # 2. Schedule (optional step)
    r = client.post(f"/api/donation-receiving/receipts/{rid}/schedule", json={"scheduled_for": "2026-12-17T10:00Z"})
    assert r.status_code == 200
    assert r.json()["status"] == "Scheduled"

    # 3. Receive physically
    r = client.post(
        f"/api/donation-receiving/receipts/{rid}/receive",
        json={"received_by": "maya@harborlight.org", "items": [{"item_id": item_id, "quantity_received": 24}]},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "Received"
    assert r.json()["received_by"] == "maya@harborlight.org"

    # 4. Inspect & accept all 24
    r = client.post(
        f"/api/donation-receiving/receipts/{rid}/inspect",
        json={
            "inspected_by": "david@harborlight.org",
            "items": [{"item_id": item_id, "quantity_accepted": 24, "quantity_rejected": 0, "lot_code": "LOT-BAKERY-01"}],
            "disposition_notes": "All loaves fresh and sealed",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "Accepted"

    # 5. Post to inventory (creates stock exactly once)
    r = client.post(f"/api/donation-receiving/receipts/{rid}/post-inventory")
    assert r.status_code == 200, r.text
    posted = r.json()
    assert posted["status"] == "Inventory Posted"
    assert len(posted["posted_transactions"]) == 1
    assert posted["posted_transactions"][0]["quantity_posted"] == 24
    assert posted["posted_transactions"][0]["lot_code"] == "LOT-BAKERY-01"

    # Second post attempt MUST fail with 409 and NOT double-increment stock
    r_dup = client.post(f"/api/donation-receiving/receipts/{rid}/post-inventory")
    assert r_dup.status_code == 409

    inv = client.get("/api/inventory").json()
    loaves = [x for x in inv if x["name"] == "Whole Wheat Loaves"]
    assert len(loaves) == 1
    assert loaves[0]["quantity"] == 24

    # 6. Acknowledge & fetch printable receipt
    r = client.post(
        f"/api/donation-receiving/receipts/{rid}/acknowledge",
        json={"method": "email", "note": "Thank-you email sent"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "Acknowledged"

    printable = client.get(f"/api/donation-receiving/receipts/{rid}/printable").json()
    assert "Whole Wheat Loaves" in printable["plain_text"]
    assert "not accounting or tax-preparation" in printable["disclaimer"].lower()

    # 7. Verify donor -> receipt -> lot -> inventory movement traceability
    trace = client.get(f"/api/donation-receiving/receipts/{rid}/traceability").json()
    assert trace["donor_name"] == "Harbor Community Bakery"
    assert trace["trace_items"][0]["lot_code"] == "LOT-BAKERY-01"
    assert trace["trace_items"][0]["inventory_movement"]["delta"] == 24
    assert "LOT-BAKERY-01" in trace["trace_items"][0]["inventory_movement"]["note"]

    # 8. Reconcile
    reconcile = client.get("/api/donation-receiving/reconcile").json()
    assert reconcile["reconciled"] is True
    assert reconcile["total_accepted_posted"] == 24
    assert reconcile["total_movement_delta"] == 24


def test_partial_acceptance_posts_only_accepted_quantities(client: TestClient):
    r = client.post(
        "/api/donation-receiving/receipts",
        json={
            "donor_name": "Valley Produce Co-op",
            "donation_type": "In-kind",
            "items": [
                {"item_name": "Gala Apples", "category": "Produce", "unit": "lbs", "quantity_pledged": 50}
            ],
        },
    )
    rid = r.json()["id"]
    item_id = r.json()["items"][0]["id"]

    client.post(f"/api/donation-receiving/receipts/{rid}/receive", json={})
    r = client.post(
        f"/api/donation-receiving/receipts/{rid}/inspect",
        json={
            "items": [
                {
                    "item_id": item_id,
                    "quantity_accepted": 35,
                    "quantity_rejected": 15,
                    "rejection_reason": "Bruised / spoiled",
                }
            ]
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "Partially Accepted"

    r = client.post(f"/api/donation-receiving/receipts/{rid}/post-inventory")
    assert r.status_code == 200
    assert r.json()["posted_transactions"][0]["quantity_posted"] == 35

    inv = client.get("/api/inventory").json()
    apples = [x for x in inv if x["name"] == "Gala Apples"]
    assert len(apples) == 1
    assert apples[0]["quantity"] == 35

    reconcile = client.get("/api/donation-receiving/reconcile").json()
    assert reconcile["reconciled"] is True
    assert reconcile["total_accepted_posted"] == 35


def test_rejected_donation_never_enters_stock(client: TestClient):
    r = client.post(
        "/api/donation-receiving/receipts",
        json={
            "donor_name": "Unknown Drop-off",
            "donation_type": "In-kind",
            "items": [
                {"item_name": "Expired Milk", "category": "Dairy", "unit": "gallons", "quantity_pledged": 10}
            ],
        },
    )
    rid = r.json()["id"]
    item_id = r.json()["items"][0]["id"]

    client.post(f"/api/donation-receiving/receipts/{rid}/receive", json={})
    r = client.post(
        f"/api/donation-receiving/receipts/{rid}/inspect",
        json={
            "items": [
                {
                    "item_id": item_id,
                    "quantity_accepted": 0,
                    "quantity_rejected": 10,
                    "rejection_reason": "Past expiration date",
                }
            ]
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "Rejected"

    # Attempting to post rejected donation MUST fail
    r_post = client.post(f"/api/donation-receiving/receipts/{rid}/post-inventory")
    assert r_post.status_code == 409

    inv = client.get("/api/inventory").json()
    assert not any(x["name"] == "Expired Milk" for x in inv)

    reconcile = client.get("/api/donation-receiving/reconcile").json()
    assert reconcile["reconciled"] is True
    assert reconcile["total_accepted_posted"] == 0


def test_duplicate_submission_idempotency(client: TestClient):
    payload = {
        "donor_name": "Metro Food Drive",
        "donation_type": "In-kind",
        "idempotency_key": "drive-2026-12-16-batch-001",
        "items": [{"item_name": "Canned Beans", "category": "Pantry", "unit": "cans", "quantity_pledged": 40}],
    }
    r1 = client.post("/api/donation-receiving/receipts", json=payload)
    assert r1.status_code == 201
    assert r1.json()["idempotent_replay"] is False

    r2 = client.post("/api/donation-receiving/receipts", json=payload)
    assert r2.status_code == 201
    assert r2.json()["idempotent_replay"] is True
    assert r2.json()["id"] == r1.json()["id"]

    listing = client.get("/api/donation-receiving/receipts").json()
    assert listing["count"] == 1


def test_transaction_rollback_on_post_failure(client: TestClient, monkeypatch):
    r = client.post(
        "/api/donation-receiving/receipts",
        json={
            "donor_name": "Rollback Test Donor",
            "donation_type": "In-kind",
            "items": [
                {"item_name": "Rice Bags", "category": "Grains", "unit": "bags", "quantity_pledged": 10},
                {"item_name": "Pasta Boxes", "category": "Grains", "unit": "boxes", "quantity_pledged": 12},
            ],
        },
    )
    rid = r.json()["id"]
    items = r.json()["items"]
    client.post(f"/api/donation-receiving/receipts/{rid}/receive", json={})
    client.post(
        f"/api/donation-receiving/receipts/{rid}/inspect",
        json={
            "items": [
                {"item_id": items[0]["id"], "quantity_accepted": 10, "quantity_rejected": 0},
                {"item_id": items[1]["id"], "quantity_accepted": 12, "quantity_rejected": 0},
            ]
        },
    )

    # Force a mid-transaction failure after the first item is processed
    orig_post = dr._post_accepted_items_in_tx

    def failing_post(c, org_id, receipt_id, receipt_number, donor_name, actor, now):
        orig_post(c, org_id, receipt_id, receipt_number, donor_name, actor, now)
        raise RuntimeError("Simulated DB failure mid-post")

    monkeypatch.setattr(dr, "_post_accepted_items_in_tx", failing_post)

    with pytest.raises(RuntimeError, match="Simulated DB failure mid-post"):
        client.post(f"/api/donation-receiving/receipts/{rid}/post-inventory")

    # Verify full rollback: no inventory created, receipt still in Accepted status
    inv = client.get("/api/inventory").json()
    assert not any(x["name"] in ("Rice Bags", "Pasta Boxes") for x in inv)

    rec = client.get(f"/api/donation-receiving/receipts/{rid}").json()
    assert rec["status"] == "Accepted"
    assert all(it["inventory_movement_id"] is None for it in rec["items"])


def test_monetary_donation_separate_ledger_and_no_inventory(client: TestClient):
    r = client.post(
        "/api/donation-receiving/receipts",
        json={
            "donor_name": "Civic Foundation",
            "donor_email": "grants@civic.test",
            "donation_type": "Monetary",
            "monetary_amount": 500.0,
            "currency": "USD",
            "payment_method": "Check",
            "restrictions": "Winter pantry supplies",
        },
    )
    assert r.status_code == 201, r.text
    rec = r.json()
    rid = rec["id"]
    assert rec["monetary_ledger"]["amount"] == 500.0
    assert "not accounting or tax-preparation" in rec["disclaimer"].lower()

    # Cannot post monetary donation to physical inventory
    r_post = client.post(f"/api/donation-receiving/receipts/{rid}/post-inventory")
    assert r_post.status_code == 400

    # Acknowledge monetary donation directly
    r_ack = client.post(
        f"/api/donation-receiving/receipts/{rid}/acknowledge",
        json={"method": "letter", "note": "Mailed operational receipt"},
    )
    assert r_ack.status_code == 200
    assert r_ack.json()["status"] == "Acknowledged"

    ledger = client.get("/api/donation-receiving/monetary-ledger").json()
    assert ledger["count"] == 1
    assert ledger["entries"][0]["amount"] == 500.0
    assert "not accounting or tax-preparation" in ledger["disclaimer"].lower()


def test_donor_to_receipt_to_lot_to_distribution_traceability(client: TestClient):
    import distribution_fulfillment as df
    import main as m

    df.ensure_distribution_tables()

    # 1. Create, receive, inspect, and post an in-kind donation
    r = client.post(
        "/api/donation-receiving/receipts",
        json={
            "donor_name": "Harbor Grocers Co-op",
            "donor_email": "donations@harborgrocers.test",
            "donation_type": "In-kind",
            "items": [
                {
                    "item_name": "Canned Black Beans",
                    "category": "Pantry",
                    "unit": "cans",
                    "location": "Shelf B",
                    "quantity_pledged": 30,
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    item_id = r.json()["items"][0]["id"]

    assert client.post(f"/api/donation-receiving/receipts/{rid}/receive", json={}).status_code == 200
    assert (
        client.post(
            f"/api/donation-receiving/receipts/{rid}/inspect",
            json={"items": [{"item_id": item_id, "quantity_accepted": 30, "quantity_rejected": 0}]},
        ).status_code
        == 200
    )
    post_resp = client.post(f"/api/donation-receiving/receipts/{rid}/post-inventory")
    assert post_resp.status_code == 200, post_resp.text
    posted = post_resp.json()["posted_transactions"][0]
    lot_code = posted["lot_code"]
    inv_item_id = posted["inventory_item_id"]

    # 2. Record an outbound distribution movement and fulfillment package line
    now = m.stamp()
    org_id = int(m.DEFAULT_ORG_ID)
    with m.connect() as c:
        c.execute(
            "INSERT INTO movements (item_id, delta, reason, note, created_at, org_id) VALUES (?, ?, ?, ?, ?, ?)",
            (inv_item_id, -10, "Distribution", f"Distributed from lot {lot_code}", now, org_id),
        )
        sess_id = c.execute(
            """
            INSERT INTO distribution_sessions (org_id, title, session_date, start_time, end_time, location)
            VALUES (?, 'Morning Pantry', '2026-12-16', '09:00', '12:00', 'Main Hall')
            """,
            (org_id,),
        ).lastrowid
        appt_id = c.execute(
            """
            INSERT INTO distribution_appointments (org_id, session_id, household_name, household_size, status)
            VALUES (?, ?, 'Rivera Household', 4, 'completed')
            """,
            (org_id, sess_id),
        ).lastrowid
        c.execute(
            """
            INSERT INTO distribution_package_lines
            (org_id, appointment_id, inventory_item_id, item_name, unit, requested_qty, reserved_qty, distributed_qty)
            VALUES (?, ?, ?, 'Canned Black Beans', 'cans', 10, 10, 10)
            """,
            (org_id, appt_id, inv_item_id),
        )
        c.execute(
            """
            INSERT INTO distribution_completions (org_id, appointment_id, session_id, completion_number, fulfillment_status, completed_at)
            VALUES (?, ?, ?, 'DIST-2026-0001', 'completed', ?)
            """,
            (org_id, appt_id, sess_id, now),
        )

    # 3. Verify receipt-level traceability includes outbound movements & distributions
    trace = client.get(f"/api/donation-receiving/receipts/{rid}/traceability")
    assert trace.status_code == 200, trace.text
    t_item = trace.json()["trace_items"][0]
    assert t_item["lot_code"] == lot_code
    assert len(t_item["outbound_movements"]) == 1
    assert t_item["outbound_movements"][0]["delta"] == -10
    assert len(t_item["distributions"]) == 1
    assert t_item["distributions"][0]["household_name"] == "Rivera Household"
    assert t_item["distributions"][0]["completion_number"] == "DIST-2026-0001"
    assert t_item["quantity_distributed_total"] == 10.0

    # 4. Verify lot-level traceability endpoint
    lot_trace = client.get(f"/api/donation-receiving/lots/{lot_code}/traceability")
    assert lot_trace.status_code == 200, lot_trace.text
    lt = lot_trace.json()
    assert lt["lot_code"] == lot_code
    assert lt["donor_name"] == "Harbor Grocers Co-op"
    assert lt["receipt_id"] == rid
    assert lt["quantity_distributed_total"] == 10.0
    assert len(lt["distributions"]) == 1


def test_printable_and_email_ready_receipt_output(client: TestClient):
    r = client.post(
        "/api/donation-receiving/receipts",
        json={
            "donor_name": "Smith & Sons <Market>",
            "donor_email": "owner@smithsons.test",
            "donation_type": "In-kind",
            "items": [
                {"item_name": "Oatmeal", "category": "Grains", "unit": "boxes", "quantity_pledged": 5}
            ],
        },
    )
    assert r.status_code == 201
    rid = r.json()["id"]

    pr = client.get(f"/api/donation-receiving/receipts/{rid}/printable")
    assert pr.status_code == 200, pr.text
    data = pr.json()
    assert "Smith & Sons <Market>" in data["plain_text"]
    assert "Smith &amp; Sons &lt;Market&gt;" in data["html"]
    assert data["email_subject"].startswith("Harborlight Donation Receipt ")
    assert data["email_ready"]["to"] == "owner@smithsons.test"
    assert data["email_ready"]["subject"] == data["email_subject"]
    assert data["email_ready"]["body_text"] == data["plain_text"]
    assert data["email_ready"]["body_html"] == data["html"]
    assert "not accounting or tax-preparation" in data["disclaimer"].lower()


def test_lot_traceability_not_found_returns_404(client: TestClient):
    resp = client.get("/api/donation-receiving/lots/LOT-NONEXISTENT-999/traceability")
    assert resp.status_code == 404
