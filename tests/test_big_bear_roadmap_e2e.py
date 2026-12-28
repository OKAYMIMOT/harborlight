"""PR-00 through PR-14 End-to-End Simulated Pantry Day & Roadmap Verification Suite.

Runs a complete fictional pantry day against `main:app`:
  donation intake -> inspection -> partial acceptance -> canonical inventory posting ->
  food-safety quarantine/expiry allocation blocks -> household lookup & visit ->
  guided distribution (idempotent single stock deduction) -> volunteer daily tasks ->
  restock watch -> end-of-day closeout (no double deduction) -> reconciled daily report ->
  truthful Director Home & 5-item simplified navigation.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

import main  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_simplified_five_item_navigation_and_truthful_home() -> None:
    """PR-06 & PR-07: 5 primary nav items, admin-only Settings, no hardcoded Pantry Open & Ready."""
    index_html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    for label in ("Home", "Households", "Distribution", "Inventory &amp; Donations", "Volunteers", "Reports"):
        assert label in index_html, f"Missing primary nav item: {label}"
    assert 'data-view="settings" data-admin-only hidden' in index_html

    app_js = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "Pantry Open &amp; Ready" not in app_js
    assert "Everything is ready for today's food pantry operations." not in app_js


def test_simulated_pantry_day_end_to_end(monkeypatch, tmp_path) -> None:
    """PR-01..PR-14: Full fictional pantry day with canonical ledger reconciliation."""
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    monkeypatch.setattr(main, "DB", tmp_path / "fictional-pantry.db")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    main.init()
    client = TestClient(main.app)

    # 1. PR-02: Receive, inspect, partially accept, and post an in-kind donation to canonical inventory
    idem_suffix = uuid.uuid4().hex[:8]
    recv = client.post(
        "/api/donation-receiving/receipts",
        json={
            "donor_name": "Fictional Mountain Market",
            "donation_type": "In-kind",
            "idempotency_key": f"sim-day-donation-{idem_suffix}",
            "items": [
                {
                    "item_name": f"Canned Black Beans ({idem_suffix})",
                    "category": "Pantry Staples",
                    "quantity_pledged": 25,
                    "unit": "cans",
                    "location": "Shelf A1",
                    "expiration_date": (date.today() + timedelta(days=90)).isoformat(),
                }
            ],
        },
    )
    assert recv.status_code in (200, 201), recv.text
    receipt_id = recv.json()["id"]
    receipt_item_id = recv.json()["items"][0]["id"]

    mark_recv = client.post(
        f"/api/donation-receiving/receipts/{receipt_id}/receive",
        json={"items": [{"item_id": receipt_item_id, "quantity_received": 25}]},
    )
    assert mark_recv.status_code == 200, mark_recv.text

    insp = client.post(
        f"/api/donation-receiving/receipts/{receipt_id}/inspect",
        json={
            "disposition": "Partially Accepted",
            "disposition_notes": "20 cans good, 5 dented rejected",
            "items": [
                {
                    "item_id": receipt_item_id,
                    "quantity_accepted": 20,
                    "quantity_rejected": 5,
                    "inspection_status": "Partially Accepted",
                    "inspection_notes": "5 dented cans rejected",
                }
            ],
        },
    )
    assert insp.status_code == 200, insp.text

    posted = client.post(f"/api/donation-receiving/receipts/{receipt_id}/post-inventory")
    assert posted.status_code == 200, posted.text
    assert posted.json()["status"] == "Inventory Posted"

    # Duplicate post must be rejected with 409
    dup_post = client.post(f"/api/donation-receiving/receipts/{receipt_id}/post-inventory")
    assert dup_post.status_code == 409

    # Verify canonical food_inventory received exactly 20 cans (not 25)
    item_query = f"Canned Black Beans ({idem_suffix})"
    inv_list = client.get("/api/food-inventory/items", params={"search": item_query})
    assert inv_list.status_code == 200
    items = inv_list.json()["items"]
    assert len(items) >= 1
    bean_item = next(i for i in items if i["name"] == item_query)
    bean_item_id = bean_item["id"]
    assert bean_item["quantity_on_hand"] == 20

    # 2. PR-03: Food-safety server-side block on quarantined lot
    lots_resp = client.get(f"/api/food-inventory/items/{bean_item_id}")
    assert lots_resp.status_code == 200
    lot_id = lots_resp.json()["lots"][0]["id"]

    q_resp = client.post(
        f"/api/food-inventory/lots/{lot_id}/safety-status",
        json={"status": "Quarantined", "reason": "Pending temperature check"},
    )
    assert q_resp.status_code == 200

    blocked_res = client.post(
        f"/api/food-inventory/items/{bean_item_id}/reserve",
        json={"quantity": 2, "lot_id": lot_id, "request_ref": "sim-blocked"},
    )
    assert blocked_res.status_code == 409, "Quarantined lot must be blocked server-side!"

    attn = client.get("/api/food-inventory/needs-attention")
    assert attn.status_code == 200
    assert any(l["id"] == lot_id for l in attn.json()["quarantined"])

    # Clear quarantine back to Available so distribution can proceed
    clear_resp = client.post(
        f"/api/food-inventory/lots/{lot_id}/safety-status",
        json={"status": "Available", "reason": "Inspection passed"},
    )
    assert clear_resp.status_code == 200

    # 3. PR-04 & PR-05: Register fictional household, search, check in, and distribute (idempotent)
    hh_resp = client.post(
        "/api/households",
        json={
            "primary_name": "Alex Fictional",
            "household_size": 3,
            "preferred_language": "English",
        },
    )
    assert hh_resp.status_code in (200, 201), hh_resp.text
    hh_data = hh_resp.json()
    hh_id = hh_data["household"]["id"] if "household" in hh_data else hh_data["id"]

    search_resp = client.get("/api/pantry/households/search?q=Alex")
    assert search_resp.status_code == 200
    assert any(h["id"] == hh_id for h in search_resp.json()["households"])

    dist_payload = {
        "household_id": hh_id,
        "visit_mode": "walk_in",
        "idempotency_key": f"sim-day-dist-{idem_suffix}",
        "items": [
            {
                "item_id": bean_item_id,
                "lot_id": lot_id,
                "quantity_requested": 4,
                "quantity_provided": 4,
            }
        ],
    }
    d1 = client.post("/api/pantry/checkin-distribution", json=dist_payload)
    assert d1.status_code == 201, d1.text
    assert d1.json()["idempotent_replay"] is False

    # Replay same idempotency_key must NOT deduct stock twice
    d2 = client.post("/api/pantry/checkin-distribution", json=dist_payload)
    assert d2.status_code == 201
    assert d2.json()["idempotent_replay"] is True

    after_items = client.get("/api/food-inventory/items", params={"search": item_query}).json()["items"]
    after_inv = next(i for i in after_items if i["name"] == item_query)
    assert after_inv["quantity_on_hand"] == 16  # 20 - 4 = 16 (single deduction!)

    # 4. PR-08: Volunteer daily task checklist
    task_resp = client.post(
        "/api/pantry/volunteers/tasks",
        json={"title": "Stock canned goods shelf", "assigned_to": "Sam Volunteer"},
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["task"]["id"]
    done_resp = client.patch(
        f"/api/pantry/volunteers/tasks/{task_id}",
        json={"status": "completed", "issue_note": ""},
    )
    assert done_resp.status_code == 200
    assert done_resp.json()["task"]["status"] == "completed"

    # 5. PR-09: Restock watch
    restock = client.get("/api/food-inventory/restock-watch")
    assert restock.status_code == 200
    assert "items" in restock.json()

    # 6. PR-10: End-of-day closeout (no double stock deduction)
    closeout = client.post(
        "/api/pantry/distributions/closeout",
        json={"prepared_units": 10, "notes": "Smooth afternoon distribution"},
    )
    assert closeout.status_code == 200
    assert closeout.json()["stock_deducted"] is False

    # 7. PR-07 & PR-11: Truthful Director Home & Reconciled Daily Summary Report
    home = client.get("/api/pantry/director-home")
    assert home.status_code == 200
    assert home.json()["pantry_status"]["derived_from_records"] is True
    assert home.json()["counts"]["today_visits"] >= 1
    assert home.json()["counts"]["today_distributions"] >= 1

    report = client.get("/api/pantry/reports/daily-summary")
    assert report.status_code == 200
    assert report.json()["reconciled_to_canonical_ledger"] is True
    assert report.json()["summary"]["units_distributed"] >= 4


def test_ui_workflows_print_and_backup_restore_drill(tmp_path: Path) -> None:
    """PR-11/PR-13/PR-14: Verify pantry_workflows.js wiring, print CSS, and SQLite backup/restore drill."""
    index_html = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "st_josephs_ui.js" in index_html

    workflows_js = (REPO_ROOT / "static" / "pantry_workflows.js").read_text(encoding="utf-8")
    for endpoint in (
        "/api/pantry/director-home",
        "/api/pantry/households/search",
        "/api/pantry/checkin-distribution",
        "/api/food-inventory/needs-attention",
        "/api/food-inventory/restock-watch",
        "/api/pantry/volunteers/today",
        "/api/pantry/distributions/closeout",
        "/api/pantry/reports/daily-summary",
    ):
        assert endpoint in workflows_js, f"Missing UI wiring for {endpoint}"
    assert "Print Most Needed Items" in workflows_js
    assert "Print Report" in workflows_js

    styles_css = (REPO_ROOT / "static" / "styles.css").read_text(encoding="utf-8")
    assert "@media print" in styles_css

    # Backup & restore drill against a temporary SQLite database
    import sqlite3

    src_db = tmp_path / "pantry_live.db"
    bak_db = tmp_path / "pantry_backup.db"
    restored_db = tmp_path / "pantry_restored.db"

    with sqlite3.connect(src_db) as conn:
        conn.execute("CREATE TABLE drill_ledger(id INTEGER PRIMARY KEY, item TEXT, qty INTEGER)")
        conn.execute("INSERT INTO drill_ledger(item, qty) VALUES('Oats', 42)")
        conn.commit()
        with sqlite3.connect(bak_db) as bconn:
            conn.backup(bconn)

    # Simulate restore into fresh target and verify integrity
    with sqlite3.connect(bak_db) as bconn, sqlite3.connect(restored_db) as rconn:
        bconn.backup(rconn)
        row = rconn.execute("SELECT item, qty FROM drill_ledger").fetchone()
        assert row == ("Oats", 42)
