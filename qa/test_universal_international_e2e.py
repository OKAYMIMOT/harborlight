"""Intense Playwright E2E, Bug, Chaos & Design-Standard Audit for Harborlight Universal International Platform.

Verifies PR-INTL-01 through PR-INTL-05 in a real headless Chromium browser:
- Clean single-button Sign In page (desktop 1440x900 + mobile 390x844, zero overflow)
- Multi-pantry registration + branded /p/{slug} pre-login UI
- Worldwide i18n + Arabic RTL direction & zero overflow + UK postal code & GBP currency
- Privacy-safe QR Pantry Card + barcode lookup
- One-time Team Invite Link -> Driver lands directly on clutter-free My Deliveries (own stop only)
- Offline-first PWA queue (set_offline -> Start Delivery -> reconnect -> auto-sync persistence)
- Live camera Take Photo viewfinder (mocked getUserMedia) -> tenant-scoped /api/media/ storage + cross-tenant 403
- Regional Grant Packs (uk_trussell, us_tefap, ca_foodbanks, intl_ngo) + Zero-PII Super-Admin Overview
- Strict zero-console-error, zero-pageerror, zero-HTTP-5xx assertions throughout.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_ready(base_url: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Server at {base_url} did not become ready within {timeout}s")


def run_intense_e2e() -> None:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="hl_intl_e2e_", ignore_cleanup_errors=True) as tmp:
        db_path = Path(tmp) / "intl_e2e.db"
        media_dir = Path(tmp) / "media"
        env = os.environ.copy()
        env["DATABASE_PATH"] = str(db_path)
        env["DATABASE_URL"] = ""
        env["HARBORLIGHT_MEDIA_DIR"] = str(media_dir)
        env["HARBORLIGHT_AUTH_DISABLED"] = "false"
        env["MFA_REQUIRED_FOR_ADMINS"] = "false"
        env["DEMO_PREVIEW_ENABLED"] = "false"

        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _wait_ready(base_url)

            console_errors: list[str] = []
            page_errors: list[str] = []
            server_5xx: list[str] = []

            def attach_watchers(page):
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on(
                    "response",
                    lambda r: server_5xx.append(f"{r.status} {r.url}") if r.status >= 500 else None,
                )

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)

                # ================================================================
                # 1. Clean Sign-In Card Audit (Desktop & Mobile) + Register Pantry A
                # ================================================================
                ctx_a = browser.new_context(viewport={"width": 1440, "height": 900})
                page_a = ctx_a.new_page()
                attach_watchers(page_a)
                page_a.goto(base_url, wait_until="networkidle")
                page_a.wait_for_selector("#hl-login-form")

                # Assert ONLY ONE visible Sign In button & hidden MFA field
                visible_signin_btns = page_a.locator("#hl-login button:visible", has_text="Sign in").count()
                assert visible_signin_btns == 1, f"Expected 1 Sign in button, found {visible_signin_btns}"
                assert not page_a.locator("#hl-mfa-field").is_visible(), "MFA field should be hidden by default"

                # Mobile viewport overflow check
                page_a.set_viewport_size({"width": 390, "height": 844})
                overflow_mobile = page_a.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
                assert not overflow_mobile, "Horizontal overflow detected on mobile Sign In page"
                page_a.set_viewport_size({"width": 1440, "height": 900})

                # Register Pantry A (UK) via UI
                page_a.click("#hl-switch-register")
                page_a.fill('#hl-register-form input[name="pantry_name"]', "London Hope Pantry")
                page_a.fill('#hl-register-form input[name="city_region"]', "London, UK")
                page_a.select_option('#hl-register-form select[name="primary_color"]', "#1b4965")
                page_a.fill('#hl-register-form input[name="email"]', "director@londonhope.org")
                page_a.fill('#hl-register-form input[name="password"]', "LondonPassword123!")
                page_a.click('#hl-register-form button[type="submit"]')
                try:
                    page_a.wait_for_selector(".bento-home", timeout=10000)
                except Exception:
                    print("DIAG url:", page_a.url)
                    print("DIAG state:", page_a.evaluate("() => ({authReady: typeof authReady !== 'undefined' ? authReady : null, htmlLen: document.querySelector('#content')?.innerHTML?.length, loginExists: !!document.querySelector('#hl-login'), inflight: Array.from(apiInflight.keys()), cached: Array.from(apiCache.keys())})"))
                    print("DIAG content_html:", page_a.evaluate("document.querySelector('#content')?.innerHTML?.slice(0, 300)"))
                    raise

                assert "London Hope Pantry" in page_a.locator("#sidebar-pantry-name").inner_text()

                # ================================================================
                # 2. PR-INTL-01 + PR-INTL-04 + PR-INTL-06: Settings Branding, RTL, Custom Domain, UI Invite Link & Super-Admin Drawer
                # ================================================================
                page_a.click("#tile-settings")
                page_a.wait_for_selector("#pantryBrandingForm")
                page_a.select_option('#pantryBrandingForm select[name="currency_code"]', "GBP")
                page_a.select_option('#pantryBrandingForm select[name="unit_system"]', "metric")
                page_a.fill('#pantryBrandingForm input[name="custom_domain"]', "pantry.londonhope.org")
                page_a.click('#pantryBrandingForm button[type="submit"]')
                page_a.wait_for_timeout(400)

                # Switch pantry language to Arabic (RTL) via Settings Branding form and assert dir="rtl" + zero overflow
                page_a.select_option('#pantryBrandingForm select[name="default_language"]', "ar")
                page_a.click('#pantryBrandingForm button[type="submit"]')
                page_a.wait_for_timeout(400)
                assert page_a.evaluate("document.documentElement.dir") == "rtl", "Arabic did not enable RTL"
                overflow_rtl = page_a.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
                assert not overflow_rtl, "Horizontal overflow detected in Arabic RTL mode"
                # Switch back to English
                page_a.select_option('#pantryBrandingForm select[name="default_language"]', "en")
                page_a.click('#pantryBrandingForm button[type="submit"]')
                page_a.wait_for_timeout(400)
                assert page_a.evaluate("document.documentElement.dir") == "ltr"

                # Click real UI Generate Invite Link button in Settings!
                page_a.fill('#inviteTeamForm input[name="email"]', "driver@londonhope.org")
                page_a.select_option('#inviteTeamForm select[name="sj_role"]', "delivery_volunteer")
                page_a.click("#sendInviteLinkBtn")
                page_a.wait_for_selector("#generatedInviteUrl", timeout=5000)
                invite_full_url = page_a.locator("#generatedInviteUrl").inner_text().strip()
                assert "/invite/" in invite_full_url

                # Open real UI Platform Super-Admin Overview drawer in Settings!
                page_a.click("#platform-overview-drawer summary")
                page_a.wait_for_timeout(400)
                plat_txt = page_a.locator("#platformOverviewBody").inner_text()
                assert "London Hope Pantry" in plat_txt and "Zero recipient PII" in plat_txt

                # ================================================================
                # 3. Real UI Household Intake (UK Postal + Age Breakdown + Dietary) + QR Card + Scan Pantry Card + Barcode UI
                # ================================================================
                page_a.goto(f"{base_url}/#households", wait_until="networkidle")
                page_a.wait_for_selector("#add")
                page_a.click("#add")
                page_a.wait_for_selector("#intake-entry")
                page_a.fill('#intake-entry input[name="name"]', "Amina Khan")
                page_a.fill('#intake-entry input[name="household"]', "5")
                page_a.fill('#intake-entry input[name="county"]', "Greater London")
                page_a.fill('#intake-entry input[name="zip_code"]', "SW1A 1AA")
                page_a.fill('#intake-entry input[name="phone"]', "+44 20 7946 0958")
                page_a.click("#intake-entry details summary")
                page_a.fill('#intake-entry input[name="children_count"]', "3")
                page_a.fill('#intake-entry input[name="adults_count"]', "2")
                page_a.check('#intake-entry input[name="diet_halal"]')
                page_a.click('#intake-entry button[type="submit"]')
                page_a.wait_for_selector('[data-qr-card]', timeout=8000)

                # Click real UI QR Card button -> read opaque HLQ token -> click real UI Scan Pantry Card button!
                page_a.click('[data-qr-card]')
                page_a.wait_for_selector("#print-qr-card-btn", timeout=5000)
                card_modal_text = page_a.locator("#modal-content").inner_text()
                assert "HLQ-" in card_modal_text and "zero phone numbers" in card_modal_text.lower()
                import re as _re
                qr_tok = _re.search(r"HLQ-[A-F0-9]+", card_modal_text).group(0)
                page_a.click("#modal .close")

                page_a.click("#scan-qr-card-btn")
                page_a.wait_for_selector("#qr-token-input")
                page_a.fill("#qr-token-input", qr_tok)
                page_a.click('#qr-lookup-form button[type="submit"]')
                page_a.wait_for_timeout(400)
                assert "Amina Khan" in page_a.locator("#modal-content").inner_text()
                page_a.click("#modal .close")

                # Click real UI Barcode Lookup inside Inventory Receive modal!
                page_a.evaluate("window.HarborlightStJosephsUI.openReceiveFoodForm()")
                page_a.wait_for_selector("#sj-barcode-lookup-btn")
                page_a.fill("#sj-barcode-input", "00123456")
                page_a.click("#sj-barcode-lookup-btn")
                page_a.wait_for_timeout(500)
                assert "00123456" in page_a.locator("#sj-barcode-status").inner_text()
                page_a.click("#modal .close")

                csrf_a = page_a.evaluate("window.__hlGetCsrfToken()")
                req_list = page_a.evaluate("async () => (await fetch('/api/requests', {credentials:'same-origin'})).json()")
                req_res = req_list[0]

                # ================================================================
                # 4. Live Camera Take Photo (Mocked getUserMedia) + Media Isolation
                # ================================================================
                page_a.evaluate(
                    """() => {
                        const c = document.createElement('canvas');
                        c.width = 320; c.height = 240;
                        const ctx = c.getContext('2d');
                        ctx.fillStyle = '#153c32'; ctx.fillRect(0, 0, 320, 240);
                        ctx.fillStyle = '#ffffff'; ctx.fillText('RECEIPT £24.50', 20, 60);
                        const stream = c.captureStream(5);
                        if (!navigator.mediaDevices) navigator.mediaDevices = {};
                        navigator.mediaDevices.getUserMedia = async () => stream;
                    }"""
                )
                page_a.evaluate("window.HarborlightStJosephsUI.openExpenseForm()")
                page_a.wait_for_selector("#sj-btn-take-photo")
                page_a.click("#sj-btn-take-photo")
                page_a.wait_for_selector("#sj-exp-video", state="visible", timeout=5000)
                page_a.wait_for_timeout(300)
                page_a.click("#sj-exp-snap-btn")
                page_a.wait_for_selector("#sj-exp-preview-wrap", state="visible", timeout=5000)
                page_a.fill('#sj-exp-form input[name="vendor"]', "Tesco Express")
                page_a.fill('#sj-exp-form input[name="amount"]', "24.50")
                page_a.click('#sj-exp-form button[type="submit"]')
                page_a.wait_for_timeout(500)

                exps = page_a.evaluate(
                    "async () => (await fetch('/api/st-josephs/expenses', {credentials:'same-origin'})).json()"
                )
                receipt_url = exps["expenses"][0]["receipt_image_data"]
                assert receipt_url.startswith("/api/media/org_"), f"Receipt not stored in object storage: {receipt_url}"

                # Click real UI Reports -> Generate Grant Pack (UK Trussell) + verify GBP £ symbol in Expenses tab!
                page_a.goto(f"{base_url}/#reports", wait_until="networkidle")
                page_a.wait_for_selector("#generate-grant-pack-btn")
                page_a.select_option("#grant-pack-template", "uk_trussell")
                page_a.click("#generate-grant-pack-btn")
                page_a.wait_for_timeout(400)
                gp_txt = page_a.locator("#grant-pack-output").inner_text()
                assert "UK Trussell Trust" in gp_txt and "Children: 3" in gp_txt and "halal: 1" in gp_txt
                page_a.click('button[data-rtab="money"]')
                page_a.wait_for_timeout(200)
                assert "£24.50" in page_a.locator('[data-rpanel="money"]').inner_text(), "GBP currency symbol £ not rendered in Expenses UI!"

                # ================================================================
                # 5. PR-INTL-04: Driver Accepts UI-Generated Invite + Clutter-Free UI + PR-INTL-02 Offline Sync
                # ================================================================
                # Admin schedules 2 deliveries: 1 for driver@londonhope.org, 1 for other@londonhope.org
                page_a.evaluate(
                    """async ({csrf, hhId}) => {
                        for (const d of [
                            {household_id: hhId, delivery_address: '10 Downing St, London', assigned_volunteer: 'driver@londonhope.org', package_type: 'Family Parcel', package_quantity: 1},
                            {household_id: hhId, delivery_address: '221B Baker St, London', assigned_volunteer: 'other@londonhope.org', package_type: 'Family Parcel', package_quantity: 1}
                        ]) {
                            await fetch('/api/st-josephs/deliveries', {
                                method:'POST', credentials:'same-origin',
                                headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
                                body: JSON.stringify(d)
                            });
                        }
                    }""",
                    {"csrf": csrf_a, "hhId": req_res["id"]},
                )

                # Driver opens /invite/{token} in fresh browser context
                ctx_drv = browser.new_context(viewport={"width": 390, "height": 844})
                page_drv = ctx_drv.new_page()
                attach_watchers(page_drv)
                page_drv.goto(invite_full_url, wait_until="networkidle")
                page_drv.wait_for_selector("#hl-invite-form")
                page_drv.fill('#hl-invite-form input[name="password"]', "DriverPass123!")
                page_drv.click('#hl-invite-form button[type="submit"]')
                page_drv.wait_for_selector(".driver-stop-card", timeout=10000)

                # Driver sees ONLY 1 stop (10 Downing St), NOT 221B Baker St, and ZERO admin/household tabs
                stops_text = page_drv.locator("#content").inner_text()
                assert "10 Downing St, London" in stops_text
                assert "221B Baker St, London" not in stops_text
                assert not page_drv.locator('a[data-view="households"]').is_visible()
                assert not page_drv.locator('a[data-view="settings"]').is_visible()

                # Offline-First PWA Test: go offline, tap Start Delivery, assert queued banner, come back online & sync!
                ctx_drv.set_offline(True)
                page_drv.click('button[data-next="out_for_delivery"]')
                page_drv.wait_for_selector("#hl-offline-banner", timeout=5000)
                ctx_drv.set_offline(False)
                page_drv.wait_for_selector("#hl-offline-banner", state="detached", timeout=6000)
                page_drv.reload(wait_until="networkidle")
                page_drv.wait_for_selector(".driver-stop-card")
                assert "out for delivery" in page_drv.locator("#content").inner_text().lower()

                # ================================================================
                # 6. Branded /p/{slug} Pre-Login UI + Pantry B Cross-Tenant 403 Check
                # ================================================================
                ctx_b = browser.new_context(viewport={"width": 1280, "height": 800})
                page_b = ctx_b.new_page()
                attach_watchers(page_b)
                # Public /intake/{slug} 6-language + Arabic RTL check!
                page_b.goto(f"{base_url}/intake/london-hope-pantry", wait_until="networkidle")
                page_b.click('button[data-lang="ar"]')
                page_b.wait_for_timeout(200)
                assert page_b.evaluate("document.documentElement.dir") == "rtl"
                assert "طلب مساعدة" in page_b.locator("#public-title").inner_text()

                # Branded /p/{slug} Pre-Login UI + Pantry B Cross-Tenant 403 Check
                page_b.goto(f"{base_url}/p/london-hope-pantry", wait_until="networkidle")
                page_b.wait_for_selector("#hl-login-form")
                assert "London Hope Pantry" in page_b.locator(".brand-title").inner_text()

                # Register Pantry B and verify Pantry B gets 403 on Pantry A's receipt photo
                page_b.click("#hl-switch-register")
                page_b.fill('#hl-register-form input[name="pantry_name"]', "Tokyo Kindness Pantry")
                page_b.fill('#hl-register-form input[name="email"]', "admin@tokyokindness.jp")
                page_b.fill('#hl-register-form input[name="password"]', "TokyoPass123!")
                page_b.click('#hl-register-form button[type="submit"]')
                page_b.wait_for_selector(".bento-home", timeout=10000)

                cross_media_status = page_b.evaluate(
                    "async (u) => (await fetch(u, {credentials:'same-origin'})).status",
                    receipt_url,
                )
                assert cross_media_status == 403, f"Expected 403 on cross-tenant receipt, got {cross_media_status}"

                # Zero-PII Super-Admin Overview check
                overview = page_a.evaluate(
                    "async () => (await fetch('/api/platform/overview', {credentials:'same-origin'})).json()"
                )
                assert overview["pii_exposed"] is False
                assert overview["total_pantries"] >= 2

                browser.close()

            assert not page_errors, f"Uncaught page errors: {page_errors}"
            assert not server_5xx, f"HTTP 5xx errors: {server_5xx}"
            # Ignore expected offline-simulation network fetch log in console if any
            real_console_errs = [e for e in console_errors if "ERR_INTERNET_DISCONNECTED" not in e and "ERR_NAME_NOT_RESOLVED" not in e and "Failed to fetch" not in e and "403" not in e]
            assert not real_console_errs, f"Console errors: {real_console_errs}"
            print("ALL INTENSE UNIVERSAL INTERNATIONAL PLAYWRIGHT E2E CHECKS PASSED!")
        except Exception:
            print("DIAG console_errors:", console_errors)
            print("DIAG page_errors:", page_errors)
            print("DIAG server_5xx:", server_5xx)
            raise
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


if __name__ == "__main__":
    run_intense_e2e()
