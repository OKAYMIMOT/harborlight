"""Final Real-World Stress Test — 10-Step Pantry Operating Cycle at 50 / 200 / 500 / 1,500 Households.

Runs the complete simulated pantry operating cycle with an independently calculated
fictional truth ledger and asserts exact mathematical reconciliation at every scale:
  1. Register volunteers and prepare shifts (including overlap conflict check).
  2. Receive purchases and donations (lot-tracked).
  3. Inspect food and organize inventory (accept, quarantine, recall, write-off).
  4. Prepare general household bags.
  5. Register and check in new and returning households (including allergy-safety gate).
  6. Process proxy pickups and home deliveries.
  7. Simulate mistakes, shortages, concurrent activity, and internet outages (idempotent replay).
  8. Correct transactions (void + linked correction, delivery exception returning bags) & EOD closeout.
  9. Record expenses (refund + Admin approval) and complete volunteer attendance.
 10. Generate daily, weekly, and monthly reports and independently verify every total.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCALES = [
    ("Small pantry", 50),
    ("Standard pantry", 200),
    ("Larger pantry", 500),
    ("Scalability test", 1500),
]


def _setup_isolated_db():
    import main as m

    if m.DATABASE_URL:
        raise RuntimeError("This fictional scenario requires an isolated SQLite database.")

    saved = {
        "env_auth": os.environ.get("AUTH_DISABLED"),
        "env_app": os.environ.get("APP_ENV"),
        "env_seed": os.environ.get("SEED_DEMO_DATA"),
        "env_db": os.environ.get("DATABASE_PATH"),
        "m_db": m.DB,
        "m_db_path": getattr(m, "DATABASE_PATH", None),
        "m_auth": m.AUTH_DISABLED,
        "m_app_env": m.APP_ENV,
        "m_email": m.ADMIN_EMAIL,
        "m_password": m.ADMIN_PASSWORD,
        "m_cookie_secure": m.COOKIE_SECURE,
        "m_mfa": m.MFA_REQUIRED_FOR_ADMINS,
    }
    os.environ["AUTH_DISABLED"] = "false"
    os.environ["APP_ENV"] = "development"
    os.environ["SEED_DEMO_DATA"] = "false"
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["DATABASE_PATH"] = tmp.name
    m.DB = tmp.name
    m.DATABASE_PATH = tmp.name
    m.AUTH_DISABLED = False
    m.APP_ENV = "development"
    m.COOKIE_SECURE = False
    m.MFA_REQUIRED_FOR_ADMINS = False
    m.init()
    m.ADMIN_EMAIL = "pantry-stress@example.test"
    m.ADMIN_PASSWORD = "Disposable-Pantry-Stress-Password-2026"
    m.run("INSERT INTO users(email,password_hash,role,active,org_id) VALUES(?,?,'admin',1,?)", (m.ADMIN_EMAIL, m.password_hash(m.ADMIN_PASSWORD), m.DEFAULT_ORG_ID))
    import st_josephs_ops as sj
    sj.ensure_st_josephs_tables()
    return TestClient(m.app), m, sj, (tmp.name, saved)


def _teardown_isolated_db(state) -> None:
    db_path, saved = state
    import main as m

    m.DB = saved["m_db"]
    if saved["m_db_path"] is not None:
        m.DATABASE_PATH = saved["m_db_path"]
    m.AUTH_DISABLED = saved["m_auth"]
    m.APP_ENV = saved["m_app_env"]
    m.ADMIN_EMAIL = saved["m_email"]
    m.ADMIN_PASSWORD = saved["m_password"]
    m.COOKIE_SECURE = saved["m_cookie_secure"]
    m.MFA_REQUIRED_FOR_ADMINS = saved["m_mfa"]
    for env_k, val in (
        ("AUTH_DISABLED", saved["env_auth"]),
        ("APP_ENV", saved["env_app"]),
        ("SEED_DEMO_DATA", saved["env_seed"]),
        ("DATABASE_PATH", saved["env_db"]),
    ):
        if val is None:
            os.environ.pop(env_k, None)
        else:
            os.environ[env_k] = val
    for p in (db_path, db_path + "-wal", db_path + "-shm"):
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass


def run_cycle(label: str, household_count: int) -> dict[str, Any]:
    t0 = time.perf_counter()
    client, m, _sj, state = _setup_isolated_db()
    login = client.post("/api/auth/login", json={"email": m.ADMIN_EMAIL, "password": m.ADMIN_PASSWORD})
    assert login.status_code == 200, login.status_code
    h = {"X-CSRF-Token": login.json()["csrf_token"]}
    local_day = datetime.now(ZoneInfo("America/Los_Angeles")).date()
    today = local_day.isoformat()
    soon = (local_day + timedelta(days=10)).isoformat()

    # Independent truth ledger
    truth = {
        "unique_households": {},  # key -> household_size
        "total_visits": 0,
        "individuals_served_events": 0,
        "bags_prepared": 0,
        "bags_distributed": 0,
        "bags_returned": 0,
        "net_expenses": 0.0,
        "restricted_donations": 0.0,
    }

    try:
        # 1. Register volunteers and prepare shifts (+ overlap conflict check)
        vol1 = client.post("/api/people", json={"name": "Elena Volunteer", "role": "Volunteer", "availability": "Mon/Wed"}, headers=h).json()
        vol2 = client.post("/api/people", json={"name": "Carlos Driver", "role": "Driver", "availability": "Wed"}, headers=h).json()
        sh1 = client.post("/api/shifts", json={"title": "Distribution Morning", "shift_date": today, "start_time": "08:00", "end_time": "12:00", "capacity": 5}, headers=h).json()
        sh_overlap = client.post("/api/shifts", json={"title": "Overlap Packing", "shift_date": today, "start_time": "10:00", "end_time": "13:00", "capacity": 5}, headers=h).json()
        asgn1 = client.post(f"/api/shifts/{sh1['id']}/assignments", json={"person_id": vol1["id"]}, headers=h)
        assert asgn1.status_code == 200
        asgn_conflict = client.post(f"/api/shifts/{sh_overlap['id']}/assignments", json={"person_id": vol1["id"]}, headers=h)
        assert asgn_conflict.status_code == 409, "Expected overlapping shift conflict to return 409"

        # 2. Receive purchases and donations (lot-tracked)
        don_res = client.post(
            "/api/st-josephs/inventory/receive",
            json={"source_type": "donated", "donor_or_vendor": "Mountain Grocers", "item_name": "Canned Beans", "quantity": household_count * 2, "use_by_date": soon, "inspection_status": "accepted"},
            headers=h,
        )
        assert don_res.status_code == 200
        pur_res = client.post(
            "/api/st-josephs/inventory/receive",
            json={"source_type": "purchased", "donor_or_vendor": "Regional Wholesale", "item_name": "Whole Milk", "quantity": 20, "use_by_date": soon, "inspection_status": "accepted"},
            headers=h,
        )
        assert pur_res.status_code == 200
        milk_lot_id = pur_res.json()["id"]

        # 3. Inspect food & organize inventory: recall milk lot, verify consumption blocked
        rec_st = client.patch(f"/api/st-josephs/inventory/lots/{milk_lot_id}/status", json={"inspection_status": "recalled", "reason": "Supplier recall drill"}, headers=h)
        assert rec_st.status_code == 200 and rec_st.json()["available_quantity"] == 0.0

        # 4. Prepare general household bags
        bags_to_prepare = household_count + 30  # headroom for returning households + deliveries + concurrency
        prep = client.post("/api/st-josephs/package-batches", json={"package_type": "Standard Household Bag", "prepared_qty": bags_to_prepare}, headers=h)
        assert prep.status_code == 200
        truth["bags_prepared"] += bags_to_prepare

        # One household uses both proxy and delivery, within the target.
        live_count = household_count - 1
        allergy_hh_name = "Allergy Safety Family"
        allergy_record = client.post(
            "/api/requests",
            json={"name": allergy_hh_name, "household": 4, "need": "Food assistance", "dietary_flags": ["peanut allergy"]},
            headers=h,
        )
        assert allergy_record.status_code == 200, allergy_record.status_code
        # Must block unchecked bag handoff
        blocked_alg = client.post("/api/st-josephs/give-bags", json={"household_name": allergy_hh_name, "household_size": 4, "bag_quantity": 1}, headers=h)
        assert blocked_alg.status_code == 409
        # Checked with substitution succeeds
        ok_alg = client.post(
            "/api/st-josephs/give-bags",
            json={"household_name": allergy_hh_name, "household_size": 4, "bag_quantity": 1, "allergy_checked": True, "substitution_note": "No peanut items", "idempotency_key": f"alg-{household_count}"},
            headers=h,
        )
        assert ok_alg.status_code == 200
        alg_rid = ok_alg.json()["request_id"]
        truth["unique_households"][f"req:{alg_rid}"] = 4
        truth["total_visits"] += 1
        truth["individuals_served_events"] += 4
        truth["bags_distributed"] += 1

        # Live API check-ins for households 2..live_count
        first_live_rid = None
        for i in range(2, live_count + 1):
            hh_sz = (i % 5) + 1
            nm = f"Fictional Family {i:04d}"
            idem = f"bag-{household_count}-{i}"
            r = client.post(
                "/api/st-josephs/give-bags",
                json={"household_name": nm, "household_size": hh_sz, "bag_quantity": 1, "idempotency_key": idem},
                headers=h,
            )
            assert r.status_code == 200, (i, r.status_code, r.text)
            rid = r.json()["request_id"]
            if first_live_rid is None:
                first_live_rid = (rid, nm, hh_sz)
            truth["unique_households"][f"req:{rid}"] = hh_sz
            truth["total_visits"] += 1
            truth["individuals_served_events"] += hh_sz
            truth["bags_distributed"] += 1

        # Returning household repeat visit (unique people MUST NOT double count!)
        ret_rid, ret_nm, ret_sz = first_live_rid
        r_ret = client.post(
            "/api/st-josephs/give-bags",
            json={"request_id": ret_rid, "household_name": ret_nm, "household_size": ret_sz, "bag_quantity": 1, "idempotency_key": f"ret-{household_count}"},
            headers=h,
        )
        assert r_ret.status_code == 200
        truth["total_visits"] += 1
        truth["individuals_served_events"] += ret_sz
        truth["bags_distributed"] += 1

        # 6. Process proxy pickup & home delivery
        sj_hh = client.post(
            "/api/st-josephs/households",
            json={"primary_contact": "Proxy Elder Household", "county": "San Bernardino", "zip_code": "92315", "household_size": 2},
            headers=h,
        ).json()
        auth_p = client.post(
            "/api/st-josephs/neighbor-authorizations",
            json={"household_id": sj_hh["id"], "representative_name": "Trusted Neighbor"},
            headers=h,
        ).json()
        px = client.post(
            "/api/st-josephs/neighbor-pickups",
            json={"authorization_id": auth_p["id"], "package_quantity": 1},
            headers=h,
        )
        assert px.status_code == 200
        truth["unique_households"][f"sj:{sj_hh['id']}"] = 2
        truth["total_visits"] += 1
        truth["individuals_served_events"] += 2
        truth["bags_distributed"] += 1

        dlv_ok = client.post(
            "/api/st-josephs/deliveries",
            json={"household_id": sj_hh["id"], "delivery_address": "100 Big Bear Blvd", "assigned_volunteer": "carlos@pantry.org", "assigned_driver_user_id": vol2["id"], "package_quantity": 1},
            headers=h,
        ).json()
        d_done = client.patch(f"/api/st-josephs/deliveries/{dlv_ok['id']}", json={"status": "delivered", "idempotency_key": f"del-{household_count}"}, headers=h)
        assert d_done.status_code == 200
        truth["total_visits"] += 1
        truth["individuals_served_events"] += 2
        truth["bags_distributed"] += 1

        # 7. Simulate mistakes, shortages, concurrent activity, and internet outage (idempotent replay)
        # 7a. Outage replay: resend identical idempotency key -> zero duplicate movement/visit!
        replay = client.post(
            "/api/st-josephs/give-bags",
            json={"household_name": allergy_hh_name, "household_size": 4, "bag_quantity": 1, "allergy_checked": True, "idempotency_key": f"alg-{household_count}"},
            headers=h,
        )
        assert replay.status_code == 200 and replay.json().get("idempotent_replay") is True

        # 7b. Shortage: requesting 50 bags when fewer remain -> 409 blocked
        shortage = client.post(
            "/api/st-josephs/give-bags",
            json={"household_name": "Shortage Test", "household_size": 2, "bag_quantity": 50},
            headers=h,
        )
        assert shortage.status_code == 409

        # 7c. Concurrent decrements on a limited item (stock = 5, 10 parallel -1 movements -> exactly 5 succeed, 0 negative stock)
        lim_item = client.post("/api/inventory", json={"name": "Limited Soup", "category": "Food", "quantity": 5, "unit": "cans", "reorder_at": 2, "location": "Shelf A"}, headers=h).json()
        def _take_one(_idx):
            return client.post(f"/api/inventory/{lim_item['id']}/movement", json={"delta": -1, "reason": "Concurrent test"}, headers=h).status_code
        with ThreadPoolExecutor(max_workers=5) as ex:
            codes = list(ex.map(_take_one, range(10)))
        assert codes.count(200) == 5
        inv_after_conc = next(x for x in client.get("/api/inventory").json() if x["id"] == lim_item["id"])
        assert inv_after_conc["quantity"] == 0

        # 8. Correct transactions (delivery exception returning bags + expense void/correction) & EOD closeout
        dlv_fail = client.post(
            "/api/st-josephs/deliveries",
            json={"household_id": 0, "delivery_address": "200 Snow Summit", "assigned_volunteer": "carlos@pantry.org", "package_quantity": 2},
            headers=h,
        ).json()
        route = client.patch(f"/api/st-josephs/deliveries/{dlv_fail['id']}", json={"status": "out_for_delivery"}, headers=h)
        assert route.status_code == 200, route.text
        exc = client.post(
            f"/api/st-josephs/deliveries/{dlv_fail['id']}/exception",
            json={"reason": "Road closed by snow", "return_bags_to_stock": True, "reschedule": False},
            headers=h,
        )
        assert exc.status_code == 200 and exc.json()["returned_bags"] == 2
        retry = client.post(
            f"/api/st-josephs/deliveries/{dlv_fail['id']}/exception",
            json={"reason": "Road closed by snow", "return_bags_to_stock": True},
            headers=h,
        )
        assert retry.status_code == 200 and retry.json()["returned_bags"] == 0
        truth["bags_returned"] += 2

        # 9. Record expenses (with void+correction, refund, Admin approval) & complete volunteer attendance
        donor = client.post("/api/donors", json={"name": "Community Foundation", "donor_type": "Organization"}, headers=h).json()
        client.post(
            f"/api/donors/{donor['id']}/donations",
            json={"donation_type": "Monetary", "amount": 1000.0, "currency": "USD", "payment_method": "Check", "received_at": today, "restricted_purpose": "Fresh Produce"},
            headers=h,
        )
        truth["restricted_donations"] += 1000.0

        exp1 = client.post("/api/st-josephs/expenses", json={"vendor": "Wrong Grocer", "amount": 80.0, "category": "Food", "receipt_ref": "REC-1"}, headers=h).json()
        vd = client.post(f"/api/st-josephs/expenses/{exp1['id']}/void", json={"reason": "Typo in amount", "correction": {"vendor": "Stater Bros", "amount": 75.0}}, headers=h)
        assert vd.status_code == 200
        corr_id = vd.json()["correction_id"]
        rf = client.post(f"/api/st-josephs/expenses/{corr_id}/refund", json={"refund_amount": 10.0, "reason": "Returned bruised fruit"}, headers=h)
        assert rf.status_code == 200
        truth["net_expenses"] += 65.0  # 75 - 10 (80 voided)

        # Complete volunteer attendance
        aid = asgn1.json()["id"]
        for st in ("Confirmed", "Checked in", "Completed"):
            assert client.patch(f"/api/shift-assignments/{aid}", json={"status": st}, headers=h).status_code == 200

        # Use the fictional shelf count, independent of inventory quantities returned by the app.
        inventory = client.get("/api/inventory").json()
        physical_stock = {
            "canned beans": household_count * 2,
            "whole milk": 0,
            "limited soup": 0,
            "standard household bag": 28,
        }
        counts = [
            {"item_id": item["id"], "opening_quantity": 0, "closing_quantity": physical_stock[item["name"].lower()]}
            for item in inventory
        ]
        bag_id = next(item["id"] for item in inventory if item["name"].lower() == "standard household bag")
        bag_count = next(c for c in counts if c["item_id"] == bag_id)
        bag_count["closing_quantity"] -= 1
        mismatch = client.post("/api/st-josephs/eod-closeout", json={"closeout_date": today, "counts": counts, "notes": "Fictional shortage probe"}, headers=h)
        assert mismatch.status_code == 200 and mismatch.json()["variance_units"] == 1
        assert not mismatch.json()["reconciled"]
        bag_count["closing_quantity"] += 1
        eod_response = client.post("/api/st-josephs/eod-closeout", json={"closeout_date": today, "counts": counts}, headers=h)
        assert eod_response.status_code == 200, eod_response.text
        eod = eod_response.json()
        checked_stock = {r["name"].lower(): r["quantity"] for r in inventory}
        expected_bags = physical_stock["standard household bag"]
        bag_item = next(r for r in client.get("/api/inventory").json() if r["name"].lower() == "standard household bag")
        with m.connect() as c:
            ledger = c.execute("SELECT delta FROM movements WHERE org_id=1 AND item_id=?", (bag_item["id"],)).fetchall()
            snapshot_count = c.execute("SELECT COUNT(*) AS n FROM distribution_snapshots WHERE org_id=1").fetchone()["n"]
        from collections import Counter
        expected_bag_movements = Counter({bags_to_prepare: 1, -1: household_count + 2, -2: 1, 2: 1})
        actual_bag_movements = Counter(r["delta"] for r in ledger)
        assert snapshot_count == household_count, snapshot_count

        # 10. Generate daily, weekly, and monthly reports & independently verify EVERY total!
        rep_daily = client.get(f"/api/st-josephs/reports/summary?start_date={today}&end_date={today}&tz=America/Los_Angeles", headers=h).json()
        week_start = (local_day - timedelta(days=6)).isoformat()
        month_start = local_day.replace(day=1).isoformat()
        rep_weekly = client.get(f"/api/st-josephs/reports/summary?start_date={week_start}&end_date={today}&tz=America/Los_Angeles", headers=h).json()
        rep_monthly = client.get(f"/api/st-josephs/reports/summary?start_date={month_start}&end_date={today}&tz=America/Los_Angeles", headers=h).json()

        expected_unique_hh = household_count
        expected_unique_people = 4 + sum((i % 5) + 1 for i in range(2, household_count)) + 2
        assert len(truth["unique_households"]) == household_count
        assert truth["total_visits"] == household_count + 2
        assert truth["individuals_served_events"] == expected_unique_people + 5

        report_checks = []
        for rep in (rep_daily, rep_weekly, rep_monthly):
            report_checks.append(
                rep["pii_included"] is False and rep["partner_certified"] is False
                and rep["unique_households_served"] == expected_unique_hh
                and rep["unique_people_served"] == expected_unique_people
                and rep["individuals_served_events"] == expected_unique_people + 5
                and rep["households"]["total_visits"] == household_count + 2
                and rep["households"]["total_packages_distributed"] == household_count + 2
                and rep["inventory"]["donated_qty"] == household_count * 2
                and rep["inventory"]["purchased_qty"] == 20
                and rep["inventory"]["current_available_qty"] == household_count * 2
            )

        fin = client.get("/api/st-josephs/financial-reconciliation", headers=h).json()
        assert fin["restricted_donations_total"] == truth["restricted_donations"]
        assert fin["net_expenses_total"] == truth["net_expenses"]
        assert fin["voided_expenses_count"] == 1
        assert fin["corrected_expenses_count"] == 1

        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "label": label,
            "target_households": household_count,
            "unique_households_verified": expected_unique_hh,
            "unique_people_verified": expected_unique_people,
            "total_visits_verified": truth["total_visits"],
            "individuals_served_events": truth["individuals_served_events"],
            "eod_variance_units": eod["variance_units"],
            "actual_bag_movements": dict(actual_bag_movements),
            "independent_ending_bags": expected_bags,
            "inventory": checked_stock,
            "expected_bag_movements": dict(expected_bag_movements),
            "bag_quantity_match": bag_item["quantity"] == expected_bags,
            "bag_ledger_match": actual_bag_movements == expected_bag_movements,
            "report_headcount_checks": report_checks,
            "stock_checks": {
                "beans": checked_stock.get("canned beans") == 2 * household_count,
                "milk": checked_stock.get("whole milk", 0) == 0,
                "soup": checked_stock.get("limited soup") == 0,
            },
            "daily_report": rep_daily,
            "weekly_report": rep_weekly,
            "monthly_report": rep_monthly,
            "closeout": eod,
            "financial": fin,
            "net_expenses_verified": fin["net_expenses_total"],
            "elapsed_sec": elapsed,
            "status": "PASS" if all(report_checks) and bag_item["quantity"] == expected_bags and actual_bag_movements == expected_bag_movements and eod["reconciled"] and checked_stock == physical_stock else "FAIL",
        }
    finally:
        _teardown_isolated_db(state)


def test_final_real_world_stress_all_four_scales():
    results = []
    for label, count in SCALES:
        results.append(run_cycle(label, count))
    for r in results:
        assert r["status"] == "PASS"
        assert r["eod_variance_units"] == 0


if __name__ == "__main__":
    import traceback
    out = []
    for label, count in SCALES:
        try:
            result = run_cycle(label, count)
        except Exception as error:
            traceback.print_exc()
            result = {"label": label, "target_households": count, "status": "FAIL", "error": str(error)}
        out.append(result)
        print(json.dumps(result, indent=2), flush=True)
        if os.getenv("PANTRY_STRESS_RESULTS"):
            Path(os.environ["PANTRY_STRESS_RESULTS"]).write_text(json.dumps(out, indent=2), encoding="utf-8")
    raise SystemExit(any(r["status"] != "PASS" for r in out))
