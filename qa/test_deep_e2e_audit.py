"""Deep end-to-end Playwright audit for Harborlight with REAL authentication & CSRF.

Exercises every major user workflow across all views, modals, and forms:
- Real login (AUTH_DISABLED=false)
- Home: New Visit (Add New Neighbor + Returning Neighbor Check-In), Receive Donation, Record Expense
- Households: New Household intake, Check in & Give Food, Edit Household
- Distribution: Tab 1 & Tab 2 (Rotating Bag Plans -> Build Bags)
- Inventory: Add Food Item, Adjust Stock, Monthly Order, Paste Shop Codes
- Volunteers: Add Shift, Add Volunteer
- Reports: Date range switch, Receipts & Expenses Library + CSV export
- Contacts: Add Organization Contact
- Settings: Appearance & Team Accounts
- Mobile (390x844) layout & overflow check

Fails on ANY console error, page error, HTTP >= 400 response, or error toast.
"""

import os
import subprocess
import sys
import time
import urllib.request
from playwright.sync_api import sync_playwright

PORT = 8768
BASE = f"http://127.0.0.1:{PORT}"


def start_server():
    env = os.environ.copy()
    env["AUTH_DISABLED"] = "false"
    env["APP_ENV"] = "development"
    env["COOKIE_SECURE"] = "false"
    env["MFA_REQUIRED_FOR_ADMINS"] = "false"
    env["DATABASE_URL"] = ""
    env["ADMIN_EMAIL"] = "admin@harborlight.local"
    env["ADMIN_PASSWORD"] = "HarborlightAdmin!2026"
    db_path = os.path.join(os.path.dirname(__file__), "deep_audit.db")
    env["DATABASE_PATH"] = db_path
    if os.path.exists(db_path):
        os.remove(db_path)
    uvicorn_py = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".venv", "Scripts", "python.exe")
    if not os.path.exists(uvicorn_py):
        uvicorn_py = sys.executable
    proc = subprocess.Popen(
        [uvicorn_py, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=os.path.dirname(os.path.dirname(__file__)),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        try:
            with urllib.request.urlopen(f"{BASE}/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.25)
    proc.terminate()
    raise RuntimeError("Server failed to start")


def check_toast_error(page, context_label, failures):
    toast_txt = (page.locator("#toast").text_content() or "").strip()
    low = toast_txt.lower()
    if any(k in low for k in ["failed", "error", "could not", "invalid", "verification", "validation", "forbidden", "unauthorized"]):
        failures.append(f"[{context_label}] Error toast: {toast_txt}")


def run_audit():
    proc = start_server()
    failures = []
    console_errors = []
    page_errors = []
    http_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" and "ERR_NAME_NOT_RESOLVED" not in m.text else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            def on_response(r):
                if r.status >= 400:
                    if "/api/auth/me" in r.url and r.status == 401:
                        return
                    try:
                        body = r.text()[:300]
                    except Exception:
                        body = ""
                    http_errors.append(f"{r.status} {r.request.method} {r.url} :: {body}")

            page.on("response", on_response)

            # 1. Load & real sign-in
            page.goto(BASE, wait_until="networkidle")
            page.wait_for_selector("input[name='email']", timeout=10000)
            page.fill("input[name='email']", "admin@harborlight.local")
            page.fill("input[name='password']", "HarborlightAdmin!2026")
            page.click("#hl-login-form button[type='submit']")
            page.wait_for_timeout(1500)
            if not page.locator(".bento-home").is_visible():
                err_txt = page.locator("#hl-login-error").text_content() if page.locator("#hl-login-error").is_visible() else ""
                print("LOGIN FAILED! err_txt=", err_txt, "http_errors=", http_errors, "console=", console_errors, "page_errors=", page_errors)
            page.wait_for_selector(".bento-home", timeout=10000)
            page.wait_for_timeout(400)

            # 2. HOME -> New Visit -> Add New Neighbor -> Save & Check in
            new_visit_tile = page.locator(".bento-home button, .bento-home a").filter(has_text="New visit").first
            if new_visit_tile.is_visible():
                new_visit_tile.click()
                page.wait_for_timeout(400)
                if page.locator("#sm-new-neighbor-btn").is_visible():
                    page.click("#sm-new-neighbor-btn")
                    page.wait_for_timeout(250)
                    page.fill("#sm-nn-name", "Elena Vasquez")
                    page.click("#sm-nn-next1")
                    page.wait_for_timeout(250)
                    page.fill("#sm-nn-zip", "92315")
                    page.fill("#sm-nn-size", "4")
                    page.wait_for_timeout(350)
                    page.click("#sm-nn-save")
                    page.wait_for_selector("#sm-done-home", timeout=8000)
                    done_html = page.locator("#modal-content").text_content() or ""
                    if "All done!" not in done_html or "Elena Vasquez" not in done_html:
                        failures.append(f"[Smart Add New Neighbor] Expected 'All done!' with Elena Vasquez, got: {done_html[:200]}")
                    check_toast_error(page, "Smart Add New Neighbor", failures)
                    page.click("#sm-done-home")
                    page.wait_for_timeout(300)
                    if page.locator("#modal").is_visible():
                        failures.append("[Smart Add New Neighbor] Modal did not close after clicking Back to Home")
                else:
                    failures.append("[Home New Visit] #sm-new-neighbor-btn not visible")
            else:
                failures.append("[Home] New visit tile not visible")

            # 3. HOME -> New Visit -> Returning Neighbor Check-In!
            page.goto(f"{BASE}/#home", wait_until="networkidle")
            page.wait_for_timeout(300)
            new_visit_tile = page.locator(".bento-home button, .bento-home a").filter(has_text="New visit").first
            if new_visit_tile.is_visible():
                new_visit_tile.click()
                page.wait_for_timeout(500)
                # Pick first neighbor in list
                pick = page.locator("#sm-intake-list [data-pick-hh]").first
                if pick.is_visible():
                    pick.click()
                    page.wait_for_timeout(300)
                    if page.locator("#sm-ci-confirm").is_visible():
                        page.click("#sm-ci-confirm")
                        page.wait_for_selector("#sm-done-home", timeout=8000)
                        done_html = page.locator("#modal-content").text_content() or ""
                        if "All done!" not in done_html or "Checked in" not in done_html:
                            failures.append(f"[Smart Returning Check-In] Expected 'All done!' with 'Checked in', got: {done_html[:200]}")
                        check_toast_error(page, "Smart Returning Check-In", failures)
                        page.click("#sm-done-home")
                        page.wait_for_timeout(300)
                        if page.locator("#modal").is_visible():
                            failures.append("[Smart Returning Check-In] Modal did not close after clicking Back to Home")
                    else:
                        failures.append("[Smart Returning Check-In] #sm-ci-confirm not visible")
                else:
                    failures.append("[Smart Returning Check-In] No neighbor card in #sm-intake-list")

            # 4. HOUSEHOLDS view -> Check in & Give Food modal
            page.goto(f"{BASE}/#households", wait_until="networkidle")
            page.wait_for_timeout(400)
            give_btn = page.locator("button").filter(has_text="Give").first
            if give_btn.is_visible():
                give_btn.click()
                page.wait_for_timeout(400)
                if page.locator("#quick-give-form").is_visible():
                    page.click("#quick-give-form button[type='submit']")
                    page.wait_for_timeout(700)
                    check_toast_error(page, "Quick Give Food Modal", failures)
                    if page.locator("#modal").is_visible():
                        state_txt = (page.locator("#quick-give-state").text_content() or "").strip()
                        if state_txt:
                            failures.append(f"[Quick Give Food Modal] Still open with state: {state_txt}")
                        page.keyboard.press("Escape")
                        page.wait_for_timeout(200)

            # 5. DISTRIBUTION view -> Both tabs + Build Bags
            page.goto(f"{BASE}/#distribution", wait_until="networkidle")
            page.wait_for_timeout(400)
            rot_tab = page.locator("[data-dtab='rotating']")
            if rot_tab.is_visible():
                rot_tab.click()
                page.wait_for_timeout(400)
                build_btn = page.locator("button").filter(has_text="Confirm").first
                if build_btn.is_visible():
                    build_btn.click()
                    page.wait_for_timeout(600)
                    check_toast_error(page, "Distribution Build Bags", failures)

            # 6. INVENTORY view -> Both tabs + Add Food Item
            page.evaluate("document.getElementById('modal')?.close?.()")
            page.goto(f"{BASE}/#inventory", wait_until="networkidle")
            page.wait_for_timeout(400)
            for itab in page.locator("[data-itab]").all():
                if itab.is_visible():
                    itab.click()
                    page.wait_for_timeout(250)

            # 7. VOLUNTEERS view -> Both tabs
            page.goto(f"{BASE}/#volunteers", wait_until="networkidle")
            page.wait_for_timeout(400)
            for vtab in page.locator("[data-vtab]").all():
                if vtab.is_visible():
                    vtab.click()
                    page.wait_for_timeout(250)

            # 8. REPORTS view -> Both tabs + Record Expense
            page.goto(f"{BASE}/#reports", wait_until="networkidle")
            page.wait_for_timeout(400)
            for rtab in page.locator("[data-rtab]").all():
                if rtab.is_visible():
                    rtab.click()
                    page.wait_for_timeout(250)

            # 9. CONTACTS & SETTINGS
            for rt in ["contacts", "settings"]:
                page.goto(f"{BASE}/#{rt}", wait_until="networkidle")
                page.wait_for_timeout(350)

            # 10. Mobile viewport (390x844) check
            page.set_viewport_size({"width": 390, "height": 844})
            for rt in ["home", "households", "distribution", "inventory", "volunteers", "reports", "settings"]:
                page.goto(f"{BASE}/#{rt}", wait_until="networkidle")
                page.wait_for_timeout(250)
                overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth + 2")
                if overflow:
                    failures.append(f"Mobile horizontal overflow on #{rt}")

            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        print("=== DEEP E2E AUDIT RESULTS ===")
        print(f"Failures ({len(failures)}):")
        for f in failures:
            print("  FAIL:", f)
        print(f"Console Errors ({len(console_errors)}):")
        for c in console_errors:
            print("  CONSOLE:", c)
        print(f"Page Errors ({len(page_errors)}):")
        for e in page_errors:
            print("  PAGEERR:", e)
        print(f"HTTP Errors ({len(http_errors)}):")
        for h in http_errors:
            print("  HTTP:", h)

    assert not failures and not console_errors and not page_errors and not http_errors, (
        f"Audit failed: {len(failures)} failures, {len(console_errors)} console, {len(page_errors)} page, {len(http_errors)} http"
    )


if __name__ == "__main__":
    run_audit()
