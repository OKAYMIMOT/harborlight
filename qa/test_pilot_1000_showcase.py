"""End-to-end verification of the Live 1,000-Household / 2,000-Individual Pilot Showcase button & API."""
from __future__ import annotations

import time
from qa.final_pantry_stress_test import _setup_isolated_db, _teardown_isolated_db


def test_pilot_1000_showcase_login_data_receipts_and_live_workflows():
    client, _m, _sj, state = _setup_isolated_db()
    try:
        # 1. Pre-login /api/auth/me advertises pilot_login_enabled=True
        me0 = client.get("/api/auth/me")
        assert me0.status_code == 200
        assert me0.json().get("pilot_login_enabled") is True

        # 2. Click Pilot button -> POST /api/auth/pilot-login seeds 1,000 HH / 2,000 individuals
        t0 = time.perf_counter()
        pl = client.post("/api/auth/pilot-login", json={})
        elapsed = time.perf_counter() - t0
        assert pl.status_code == 200, pl.text
        data = pl.json()
        assert data["role"] == "admin"
        assert data["sj_role"] == "director"
        assert data["mfa_enrollment_required"] is False
        h = {"X-CSRF-Token": data["csrf_token"]}
        assert elapsed < 15.0, f"Pilot seed took too long: {elapsed:.2f}s"

        # 3. Verify 1,000 unique households totaling EXACTLY 2,000 individuals (65% returning, 35% new)
        reqs = client.get("/api/requests", headers=h).json()
        assert len(reqs) == 1000
        assert sum(int(r["household"]) for r in reqs) == 2000
        assert len({r["name"].lower() for r in reqs}) == 1000
        fulfilled = [r for r in reqs if r["status"] == "Fulfilled"]
        ready = [r for r in reqs if r["status"] == "Ready"]
        new_pending = [r for r in reqs if r["status"] in ("New", "In review")]
        assert len(fulfilled) == 420
        assert len(ready) == 230
        assert len(fulfilled) + len(ready) == 650  # 65% returning neighbors
        assert len(new_pending) == 350  # 35% new check-ins to be done

        # 4. Volunteers (36), Shifts (8), Deliveries (65 across all 5 statuses)
        people = client.get("/api/people", headers=h).json()
        assert len(people) == 36
        shifts = client.get("/api/shifts", headers=h).json()
        assert len(shifts) == 8
        deliveries_payload = client.get("/api/st-josephs/deliveries", headers=h).json()
        deliveries = deliveries_payload["deliveries"] if isinstance(deliveries_payload, dict) else deliveries_payload
        assert len(deliveries) == 65
        statuses = {s: sum(1 for d in deliveries if d["status"] == s) for s in ("delivered", "out_for_delivery", "assigned", "waiting_for_assignment", "unable_to_deliver")}
        assert statuses == {"delivered": 25, "out_for_delivery": 15, "assigned": 15, "waiting_for_assignment": 7, "unable_to_deliver": 3}

        # 5. Inventory (18 items, exact bag count), 24 lots (donated/purchased/quarantined/recalled)
        inv = client.get("/api/inventory", headers=h).json()
        assert len(inv) == 18
        bag_item = next(x for x in inv if x["name"] == "Standard Household Bag")
        walkin_bags = sum(int(r["household"]) for r in fulfilled)
        expected_remaining_bags = 2400 - (walkin_bags + 25 + 25)
        assert bag_item["quantity"] == expected_remaining_bags

        lots_payload = client.get("/api/st-josephs/inventory/lots", headers=h).json()
        lots = lots_payload["lots"] if isinstance(lots_payload, dict) else lots_payload
        assert len(lots) == 24
        assert any(x["inspection_status"] == "quarantined" for x in lots)
        assert any(x["inspection_status"] == "recalled" for x in lots)

        # 6. Expenses (14) + REAL legible itemized PNG receipt image accessible via /api/media/...
        exps_payload = client.get("/api/st-josephs/expenses", headers=h).json()
        exps = exps_payload["expenses"] if isinstance(exps_payload, dict) else exps_payload
        assert len(exps) == 14
        first_with_img = next(x for x in exps if x.get("receipt_image_data"))
        img_ref = first_with_img["receipt_image_data"]
        if img_ref.startswith("/api/media/"):
            img_resp = client.get(img_ref, headers=h)
            assert img_resp.status_code == 200
            assert img_resp.content.startswith(b"\x89PNG\r\n\x1a\n")
        else:
            assert img_ref.startswith("data:image/png;base64,")

        # 7. Live reports & exports (zero PII, exact reconciliation: 700 all-time / 470 today)
        from st_josephs_ops import _pantry_local_date
        today = _pantry_local_date()
        summary = client.get("/api/st-josephs/reports/summary", headers=h).json()
        assert summary["pii_included"] is False
        assert summary["unique_households_served"] == 700
        summary_today = client.get(f"/api/st-josephs/reports/summary?start_date={today}&end_date={today}", headers=h).json()
        assert summary_today["pii_included"] is False
        assert summary_today["unique_households_served"] == 470
        grant = client.get(f"/api/reports/grant-pack?template=us_tefap&start_date={today}&end_date={today}", headers=h).json()
        assert grant["pii_included"] is False
        assert grant["metrics"]["unique_households"] == 470
        fin = client.get("/api/st-josephs/financial-reconciliation", headers=h).json()
        assert fin["net_expenses_total"] > 10000.0
        assert fin["voided_expenses_count"] == 1
        assert client.get("/api/st-josephs/expenses/export.csv", headers=h).status_code == 200
        assert client.get("/api/reports/board.pdf?period=today", headers=h).status_code == 200

        # 8. Live interactive check-in of a pending new household works end-to-end
        target_new = next(r for r in new_pending if not r.get("dietary_flags") or r["dietary_flags"] == "[]")
        give = client.post(
            "/api/st-josephs/give-bags",
            json={"request_id": target_new["id"], "household_name": target_new["name"], "household_size": target_new["household"], "bag_quantity": target_new["household"]},
            headers=h,
        )
        assert give.status_code == 200, give.text
        bag_after = next(x for x in client.get("/api/inventory", headers=h).json() if x["name"] == "Standard Household Bag")
        assert bag_after["quantity"] == expected_remaining_bags - int(target_new["household"])

        # 9. Repeat pilot-login is idempotent & instant
        pl2 = client.post("/api/auth/pilot-login", json={})
        assert pl2.status_code == 200
        assert pl2.json()["pilot_summary"]["already_populated"] is True
    finally:
        client.close()
        _teardown_isolated_db(state)
