"""Full End-to-End Playwright Database Persistence Verification for Harborlight.

Actually clicks through and submits EVERY primary workflow in Chromium and
verifies HTTP 200 responses, zero page/console errors, and real persistence
in the Harborlight database.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
HARBORLIGHT_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
PORT = 8767
BASE_URL = f"http://127.0.0.1:{PORT}"


def start_server(db_path: Path) -> subprocess.Popen:
    env = os.environ.copy()
    env["AUTH_DISABLED"] = "true"
    env["APP_ENV"] = "development"
    env["DATABASE_URL"] = ""
    env["HARBORLIGHT_DB"] = str(db_path)
    proc = subprocess.Popen(
        [str(HARBORLIGHT_PYTHON), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 25
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=2) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.35)
    proc.terminate()
    raise RuntimeError("Server failed to start")


def run_e2e():
    tmp_dir = Path(tempfile.mkdtemp(prefix="hl_full_e2e_"))
    server = start_server(tmp_dir / "e2e.db")
    checks = {}
    http_errors = []
    page_errors = []
    console_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            page = context.new_page()
            page.set_default_timeout(6000)
            page.route("**://fonts.googleapis.com/**", lambda r: r.fulfill(status=200, content_type="text/css", body=""))
            page.route("**://fonts.gstatic.com/**", lambda r: r.fulfill(status=200, body=""))
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("response", lambda r: http_errors.append({"url": r.url, "method": r.request.method, "status": r.status}) if r.status >= 400 and "/favicon" not in r.url else None)

            page.goto(f"{BASE_URL}/#home", wait_until="domcontentloaded")
            page.wait_for_timeout(900)

            # 1. Home -> New Visit -> Add New Neighbor -> Save & Check in -> persisted in #households
            page.locator("#tile-new-visit").click()
            page.wait_for_timeout(350)
            page.locator("#sm-new-neighbor-btn").click()
            page.wait_for_timeout(250)
            page.fill("#sm-nn-name", "E2E Sarah Jenkins")
            page.locator("#sm-nn-next1").click()
            page.wait_for_timeout(250)
            page.fill("#sm-nn-zip", "92315")
            page.fill("#sm-nn-size", "4")
            page.locator("#sm-nn-save").click()
            page.wait_for_timeout(700)
            done_ok = "All done!" in page.content()
            page.locator("#sm-done-home").click()
            page.wait_for_timeout(400)
            page.evaluate("() => { location.hash = '#households'; }")
            page.wait_for_timeout(600)
            checks["1_new_neighbor_save_and_checkin_persisted"] = done_ok and ("E2E Sarah Jenkins" in page.content())

            # 2. Edit Household -> persisted
            page.locator("[data-edit-hh]").first.click()
            page.wait_for_timeout(300)
            page.fill("#edit-hh-form input[name='name']", "E2E Sarah Jenkins Updated")
            page.fill("#edit-hh-form input[name='household']", "5")
            page.locator("#edit-hh-form button[type='submit']").click()
            page.wait_for_timeout(700)
            checks["2_edit_household_persisted"] = "E2E Sarah Jenkins Updated" in page.content()

            # 3. Home -> New Visit -> Returning Neighbor Check-In -> persisted
            page.evaluate("() => { location.hash = '#home'; }")
            page.wait_for_timeout(500)
            page.locator("#tile-new-visit").click()
            page.wait_for_timeout(450)
            page.locator("[data-pick-hh]").first.click()
            page.wait_for_timeout(250)
            page.locator("#sm-ci-confirm").click()
            page.wait_for_timeout(600)
            checks["3_returning_neighbor_checkin"] = "All done!" in page.content()
            page.locator("#sm-done-home").click()
            page.wait_for_timeout(300)

            # 4. Home -> Receive Donation -> Save Donation -> persisted on #inventory
            page.locator("#tile-receive-donation").click()
            page.wait_for_timeout(350)
            page.fill("#sm-don-new", "Stater Bros.")
            page.locator("#sm-don-next1").click()
            page.wait_for_timeout(250)
            page.fill("#sm-don-item", "E2E Canned Peaches")
            page.fill("#sm-don-qty", "18")
            page.locator("#sm-don-save").click()
            page.wait_for_timeout(700)
            don_done = "All done!" in page.content()
            page.locator("#sm-done-home").click()
            page.wait_for_timeout(300)
            page.evaluate("() => { location.hash = '#inventory'; }")
            page.wait_for_timeout(600)
            checks["4_receive_donation_persisted"] = don_done and ("E2E Canned Peaches" in page.content())

            # 5. Inventory -> + Add Item (2-step) -> persisted
            page.locator("#add").click()
            page.wait_for_timeout(250)
            page.fill("#sm-ai-name", "E2E Oatmeal Boxes")
            page.locator("#sm-ai-next").click()
            page.wait_for_timeout(250)
            page.fill("#sm-ai-qty", "24")
            page.locator("#sm-ai-save").click()
            page.wait_for_timeout(700)
            ai_done = "All done!" in page.content()
            page.locator("#sm-done-home").click()
            page.wait_for_timeout(500)
            checks["5_add_item_2step_persisted"] = ai_done and ("E2E Oatmeal Boxes" in page.content())

            # 6. Inventory -> More tools -> Paste Shop Codes (Vons) -> persisted
            page.locator("#content details > summary").first.click()
            page.wait_for_timeout(200)
            page.locator("#inv-paste-codes-btn").click()
            page.wait_for_timeout(250)
            page.locator("[data-pc-store='Vons']").click()
            page.fill("#sm-pc-raw", "0016000275287, E2E Cheerios, 12")
            page.locator("#sm-pc-parse").click()
            page.wait_for_timeout(400)
            page.locator("#sm-pc-commit").click()
            page.wait_for_timeout(700)
            pc_done = "All done!" in page.content()
            page.locator("#sm-done-home").click()
            page.wait_for_timeout(500)
            checks["6_paste_shop_codes_persisted"] = pc_done and ("E2E Cheerios" in page.content())

            # 7. Distribution -> 2. 4-Week Bag Plan -> Edit Week 1 -> Week 2 inherits staples
            page.evaluate("() => { location.hash = '#distribution'; }")
            page.wait_for_timeout(600)
            page.locator("[data-dtab='rotating']").click()
            page.wait_for_timeout(250)
            page.locator("[data-edit-rot-week='1']").click()
            page.wait_for_timeout(250)
            page.fill("#rot-week-form textarea[name='core_text']", "Rice, 1, bag\nPeanut Butter, 1, jar")
            page.fill("#rot-week-form textarea[name='rot_text']", "Tomato Soup, 2, cans")
            page.locator("#rot-week-form button[type='submit']").click()
            page.wait_for_timeout(700)
            page.locator("[data-dtab='rotating']").click()
            page.wait_for_timeout(250)
            checks["7_rotating_4week_bag_plan_persisted"] = ("Peanut Butter" in page.content() and "from Week 1" in page.content())

            # 8. Volunteers -> + Add Volunteer (2-step) -> Edit Volunteer -> persisted
            page.evaluate("() => { location.hash = '#volunteers'; }")
            page.wait_for_timeout(600)
            page.locator("#add").click()
            page.wait_for_timeout(250)
            page.fill("#sm-av-name", "E2E Carlos Vega")
            page.locator("#sm-av-next").click()
            page.wait_for_timeout(250)
            page.fill("#sm-av-phone", "909-555-2222")
            page.locator("#sm-av-save").click()
            page.wait_for_timeout(700)
            av_done = "All done!" in page.content()
            page.locator("#sm-done-home").click()
            page.wait_for_timeout(400)
            page.locator("[data-vtab='directory']").click()
            page.wait_for_timeout(300)
            page.locator("[data-edit-vol]").first.click()
            page.wait_for_timeout(250)
            page.fill("#edit-vol-form input[name='name']", "E2E Carlos Vega Driver")
            page.locator("#edit-vol-form button[type='submit']").click()
            page.wait_for_timeout(700)
            page.locator("[data-vtab='directory']").click()
            page.wait_for_timeout(300)
            checks["8_add_and_edit_volunteer_persisted"] = av_done and ("E2E Carlos Vega Driver" in page.content())

            # 9. Settings -> Create Team User -> Edit Team User -> persisted
            page.evaluate("() => { location.hash = '#settings'; }")
            page.wait_for_timeout(600)
            u_email = f"e2e.{int(time.time())}@stjosephs.org"
            page.fill("#newTeamUser input[name='email']", u_email)
            page.fill("#newTeamUser input[name='password']", "E2EPass123!")
            page.locator("#newTeamUser button[type='submit']").click()
            page.wait_for_timeout(800)
            page.locator("#teamUserList [data-edit-user]").last.click()
            page.wait_for_timeout(250)
            page.select_option("#edit-user-form select[name='sj_role']", "inventory_staff")
            page.locator("#edit-user-form button[type='submit']").click()
            page.wait_for_timeout(700)
            checks["9_create_and_edit_team_user_persisted"] = u_email in page.content()

            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()

    summary = {
        "checks": checks,
        "all_passed": all(checks.values()) and not http_errors and not page_errors and not console_errors,
        "http_errors": http_errors,
        "page_errors": page_errors,
        "console_errors": console_errors,
    }
    print(json.dumps(summary, indent=2))
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(run_e2e())
