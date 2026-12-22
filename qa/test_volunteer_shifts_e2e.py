"""
Playwright E2E test for Volunteer Shift Assignment, Check-In, Check-Out, and Cancellation.
Verifies full UI + backend persistence across reloads.
"""
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PORT = 8779
BASE = f"http://127.0.0.1:{PORT}"
DB_PATH = ROOT / "qa" / "volunteer_shifts_e2e.db"


def wait_for_server(url: str, timeout: float = 20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Server did not start at {url}")


def main():
    for ext in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + ext)
        if p.exists():
            p.unlink()

    env = os.environ.copy()
    env.update({
        "AUTH_DISABLED": "false",
        "APP_ENV": "development",
        "COOKIE_SECURE": "false",
        "MFA_REQUIRED_FOR_ADMINS": "false",
        "DATABASE_URL": "",
        "ADMIN_EMAIL": "admin@harborlight.local",
        "ADMIN_PASSWORD": "HarborlightAdmin!2026",
        "DATABASE_PATH": str(DB_PATH),
        "SEED_DEMO_DATA": "true",
        "DEMO_LOGIN_ENABLED": "true",
        "PYTHONUNBUFFERED": "1",
    })
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_server(f"{BASE}/")
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            console_errors = []
            page_errors = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" and "ERR_NAME_NOT_RESOLVED" not in m.text else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            # 1. Sign in as admin
            page.goto(BASE, wait_until="networkidle")
            page.wait_for_selector("#hl-login-form", timeout=10000)
            page.fill('#hl-login-form input[name="email"]', "admin@harborlight.local")
            page.fill('#hl-login-form input[name="password"]', "HarborlightAdmin!2026")
            page.click('#hl-login-form button[type="submit"]')
            page.wait_for_selector(".bento-home", timeout=10000)

            # 2. Navigate to Volunteers & Shifts
            page.goto(f"{BASE}/#volunteers", wait_until="networkidle")
            page.wait_for_selector("[data-shift-roster]", timeout=10000)

            # 3. Open Attendance modal for the first shift
            first_roster_btn = page.locator("[data-shift-roster]").first
            shift_id = first_roster_btn.get_attribute("data-shift-roster")
            first_roster_btn.click()
            page.wait_for_selector("#roster-assign-form", timeout=5000)

            # 4. Assign an available volunteer to the shift
            select = page.locator('#roster-assign-form select[name="person_id"]')
            options = select.locator("option").all()
            assert len(options) >= 2, f"Expected at least 1 assignable volunteer, found {len(options)-1}"
            vol1_val = options[1].get_attribute("value")
            vol1_label = options[1].inner_text().split(" (")[0].strip()
            select.select_option(vol1_val)
            page.locator("#roster-assign-btn").click()

            # Verify volunteer appears in roster with Assigned status
            vol1_row = page.locator("[data-roster-row]", has_text=vol1_label).first
            vol1_row.wait_for(state="visible", timeout=5000)
            assert "Assigned" in vol1_row.inner_text(), f"Expected Assigned status, got: {vol1_row.inner_text()}"

            # 5. Check In the volunteer
            vol1_row.locator('button[data-next="Checked in"]').click()
            vol1_row = page.locator("[data-roster-row]", has_text=vol1_label).first
            vol1_row.locator('button[data-next="Completed"]').wait_for(state="visible", timeout=5000)
            assert "Checked in" in vol1_row.inner_text(), f"Expected Checked in status, got: {vol1_row.inner_text()}"
            assert "In:" in vol1_row.inner_text(), f"Expected check-in timestamp, got: {vol1_row.inner_text()}"

            # 6. Check Out the volunteer
            vol1_row.locator('button[data-next="Completed"]').click()
            page.locator("[data-roster-row]", has_text=vol1_label).locator("text=Completed").wait_for(state="visible", timeout=5000)
            vol1_row = page.locator("[data-roster-row]", has_text=vol1_label).first
            assert "Completed" in vol1_row.inner_text(), f"Expected Completed status, got: {vol1_row.inner_text()}"
            assert "Out:" in vol1_row.inner_text(), f"Expected check-out timestamp, got: {vol1_row.inner_text()}"

            # 7. Assign a second volunteer and Cancel them
            select = page.locator('#roster-assign-form select[name="person_id"]')
            options2 = select.locator("option").all()
            if len(options2) >= 2:
                vol2_val = options2[1].get_attribute("value")
                vol2_label = options2[1].inner_text().split(" (")[0].strip()
                select.select_option(vol2_val)
                page.locator("#roster-assign-btn").click()
                vol2_row = page.locator("[data-roster-row]", has_text=vol2_label).first
                vol2_row.wait_for(state="visible", timeout=5000)

                vol2_row.locator('button[data-next="Cancelled"]').click()
                page.locator("[data-roster-row]", has_text=vol2_label).locator("text=Cancelled").wait_for(state="visible", timeout=5000)
                vol2_row = page.locator("[data-roster-row]", has_text=vol2_label).first
                assert "Cancelled" in vol2_row.inner_text(), f"Expected Cancelled status, got: {vol2_row.inner_text()}"

            # 8. Full page reload & verify backend persistence
            page.reload(wait_until="networkidle")
            page.wait_for_selector(f'[data-shift-roster="{shift_id}"]', timeout=10000)
            page.locator(f'[data-shift-roster="{shift_id}"]').click()
            page.wait_for_selector("#roster-assign-form", timeout=5000)
            reloaded_row = page.locator("[data-roster-row]", has_text=vol1_label).first
            assert "Completed" in reloaded_row.inner_text(), "Completed status did not persist after reload!"

            assert not console_errors, f"Console errors: {console_errors}"
            assert not page_errors, f"Page errors: {page_errors}"
            browser.close()
            print("PASS: Volunteer shift assign -> check-in -> check-out -> cancel -> reload persistence verified!")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    main()
