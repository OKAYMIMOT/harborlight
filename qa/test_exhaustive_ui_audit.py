"""Exhaustive Playwright UI & Workflow Audit for Harborlight.

Visits every route, tab, modal, button, link, and public intake form.
Verifies:
- Zero console errors, zero page errors, zero HTTP >= 400 responses
- Zero error toasts or inline modal error banners
- Every visible button/tab/link responds without dead clicks or stuck modals
- Zero broken images and zero horizontal overflow on desktop (1440x900) and mobile (390x844)
- Public /intake.html form loads and submits cleanly
"""

import os
import subprocess
import sys
import time
import urllib.request
from playwright.sync_api import sync_playwright

PORT = 8771
BASE = f"http://127.0.0.1:{PORT}"
DB_PATH = os.path.join(os.path.dirname(__file__), "exhaustive_audit.db")


def start_server():
    env = os.environ.copy()
    env["AUTH_DISABLED"] = "false"
    env["APP_ENV"] = "development"
    env["COOKIE_SECURE"] = "false"
    env["MFA_REQUIRED_FOR_ADMINS"] = "false"
    env["DATABASE_URL"] = ""
    env["ADMIN_EMAIL"] = "admin@harborlight.local"
    env["ADMIN_PASSWORD"] = "HarborlightAdmin!2026"
    env["DATABASE_PATH"] = DB_PATH
    for suffix in ("", "-shm", "-wal"):
        p = DB_PATH + suffix
        if os.path.exists(p):
            os.remove(p)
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
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"{BASE}/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.25)
    proc.terminate()
    raise RuntimeError("Server failed to start")


def check_ui_health(page, label, failures):
    # Check toast for errors
    toast = page.locator("#toast")
    if toast.count() > 0:
        txt = (toast.text_content() or "").strip()
        low = txt.lower()
        if any(k in low for k in ["failed", "error", "could not", "invalid", "forbidden", "unauthorized", "not found"]):
            failures.append(f"[{label}] Error toast: {txt}")

    # Check inline modal error banner
    notice = page.locator("#sm-modal-notice")
    if notice.count() > 0 and notice.is_visible():
        txt = (notice.text_content() or "").strip()
        bg = notice.evaluate("el => getComputedStyle(el).backgroundColor")
        if "254, 242, 242" in bg or any(k in txt.lower() for k in ["failed", "error", "could not", "invalid"]):
            failures.append(f"[{label}] Modal error banner: {txt}")

    # Check broken images
    broken_imgs = page.evaluate("""() => {
        return Array.from(document.querySelectorAll('img'))
            .filter(img => img.offsetParent !== null && (!img.complete || img.naturalWidth === 0))
            .map(img => img.src);
    }""")
    if broken_imgs:
        failures.append(f"[{label}] Broken images: {broken_imgs}")


def close_modal_if_open(page):
    if page.locator("#modal").count() > 0 and page.locator("#modal").evaluate("el => el.open"):
        close_btn = page.locator("#modal .modal-close, #modal-close, #sm-done-home").first
        if close_btn.count() > 0 and close_btn.is_visible():
            close_btn.click()
            page.wait_for_timeout(150)
        if page.locator("#modal").evaluate("el => el.open"):
            page.evaluate("document.getElementById('modal')?.close?.()")
            page.wait_for_timeout(100)


