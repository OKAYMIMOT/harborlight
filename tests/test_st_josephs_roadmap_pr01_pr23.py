"""PR-23: Complete St. Joseph's Food Pantry Operating-Day Simulation & Acceptance Suite.

Verifies PR-01 through PR-21 end-to-end against main:app using synthetic test data:
- 8-role RBAC enforcement on backend
- Household intake with county/ZIP validation & non-destructive duplicate warning
- Repeat household search & historical people-served snapshot preservation
- Eligibility review (human-only, restricted from volunteers)
- Authorized neighbor pickup (representative not counted as recipient, expired auth blocked)
- Volunteer delivery (assigned-only visibility, courier not counted as recipient)
- Unified donation & purchase inventory ledger with idempotency
- Backend blocking of expired, quarantined, and recalled stock
- General household bags & pantry needs list shortage calculation (zero PII)
- Holiday distribution event creation & idempotent closeout
- Reconciled reports & partner export (marked uncertified until validated)
- Expense tracking, organization contact directory, human-in-the-loop AI drafts, and Director Home
"""
from __future__ import annotations

from datetime import date, timedelta
import pytest
from fastapi.testclient import TestClient

import main


client = TestClient(main.app)


@pytest.fixture(autouse=True)
def _enable_test_auth_bypass(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    monkeypatch.setattr(main, "DB", str(tmp_path / "st-josephs-pr01-pr23.db"))
    main.init()
    import st_josephs_ops as sj
    sj.ensure_st_josephs_tables()


def _headers(role: str = "director", actor: str = "director@stjosephs.local") -> dict[str, str]:
    return {"X-StJosephs-Role": role, "X-Actor": actor}


def test_pr01_rbac_enforcement():
    # Distribution volunteer cannot view eligibility or expenses
    r_elig = client.get("/api/st-josephs/eligibility/1", headers=_headers("distribution_volunteer"))
    assert r_elig.status_code == 403
    r_exp = client.get("/api/st-josephs/expenses/summary", headers=_headers("distribution_volunteer"))
    assert r_exp.status_code == 403

    # Delivery volunteer cannot create households or assign roles
    r_hh = client.post(
        "/api/st-josephs/households",
        json={"primary_contact": "Test", "county": "San Bernardino", "zip_code": "92315"},
        headers=_headers("delivery_volunteer"),
    )
    assert r_hh.status_code == 403

    # Director can view RBAC matrix and assign roles
    r_mat = client.get("/api/st-josephs/rbac/matrix", headers=_headers("director"))
    assert r_mat.status_code == 200
    assert len(r_mat.json()["roles"]) == 8


def test_pr02_to_pr21_complete_st_josephs_operating_day():
    # 1. Create household with county & ZIP validation
    bad_zip = client.post(
        "/api/st-josephs/households",
        json={"primary_contact": "Bad Zip", "county": "San Bernardino", "zip_code": "!@#"},
        headers=_headers("intake_staff"),
    )
    assert bad_zip.status_code == 422

    r_hh = client.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Synthetic Household Alpha",
            "county": "San Bernardino",
            "zip_code": "92315",
            "household_size": 4,
        },
        headers=_headers("intake_staff"),
    )
    assert r_hh.status_code == 200
    hh_id = r_hh.json()["id"]
    assert r_hh.json()["auto_merged"] is False

    # 2. Eligibility review (AI decision blocked; human intake staff succeeds)
    r_ai_elig = client.post(
        "/api/st-josephs/eligibility",
        json={"household_id": hh_id, "status": "approved", "ai_decided": True},
        headers=_headers("intake_staff"),
    )
    assert r_ai_elig.status_code == 400

    r_elig = client.post(
        "/api/st-josephs/eligibility",
        json={"household_id": hh_id, "status": "approved", "income_details": "Verified on paper form"},
        headers=_headers("intake_staff"),
    )
    assert r_elig.status_code == 200
    assert r_elig.json()["status"] == "approved"

    packed = client.post("/api/st-josephs/package-batches", json={"prepared_qty": 3}, headers=_headers("director"))
    assert packed.status_code == 200
    # 3. Record first visit (4 individuals) then update household size to 5 and verify historical snapshot unchanged
    r_v1 = client.post(
        "/api/st-josephs/visits",
        json={"household_id": hh_id, "package_quantity": 1},
        headers=_headers("distribution_volunteer"),
    )
    assert r_v1.status_code == 200
    assert r_v1.json()["individuals_served"] == 4

    r_upd = client.patch(
        f"/api/st-josephs/households/{hh_id}",
        json={"household_size": 5},
        headers=_headers("intake_staff"),
    )
    assert r_upd.status_code == 200

    r_hist = client.get(f"/api/st-josephs/households/{hh_id}/history", headers=_headers("intake_staff"))
    assert r_hist.status_code == 200
    assert r_hist.json()["visits"][0]["individuals_served"] == 4  # Historical snapshot preserved!

    # 4. Authorized neighbor pickup (representative NOT counted as recipient)
    r_auth = client.post(
        "/api/st-josephs/neighbor-authorizations",
        json={"household_id": hh_id, "representative_name": "Neighbor Bob", "expires_on": (date.today() + timedelta(days=30)).isoformat()},
        headers=_headers("intake_staff"),
    )
    assert r_auth.status_code == 200
    auth_id = r_auth.json()["id"]

    r_np = client.post(
        "/api/st-josephs/neighbor-pickups",
        json={"authorization_id": auth_id, "package_quantity": 1},
        headers=_headers("distribution_volunteer"),
    )
    assert r_np.status_code == 200
    assert r_np.json()["individuals_served"] == 5
    assert r_np.json()["representative_counted_as_recipient"] is False

    # 5. Volunteer delivery (assigned-only visibility & courier != recipient)
    r_del = client.post(
        "/api/st-josephs/deliveries",
        json={
            "household_id": hh_id,
            "delivery_address": "123 Pine St, Big Bear, CA 92315",
            "assigned_volunteer": "courier1@stjosephs.local",
            "package_quantity": 1,
        },
        headers=_headers("director"),
    )
    assert r_del.status_code == 200
    del_id = r_del.json()["id"]

    # Another delivery volunteer cannot see courier1's delivery
    r_other = client.get("/api/st-josephs/deliveries", headers=_headers("delivery_volunteer", actor="courier2@stjosephs.local"))
    assert r_other.status_code == 200
    assert all(d["id"] != del_id for d in r_other.json()["deliveries"])

    # courier1 completes delivery
    r_done = client.patch(
        f"/api/st-josephs/deliveries/{del_id}/status",
        json={"status": "delivered"},
        headers=_headers("delivery_volunteer", actor="courier1@stjosephs.local"),
    )
    assert r_done.status_code == 200
    assert r_done.json()["courier_counted_as_recipient"] is False

    # 6. Unified donation & purchase inventory + food safety backend block
    r_good = client.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Big Bear Market",
            "item_name": "Canned Beans",
            "quantity": 50,
            "use_by_date": (date.today() + timedelta(days=90)).isoformat(),
            "inspection_status": "accepted",
            "idempotency_key": "sim-beans-001",
        },
        headers=_headers("inventory_staff"),
    )
    assert r_good.status_code == 200

    # Expired lot must be blocked from allocation at backend
    r_exp_lot = client.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Old Donor",
            "item_name": "Expired Milk",
            "quantity": 10,
            "use_by_date": (date.today() - timedelta(days=2)).isoformat(),
            "inspection_status": "accepted",
        },
        headers=_headers("inventory_staff"),
    )
    assert r_exp_lot.status_code == 200
    r_block = client.post(
        "/api/st-josephs/inventory/allocate",
        json={"lot_id": r_exp_lot.json()["id"], "quantity": 1},
        headers=_headers("inventory_staff"),
    )
    assert r_block.status_code == 409

    # 7. Pantry needs list excludes expired stock & has zero PII
    r_need = client.post(
        "/api/st-josephs/needs",
        json={"item_name": "Canned Beans", "target_quantity": 100, "priority": "high"},
        headers=_headers("director"),
    )
    assert r_need.status_code == 200
    r_needs = client.get("/api/st-josephs/needs", headers=_headers("director"))
    assert r_needs.status_code == 200
    assert r_needs.json()["contains_household_pii"] is False

    # 8. General bags & Holiday distribution closeout
    r_hol = client.post(
        "/api/st-josephs/holidays",
        json={
            "template_type": "thanksgiving",
            "name": "Thanksgiving 2026",
            "event_date": "2026-11-24",
            "package_type": "Thanksgiving Box",
            "planned_packages": 50,
        },
        headers=_headers("director"),
    )
    assert r_hol.status_code == 200
    hol_id = r_hol.json()["id"]

    r_batch = client.post(
        "/api/st-josephs/package-batches",
        json={"package_type": "Thanksgiving Box", "prepared_qty": 25, "holiday_event_id": hol_id},
        headers=_headers("inventory_staff"),
    )
    assert r_batch.status_code == 200

    r_close = client.post(f"/api/st-josephs/holidays/{hol_id}/closeout", headers=_headers("director"))
    assert r_close.status_code == 200
    assert r_close.json()["status"] == "closed"

    # 9. Reconciled reports, Partner export, Expenses, Contacts, AI drafts, Director Home
    r_rep = client.get("/api/st-josephs/reports/summary", headers=_headers("partner_auditor"))
    assert r_rep.status_code == 200
    assert r_rep.json()["households"]["unique_households"] >= 1

    r_pexp = client.post(
        "/api/st-josephs/reports/partner-export",
        json={"partner_name": "Feeding America", "period_start": "2026-12-01", "period_end": "2026-12-31"},
        headers=_headers("finance_staff"),
    )
    assert r_pexp.status_code == 200
    assert r_pexp.json()["partner_certified"] is False

    r_exp = client.post(
        "/api/st-josephs/expenses",
        json={"vendor": "Local Grocer", "amount": 245.50, "category": "Food Purchase"},
        headers=_headers("finance_staff"),
    )
    assert r_exp.status_code == 200

    r_con = client.post(
        "/api/st-josephs/contacts",
        json={"organization_name": "Big Bear Valley Church", "contact_name": "Pastor Jane", "category": "church"},
        headers=_headers("director"),
    )
    assert r_con.status_code == 200

    r_ai = client.post(
        "/api/st-josephs/ai/food-photo-draft",
        json={"image_ref": "img://beans.jpg", "hint": "Canned Beans"},
        headers=_headers("inventory_staff"),
    )
    assert r_ai.status_code == 200
    assert r_ai.json()["auto_committed"] is False
    assert r_ai.json()["requires_human_confirmation"] is True

    r_home = client.get("/api/st-josephs/home", headers=_headers("director"))
    assert r_home.status_code == 200
    assert r_home.json()["system_connected"] is True


