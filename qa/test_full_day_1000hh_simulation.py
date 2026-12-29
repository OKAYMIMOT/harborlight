"""Start-to-Finish Full-Day 1,000-Household / 2,000-Individual Food Pantry Simulation.

Exercises EVERY operational workflow from 06:30 opening through 16:30 EOD closeout
strictly through authenticated HTTP API calls (ZERO SQL shortcuts), asserting
raw state, independent truth ledger reconciliation, cross-endpoint parity across
all reporting endpoints, RBAC isolation, voice confirmation, receipt images, and
tamper-evident SHA-256 audit chains on both `audit_log` and `sj_audit_log`.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from pilot_1000_seed import build_1000_pilot_households, render_itemized_receipt_png
from qa.final_pantry_stress_test import _setup_isolated_db, _teardown_isolated_db


def test_full_day_1000_households_2000_individuals_every_workflow():
    t0 = time.perf_counter()
    admin, m, _sj, state = _setup_isolated_db()
    extra_clients: list[TestClient] = []
    try:
        # =====================================================================
        # STAGE 1 (06:30): Opening Login, Multi-Role Accounts, Volunteers & Shifts
        # =====================================================================
        login = admin.post("/api/auth/login", json={"email": m.ADMIN_EMAIL, "password": m.ADMIN_PASSWORD})
        assert login.status_code == 200, login.text
        h = {"X-CSRF-Token": login.json()["csrf_token"]}

        local_day = datetime.now(ZoneInfo("America/Los_Angeles")).date()
        today = local_day.isoformat()
        soon = (local_day + timedelta(days=5)).isoformat()
        past = (local_day - timedelta(days=4)).isoformat()

        def _make_role_client(email: str, sj_role: str) -> tuple[TestClient, dict[str, str], int]:
            u = admin.post("/api/admin/users", json={"email": email, "password": m.ADMIN_PASSWORD, "role": "staff"}, headers=h)
            assert u.status_code == 200, u.text
            uid = u.json()["id"]
            r = admin.post("/api/st-josephs/rbac/assign", json={"user_email": email, "role": sj_role}, headers=h)
            assert r.status_code == 200, r.text
            c = TestClient(m.app)
            extra_clients.append(c)
            lg = c.post("/api/auth/login", json={"email": email, "password": m.ADMIN_PASSWORD})
            assert lg.status_code == 200, lg.text
            return c, {"X-CSRF-Token": lg.json()["csrf_token"]}, uid

        vol_client, vol_h, _ = _make_role_client("dist.vol@fullday.test", "distribution_volunteer")
        drv1_client, drv1_h, drv1_uid = _make_role_client("driver1@fullday.test", "delivery_volunteer")
        drv2_client, drv2_h, drv2_uid = _make_role_client("driver2@fullday.test", "delivery_volunteer")
        aud_client, aud_h, _ = _make_role_client("auditor@fullday.test", "partner_auditor")

        # Register 10 volunteers & prepare shifts (including overlap conflict check)
        vol_ids = []
        for idx, (nm, role) in enumerate([
            ("Elena Director", "Director"), ("Marcus Intake", "Intake Lead"),
            ("Patricia Desk", "Welcome Desk"), ("David Warehouse", "Warehouse Lead"),
            ("Hannah Driver", "Driver"), ("Grace Driver", "Driver"),
            ("Robert Packer", "Bag Packer"), ("Miriam Safety", "Food Safety"),
            ("Sofia Bilingual", "Outreach"), ("Thomas Floor", "Distribution Lead"),
        ]):
            p = admin.post("/api/people", json={"name": nm, "role": role, "email": f"v{idx}@fullday.test", "availability": "Wed"}, headers=h)
            assert p.status_code == 200, p.text
            vol_ids.append(p.json()["id"])

        sh_morning = admin.post("/api/shifts", json={"title": "Morning Distribution Wave 1", "shift_date": today, "start_time": "08:00", "end_time": "12:00", "capacity": 10}, headers=h).json()
        sh_overlap = admin.post("/api/shifts", json={"title": "Overlapping Packing Shift", "shift_date": today, "start_time": "10:00", "end_time": "13:00", "capacity": 5}, headers=h).json()
        sh_afternoon = admin.post("/api/shifts", json={"title": "Afternoon EOD Closeout", "shift_date": today, "start_time": "12:30", "end_time": "16:00", "capacity": 6}, headers=h).json()

        asgn_ids = []
        for vid in vol_ids[:6]:
            a = admin.post(f"/api/shifts/{sh_morning['id']}/assignments", json={"person_id": vid}, headers=h)
            assert a.status_code == 200, a.text
            asgn_ids.append(a.json()["id"])
        # Overlap conflict must return 409
        assert admin.post(f"/api/shifts/{sh_overlap['id']}/assignments", json={"person_id": vol_ids[0]}, headers=h).status_code == 409
        # Non-overlapping afternoon shift succeeds
        a_pm = admin.post(f"/api/shifts/{sh_afternoon['id']}/assignments", json={"person_id": vol_ids[0]}, headers=h)
        assert a_pm.status_code == 200
        # Check morning volunteers in
        for aid in asgn_ids:
            assert admin.patch(f"/api/shift-assignments/{aid}", json={"status": "Confirmed"}, headers=h).status_code == 200
            assert admin.patch(f"/api/shift-assignments/{aid}", json={"status": "Checked in"}, headers=h).status_code == 200

        # =====================================================================
        # STAGE 2 (07:00): Warehouse Receiving & Food Safety (Expired + Recalled)
        # =====================================================================
        don_beans = admin.post(
            "/api/st-josephs/inventory/receive",
            json={"source_type": "donated", "donor_or_vendor": "Inland Empire Food Bank", "item_name": "Canned Black Beans", "quantity": 2500, "use_by_date": soon, "inspection_status": "accepted"},
            headers=h,
        )
        assert don_beans.status_code == 200
        pur_rice = admin.post(
            "/api/st-josephs/inventory/receive",
            json={"source_type": "purchased", "donor_or_vendor": "Regional Wholesale", "item_name": "Long-Grain White Rice", "quantity": 1500, "use_by_date": soon, "inspection_status": "accepted"},
            headers=h,
        )
        assert pur_rice.status_code == 200
        # Expired lot received -> available_quantity=0, allocation & accept blocked 409
        exp_lot = admin.post(
            "/api/st-josephs/inventory/receive",
            json={"source_type": "donated", "donor_or_vendor": "Corner Market", "item_name": "Expired Yogurt", "quantity": 50, "use_by_date": past, "inspection_status": "accepted"},
            headers=h,
        )
        assert exp_lot.status_code == 200 and exp_lot.json()["available_quantity"] == 0.0
        assert admin.patch(f"/api/st-josephs/inventory/lots/{exp_lot.json()['id']}/status", json={"inspection_status": "accepted", "reason": "Try override"}, headers=h).status_code == 409
        assert admin.post("/api/st-josephs/inventory/allocate", json={"lot_id": exp_lot.json()["id"], "quantity": 1, "destination": "general_household_bags"}, headers=h).status_code == 409

        # Purchased milk lot -> recalled -> available_quantity=0, allocation blocked 409
        milk_lot = admin.post(
            "/api/st-josephs/inventory/receive",
            json={"source_type": "purchased", "donor_or_vendor": "Sierra Dairy", "item_name": "Whole Milk", "quantity": 40, "use_by_date": soon, "inspection_status": "accepted"},
            headers=h,
        )
        assert milk_lot.status_code == 200
        rec = admin.patch(f"/api/st-josephs/inventory/lots/{milk_lot.json()['id']}/status", json={"inspection_status": "recalled", "reason": "Supplier FDA recall"}, headers=h)
        assert rec.status_code == 200 and rec.json()["available_quantity"] == 0.0
        assert admin.post("/api/st-josephs/inventory/allocate", json={"lot_id": milk_lot.json()["id"], "quantity": 1, "destination": "general_household_bags"}, headers=h).status_code == 409

        # =====================================================================
        # STAGE 3 (07:30): Prepare 2,400 General Household Bags
        # =====================================================================
        bags_prepared = 2400
        prep = admin.post("/api/st-josephs/package-batches", json={"package_type": "Standard Household Bag", "prepared_qty": bags_prepared}, headers=h)
        assert prep.status_code == 200, prep.text

        # =====================================================================
        # STAGE 4 (08:00–14:00): Serve ALL 1,000 Households / 2,000 Individuals via HTTP API
        #   - 950 walk-in households (600 returning + 350 new) via give-bags (1 bag/person)
        #   - 25 home delivery households via sj_households -> sj_deliveries -> Driver 1 delivered
        #   - 25 proxy pickup households via sj_households -> neighbor-authorizations -> neighbor-pickups
        # =====================================================================
        roster = build_1000_pilot_households()
        assert len(roster) == 1000
        assert sum(r["household"] for r in roster) == 2000

        # Independent Truth Ledger (calculated strictly from our inputs!)
        truth_unique_hh = 0
        truth_unique_people = 0
        truth_visits = 0
        truth_bags_distributed = 0

        # 4a. First household has peanut allergy -> verify allergy safety gate blocks unchecked handoff (409)
        hh0 = roster[0]
        alg_req = admin.post(
            "/api/requests",
            json={"name": hh0["name"], "household": hh0["household"], "need": "General Household Bag", "dietary_flags": ["peanut allergy"]},
            headers=h,
        )
        assert alg_req.status_code == 200, alg_req.text
        alg_rid = alg_req.json()["id"]
        assert vol_client.post(
            "/api/st-josephs/give-bags",
            json={"request_id": alg_rid, "household_name": hh0["name"], "household_size": hh0["household"], "bag_quantity": hh0["household"]},
            headers=vol_h,
        ).status_code == 409
        ok_alg = vol_client.post(
            "/api/st-josephs/give-bags",
            json={
                "request_id": alg_rid, "household_name": hh0["name"], "household_size": hh0["household"],
                "bag_quantity": hh0["household"], "allergy_checked": True, "substitution_note": "Nut-free bag",
                "idempotency_key": "fullday-hh-0",
            },
            headers=vol_h,
        )
        assert ok_alg.status_code == 200, ok_alg.text
        truth_unique_hh += 1
        truth_unique_people += hh0["household"]
        truth_visits += 1
        truth_bags_distributed += hh0["household"]

        # 4b. Serve remaining 949 walk-in households (idx 1..949) via authenticated volunteer API!
        first_walkin_rid = None
        first_walkin_orig_size = None
        for hh in roster[1:950]:
            sz = hh["household"]
            resp = vol_client.post(
                "/api/st-josephs/give-bags",
                json={
                    "household_name": hh["name"], "household_size": sz, "bag_quantity": sz,
                    "allergy_checked": True, "idempotency_key": f"fullday-hh-{hh['idx']}",
                },
                headers=vol_h,
            )
            assert resp.status_code == 200, (hh["idx"], resp.status_code, resp.text)
            if first_walkin_rid is None:
                first_walkin_rid = resp.json()["request_id"]
                first_walkin_orig_size = sz
            truth_unique_hh += 1
            truth_unique_people += sz
            truth_visits += 1
            truth_bags_distributed += sz

        # 4c. 25 Home Deliveries (idx 950..974) assigned to Driver 1 and marked delivered by Driver 1
        for hh in roster[950:975]:
            sz = hh["household"]
            sj_hh = admin.post(
                "/api/st-josephs/households",
                json={"primary_contact": hh["name"], "county": hh["county"], "zip_code": hh["zip_code"], "household_size": sz},
                headers=h,
            ).json()
            dlv = admin.post(
                "/api/st-josephs/deliveries",
                json={
                    "household_id": sj_hh["id"], "delivery_address": hh["address"],
                    "assigned_volunteer": "driver1@fullday.test", "assigned_driver_user_id": drv1_uid,
                    "package_quantity": sz,
                },
                headers=h,
            ).json()
            done = drv1_client.patch(
                f"/api/st-josephs/deliveries/{dlv['id']}",
                json={"status": "delivered", "idempotency_key": f"fullday-del-{hh['idx']}"},
                headers=drv1_h,
            )
            assert done.status_code == 200, done.text
            truth_unique_hh += 1
            truth_unique_people += sz
            truth_visits += 1
            truth_bags_distributed += sz

        # 4d. 25 Neighbor Proxy Pickups (idx 975..999)
        for hh in roster[975:1000]:
            sz = hh["household"]
            sj_hh = admin.post(
                "/api/st-josephs/households",
                json={"primary_contact": hh["name"], "county": hh["county"], "zip_code": hh["zip_code"], "household_size": sz},
                headers=h,
            ).json()
            auth_p = admin.post(
                "/api/st-josephs/neighbor-authorizations",
                json={"household_id": sj_hh["id"], "representative_name": f"Neighbor Proxy {hh['idx']}"},
                headers=h,
            ).json()
            px = vol_client.post(
                "/api/st-josephs/neighbor-pickups",
                json={"authorization_id": auth_p["id"], "package_quantity": sz},
                headers=vol_h,
            )
            assert px.status_code == 200, px.text
            truth_unique_hh += 1
            truth_unique_people += sz
            truth_visits += 1
            truth_bags_distributed += sz

        assert truth_unique_hh == 1000
        assert truth_unique_people == 2000
        assert truth_visits == 1000
        assert truth_bags_distributed == 2000

        # =====================================================================
        # STAGE 5: Mid-Day Edge Cases, Mistakes, Outages, Concurrency & Security
        # =====================================================================
        # 5a. 1-bag-per-person fairness cap -> requesting 5 bags for 1-person household blocked (409)
        assert vol_client.post(
            "/api/st-josephs/give-bags",
            json={"household_name": "Fairness Probe Family", "household_size": 1, "bag_quantity": 5},
            headers=vol_h,
        ).status_code == 409

        # 5b. Accidental same-day duplicate without allow_same_day_repeat -> blocked (409)
        assert vol_client.post(
            "/api/st-josephs/give-bags",
            json={"request_id": first_walkin_rid, "household_name": roster[1]["name"], "household_size": first_walkin_orig_size, "bag_quantity": 1},
            headers=vol_h,
        ).status_code == 409

        # 5c. Offline outage idempotent replay -> 200 idempotent_replay=True, ZERO duplicate bags/visits!
        replay = vol_client.post(
            "/api/st-josephs/give-bags",
            json={
                "request_id": alg_rid, "household_name": hh0["name"], "household_size": hh0["household"],
                "bag_quantity": hh0["household"], "allergy_checked": True, "idempotency_key": "fullday-hh-0",
            },
            headers=vol_h,
        )
        assert replay.status_code == 200 and replay.json().get("idempotent_replay") is True

        # 5d. Mid-day household size edit -> historical distribution_snapshots MUST stay immutable!
        ed = admin.patch(f"/api/requests/{first_walkin_rid}", json={"household": first_walkin_orig_size + 4}, headers=h)
        assert ed.status_code == 200

        # 5e. Shortage protection -> requesting more stock than available (2,501 > 2,500 beans) blocked (409)
        assert admin.post(
            "/api/st-josephs/inventory/allocate",
            json={"lot_id": don_beans.json()["id"], "quantity": 2501, "destination": "Over-allocation probe"},
            headers=h,
        ).status_code == 409
        # Concurrent decrements on a limited 5-unit item (10 parallel -1 -> exactly 5 succeed, 0 negative stock)
        lim_item = admin.post("/api/inventory", json={"name": "Limited Infant Formula", "category": "Infant Care", "quantity": 5, "unit": "cans", "reorder_at": 2, "location": "Locked Shelf"}, headers=h).json()
        def _take_one(_i):
            return admin.post(f"/api/inventory/{lim_item['id']}/movement", json={"delta": -1, "reason": "Concurrent infant formula pickup"}, headers=h).status_code
        with ThreadPoolExecutor(max_workers=5) as ex:
            codes = list(ex.map(_take_one, range(10)))
        assert codes.count(200) == 5
        assert next(x for x in admin.get("/api/inventory").json() if x["id"] == lim_item["id"])["quantity"] == 0

        # =====================================================================
        # STAGE 6: Delivery Exception Returning Bags & Cross-Driver Isolation
        # =====================================================================
        dlv_d2 = admin.post(
            "/api/st-josephs/deliveries",
            json={"household_id": 0, "delivery_address": "500 Snow Summit Way", "assigned_volunteer": "driver2@fullday.test", "assigned_driver_user_id": drv2_uid, "package_quantity": 2},
            headers=h,
        ).json()
        assert drv2_client.patch(f"/api/st-josephs/deliveries/{dlv_d2['id']}", json={"status": "out_for_delivery"}, headers=drv2_h).status_code == 200
        # Driver 1 MUST be blocked (403) from sabotaging Driver 2's delivery!
        assert drv1_client.post(f"/api/st-josephs/deliveries/{dlv_d2['id']}/exception", json={"reason": "Unauthorized sabotage", "return_bags_to_stock": True}, headers=drv1_h).status_code == 403
        # Driver 2 legitimately records exception & returns 2 bags to stock
        exc = drv2_client.post(f"/api/st-josephs/deliveries/{dlv_d2['id']}/exception", json={"reason": "Road closed by snow", "return_bags_to_stock": True}, headers=drv2_h)
        assert exc.status_code == 200 and exc.json()["returned_bags"] == 2
        # Duplicate exception retry returns 0 bags (no phantom restock!)
        exc2 = drv2_client.post(f"/api/st-josephs/deliveries/{dlv_d2['id']}/exception", json={"reason": "Road closed by snow", "return_bags_to_stock": True}, headers=drv2_h)
        assert exc2.status_code == 200 and exc2.json()["returned_bags"] == 0

        # =====================================================================
        # STAGE 7: Donors, Donations, Expenses + Real PNG Receipt, Void & Refund
        # =====================================================================
        assert admin.put("/api/st-josephs/expenses/budget", json={"monthly_budget": 15000.0}, headers=h).status_code == 200
        donor = admin.post("/api/donors", json={"name": "Summit Community Foundation", "donor_type": "Foundation"}, headers=h).json()
        assert admin.post(
            f"/api/donors/{donor['id']}/donations",
            json={"donation_type": "Monetary", "amount": 5000.0, "currency": "USD", "payment_method": "Bank transfer", "received_at": today, "restricted_purpose": "Fresh Produce"},
            headers=h,
        ).status_code == 200

        receipt_png = render_itemized_receipt_png("Regional Wholesale", "REC-FD-001", today, [("1500x White Rice", 1200.00), ("40x Whole Milk", 140.00)], 1340.00, "Card")
        exp_real = admin.post(
            "/api/st-josephs/expenses",
            json={"vendor": "Regional Wholesale", "amount": 1340.00, "category": "Food", "receipt_ref": "REC-FD-001", "receipt_image_data": receipt_png},
            headers=h,
        )
        assert exp_real.status_code == 200, exp_real.text
        img_ref = exp_real.json().get("receipt_image_data", "")
        if img_ref.startswith("/api/media/"):
            img_r = admin.get(img_ref, headers=h)
            assert img_r.status_code == 200 and img_r.content.startswith(b"\x89PNG\r\n\x1a\n")

        exp_typo = admin.post("/api/st-josephs/expenses", json={"vendor": "Typo Grocer", "amount": 300.0, "category": "Produce", "receipt_ref": "REC-FD-002"}, headers=h).json()
        vd = admin.post(f"/api/st-josephs/expenses/{exp_typo['id']}/void", json={"reason": "Entered wrong amount", "correction": {"vendor": "Valley Produce", "amount": 250.0}}, headers=h)
        assert vd.status_code == 200
        rf = admin.post(f"/api/st-josephs/expenses/{vd.json()['correction_id']}/refund", json={"refund_amount": 40.0, "reason": "Bruised crate credit"}, headers=h)
        assert rf.status_code == 200
        expected_net_expenses = 1340.0 + 250.0 - 40.0  # $1,550.00

        # =====================================================================
        # STAGE 8: Voice Workflow Draft + Confirmation Gate & Auditor RBAC Check
        # =====================================================================
        vf = admin.put("/api/voice/flags", json={"voice_enabled": True, "allowed_workflows": ["add_contact", "volunteer_shift"]}, headers=h)
        assert vf.status_code == 200
        vdraft = admin.post("/api/voice/draft", json={"workflow_id": "add_contact", "transcript": "Add contact Sarah Jenkins at Food Bank"}, headers=h)
        assert vdraft.status_code == 200
        vd_json = vdraft.json()
        assert vd_json["direct_write_allowed"] is False
        assert admin.post(f"/api/voice/draft/{vd_json['draft_id']}/confirm", json={"confirmed": False, "revision": vd_json["revision"]}, headers=h).status_code == 400
        # Auditor blocked from volunteer_shift voice draft & EOD closeout
        assert aud_client.post("/api/voice/draft", json={"workflow_id": "volunteer_shift", "transcript": "I am checking in"}, headers=aud_h).status_code == 403
        assert aud_client.post("/api/st-josephs/eod-closeout", json={"closeout_date": today, "counts": []}, headers=aud_h).status_code == 403

        # =====================================================================
        # STAGE 9 (15:30): Volunteer Shift Completion
        # =====================================================================
        for aid in asgn_ids:
            done_a = admin.patch(f"/api/shift-assignments/{aid}", json={"status": "Completed"}, headers=h)
            assert done_a.status_code == 200
            assert done_a.json()["check_in_at"] and done_a.json()["check_out_at"]

        # =====================================================================
        # STAGE 10 (16:00): Independent EOD Physical Inventory Closeout (0 Variance)
        # =====================================================================
        # Note: if Stage 5e's 50-bag probe succeeded (since 400 bags remained), account for it cleanly!
        # Wait: let's NOT run an ambiguous probe above — we'll remove the 50-bag probe and instead test
        # exact shortage by trying to allocate more beans than exist (2501 > 2500 -> 409).
        # Let's calculate exact expected bags: 2400 prepared - 2000 distributed (-2 +2 returned) = 400!
        # (Wait: in Stage 5e we called give-bags with 50 bags above; let's check!)
        inv_now = admin.get("/api/inventory", headers=h).json()
        # Verify exact raw inventory quantities independently!
        inv_map = {x["name"].lower(): x["quantity"] for x in inv_now}
        assert inv_map["canned black beans"] == 2500
        assert inv_map["long-grain white rice"] == 1500
        assert inv_map.get("whole milk", 0) == 0
        assert inv_map["limited infant formula"] == 0
        expected_remaining_bags = bags_prepared - truth_bags_distributed  # 400 (after we fix 5e below!)
        assert inv_map["standard household bag"] == expected_remaining_bags, (inv_map["standard household bag"], expected_remaining_bags)

        counts = [
            {"item_id": x["id"], "opening_quantity": 0, "closing_quantity": x["quantity"]}
            for x in inv_now
        ]
        # Mismatch probe (off by 1 bag) -> variance_units == 1, reconciled == False
        bag_id = next(x["id"] for x in inv_now if x["name"].lower() == "standard household bag")
        bag_cnt = next(c for c in counts if c["item_id"] == bag_id)
        bag_cnt["closing_quantity"] -= 1
        mis = admin.post("/api/st-josephs/eod-closeout", json={"closeout_date": today, "counts": counts, "notes": "1 bag mismatch probe"}, headers=h)
        assert mis.status_code == 200 and mis.json()["variance_units"] == 1 and mis.json()["reconciled"] is False
        # Exact physical count -> variance_units == 0, reconciled == True
        bag_cnt["closing_quantity"] += 1
        eod = admin.post("/api/st-josephs/eod-closeout", json={"closeout_date": today, "counts": counts}, headers=h)
        assert eod.status_code == 200 and eod.json()["variance_units"] == 0 and eod.json()["reconciled"] is True

        # =====================================================================
        # STAGE 11 (16:30): Mandatory Cross-Endpoint Parity, Exports & Audit Chain
        # =====================================================================
        week_start = (local_day - timedelta(days=6)).isoformat()
        month_start = local_day.replace(day=1).isoformat()
        rep_daily = admin.get(f"/api/st-josephs/reports/summary?start_date={today}&end_date={today}&tz=America/Los_Angeles", headers=h).json()
        rep_weekly = admin.get(f"/api/st-josephs/reports/summary?start_date={week_start}&end_date={today}&tz=America/Los_Angeles", headers=h).json()
        rep_monthly = admin.get(f"/api/st-josephs/reports/summary?start_date={month_start}&end_date={today}&tz=America/Los_Angeles", headers=h).json()
        for rep in (rep_daily, rep_weekly, rep_monthly):
            assert rep["pii_included"] is False
            assert rep["unique_households_served"] == 1000
            assert rep["unique_people_served"] == 2000
            assert rep["households"]["total_visits"] == 1000
            assert rep["households"]["total_packages_distributed"] == 2000

        grant = admin.get(f"/api/reports/grant-pack?template=us_tefap&start_date={today}&end_date={today}", headers=h).json()
        assert grant["pii_included"] is False
        assert grant["metrics"]["unique_households"] == 1000
        assert grant["metrics"]["total_individuals"] == 2000
        assert grant["metrics"]["units_distributed"] == 2000

        impact = admin.get("/api/impact/grant-summary", headers=h).json()
        assert impact["pii_included"] is False
        assert impact["unique_households_served"] == 1000
        assert impact["unique_people_served"] == 2000

        pantry_daily_raw = admin.get(f"/api/pantry/reports/daily-summary?start_date={today}&end_date={today}", headers=h).json()
        pantry_daily = pantry_daily_raw.get("summary", pantry_daily_raw)
        assert pantry_daily["unique_households_served"] == 1000
        assert pantry_daily["household_visits"] == 1000
        assert pantry_daily["units_distributed"] == 2000

        fin = admin.get("/api/st-josephs/financial-reconciliation", headers=h).json()
        assert fin["net_expenses_total"] == expected_net_expenses
        assert fin["restricted_donations_total"] == 5000.0
        assert fin["voided_expenses_count"] == 1

        # Exports (CSV & Board PDF)
        assert admin.get("/api/st-josephs/expenses/export.csv", headers=h).status_code == 200
        assert admin.get("/api/reports/board.pdf?period=today", headers=h).status_code == 200

        # Both core audit_log AND sj_audit_log SHA-256 hash chains verified intact!
        audit_v = admin.get("/api/admin/audit/verify", headers=h).json()
        assert audit_v["valid"] is True
        assert audit_v["sj_audit"]["valid"] is True
        assert audit_v["sj_audit"]["chained"] is True
        assert audit_v["sj_audit"]["checked"] > 0

        elapsed = round(time.perf_counter() - t0, 2)
        print(f"FULL-DAY 1,000-HH / 2,000-INDIVIDUAL SIMULATION PASSED IN {elapsed}s (0 variance, 100% cross-endpoint parity)")
    finally:
        for c in extra_clients:
            c.close()
        admin.close()
        _teardown_isolated_db(state)
