"""Verification tests for St. Joseph's Big Bear final PR (ST-00..ST-13) & elderly-friendly Bento UI."""

from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main


client = TestClient(main.app)
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _enable_test_auth_bypass(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)


def _headers(role: str, actor: str = "tester@stjosephs.local") -> dict[str, str]:
    return {"X-StJosephs-Role": role, "X-Actor": actor}


def test_st06_six_role_aliases_enforce_least_privilege():
    # Delivery driver cannot read expenses or contacts
    assert client.get("/api/st-josephs/expenses", headers=_headers("delivery_driver")).status_code == 403
    assert client.get("/api/st-josephs/contacts", headers=_headers("delivery_driver")).status_code == 403
    assert client.get("/api/st-josephs/deliveries", headers=_headers("delivery_driver")).status_code == 200

    # Treasurer can read/write expenses and reports, but cannot write households
    assert client.get("/api/st-josephs/expenses", headers=_headers("treasurer")).status_code == 200
    assert client.post(
        "/api/st-josephs/households",
        json={"primary_contact": "Blocked Test", "county": "San Bernardino", "zip_code": "92315", "household_size": 2},
        headers=_headers("treasurer"),
    ).status_code == 403

    # Warehouse volunteer can view inventory lots, cannot read expenses
    assert client.get("/api/st-josephs/inventory/lots", headers=_headers("warehouse_volunteer")).status_code == 200
    assert client.get("/api/st-josephs/expenses", headers=_headers("warehouse_volunteer")).status_code == 403

    # Board / read-only can read summary reports, cannot write inventory or expenses
    assert client.get("/api/st-josephs/reports/summary", headers=_headers("board_readonly")).status_code == 200
    assert client.post(
        "/api/st-josephs/expenses",
        json={"vendor": "Test", "amount": 10.0, "category": "Food"},
        headers=_headers("board_readonly"),
    ).status_code == 403


def test_st02_st03_expiration_writeoff_and_bidirectional_trace():
    past_date = (date.today() - timedelta(days=2)).isoformat()
    soon_date = (date.today() + timedelta(days=5)).isoformat()

    r_exp = client.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Smith Market Big Bear",
            "item_name": "Fresh Milk Gallon",
            "quantity": 6,
            "use_by_date": past_date,
            "inspection_status": "accepted",
        },
        headers=_headers("warehouse_volunteer"),
    )
    assert r_exp.status_code == 200
    exp_lot_id = r_exp.json()["id"]

    # Expired lot cannot be allocated
    r_alloc = client.post(
        "/api/st-josephs/inventory/allocate",
        json={"lot_id": exp_lot_id, "quantity": 1, "destination": "Bag Station"},
        headers=_headers("warehouse_volunteer"),
    )
    assert r_alloc.status_code == 409

    # Write off expired lot with reason
    r_wo = client.post(
        f"/api/st-josephs/inventory/lots/{exp_lot_id}/write-off",
        json={"reason": "Expired past use-by date"},
        headers=_headers("warehouse_volunteer"),
    )
    assert r_wo.status_code == 200
    assert r_wo.json()["status"] == "written_off"

    # Receive soon-expiring lot and trace by donor
    r_soon = client.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Smith Market Big Bear",
            "item_name": "Whole Grain Bread",
            "quantity": 12,
            "use_by_date": soon_date,
            "inspection_status": "accepted",
        },
        headers=_headers("warehouse_volunteer"),
    )
    assert r_soon.status_code == 200
    r_trace = client.get("/api/st-josephs/inventory/trace?donor=Smith%20Market", headers=_headers("director_admin"))
    assert r_trace.status_code == 200
    assert len(r_trace.json()["traces"]) >= 2


def test_st04_st09_st10_bags_holidays_and_receipt_confirmation():
    r_batch = client.post(
        "/api/st-josephs/package-batches",
        json={"package_type": "Standard Household Bag", "prepared_qty": 15},
        headers=_headers("warehouse_volunteer"),
    )
    assert r_batch.status_code == 200
    r_list_batches = client.get("/api/st-josephs/package-batches", headers=_headers("director_admin"))
    assert r_list_batches.status_code == 200
    assert r_list_batches.json()["reconcile"]["built"] >= 15

    r_hol = client.post(
        "/api/st-josephs/holidays",
        json={
            "template_type": "easter",
            "name": "Easter 2027 Pantry Drive",
            "event_date": "2027-03-28",
            "package_type": "Easter Family Box",
            "planned_packages": 60,
        },
        headers=_headers("director_admin"),
    )
    assert r_hol.status_code == 200
    r_list_hol = client.get("/api/st-josephs/holidays", headers=_headers("director_admin"))
    assert r_list_hol.status_code == 200
    assert any(ev["name"] == "Easter 2027 Pantry Drive" for ev in r_list_hol.json()["events"])

    # Create expense with pending receipt, verify /home counts it, then confirm
    r_exp = client.post(
        "/api/st-josephs/expenses",
        json={
            "vendor": "Stater Bros Big Bear",
            "amount": 88.50,
            "category": "Food Purchase",
            "purpose": "Produce restock",
            "review_status": "pending_receipt",
        },
        headers=_headers("treasurer"),
    )
    assert r_exp.status_code == 200
    exp_id = r_exp.json()["id"]

    r_home = client.get("/api/st-josephs/home", headers=_headers("director_admin"))
    assert r_home.status_code == 200
    assert r_home.json()["priorities"]["receipts_to_confirm"] >= 1

    r_conf = client.patch(f"/api/st-josephs/expenses/{exp_id}/confirm-receipt", headers=_headers("treasurer"))
    assert r_conf.status_code == 200
    assert r_conf.json()["review_status"] == "confirmed"


def test_bento_home_and_elderly_friendly_subpage_ui():
    css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    # Keeps current version's Plus Jakarta Sans font
    assert '"Plus Jakarta Sans"' in css

    # Bento Home layout & Elderly Large Text styles present
    for css_marker in (
        ".bento-home",
        ".bento-grid",
        ".bento-tile--hero",
        ".bento-attention",
        ".subpage-back-bar",
        "body.elderly-large-text",
    ):
        assert css_marker in css, f"Missing CSS marker: {css_marker}"

    # Bento Home tiles + elderly subpage flows present in app.js
    for js_marker in (
        "tile-new-visit",
        "Check in a family or a neighbor\\'s helper",
        "tile-receive-donation",
        "tile-distribution",
        "tile-inventory",
        "tile-volunteers",
        "tile-reports",
        "tile-contacts",
        "tile-settings",
        "Needs your attention",
        "Look &rsaquo;",
        "openNewVisitModal",
        "Returning neighbor?",
        "subpageBackBar",
        "Back to Home",
        'if(view==="contacts")',
    ):
        assert js_marker in js, f"Missing JS marker: {js_marker}"
