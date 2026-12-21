"""Full-site Playwright stress test for Harborlight (Desktop + Mobile).

Verifies:
- Zero console errors, zero page errors, zero 5xx/4xx HTTP errors
- Top-left Saint Joseph's logo & favicon
- Zero horizontal overflow on Desktop (1440x900) and Mobile (390x844)
- Holiday Drives completely removed
- Every tab on Distribution, Inventory, Volunteers, Reports stays active even after liveSync/focus (never snaps back to Tab 1)
- Record Expense & Receipt modal has Take Photo + Upload Photo buttons, saves to DB, appears in Receipts & Expenses Library, and CSV export works
- Mobile preview window (/static/mobile_preview.html) loads cleanly with interactive iframe
"""

import os
import subprocess
import sys
import time
import urllib.request
from playwright.sync_api import sync_playwright

PORT = 8767
BASE = f"http://127.0.0.1:{PORT}"


def start_server():
    env = os.environ.copy()
    env["AUTH_DISABLED"] = "true"
    env["APP_ENV"] = "development"
    env["DATABASE_URL"] = ""
    env["HARBORLIGHT_DB"] = os.path.join(os.path.dirname(__file__), "stress_test.db")
    if os.path.exists(env["HARBORLIGHT_DB"]):
        os.remove(env["HARBORLIGHT_DB"])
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
    for _ in range(40):
        try:
            with urllib.request.urlopen(f"{BASE}/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.25)
    proc.terminate()
    raise RuntimeError("Server failed to start")


def main():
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

            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("response", lambda r: http_errors.append(f"{r.status} {r.url}") if r.status >= 400 and "/auth/me" not in r.url else None)

            # 1. Load & sign in
            page.goto(BASE, wait_until="networkidle")
            if page.locator("input[name='email']").is_visible():
                page.fill("input[name='email']", "admin@harborlight.local")
                page.fill("input[name='password']", "HarborlightAdmin!2026")
                page.click("button[type='submit']")
                page.wait_for_selector(".bento-home", timeout=10000)

            # 2. Check logo & favicon
            logo = page.locator(".floating-brand-logo img")
            if not logo.is_visible():
                failures.append("Top-left Saint Joseph's logo not visible")
            fav = page.locator("link[rel='icon']").get_attribute("href")
            if "saint-josephs-logo.png" not in (fav or ""):
                failures.append(f"Favicon mismatch: {fav}")

            # 3. Check all routes & verify zero overflow + Holiday Drives removed
            routes = ["home", "households", "distribution", "inventory", "volunteers", "reports", "contacts", "settings"]
            for rt in routes:
                page.goto(f"{BASE}/#{rt}", wait_until="networkidle")
                page.wait_for_timeout(250)
                overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth + 2")
                if overflow:
                    failures.append(f"Desktop horizontal overflow on #{rt}")
                if "holiday drives" in page.content().lower():
                    failures.append(f"Holiday Drives still present on #{rt}")

            # 4. Tab persistence test across Distribution, Inventory, Volunteers, Reports (triggers focus/liveSync!)
            tab_checks = [
                ("distribution", "data-dtab", "rotating", "data-dpanel"),
                ("distribution", "data-dtab", "recent", "data-dpanel"),
                ("inventory", "data-itab", "expiring", "data-ipanel"),
                ("inventory", "data-itab", "needs", "data-ipanel"),
                ("volunteers", "data-vtab", "assign", "data-vpanel"),
                ("volunteers", "data-vtab", "directory", "data-vpanel"),
                ("reports", "data-rtab", "money", "data-rpanel"),
            ]
            for rt, tab_attr, tab_val, panel_attr in tab_checks:
                page.goto(f"{BASE}/#{rt}", wait_until="networkidle")
                page.wait_for_timeout(200)
                btn = page.locator(f"[{tab_attr}='{tab_val}']")
                if not btn.is_visible():
                    failures.append(f"Tab {tab_val} not visible on #{rt}")
                    continue
                btn.click()
                page.wait_for_timeout(150)
                # Trigger window focus (fires liveSync -> render()) and verify tab does NOT snap back!
                page.evaluate("window.dispatchEvent(new Event('focus'))")
                page.wait_for_timeout(400)
                cls = page.locator(f"[{tab_attr}='{tab_val}']").get_attribute("class") or ""
                is_hidden = page.locator(f"[{panel_attr}='{tab_val}']").is_hidden()
                if "is-active" not in cls or is_hidden:
                    failures.append(f"Tab {tab_val} on #{rt} snapped back after liveSync! class='{cls}' hidden={is_hidden}")

            # 5. Record Expense modal + Receipts Library + CSV download
            page.goto(f"{BASE}/#reports", wait_until="networkidle")
            page.wait_for_timeout(200)
            page.click("#rep-money-add")
            page.wait_for_selector("#sj-exp-form", timeout=5000)
            if not page.locator("#sj-btn-take-photo").is_visible() or not page.locator("#sj-btn-upload-photo").is_visible():
                failures.append("Take Photo / Upload Photo buttons missing in Record Expense modal")
            page.fill("#sj-exp-form input[name='vendor']", "Stater Bros Stress Test")
            page.fill("#sj-exp-form input[name='amount']", "42.50")
            page.click("#sj-exp-form button[type='submit']")
            page.wait_for_timeout(400)
            page.click("[data-rtab='money']")
            page.wait_for_timeout(200)
            if "Stater Bros Stress Test" not in page.content():
                failures.append("Saved expense did not appear in Receipts & Expenses Library")
            csv_status = page.evaluate("fetch('/api/st-josephs/expenses/export.csv').then(r => r.status)")
            if csv_status != 200:
                failures.append(f"Expenses CSV export returned {csv_status}")

            # 6. Mobile viewport (390x844) check across all routes
            page.set_viewport_size({"width": 390, "height": 844})
            for rt in routes:
                page.goto(f"{BASE}/#{rt}", wait_until="networkidle")
                page.wait_for_timeout(200)
                overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth + 2")
                if overflow:
                    failures.append(f"Mobile (390px) horizontal overflow on #{rt}")

            # 7. Mobile preview window check
            page.set_viewport_size({"width": 1280, "height": 960})
            page.goto(f"{BASE}/static/mobile_preview.html", wait_until="networkidle")
            page.wait_for_timeout(300)
            if not page.locator("#preview-frame").is_visible():
                failures.append("Mobile preview iframe not visible")

            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    print(f"FAILURES: {len(failures)}")
    for f in failures:
        print("  - FAIL:", f)
    print(f"CONSOLE_ERRORS: {len(console_errors)}")
    for e in console_errors:
        print("  - CONSOLE:", e)
    print(f"PAGE_ERRORS: {len(page_errors)}")
    for e in page_errors:
        print("  - PAGE:", e)
    print(f"HTTP_ERRORS: {len(http_errors)}")
    for e in http_errors:
        print("  - HTTP:", e)

    if failures or console_errors or page_errors or http_errors:
        sys.exit(1)
    print("ALL FULL-SITE STRESS TESTS PASSED (0 failures, 0 console errors, 0 page errors, 0 HTTP errors)!")


if __name__ == "__main__":
    main()
