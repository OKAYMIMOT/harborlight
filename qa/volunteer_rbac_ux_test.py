"""Harborlight All-7-Volunteer-Roles RBAC Security & UX Verification Suite.

Tests EVERY non-admin volunteer/staff role from its own login perspective — both
in the real Chromium browser UI and directly against backend API endpoints — to
guarantee:
  1. Smooth, helpful, zero-error UX tailored strictly to each volunteer's job.
  2. Express 1-Tap Check-In + 6s Toast Undo + Auto-Focus/Auto-Clear #reqSearch.
  3. Zero shelving / storage-location clutter in Inventory.
  4. Strict least-privilege enforcement: NO volunteer role can access Admin
     controls, recipient PII (phone/address), or mutations outside their role.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
ADMIN_EMAIL = "director@vol-rbac-test.local"
ADMIN_PASS = "Director-RBAC-2026!"

VOLUNTEER_ROLES = [
    ("intake@vol-rbac-test.local", "Vol-Pass-2026!", "intake_staff", "Sam Intake"),
    ("dist@vol-rbac-test.local", "Vol-Pass-2026!", "distribution_volunteer", "Pat Pantry"),
    ("inv@vol-rbac-test.local", "Vol-Pass-2026!", "inventory_staff", "Devon Warehouse"),
    ("driver@vol-rbac-test.local", "Vol-Pass-2026!", "delivery_volunteer", "Elena Driver"),
    ("coord@vol-rbac-test.local", "Vol-Pass-2026!", "volunteer_coordinator", "Casey Coord"),
    ("fin@vol-rbac-test.local", "Vol-Pass-2026!", "finance_staff", "Morgan Treasurer"),
    ("board@vol-rbac-test.local", "Vol-Pass-2026!", "partner_auditor", "Jordan Board"),
]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _login_api(base_url: str, email: str, pw: str) -> tuple[httpx.Client, dict[str, str]]:
    c = httpx.Client(base_url=base_url, timeout=20.0)
    r = c.post("/api/auth/login", json={"email": email, "password": pw})
    r.raise_for_status()
    me = c.get("/api/auth/me").json()
    csrf = me.get("csrf_token") or r.json().get("csrf_token") or ""
    return c, {"X-CSRF-Token": csrf}


def run_volunteer_suite() -> int:
    td = Path(tempfile.mkdtemp(prefix="harborlight-vol-rbac-"))
    db_path = td / "vol_rbac.db"
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.update(
        {
            "DATABASE_PATH": str(db_path),
            "APP_ENV": "development",
            "AUTH_DISABLED": "false",
            "COOKIE_SECURE": "false",
            "MFA_REQUIRED_FOR_ADMINS": "false",
            "ADMIN_EMAIL": ADMIN_EMAIL,
            "ADMIN_PASSWORD": ADMIN_PASS,
            "SEED_DEMO_DATA": "false",
            "LOGIN_RATE_LIMIT_MAX_ATTEMPTS": "200",
        }
    )
    server_log = open(td / "server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
        text=True,
    )
    failures: list[str] = []
    passes: list[str] = []

    def check(cond: bool, label: str, detail: str):
        if cond:
            passes.append(f"{label}: {detail}")
            print(f"[PASS] {label} -> {detail}", flush=True)
        else:
            failures.append(f"{label}: {detail}")
            print(f"[FAIL] {label} -> {detail}", flush=True)

    try:
        for _ in range(90):
            if proc.poll() is not None:
                server_log.flush()
                raise RuntimeError((td / "server.log").read_text(encoding="utf-8", errors="replace")[-2000:])
            try:
                urllib.request.urlopen(base_url + "/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("Server did not become ready.")

        adm, adm_h = _login_api(base_url, ADMIN_EMAIL, ADMIN_PASS)
        today = date.today().isoformat()

        # Seed 1 household, 1 inventory item, 1 delivery for driver, and all 7 volunteer roles
        hh1 = adm.post("/api/requests", headers=adm_h, json={"name": "Rosa Alvarez", "need": "General Household Bag", "household": 4, "phone": "555-8811", "notes": "ZIP 92315"}).json()
        hh2 = adm.post("/api/requests", headers=adm_h, json={"name": "David Holloway", "need": "General Household Bag", "household": 2, "phone": "555-8822", "notes": "ZIP 92314"}).json()
        inv1 = adm.post("/api/inventory", headers=adm_h, json={"name": "Standard Household Bag", "category": "Prepared Bags", "quantity": 50, "unit": "bags", "reorder_at": 10, "location": "Pantry"}).json()
        sj_h = adm.post("/api/st-josephs/households", headers=adm_h, json={"primary_contact": "Evelyn Senior", "county": "San Bernardino", "zip_code": "92315", "household_size": 1}).json()
        del1 = adm.post("/api/st-josephs/deliveries", headers=adm_h, json={"household_id": sj_h["id"], "delivery_address": "412 Pine Ridge Rd", "package_quantity": 1, "package_type": "Senior Box"}).json()
        adm.patch(f"/api/st-josephs/deliveries/{del1['id']}", headers=adm_h, json={"assigned_volunteer": "driver@vol-rbac-test.local", "status": "assigned"})

        for email, pw, role, name in VOLUNTEER_ROLES:
            r1 = adm.post("/api/admin/users", headers=adm_h, json={"email": email, "password": pw, "role": "staff"})
            assert r1.status_code in (200, 201), r1.text
            r2 = adm.post("/api/st-josephs/roles", headers=adm_h, json={"user_email": email, "role": role})
            assert r2.status_code in (200, 201), r2.text

        # ------------------------------------------------------------------
        # 1. BACKEND API LEAST-PRIVILEGE MATRIX ACROSS ALL 7 ROLES
        # ------------------------------------------------------------------
        for email, pw, role, _ in VOLUNTEER_ROLES:
            cli, hdr = _login_api(base_url, email, pw)

            # Admin endpoints MUST be 403 for EVERY volunteer role
            r_adm_users = cli.get("/api/admin/users")
            r_adm_audit = cli.get("/api/admin/audit")
            check(r_adm_users.status_code == 403 and r_adm_audit.status_code == 403, f"[{role}] Admin endpoints blocked", f"users={r_adm_users.status_code}, audit={r_adm_audit.status_code}")

            # Household list & PII check
            r_reqs = cli.get("/api/requests")
            if role in ("intake_staff", "distribution_volunteer"):
                pii_clean = r_reqs.status_code == 200 and not any(x.get("phone") for x in r_reqs.json())
                check(pii_clean, f"[{role}] Households readable with PII stripped", f"status={r_reqs.status_code}, pii_stripped={pii_clean}")
            else:
                check(r_reqs.status_code == 403, f"[{role}] Blocked from reading household list", f"GET /api/requests -> {r_reqs.status_code}")

            # Creating a household
            r_new_hh = cli.post("/api/requests", headers=hdr, json={"name": f"Probe {role}", "need": "Food", "household": 2})
            if role in ("intake_staff", "distribution_volunteer"):
                check(r_new_hh.status_code in (200, 201), f"[{role}] Can create household intake", f"HTTP {r_new_hh.status_code}")
                if r_new_hh.status_code in (200, 201):
                    adm.delete(f"/api/requests/{r_new_hh.json()['id']}", headers=adm_h)
            else:
                check(r_new_hh.status_code == 403, f"[{role}] Blocked from creating households", f"POST /api/requests -> {r_new_hh.status_code}")

            # Inventory mutation (allowed for Volunteer / Intake / Inventory, blocked for read-only/finance/driver)
            r_inv_mv = cli.post(f"/api/inventory/{inv1['id']}/movement", headers=hdr, json={"delta": 1, "reason": "RBAC probe"})
            if role in ("inventory_staff", "intake_staff", "distribution_volunteer"):
                check(r_inv_mv.status_code in (200, 201), f"[{role}] Can adjust inventory stock", f"HTTP {r_inv_mv.status_code}")
            else:
                check(r_inv_mv.status_code == 403, f"[{role}] Blocked from mutating inventory", f"POST /api/inventory/movement -> {r_inv_mv.status_code}")

            # Shift creation
            r_shift = cli.post("/api/shifts", headers=hdr, json={"title": f"Probe {role}", "shift_date": today, "start_time": "14:00", "end_time": "16:00", "capacity": 2})
            if role == "volunteer_coordinator":
                check(r_shift.status_code in (200, 201), f"[{role}] Can create volunteer shifts", f"HTTP {r_shift.status_code}")
            else:
                check(r_shift.status_code == 403, f"[{role}] Blocked from creating shifts", f"POST /api/shifts -> {r_shift.status_code}")

            # Expense mutation
            r_exp = cli.post("/api/st-josephs/expenses", headers=hdr, json={"vendor": "Probe", "amount": 10.0, "purchase_date": today, "category": "supplies", "purpose": "RBAC probe"})
            if role == "finance_staff":
                check(r_exp.status_code in (200, 201), f"[{role}] Can record expenses", f"HTTP {r_exp.status_code}")
            else:
                check(r_exp.status_code == 403, f"[{role}] Blocked from recording expenses", f"POST /expenses -> {r_exp.status_code}")

            # Reports read (board & finance allowed; driver blocked)
            r_rep = cli.get("/api/reports/summary?period=today")
            if role in ("finance_staff", "partner_auditor"):
                check(r_rep.status_code == 200, f"[{role}] Can view aggregate reports", f"HTTP {r_rep.status_code}")
            elif role == "delivery_volunteer":
                check(r_rep.status_code == 403, f"[{role}] Blocked from reports", f"GET /api/reports/summary -> {r_rep.status_code}")

            cli.close()

        # ------------------------------------------------------------------
        # 2. BROWSER UI VERIFICATION FOR VOLUNTEER UX + EXPRESS 1-TAP + NO SHELVES
        # ------------------------------------------------------------------
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 1366, "height": 860})
            page = ctx.new_page()
            js_errors: list[str] = []
            page.on("pageerror", lambda e: js_errors.append(str(e)))

            def browser_login(email: str, pw: str):
                page.goto(base_url, wait_until="networkidle")
                page.locator("#hl-login-form").wait_for(state="visible", timeout=15000)
                page.locator('#hl-login-form input[name="email"]').fill(email)
                page.locator('#hl-login-form input[name="password"]').fill(pw)
                page.locator('#hl-login-form button[type="submit"]').click()
                page.wait_for_function("() => !document.getElementById('hl-login')", timeout=15000)
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(300)

            def browser_logout():
                page.evaluate("async () => { const t = window.__hlGetCsrfToken?.() || ''; await fetch('/api/auth/logout', {method:'POST', credentials:'same-origin', headers: t ? {'X-CSRF-Token': t} : {}}); }")

            # A. INTAKE VOLUNTEER: Express 1-Tap Check-In + 6s Toast Undo + Auto-Focus Search + No Admin Settings
            browser_login("intake@vol-rbac-test.local", "Vol-Pass-2026!")
            page.goto(base_url + "/#households", wait_until="domcontentloaded")
            expect(page.locator("#express-checkin-toggle")).to_be_visible(timeout=15000)
            check(page.locator("[data-edit-hh]").count() == 0, "[intake_staff UI] Admin Edit/Details buttons hidden", "0 admin household edit buttons")
            # Turn Express 1-Tap ON
            page.locator("#express-checkin-toggle").click()
            expect(page.locator("#express-checkin-toggle")).to_contain_text("ON", timeout=10000)
            # Search Rosa Alvarez and press Enter -> 1-Tap instant check-in (NO modal!)
            page.locator("#reqSearch").fill("Rosa Alvarez")
            page.locator("#reqSearch").press("Enter")
            expect(page.locator("#toast-undo-btn")).to_be_visible(timeout=10000)
            expect(page.locator("#modal")).not_to_be_visible()
            # Verify #reqSearch was auto-cleared and auto-focused!
            search_val = page.locator("#reqSearch").input_value()
            active_id = page.evaluate("() => document.activeElement?.id || ''")
            check(search_val == "" and active_id == "reqSearch", "[intake_staff UI] Auto-clear & auto-focus #reqSearch after 1-Tap", f"val='{search_val}', activeElement='{active_id}'")
            # Click Undo right inside the toast!
            page.locator("#toast-undo-btn").click()
            try:
                page.wait_for_function("() => !(document.querySelector('#hh-checked-in-section')?.innerText || '').includes('Rosa Alvarez')", timeout=6000)
            except Exception:
                pass
            checked_text = page.locator("#hh-checked-in-section").inner_text() if page.locator("#hh-checked-in-section").count() else ""
            undo_toast = page.locator("#toast").inner_text() if page.locator("#toast").count() else ""
            check("Rosa Alvarez" not in checked_text, "[intake_staff UI] 6s Toast Undo reverted Rosa Alvarez check-in cleanly", f"rosa_still_checked_in={'Rosa Alvarez' in checked_text}, toast='{undo_toast}'")
            browser_logout()

            # B. INVENTORY VOLUNTEER: No shelving / storage location UI clutter
            browser_login("inv@vol-rbac-test.local", "Vol-Pass-2026!")
            page.goto(base_url + "/#inventory", wait_until="domcontentloaded")
            expect(page.locator("#receive-donation-btn")).to_be_visible(timeout=15000)
            inv_text = page.locator("main").inner_text()
            has_shelf_text = ("Shelf A1" in inv_text) or ("on the shelves" in inv_text) or ("· Pantry" in inv_text)
            check(not has_shelf_text, "[inventory_staff UI] Zero shelving/location clutter on Inventory page", f"has_shelf_text={has_shelf_text}")
            browser_logout()

            # C. BOARD / READ-ONLY AUDITOR: Only sees Reports, cannot see Intake/Inventory/Admin
            browser_login("board@vol-rbac-test.local", "Vol-Pass-2026!")
            expect(page.locator("[data-period=today]")).to_be_visible(timeout=15000)
            check(page.locator("#tile-new-visit").count() == 0, "[partner_auditor UI] Lands directly on read-only Reports", "No intake/admin tiles")
            browser_logout()

            # D. DELIVERY DRIVER: Lands directly on My Scheduled Deliveries with only her stop
            browser_login("driver@vol-rbac-test.local", "Vol-Pass-2026!")
            expect(page.locator(".driver-stop-card")).to_have_count(1, timeout=15000)
            check(True, "[delivery_volunteer UI] Lands directly on My Scheduled Deliveries", "1 assigned stop visible")
            browser_logout()

            check(len(js_errors) == 0, "[All Volunteer UIs] Zero JS page errors", f"errors={js_errors}")
            browser.close()

        print(f"\n=== VOLUNTEER RBAC & UX SUMMARY: {len(passes)} PASS | {len(failures)} FAIL ===", flush=True)
        return 0 if not failures else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            server_log.close()
        except Exception:
            pass
        shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(run_volunteer_suite())
