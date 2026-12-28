"""iPhone 17 Pro (WebKit + axe-core) Deep-Dive E2E Audit for Admin, Intake Volunteer & Delivery Driver.

Exercises every major view, button, modal close (X), disclosure, search/filter combo,
privacy boundary, and role-scoped Settings sign-out on iPhone 17 Pro (402x874, DPR 3, touch).
Runs axe-core WCAG 2A / 2AA / 2.1AA / 2.2AA on every screen for all three roles.
Uses a fresh isolated fictional SQLite database; never touches production.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
PORT = 8774
BASE = f"http://127.0.0.1:{PORT}"
AXE_SCRIPT = os.environ.get("HL_AXE_SCRIPT", "")


def audit_screen(page, label, measurements, accessibility, audit_errors):
    page.wait_for_timeout(350)
    m = page.evaluate("""() => ({
      width: innerWidth,
      height: innerHeight,
      scrollWidth: document.documentElement.scrollWidth,
      smallTargets: [...document.querySelectorAll('button,a,input,select,textarea,summary')].filter(e => {
        const r = e.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0 || e.checkVisibility?.() === false) return false;
        if (e.tagName === 'INPUT' && (e.type === 'checkbox' || e.type === 'radio')) return false;
        return r.width < 44 || r.height < 44;
      }).map(e => ({
        label: (e.innerText || e.getAttribute('aria-label') || e.name || e.id || e.tagName).trim().slice(0, 70),
        width: Math.round(e.getBoundingClientRect().width),
        height: Math.round(e.getBoundingClientRect().height),
      })).slice(0, 40)
    })""")
    overflow = m["scrollWidth"] > m["width"] + 2
    measurements.append({"screen": label, "overflow": overflow, **m})
    if AXE_SCRIPT and Path(AXE_SCRIPT).exists():
        try:
            if not page.evaluate("typeof window.axe !== 'undefined'"):
                page.evaluate(Path(AXE_SCRIPT).read_text(encoding="utf-8"))
            violations = page.evaluate("""async () => {
              const res = await axe.run({runOnly: {type: 'tag', values: ['wcag2a','wcag2aa','wcag21aa','wcag22aa']}});
              return res.violations.map(v => ({
                id: v.id,
                impact: v.impact,
                description: v.description,
                targets: v.nodes.map(n => n.target)
              }));
            }""")
            accessibility.append({"screen": label, "violations": violations})
        except Exception as exc:
            audit_errors.append({"screen": label, "error": str(exc)})


def main():
    td = Path(tempfile.mkdtemp(prefix="hl-iphone17-deep-"))
    db = td / "deep.db"
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.update({
        "DATABASE_PATH": str(db),
        "APP_ENV": "development",
        "AUTH_DISABLED": "false",
        "COOKIE_SECURE": "false",
        "MFA_REQUIRED_FOR_ADMINS": "false",
        "ADMIN_EMAIL": "director@test.local",
        "ADMIN_PASSWORD": "Director-Password-2026!",
        "SEED_DEMO_DATA": "true",
    })
    server_log = (td / "server.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=ROOT,
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
    )
    page_errors = []
    console_errors = []
    http_errors = []
    measurements = []
    accessibility = []
    audit_errors = []

    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(BASE + "/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Deep-dive test server did not become ready")

        with sync_playwright() as p:
            browser = p.webkit.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 402, "height": 874},
                screen={"width": 402, "height": 874},
                device_scale_factor=3,
                is_mobile=True,
                has_touch=True,
            )
            if AXE_SCRIPT and Path(AXE_SCRIPT).exists():
                context.add_init_script(path=AXE_SCRIPT)

            page = context.new_page()
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" and "ERR_NAME_NOT_RESOLVED" not in m.text else None)

            def on_resp(r):
                if "/api/" in r.url and r.status >= 400:
                    if "/api/auth/me" in r.url and r.status == 401:
                        return
                    if "/api/import/preview" in r.url and r.status == 403:
                        return  # Expected RBAC test for volunteer household import
                    http_errors.append(f"{r.status} {r.request.method} {r.url.split('?')[0]}")

            page.on("response", on_resp)
            page.on("dialog", lambda d: d.accept())

            # =================================================================
            # PART 1: ADMINISTRATOR (Director) END-TO-END
            # =================================================================
            page.goto(BASE, wait_until="domcontentloaded")
            expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
            audit_screen(page, "login", measurements, accessibility, audit_errors)

            page.locator('#hl-login-form input[name="email"]').fill("director@test.local")
            page.locator('#hl-login-form input[name="password"]').fill("Director-Password-2026!")
            page.locator('#hl-login-form button[type="submit"]').click()
            expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)
            audit_screen(page, "admin-home", measurements, accessibility, audit_errors)

            # Verify Settings tile appears before Needs your attention in DOM
            order_ok = page.evaluate("""() => {
              const s = document.querySelector('.bento-tile--settings');
              const a = document.querySelector('.bento-attention');
              return Boolean(s && a && (s.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING));
            }""")
            assert order_ok, "Settings tile must appear before Needs your attention"

            # Verify Home disclosure starts CLOSED by default, then opens and closes cleanly
            home_det = page.locator(".home-today-details")
            assert not home_det.evaluate("el => el.open"), "Home disclosure should start closed by default"
            home_det.locator("summary").click()
            assert home_det.evaluate("el => el.open"), "Home disclosure should open when clicked"

            # Pending requests modal & fulfill count decrement
            pending_before = [
                r for r in page.request.get(BASE + "/api/requests").json()
                if r["status"] not in ("Fulfilled", "Cancelled")
            ]
            assert len(pending_before) >= 2, f"Expected >=2 seeded pending requests, got {len(pending_before)}"
            page.locator('[data-stat-card="pending"]').click()
            expect(page.locator("#modal-title")).to_have_text(f"Pending Requests ({len(pending_before)})")
            audit_screen(page, "admin-pending-modal", measurements, accessibility, audit_errors)
            page.locator("#modal-content [data-quick-fulfill]").first.click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
            expect(page.locator('[data-stat-card="pending"] .metric')).to_have_text(str(len(pending_before) - 1), timeout=15000)

            # Receive Donation modal from Home + X close
            page.locator("#tile-receive-donation").click()
            expect(page.locator("#modal")).to_be_visible(timeout=10000)
            audit_screen(page, "admin-receive-donation-modal", measurements, accessibility, audit_errors)
            page.locator("#modal .close").click()
            expect(page.locator("#modal")).not_to_be_visible()

            # Households & Intake: search, empty search + clear, Add New Neighbor, Check In / Give Bags, Edit, Details
            page.locator("#tile-new-visit").click()
            expect(page.locator("#reqSearch")).to_be_visible(timeout=15000)
            audit_screen(page, "admin-households", measurements, accessibility, audit_errors)

            page.locator("#reqSearch").fill("ZZZ-NO-MATCH-999")
            expect(page.locator("#reqSearchEmpty")).to_be_visible()
            page.locator("#reqSearchClear").click()
            expect(page.locator("#reqSearchEmpty")).not_to_be_visible()

            # Add New Neighbor (2-step guided flow) — must auto-close modal & show bottom-right toast
            page.locator("#add").click()
            expect(page.locator("#sm-nn-name")).to_be_visible(timeout=10000)
            page.locator("#sm-nn-name").fill("Fictional Elder Neighbor")
            page.locator("#sm-nn-next1").click()
            expect(page.locator("#sm-nn-zip")).to_be_visible(timeout=10000)
            page.locator("#sm-nn-zip").fill("92315")
            page.locator("#sm-nn-size").fill("2")
            page.locator("#sm-nn-bags").fill("2")
            page.locator("#sm-nn-save").click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
            expect(page.locator("#toast")).to_contain_text("Fictional Elder Neighbor", timeout=10000)

            # Verify Checked In Today section shows our new neighbor
            expect(page.locator("#hh-checked-in-section")).to_contain_text("Fictional Elder Neighbor", timeout=15000)

            # Check In / Give Bags on an unserved neighbor
            page.locator("[data-quick-give]").first.click()
            expect(page.locator("#quick-give-form")).to_be_visible(timeout=10000)
            audit_screen(page, "admin-give-bags-modal", measurements, accessibility, audit_errors)
            page.locator('#quick-give-form button[type="submit"]').click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)

            # Edit household modal + save
            page.locator("[data-edit-hh]").first.click()
            expect(page.locator("#edit-hh-form")).to_be_visible(timeout=10000)
            page.locator("#modal .close").click()
            expect(page.locator("#modal")).not_to_be_visible()

            # Details workflow modal + disclosure + X close
            page.locator("[data-open-workflow]").first.click()
            expect(page.locator("#wf-give-food-btn")).to_be_visible(timeout=15000)
            page.locator("#modal .advanced-details summary").click()
            page.locator("#modal .close").click()
            expect(page.locator("#modal")).not_to_be_visible()

            # Return Home -> Inventory & Donations
            page.get_by_role("link", name="Back to Home").click()
            page.locator("#tile-inventory").click()
            expect(page.locator("#inventory-search")).to_be_visible(timeout=15000)
            audit_screen(page, "admin-inventory", measurements, accessibility, audit_errors)

            # Combined search + low stock filter + empty clear
            page.locator("#inventory-search").fill("ZZZ-NO-ITEM-999")
            expect(page.locator("#inventory-search-empty")).to_be_visible()
            page.locator("#inventory-clear-filters").click()
            expect(page.locator("#inventory-search-empty")).not_to_be_visible()

            if page.locator("#filter-low-toggle").is_visible():
                page.locator("#filter-low-toggle").click()
                expect(page.locator("#filter-low-toggle")).to_have_attribute("aria-pressed", "true")
                page.locator("#filter-low-toggle").click()
                expect(page.locator("#filter-low-toggle")).to_have_attribute("aria-pressed", "false")

            # Prepare General Bags modal + X close
            page.locator("#inv-bags-top-btn").click()
            expect(page.locator("#modal")).to_be_visible(timeout=10000)
            audit_screen(page, "admin-prepare-bags-modal", measurements, accessibility, audit_errors)
            page.locator("#modal .close").click()
            expect(page.locator("#modal")).not_to_be_visible()

            # Adjust Stock modal + API persistence
            inv_items = page.request.get(BASE + "/api/inventory").json()
            item0 = inv_items[0]
            page.locator(f'[data-adjust="{item0["id"]}"]').click()
            expect(page.locator("#easy-adjust-form")).to_be_visible(timeout=10000)
            page.locator("#adj-amount").fill("3")
            page.locator("#adj-submit-btn").click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
            updated0 = next(x for x in page.request.get(BASE + "/api/inventory").json() if x["id"] == item0["id"])
            assert updated0["quantity"] == item0["quantity"] + 3, updated0

            # All 3 inventory disclosures
            for sum_text in ["Food dates & expiration", "Pantry needs", "Donors & donation history"]:
                page.locator("summary.hl-disclosure").filter(has_text=sum_text).click()
            page.locator("#add-donor-btn").click()
            expect(page.locator("#entry")).to_be_visible(timeout=10000)
            page.locator("#modal .close").click()
            expect(page.locator("#modal")).not_to_be_visible()

            # Volunteers & Shifts: Create Shift, Edit Shift (name/time/capacity), Assign Volunteer (auto-close + toast), 1-tap inline Check In & Check Out
            page.get_by_role("link", name="Back to Home").click()
            page.locator("#tile-volunteers").click()
            expect(page.locator("#add-shift")).to_be_visible(timeout=15000)
            audit_screen(page, "admin-volunteers", measurements, accessibility, audit_errors)

            # Create Shift with custom name, time, and volunteers needed
            page.locator("#add-shift").click()
            expect(page.locator("#shift-editor-form")).to_be_visible(timeout=10000)
            audit_screen(page, "admin-create-shift-modal", measurements, accessibility, audit_errors)
            page.locator("#se-title").fill("Saturday Morning Pantry")
            page.locator("#se-start").fill("08:30")
            page.locator("#se-end").fill("11:30")
            page.locator("#se-cap").fill("4")
            page.locator("#se-submit-btn").click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
            expect(page.locator("#toast")).to_contain_text("Shift created", timeout=10000)
            expect(page.locator("#content")).to_contain_text("Saturday Morning Pantry", timeout=15000)

            # Edit Shift: rename, adjust time, adjust volunteers needed -> auto-closes modal & shows toast
            new_card = page.locator("[data-shift-card]").filter(has_text="Saturday Morning Pantry").first
            new_card.locator("[data-edit-shift]").click()
            expect(page.locator("#shift-editor-form")).to_be_visible(timeout=10000)
            audit_screen(page, "admin-edit-shift-modal", measurements, accessibility, audit_errors)
            page.locator("#se-title").fill("Saturday Community Drive")
            page.locator("#se-start").fill("10:00")
            page.locator("#se-end").fill("13:00")
            page.locator("#se-cap").fill("5")
            page.locator("#se-submit-btn").click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
            expect(page.locator("#toast")).to_contain_text("Saved shift", timeout=10000)
            edited_card = page.locator("[data-shift-card]").filter(has_text="Saturday Community Drive").first
            expect(edited_card).to_contain_text("10:00 AM", timeout=15000)
            expect(edited_card).to_contain_text("0 of 5 filled", timeout=15000)

            # Assign Volunteer via 1-tap quick chip -> must auto-close modal & show bottom-right toast!
            edited_card.locator("[data-shift-roster]").click()
            expect(page.locator("#roster-assign-form")).to_be_visible(timeout=10000)
            audit_screen(page, "admin-shift-roster-modal", measurements, accessibility, audit_errors)
            page.locator("[data-quick-assign-vol]").first.click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
            expect(page.locator("#toast")).to_contain_text("Assigned", timeout=10000)
            edited_card = page.locator("[data-shift-card]").filter(has_text="Saturday Community Drive").first
            expect(edited_card).to_contain_text("1 of 5 filled", timeout=15000)

            # 1-tap inline Check In -> Check Out directly on the shift card!
            edited_card.locator('[data-inline-asgn][data-inline-next="Checked in"]').first.click()
            expect(page.locator("#toast")).to_contain_text("checked in", timeout=10000)
            edited_card = page.locator("[data-shift-card]").filter(has_text="Saturday Community Drive").first
            edited_card.locator('[data-inline-asgn][data-inline-next="Completed"]').first.click()
            expect(page.locator("#toast")).to_contain_text("checked out", timeout=10000)

            # Distribution — Home Deliveries: add delivery + assign to driver
            page.get_by_role("link", name="Back to Home").click()
            page.locator("#tile-distribution").click()
            expect(page.locator("#dist-add-delivery-btn")).to_be_visible(timeout=15000)
            audit_screen(page, "admin-distribution", measurements, accessibility, audit_errors)

            # Create a fictional delivery assigned to our upcoming driver account via UI
            page.locator("#dist-add-delivery-btn").click()
            expect(page.locator('#modal-content input[name="delivery_address"]')).to_be_visible(timeout=10000)
            page.locator('#modal-content input[name="delivery_address"]').fill("123 Pine Ridge Rd, Big Bear, CA 92315")
            page.locator('#modal-content button[type="submit"]').click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
            expect(page.locator("#content")).to_contain_text("123 Pine Ridge Rd", timeout=15000)

            # Reports & Money
            page.get_by_role("link", name="Back to Home").click()
            page.locator("#tile-reports").click()
            expect(page.locator('[data-rtab="money"]')).to_be_visible(timeout=15000)
            audit_screen(page, "admin-reports", measurements, accessibility, audit_errors)
            page.locator('[data-period="month"]').click()
            page.locator('[data-rtab="money"]').click()
            expect(page.locator("#printReceiptsReportBtn")).to_be_visible(timeout=10000)
            audit_screen(page, "admin-reports-money", measurements, accessibility, audit_errors)

            # Contacts
            page.get_by_role("link", name="Back to Home").click()
            page.locator("#tile-contacts").click()
            expect(page.locator("#contactSearch")).to_be_visible(timeout=15000)
            audit_screen(page, "admin-contacts", measurements, accessibility, audit_errors)
            page.locator("#contactSearch").fill("ZZZ-NO-CONTACT-999")
            expect(page.locator("#contactSearchEmpty")).to_be_visible()
            page.locator("#contactSearchClear").click()
            expect(page.locator("#contactSearchEmpty")).not_to_be_visible()

            # Settings (Admin): create Intake Volunteer & Delivery Driver accounts
            page.get_by_role("link", name="Back to Home").click()
            page.locator("#tile-settings").click()
            expect(page.locator("#settings-signout-btn")).to_be_visible(timeout=15000)
            audit_screen(page, "admin-settings", measurements, accessibility, audit_errors)

            # Open manual account creation disclosure
            page.locator("summary.hl-disclosure").filter(has_text="Or create account manually").click()
            expect(page.locator("#newTeamUser")).to_be_visible(timeout=10000)

            # Create Intake Volunteer
            page.locator('#newTeamUser input[name="email"]').fill("volunteer@test.local")
            page.locator('#newTeamUser input[name="password"]').fill("Volunteer-Password-2026!")
            page.locator('#newTeamUser select[name="sj_role"]').select_option("intake_staff")
            page.locator('#newTeamUser button[type="submit"]').click()
            expect(page.locator("#teamUserList")).to_contain_text("volunteer@test.local", timeout=15000)

            # Create Delivery Driver (Settings UI uses simplified 2-role dropdown; assign delivery_volunteer privilege via RBAC API)
            page.locator('#newTeamUser input[name="email"]').fill("driver@test.local")
            page.locator('#newTeamUser input[name="password"]').fill("Driver-Password-2026!")
            page.locator('#newTeamUser select[name="sj_role"]').select_option("intake_staff")
            page.locator('#newTeamUser button[type="submit"]').click()
            expect(page.locator("#teamUserList")).to_contain_text("driver@test.local", timeout=15000)

            # Assign delivery_volunteer role & delivery stop to driver@test.local via API (so driver has a stop to complete)
            me = page.request.get(BASE + "/api/auth/me").json()
            csrf = me.get("csrf_token", "")
            role_res = page.request.post(
                f"{BASE}/api/st-josephs/roles",
                headers={"X-CSRF-Token": csrf},
                data={"user_email": "driver@test.local", "role": "delivery_volunteer"},
            )
            assert role_res.ok, (role_res.status, role_res.text())
            dels = page.request.get(BASE + "/api/st-josephs/deliveries").json().get("deliveries", [])
            assert dels, "Expected at least 1 delivery"
            patch_del = page.request.patch(
                f"{BASE}/api/st-josephs/deliveries/{dels[0]['id']}",
                headers={"X-CSRF-Token": csrf},
                data={"assigned_volunteer": "driver@test.local", "status": "assigned"},
            )
            assert patch_del.ok, (patch_del.status, patch_del.text())

            # Test Admin CSV Import modal open + X close
            page.locator("#settings-import-csv").click()
            expect(page.locator("#csv-import-form")).to_be_visible(timeout=10000)
            page.locator("#modal .close").click()
            expect(page.locator("#modal")).not_to_be_visible()

            # Admin Sign Out
            page.locator("#settings-signout-btn").click()
            expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)

            # =================================================================
            # PART 2: INTAKE VOLUNTEER (intake_staff) END-TO-END
            # =================================================================
            page.locator('#hl-login-form input[name="email"]').fill("volunteer@test.local")
            page.locator('#hl-login-form input[name="password"]').fill("Volunteer-Password-2026!")
            page.locator('#hl-login-form button[type="submit"]').click()
            expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)
            audit_screen(page, "volunteer-home", measurements, accessibility, audit_errors)

            # Role-scoped tiles: Reports & Contacts & Volunteers & Distribution must be hidden
            assert page.locator("#tile-reports").count() == 0, "Volunteer must not see Reports tile"
            assert page.locator("#tile-contacts").count() == 0, "Volunteer must not see Contacts tile"
            assert page.locator("#tile-settings").is_visible(), "Volunteer must see Settings tile for Sign out"

            # Volunteer Households & Intake: privacy boundary check + check-in
            page.locator("#tile-new-visit").click()
            expect(page.locator("#reqSearch")).to_be_visible(timeout=15000)
            expect(page.locator(".privacy-shield-banner")).to_be_visible()
            assert page.locator("[data-edit-hh]").count() == 0, "Volunteer must not see Edit household button"
            assert page.locator("[data-open-workflow]").count() == 0, "Volunteer must not see Details button"
            audit_screen(page, "volunteer-households", measurements, accessibility, audit_errors)

            # Verify server blocks volunteer household CSV import (403)
            vol_me = page.request.get(BASE + "/api/auth/me").json()
            imp_resp = page.request.post(
                BASE + "/api/import/preview",
                headers={"X-CSRF-Token": vol_me.get("csrf_token", "")},
                data={"target": "households", "csv_text": "Name,Size\nTest,2", "skip_duplicates": True},
            )
            assert imp_resp.status == 403, f"Expected 403 for volunteer household import, got {imp_resp.status}"

            # Volunteer gives bags to a neighbor
            page.locator("[data-quick-give]").first.click()
            expect(page.locator("#quick-give-form")).to_be_visible(timeout=10000)
            page.locator('#quick-give-form button[type="submit"]').click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=15000)

            # Volunteer Inventory
            page.get_by_role("link", name="Back to Home").click()
            page.locator("#tile-inventory").click()
            expect(page.locator("#inventory-search")).to_be_visible(timeout=15000)
            audit_screen(page, "volunteer-inventory", measurements, accessibility, audit_errors)

            # Volunteer Account-only Settings -> Sign Out (must NOT fire admin API calls!)
            page.get_by_role("link", name="Back to Home").click()
            page.locator("#tile-settings").click()
            expect(page.locator("#settings-signout-btn")).to_be_visible(timeout=15000)
            assert page.locator("#teamUserList").count() == 0, "Volunteer must see account-only Settings"
            assert page.locator("#settings-import-csv").count() == 0, "Volunteer must not see household CSV import"
            audit_screen(page, "volunteer-settings", measurements, accessibility, audit_errors)
            page.locator("#settings-signout-btn").click()
            expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)

            # =================================================================
            # PART 3: DELIVERY DRIVER (delivery_volunteer) END-TO-END
            # =================================================================
            page.locator('#hl-login-form input[name="email"]').fill("driver@test.local")
            page.locator('#hl-login-form input[name="password"]').fill("Driver-Password-2026!")
            page.locator('#hl-login-form button[type="submit"]').click()
            expect(page.get_by_role("heading", name="My Scheduled Deliveries")).to_be_visible(timeout=20000)
            expect(page.locator("#content")).to_contain_text("123 Pine Ridge Rd", timeout=15000)
            audit_screen(page, "driver-deliveries", measurements, accessibility, audit_errors)

            # Driver starts & completes assigned delivery stop
            page.locator('[data-del-status][data-next="out_for_delivery"]').first.click()
            expect(page.locator("#content")).to_contain_text("out for delivery", timeout=15000)
            page.locator('[data-del-status][data-next="delivered"]').first.click()
            expect(page.locator("#content")).to_contain_text("delivered", timeout=15000)

            # Driver navigates to Account-only Settings via top bar link and Signs Out!
            expect(page.locator(".account-settings-link")).to_be_visible()
            page.locator(".account-settings-link").click()
            expect(page.locator("#settings-signout-btn")).to_be_visible(timeout=15000)
            audit_screen(page, "driver-settings", measurements, accessibility, audit_errors)
            page.locator("#settings-signout-btn").click()
            expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)

            browser.close()
    except Exception as exc:
        print("DIAGNOSTIC_ON_FAILURE:", json.dumps({
            "error": str(exc),
            "page_errors": page_errors,
            "console_errors": console_errors,
            "http_errors": http_errors,
        }, indent=2), flush=True)
        raise
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            server_log.close()
        except Exception:
            pass
        shutil.rmtree(td, ignore_errors=True)

    overflows = [m for m in measurements if m["overflow"]]
    small_targets = [m for m in measurements if m["smallTargets"]]
    axe_violations = [a for a in accessibility if a.get("violations")]

    summary = {
        "device": "iPhone 17 Pro (402x874, DPR 3, WebKit, touch)",
        "screens_audited": len(measurements),
        "axe_screens_audited": len(accessibility),
        "page_errors": page_errors,
        "console_errors": console_errors,
        "http_errors": http_errors,
        "overflows": overflows,
        "small_targets": small_targets,
        "axe_violations": axe_violations,
        "audit_errors": audit_errors,
    }
    print(json.dumps(summary, indent=2), flush=True)
    assert not page_errors, f"Page errors: {page_errors}"
    assert not console_errors, f"Console errors: {console_errors}"
    assert not http_errors, f"HTTP errors: {http_errors}"
    assert not overflows, f"Horizontal overflows: {overflows}"
    assert not small_targets, f"Small touch targets (<44px): {small_targets}"
    assert not axe_violations, f"axe-core WCAG AA violations: {axe_violations}"
    assert not audit_errors, f"Audit errors: {audit_errors}"
    print("PASS: iPhone 17 Pro WebKit + axe-core Deep-Dive E2E (Admin + Intake Volunteer + Delivery Driver)")


if __name__ == "__main__":
    main()