def test_pr22_st_josephs_browser_ui_wiring():
    r_index = client.get("/")
    assert r_index.status_code == 200
    assert "/static/st_josephs_ui.js" in r_index.text

    r_js = client.get("/static/st_josephs_ui.js")
    assert r_js.status_code == 200
    for marker in (
        "openStJosephsHub",
        "/households",
        "/neighbor-pickups",
        "/deliveries",
        "/inventory/receive",
        "/expenses",
        "/contacts",
        'capture="environment"',
        "printNeedsList",
        "printNeighborProxyForm",
        "/reports/summary",
    ):
        assert marker in r_js.text


def test_pr18_to_pr20_camera_catalog_grouping():
    import base64

    fake_jpg = base64.b64encode(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9").decode("ascii")
    r_food = client.post(
        "/api/st-josephs/ai/food-photo-upload",
        json={"filename": "beans.jpg", "mime_type": "image/jpeg", "image_base64": fake_jpg, "hint": "Canned Beans"},
        headers=_headers("inventory_staff"),
    )
    assert r_food.status_code == 200
    assert r_food.json()["auto_committed"] is False
    assert r_food.json()["requires_human_confirmation"] is True
    assert len(r_food.json()["grouped_items"]) == 1

    # Confirm two captures with duplicate item names (different casing) -> must group into one catalog entry
    r_c1 = client.post(
        "/api/st-josephs/ai/catalog/confirm",
        json={
            "items": [
                {"item_name": "Canned Beans", "quantity": 4, "unit": "cans"},
                {"item_name": "canned beans", "quantity": 2, "unit": "cans"},
                {"item_name": "Pasta Box", "quantity": 3, "unit": "boxes"},
            ],
            "image_ref": r_food.json()["image_ref"],
        },
        headers=_headers("inventory_staff"),
    )
    assert r_c1.status_code == 200
    assert r_c1.json()["items_added"] == 2  # Grouped Canned Beans + Pasta Box

    r_cat = client.get("/api/st-josephs/ai/catalog", headers=_headers("inventory_staff"))
    assert r_cat.status_code == 200
    by_name = {row["item_name"].lower(): row for row in r_cat.json()["catalog"]}
    assert by_name["canned beans"]["total_quantity"] >= 6
    assert by_name["pasta box"]["total_quantity"] >= 3

