"""Comprehensive verification tests for Harborlight Smart Workflows (SM-00 through SM-14)."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

import main
from smart_workflows import ensure_smart_workflow_tables


def _client() -> TestClient:
    main.AUTH_DISABLED = True
    ensure_smart_workflow_tables()
    return TestClient(main.app)


def test_sm00_audit_and_telemetry():
    c = _client()
    r = c.get("/api/assist/audit", headers={"X-StJosephs-Role": "director"})
    assert r.status_code == 200
    body = r.json()
    assert len(body["existing_modules"]) >= 5
    assert "returning_checkin" in body["tap_budgets"]
    assert body["tap_budgets"]["returning_checkin"]["target_taps"] == 3

    t = c.post(
        "/api/assist/telemetry",
        json={"flow_name": "returning_checkin", "taps": 3, "duration_ms": 22000, "completed": True, "practiced": False},
        headers={"X-StJosephs-Role": "intake_staff"},
    )
    assert t.status_code == 200
    assert t.json()["within_tap_budget"] is True


def test_sm01_undo_flow():
    c = _client()
    hh = c.post(
        "/api/st-josephs/households",
        json={"primary_contact": "Undo Test Neighbor", "county": "San Bernardino", "zip_code": "92315", "household_size": 3},
        headers={"X-StJosephs-Role": "director"},
    )
    assert hh.status_code == 200
    hh_id = hh.json()["id"]

    reg = c.post(
        "/api/assist/undo/register",
        json={"target_table": "sj_households", "target_id": str(hh_id), "undo_action": "delete"},
        headers={"X-StJosephs-Role": "director"},
    )
    assert reg.status_code == 200
    tok = reg.json()["undo_token"]

    undone = c.post(f"/api/assist/undo/{tok}", json={}, headers={"X-StJosephs-Role": "director"})
    assert undone.status_code == 200
    assert undone.json()["undone"] is True


def test_sm02_assist_engine_shadow_kill_switch_and_role_visibility():
    c = _client()
    # SM-14 must be disabled by default
    rules_res = c.get("/api/assist/rules", headers={"X-StJosephs-Role": "director"})
    assert rules_res.status_code == 200
    rules_by_id = {r["rule_id"]: r for r in rules_res.json()["rules"]}
    assert rules_by_id["generated_drafts_optional"]["enabled"] is False

    # Non-director cannot toggle rules
    denied = c.patch(
        "/api/assist/rules/report_monthly_guide",
        json={"shadow_mode": True},
        headers={"X-StJosephs-Role": "intake_staff"},
    )
    assert denied.status_code == 403

    # Put report_monthly_guide into shadow mode -> hidden from suggestions
    sh = c.patch(
        "/api/assist/rules/report_monthly_guide",
        json={"shadow_mode": True},
        headers={"X-StJosephs-Role": "director"},
    )
    assert sh.status_code == 200
    sug_shadow = c.get("/assist/suggestions?task=report", headers={"X-StJosephs-Role": "director"})
    assert sug_shadow.status_code == 200
    assert not any(s["rule_id"] == "report_monthly_guide" for s in sug_shadow.json()["suggestions"])

    # Turn shadow mode off -> visible again and can be accepted
    c.patch("/api/assist/rules/report_monthly_guide", json={"shadow_mode": False, "enabled": True}, headers={"X-StJosephs-Role": "director"})
    sug_live = c.get("/api/assist/suggestions?task=report", headers={"X-StJosephs-Role": "director"})
    assert sug_live.status_code == 200
    live_items = [s for s in sug_live.json()["suggestions"] if s["rule_id"] == "report_monthly_guide"]
    assert len(live_items) == 1
    assert live_items[0]["reason"]

    acc = c.post(
        f"/api/assist/suggestions/{live_items[0]['id']}/accept",
        json={"taps": 3, "duration_ms": 15000},
        headers={"X-StJosephs-Role": "director"},
    )
    assert acc.status_code == 200
    assert acc.json()["status"] == "accepted"

    # Role visibility: delivery_volunteer cannot see report_monthly_guide suggestion
    sug_driver = c.get("/api/assist/suggestions?task=report", headers={"X-StJosephs-Role": "delivery_volunteer"})
    assert sug_driver.status_code == 200
    assert len(sug_driver.json()["suggestions"]) == 0

    # Home attention feed strictly limited to <= 3 items
    feed = c.get("/api/assist/attention-feed", headers={"X-StJosephs-Role": "director"})
    assert feed.status_code == 200
    assert feed.json()["max_items"] == 3
    assert len(feed.json()["items"]) <= 3


def test_sm03_intake_guide_and_zip_lookup():
    c = _client()
    z = c.get("/api/assist/zip/92315", headers={"X-StJosephs-Role": "intake_staff"})
    assert z.status_code == 200
    assert z.json()["city"] == "Big Bear Lake"
    assert z.json()["county"] == "San Bernardino"

    # Seed household
    c.post(
        "/api/st-josephs/households",
        json={"primary_contact": "Maria Lopez", "county": "San Bernardino", "zip_code": "92315", "contact_info": "909-555-4321", "household_size": 4},
        headers={"X-StJosephs-Role": "intake_staff"},
    )

    # Typo-tolerant search triggers duplicate warning without merging
    res = c.get("/api/assist/intake/suggest?q=Maria%20Lopes", headers={"X-StJosephs-Role": "intake_staff"})
    assert res.status_code == 200
    body = res.json()
    assert body["no_neighbor_scoring"] is True
    assert any("Maria Lopez" in m["name"] for m in body["matches"])
    assert len(body["duplicate_warnings"]) >= 1

    # Last 4 digits of phone search
    res_phone = c.get("/api/assist/intake/suggest?q=4321", headers={"X-StJosephs-Role": "intake_staff"})
    assert res_phone.status_code == 200
    assert any(m.get("matched_by") == "phone_last_4" for m in res_phone.json()["matches"])


def test_sm04_sm05_sm06_donation_inventory_and_needs():
    c = _client()
    # Save barcode alias
    al = c.post(
        "/api/assist/items/alias",
        json={"barcode_or_alias": "00123456789", "item_name": "Peanut Butter", "category": "Protein", "default_shelf_life_days": 270},
        headers={"X-StJosephs-Role": "inventory_staff"},
    )
    assert al.status_code == 200

    # Donation suggest: barcode match + perishable must ask
    ds = c.get("/api/assist/donations/suggest?barcode=00123456789&category=Produce&item_name=Fresh%20Apples&quantity=100", headers={"X-StJosephs-Role": "inventory_staff"})
    assert ds.status_code == 200
    dbody = ds.json()
    assert dbody["barcode_match"]["item_name"] == "Peanut Butter"
    assert dbody["shelf_life"]["perishable_must_ask"] is True
    assert dbody["storage_suggestion"]["location"]
    assert dbody["surplus_offer"]["surplus_detected"] is True

    # Add an expiring lot and an expired lot for SM-05
    soon = (date.today() + timedelta(days=5)).isoformat()
    past = (date.today() - timedelta(days=3)).isoformat()
    c.post(
        "/api/st-josephs/inventory/receive",
        json={"source_type": "donated", "donor_or_vendor": "Smith Market", "item_name": "Canned Soup", "category": "Canned Goods", "quantity": 10, "unit": "cans", "storage_location": "Shelf A1", "best_by_date": soon},
        headers={"X-StJosephs-Role": "inventory_staff"},
    )
    c.post(
        "/api/st-josephs/inventory/receive",
        json={"source_type": "donated", "donor_or_vendor": "Smith Market", "item_name": "Old Yogurt", "category": "Dairy", "quantity": 4, "unit": "cups", "storage_location": "Walk-In Fridge", "use_by_date": past},
        headers={"X-StJosephs-Role": "inventory_staff"},
    )

    uf = c.get("/api/assist/inventory/use-first", headers={"X-StJosephs-Role": "inventory_staff"})
    assert uf.status_code == 200
    uf_body = uf.json()
    assert len(uf_body["pull_list"]) >= 1
    assert len(uf_body["expired_items"]) >= 1
    assert uf_body["rotating_count"]["shelf"]
    assert "standard bag" in uf_body["bag_readiness"]["summary"].lower()

    # SM-06 Needs forecast
    nf = c.get("/api/assist/needs/forecast", headers={"X-StJosephs-Role": "director"})
    assert nf.status_code == 200
    assert nf.json()["shopping_list"]["requires_treasurer_approval"] is True


def test_sm07_sm08_sm09_sm10_sm12_sm13_and_ui_assets():
    c = _client()
    # SM-07 Receipt guide
    rc = c.post(
        "/api/assist/receipts/suggest",
        json={"vendor_name": "Chevron Big Bear", "amount": 85.0},
        headers={"X-StJosephs-Role": "finance_staff"},
    )
    assert rc.status_code == 200
    assert "Fuel" in rc.json()["suggested_category"]

    # SM-08 Report guide
    rep = c.get("/api/assist/reports/guide", headers={"X-StJosephs-Role": "director"})
    assert rep.status_code == 200
    assert rep.json()["template_built_no_external_ai"] is True
    assert "Feeding America" in rep.json()["ready_prompt"]

    # SM-09 Contacts guide
    ct = c.get("/api/assist/contacts/suggest?item=Peanut%20Butter", headers={"X-StJosephs-Role": "director"})
    assert ct.status_code == 200
    assert "suggested_contacts" in ct.json()

    # SM-10 Bags forecast
    bg = c.get("/api/assist/bags/forecast", headers={"X-StJosephs-Role": "inventory_staff"})
    assert bg.status_code == 200
    assert bg.json()["recommended_bags"] >= 1
    assert set(bg.json()["bag_mix"].keys()) == {"small", "medium", "large"}

    # SM-12 Delivery matching
    dm = c.get("/api/assist/deliveries/match", headers={"X-StJosephs-Role": "director"})
    assert dm.status_code == 200
    assert "route_groups" in dm.json()

    # SM-13 Quality dashboard
    qd = c.get("/api/assist/quality", headers={"X-StJosephs-Role": "director"})
    assert qd.status_code == 200
    assert qd.json()["shadow_promotion_threshold_pct"] == 80.0
    assert len(qd.json()["rules"]) >= 10

    # UI & Static verification
    index_html = Path("static/index.html").read_text(encoding="utf-8")
    assert "smart_workflows_ui.js" in index_html
    assert "pilot_ui.js" not in index_html
    js = Path("static/smart_workflows_ui.js").read_text(encoding="utf-8")
    for token in ("FlowRunner", "sm-undo-bar", "openSmartAddItemFlow", "openSmartAddVolunteerFlow"):
        assert token in js
    assert "Practice Mode" not in js
    assert "Help me" not in js
    assert "Read it to me" not in js


def test_no_pilot_buttons_and_simple_edits_for_households_volunteers_users():
    c = _client()
    # 1. Verify no Load/Delete/Clear Pilot Data buttons remain in UI scripts
    app_js = Path("static/app.js").read_text(encoding="utf-8")
    pilot_js = Path("static/pilot_ui.js").read_text(encoding="utf-8")
    for forbidden in ("Load Pilot Data", "Delete Pilot Data", "Load Fresh Pilot Data", "Clear Pilot Data"):
        assert forbidden not in app_js
        assert forbidden not in pilot_js
    assert "data-edit-hh" in app_js
    assert "data-edit-vol" in app_js
    assert "data-edit-user" in app_js

    # 2. Edit household after creation
    hh = c.post(
        "/api/requests",
        json={"name": "Before Edit Family", "household": 2, "need": "Standard Household Bag", "urgency": "Standard"},
    )
    assert hh.status_code == 200
    rid = hh.json()["id"]
    upd_hh = c.patch(
        f"/api/requests/{rid}",
        json={"name": "After Edit Family", "household": 5, "phone": "909-555-0199", "notes": "Updated note"},
    )
    assert upd_hh.status_code == 200
    assert upd_hh.json()["name"] == "After Edit Family"
    assert upd_hh.json()["household"] == 5
    assert upd_hh.json()["phone"] == "909-555-0199"

    # 3. Edit volunteer after creation
    vol = c.post(
        "/api/people",
        json={"name": "Sam Helper", "role": "Intake Volunteer", "email": "sam@example.org", "phone": "909-555-1111", "availability": "Tue", "skills": "Intake"},
    )
    assert vol.status_code == 200
    pid = vol.json()["id"]
    upd_vol = c.patch(
        f"/api/people/{pid}",
        json={"name": "Sam Driver", "role": "Delivery Driver", "availability": "Tue/Thu", "status": "Active"},
    )
    assert upd_vol.status_code == 200
    assert upd_vol.json()["name"] == "Sam Driver"
    assert upd_vol.json()["role"] == "Delivery Driver"
    assert upd_vol.json()["availability"] == "Tue/Thu"

    # 4. Edit team user account after creation
    usr = c.post(
        "/api/admin/users",
        json={"email": "editme.user@stjosephs.org", "password": "TempPassword123!", "role": "staff"},
    )
    if usr.status_code == 200:
        uid = usr.json()["id"]
    else:
        users = c.get("/api/admin/users").json()
        uid = next(u["id"] for u in users if u["email"] == "editme.user@stjosephs.org")
    upd_usr = c.patch(
        f"/api/admin/users/{uid}",
        json={"email": "editme.user@stjosephs.org", "role": "admin", "active": True},
    )
    assert upd_usr.status_code == 200
    assert upd_usr.json()["role"] == "admin"


def test_rotating_4_week_bag_plans_and_stater_bros_code_paste():
    c = _client()
    # 1. Rotating 1-4 week household bag plan
    upd = c.put(
        "/api/st-josephs/rotating-bag-plans/2",
        json={
            "title": "Week 2 — Pasta & Soup Bag",
            "items": [
                {"item_name": "Canned Soup", "quantity": 2, "unit": "cans"},
                {"item_name": "Pasta", "quantity": 1, "unit": "box"},
            ],
            "notes": "Add fresh bread when available",
        },
        headers={"X-StJosephs-Role": "director"},
    )
    assert upd.status_code == 200
    assert len(upd.json()["items"]) == 2

    plans = c.get("/api/st-josephs/rotating-bag-plans", headers={"X-StJosephs-Role": "inventory_staff"})
    assert plans.status_code == 200
    body = plans.json()
    assert 1 <= body["active_week"] <= 4
    assert len(body["plans"]) == 4
    wk2 = next(p for p in body["plans"] if p["week_number"] == 2)
    assert wk2["title"] == "Week 2 — Pasta & Soup Bag"

    # 2. Copy & paste shop serial/barcode codes (e.g., Stater Bros.)
    p1 = c.post(
        "/api/assist/donations/parse-codes",
        json={"donor_name": "Stater Bros.", "raw_codes": "0016000275287, Cheerios Cereal, 6\n0041196910155 x 4"},
        headers={"X-StJosephs-Role": "inventory_staff"},
    )
    assert p1.status_code == 200
    assert p1.json()["total_lines"] == 2

    cm = c.post(
        "/api/assist/donations/commit-codes",
        json={
            "donor_name": "Stater Bros.",
            "items": [
                {"code": "0016000275287", "item_name": "Cheerios Cereal", "category": "Dry Goods", "quantity": 6, "unit": "boxes"},
                {"code": "0041196910155", "item_name": "Tomato Soup", "category": "Canned Goods", "quantity": 4, "unit": "cans"},
            ],
        },
        headers={"X-StJosephs-Role": "inventory_staff"},
    )
    assert cm.status_code == 200
    assert cm.json()["saved_items"] == 2
    assert cm.json()["remembered_codes"] == 2

    # Second paste of the same serial code is automatically matched!
    p2 = c.post(
        "/api/assist/donations/parse-codes",
        json={"donor_name": "Stater Bros.", "raw_codes": "0016000275287 x 8"},
        headers={"X-StJosephs-Role": "inventory_staff"},
    )
    assert p2.status_code == 200
    assert p2.json()["matched_count"] == 1
    assert p2.json()["items"][0]["item_name"] == "Cheerios Cereal"
    assert p2.json()["items"][0]["quantity"] == 8


def test_weekly_general_bag_confirm_subtracts_from_inventory(monkeypatch, tmp_path):
    import uuid
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    monkeypatch.setattr(main, "DB", tmp_path / "bag-plan.db")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    main.init()
    c = TestClient(main.app)
    tag = uuid.uuid4().hex[:6]
    sp_name = f"Test Spaghetti {tag}"
    rc_name = f"Test Jasmine Rice {tag}"
    # Add unique test items (20 and 30) to inventory so prior runs or starter items do not collide
    sp = c.post(
        "/api/inventory",
        json={"name": sp_name, "category": "Dry Goods", "quantity": 20, "unit": "boxes", "reorder_at": 5, "location": "Shelf B1"},
    )
    assert sp.status_code == 200
    rc = c.post(
        "/api/inventory",
        json={"name": rc_name, "category": "Dry Goods", "quantity": 30, "unit": "bags", "reorder_at": 5, "location": "Shelf B2"},
    )
    assert rc.status_code == 200

    # Set Week 1 bag: 2 Rice (base staple) + 1 Spaghetti (Week 1 rotating)
    w1 = c.put(
        "/api/st-josephs/rotating-bag-plans/1",
        json={
            "title": "Week 1 General Bag",
            "core_items": [{"item_name": rc_name, "quantity": 2, "unit": "bags"}],
            "rotating_items": [{"item_name": sp_name, "quantity": 1, "unit": "box"}],
        },
        headers={"X-StJosephs-Role": "director"},
    )
    assert w1.status_code == 200

    # Confirm 3 completed Week 1 General Bags -> subtracts 6 Rice & 3 Spaghetti
    bld = c.post(
        "/api/st-josephs/rotating-bag-plans/1/build-bags",
        json={"bag_count": 3},
        headers={"X-StJosephs-Role": "inventory_staff"},
    )
    assert bld.status_code == 200, bld.text
    body = bld.json()
    assert body["confirmed"] is True
    assert body["bag_count"] == 3
    by_name = {d["item_name"]: d for d in body["deductions"]}
    assert by_name[rc_name]["subtracted"] == 6
    assert by_name[rc_name]["remaining_in_inventory"] == 24
    assert by_name[sp_name]["subtracted"] == 3
    assert by_name[sp_name]["remaining_in_inventory"] == 17
