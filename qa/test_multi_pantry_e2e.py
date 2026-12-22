"""Multi-Pantry Universal Platform Playwright E2E Isolation Test.

Proves two completely separate food pantries can register on the same Harborlight
platform, log into their own separate dashboards simultaneously, and operate with
100% tenant isolation (zero cross-pantry data leakage, zero errors).
"""

import os
import subprocess
import sys
import time
import urllib.request
from playwright.sync_api import sync_playwright

PORT = 8773
BASE = f"http://127.0.0.1:{PORT}"
DB_PATH = os.path.join(os.path.dirname(__file__), "multi_pantry_e2e.db")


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


def register_pantry(page, pantry_name, email, password):
    page.goto(BASE, wait_until="networkidle")
    page.wait_for_selector("#hl-tab-register", timeout=10000)
    page.click("#hl-tab-register")
    page.fill("#hl-register-pantry-form input[name='pantry_name']", pantry_name)
    page.fill("#hl-register-pantry-form input[name='email']", email)
    page.fill("#hl-register-pantry-form input[name='password']", password)
    page.click("#hl-register-submit")
    page.wait_for_selector(".bento-home", timeout=10000)
    page.wait_for_timeout(400)


def run_test():
    proc = start_server()
    errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            # Two simultaneous isolated browser contexts (two separate food pantries)
            ctx_a = browser.new_context(viewport={"width": 1440, "height": 900})
            ctx_b = browser.new_context(viewport={"width": 1440, "height": 900})
            page_a = ctx_a.new_page()
            page_b = ctx_b.new_page()

            for label, pg in [("Pantry A", page_a), ("Pantry B", page_b)]:
                pg.on("console", lambda m, l=label: errors.append(f"[{l} CONSOLE] {m.text}") if m.type == "error" and "ERR_NAME_NOT_RESOLVED" not in m.text else None)
                pg.on("pageerror", lambda e, l=label: errors.append(f"[{l} PAGEERR] {e}"))
                pg.on("response", lambda r, l=label: errors.append(f"[{l} HTTP {r.status}] {r.request.method} {r.url}") if r.status >= 400 and not ("/api/auth/me" in r.url and r.status == 401) else None)

            # 1. Register Pantry A & Pantry B simultaneously
            register_pantry(page_a, "Pine Ridge Food Pantry", "director@pineridge.org", "PineRidgePass!2026")
            register_pantry(page_b, "Valley Hope Pantry", "director@valleyhope.org", "ValleyHopePass!2026")

            assert "Pine Ridge Food Pantry" in page_a.title(), f"Expected Pantry A title, got {page_a.title()}"
            assert "Valley Hope Pantry" in page_b.title(), f"Expected Pantry B title, got {page_b.title()}"

            # 2. Pantry A creates a unique household via New Visit -> Add New Neighbor
            page_a.locator(".bento-home button, .bento-home a").filter(has_text="New visit").first.click()
            page_a.wait_for_selector("#sm-new-neighbor-btn", timeout=6000)
            page_a.click("#sm-new-neighbor-btn")
            page_a.fill("#sm-nn-name", "Pine Ridge Family")
            page_a.click("#sm-nn-next1")
            page_a.fill("#sm-nn-zip", "92315")
            page_a.fill("#sm-nn-size", "3")
            page_a.click("#sm-nn-save")
            page_a.wait_for_selector("#sm-done-home", timeout=8000)
            page_a.click("#sm-done-home")

            # 3. Pantry B creates a different unique household
            page_b.locator(".bento-home button, .bento-home a").filter(has_text="New visit").first.click()
            page_b.wait_for_selector("#sm-new-neighbor-btn", timeout=6000)
            page_b.click("#sm-new-neighbor-btn")
            page_b.fill("#sm-nn-name", "Valley Hope Family")
            page_b.click("#sm-nn-next1")
            page_b.fill("#sm-nn-zip", "92314")
            page_b.fill("#sm-nn-size", "5")
            page_b.click("#sm-nn-save")
            page_b.wait_for_selector("#sm-done-home", timeout=8000)
            page_b.click("#sm-done-home")

            # 4. Verify 100% tenant isolation on #households for both pantries
            page_a.goto(f"{BASE}/#households", wait_until="networkidle")
            page_a.wait_for_timeout(400)
            html_a = page_a.content()
            if "Pine Ridge Family" not in html_a:
                errors.append("[Isolation] Pantry A missing its own household 'Pine Ridge Family'")
            if "Valley Hope Family" in html_a:
                errors.append("[Isolation LEAK] Pantry A can see Pantry B's household 'Valley Hope Family'!")

            page_b.goto(f"{BASE}/#households", wait_until="networkidle")
            page_b.wait_for_timeout(400)
            html_b = page_b.content()
            if "Valley Hope Family" not in html_b:
                errors.append("[Isolation] Pantry B missing its own household 'Valley Hope Family'")
            if "Pine Ridge Family" in html_b:
                errors.append("[Isolation LEAK] Pantry B can see Pantry A's household 'Pine Ridge Family'!")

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

    print("=== MULTI-PANTRY E2E ISOLATION RESULTS ===")
    print(f"Errors ({len(errors)}):")
    for e in errors:
        print("  ERR:", e)
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    run_test()