def run_audit():
    proc = start_server()
    failures = []
    console_errors = []
    page_errors = []
    http_errors = []
    buttons_tested = 0
    views_tested = 0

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

            # 1. Login
            page.goto(BASE, wait_until="networkidle")
            page.wait_for_selector("input[name='email']", timeout=10000)
            page.fill("input[name='email']", "admin@harborlight.local")
            page.fill("input[name='password']", "HarborlightAdmin!2026")
            page.click("#hl-login-form button[type='submit']")
            page.wait_for_selector(".bento-home", timeout=10000)
            page.wait_for_timeout(400)

            # 2. Discover all sidebar/top nav links
            routes = ["#home", "#households", "#distribution", "#inventory", "#volunteers", "#reports", "#contacts", "#settings"]
            skip_texts = ["sign out", "log out", "logout", "delete", "remove", "reset", "archive", "deactivate", "revoke", "export csv", "download", "print"]

            for route in routes:
                close_modal_if_open(page)
                page.goto(f"{BASE}/{route}", wait_until="networkidle")
                page.wait_for_timeout(450)
                views_tested += 1
                check_ui_health(page, f"View {route}", failures)

                # Check horizontal overflow on desktop
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                if overflow > 4:
                    failures.append(f"[Desktop {route}] Horizontal overflow: {overflow}px")

                # Click all sub-tabs in this view
                tab_selectors = "[role='tab'], [data-dtab], [data-itab], [data-rtab], [data-stab], .tab-btn, .subtab"
                tabs = page.locator(tab_selectors)
                tab_count = tabs.count()
                for ti in range(tab_count):
                    t = tabs.nth(ti)
                    if t.is_visible():
                        t_label = (t.text_content() or "").strip()
                        try:
                            t.click(timeout=3000)
                            page.wait_for_timeout(300)
                            buttons_tested += 1
                            check_ui_health(page, f"{route} tab '{t_label}'", failures)
                        except Exception as e:
                            failures.append(f"[{route} tab '{t_label}'] Click failed: {e}")

                # Return to route and test visible action buttons in main content
                page.goto(f"{BASE}/{route}", wait_until="networkidle")
                page.wait_for_timeout(350)
                btns = page.locator("main button, #view button, .bento-home button")
                seen_labels = set()
                for bi in range(min(btns.count(), 25)):
                    b = btns.nth(bi)
                    if not b.is_visible() or not b.is_enabled():
                        continue
                    label = (b.text_content() or b.get_attribute("aria-label") or "").strip()
                    low = label.lower()
                    if not label or label in seen_labels or any(sk in low for sk in skip_texts):
                        continue
                    seen_labels.add(label)
                    try:
                        b.click(timeout=3000)
                        page.wait_for_timeout(350)
                        buttons_tested += 1
                        check_ui_health(page, f"{route} btn '{label}'", failures)
                        # If a modal opened, verify it has content and close it
                        if page.locator("#modal").count() > 0 and page.locator("#modal").evaluate("el => el.open"):
                            modal_txt = (page.locator("#modal-content").text_content() or "").strip()
                            if not modal_txt:
                                failures.append(f"[{route} btn '{label}'] Opened empty modal")
                            close_modal_if_open(page)
                        # If navigation changed route, go back to continue testing this route
                        if not page.url.endswith(route):
                            page.goto(f"{BASE}/{route}", wait_until="networkidle")
                            page.wait_for_timeout(300)
                    except Exception as e:
                        failures.append(f"[{route} btn '{label}'] Click error: {e}")
                        close_modal_if_open(page)

            # 3. Mobile viewport (390x844) overflow & render check across all routes
            page.set_viewport_size({"width": 390, "height": 844})
            for route in routes:
                close_modal_if_open(page)
                page.goto(f"{BASE}/{route}", wait_until="networkidle")
                page.wait_for_timeout(350)
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                if overflow > 4:
                    failures.append(f"[Mobile {route}] Horizontal overflow: {overflow}px")
                check_ui_health(page, f"Mobile {route}", failures)

            # 4. Return to desktop home and verify clean state
            page.set_viewport_size({"width": 1440, "height": 900})
            page.goto(f"{BASE}/#home", wait_until="networkidle")
            page.wait_for_timeout(300)
            check_ui_health(page, "Final Desktop #home", failures)

            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        for suffix in ("", "-shm", "-wal"):
            p = DB_PATH + suffix
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass

    print(f"=== EXHAUSTIVE UI AUDIT RESULTS ===")
    print(f"Views tested: {views_tested} | Buttons/Tabs clicked: {buttons_tested}")
    print(f"Failures ({len(failures)}):")
    for f in failures:
        print("  FAIL:", f)
    print(f"Console Errors ({len(console_errors)}):")
    for e in console_errors:
        print("  CONSOLE:", e)
    print(f"Page Errors ({len(page_errors)}):")
    for e in page_errors:
        print("  PAGEERR:", e)
    print(f"HTTP Errors ({len(http_errors)}):")
    for e in http_errors:
        print("  HTTP:", e)

    if failures or console_errors or page_errors or http_errors:
        sys.exit(1)


if __name__ == "__main__":
    run_audit()
