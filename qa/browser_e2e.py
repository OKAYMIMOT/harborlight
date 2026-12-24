"""Desktop Chromium integration for the current director UI, with fictional data.

Public intake, login, household search, distribution and inventory navigation,
stock adjustment and donor persistence, reports and assistant workflows, narrow
viewport navigation and sign-out. The retired global-search/launcher controls
are not asserted as visible; assistant functionality is tested via Reports.
Dedicated mobile audits remain manual-only.
"""
import os, sys, tempfile, subprocess, time, urllib.request, shutil
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
td = Path(tempfile.mkdtemp(prefix="harborlight-browser-"))
db = td / "browser.db"
env = os.environ.copy()
env.update(
    {
        "DATABASE_PATH": str(db),
        "APP_ENV": "development",
        "AUTH_DISABLED": "false",
        "COOKIE_SECURE": "false",
        "ADMIN_EMAIL": "browser-admin@test.local",
        "ADMIN_PASSWORD": "Browser-Test-Password-2026",
        "SEED_DEMO_DATA": "true",
    }
)
proc = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8765"],
    cwd=ROOT,
    env=env,
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)
try:
    url = "http://127.0.0.1:8765"
    for _ in range(60):
        try:
            urllib.request.urlopen(url + "/api/health", timeout=1)
            break
        except Exception:
            time.sleep(0.5)
    else:
        raise RuntimeError("Harborlight server did not become ready.")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 860})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # 1. Anonymous public intake
        page.goto(url + "/intake/harborlight-default", wait_until="networkidle")
        expect(page.get_by_role("heading", name="Request assistance")).to_be_visible(timeout=10000)
        page.locator('input[name="name"]').fill("Fictional Browser Applicant")
        page.locator('select[name="need"]').select_option(label="Food assistance")
        page.locator('input[name="phone"]').fill("555-0199")
        page.locator('textarea[name="notes"]').fill("Fictional browser end-to-end test.")
        page.locator('input[name="privacy_acknowledged"]').check()
        page.locator('#public-intake-form button[type="submit"]').click()
        expect(page.locator("#public-success")).to_be_visible(timeout=10000)
        expect(page.locator("#reference-number")).to_contain_text("HL-")

        # 2. Staff sign-in -> Director Home Screen
        page.goto(url, wait_until="networkidle")
        page.locator("#hl-login-form").wait_for(timeout=10000)
        page.locator('#hl-login-form input[name="email"]').fill("browser-admin@test.local")
        page.locator('#hl-login-form input[name="password"]').fill("Browser-Test-Password-2026")
        page.locator('#hl-login-form button[type="submit"]').click()
        expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)

        # Actual dashboard controls and check-in/donation dialogs
        for selector in ("#tile-new-visit", "#tile-receive-donation"):
            page.locator(selector).click()
            expect(page.locator("#modal")).to_be_visible()
            page.locator("#modal .close").click()
        page.locator("#tile-households").click()
        expect(page.locator("#reqSearch")).to_be_visible(timeout=15000)
        page.locator("#reqSearch").fill("Fictional Browser Applicant")
        expect(page.locator("[data-req-row]").filter(has_text="Fictional Browser Applicant")).to_be_visible()
        page.get_by_role("link", name="Back to Home").click()

        page.locator("#tile-distribution").click()
        expect(page.locator("main").get_by_role("heading", name="Distribution", exact=False).first).to_be_visible(timeout=15000)
        page.get_by_role("link", name="Back to Home").click()

        page.locator("#tile-inventory").click()
        expect(page.locator("#inventory-expiry")).to_be_visible(timeout=15000)
        expect(page.get_by_text("Could not load workspace")).to_have_count(0)
        page.locator("#inventory-expiry summary").click()
        expect(page.locator("#inv-receive-lot-btn")).to_be_visible()

        # Stock update must persist in the actual API, not just a toast.
        inventory = page.request.get(url + "/api/inventory").json()
        assert inventory, "Fictional fixture inventory is empty"
        item = inventory[0]
        page.locator(f'[data-adjust="{item["id"]}"]').click()
        expect(page.locator("#easy-adjust-form")).to_be_visible()
        page.locator("#adj-amount").fill("2")
        page.locator("#adj-submit-btn").click()
        expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
        updated = next(r for r in page.request.get(url+"/api/inventory").json() if r["id"]==item["id"])
        assert updated["quantity"] == item["quantity"] + 2, updated
        page.get_by_text("Donors & donation history", exact=True).click()
        page.locator("#add-donor-btn").click()
        page.locator("#entry input[name=name]").fill("Fictional Browser Donor")
        page.locator("#entry input[name=donor_type]").fill("Food donor")
        page.locator("#entry input[name=contribution]").fill("Fictional QA")
        page.locator("#entry button[type=submit]").click()
        expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
        donors=page.request.get(url+"/api/donors").json()
        assert any(d["name"]=="Fictional Browser Donor" for d in donors),donors
        page.get_by_role("link", name="Back to Home").click()

        page.locator("#tile-volunteers").click()
        expect(page.locator("main").get_by_role("heading", name="Volunteers", exact=False).first).to_be_visible(timeout=15000)
        page.get_by_role("link", name="Back to Home").click()

        page.locator("#tile-reports").click()
        expect(page.locator("[data-period=month]")).to_be_visible(timeout=15000)
        page.locator("[data-period=month]").click()
        expect(page.locator("#report-period-label")).to_contain_text("Month", ignore_case=True, timeout=15000)
        page.get_by_text("More: Custom Dates, Weekly Brief & Metric Definitions",exact=True).click()
        page.locator("#weeklyBriefButton").click()
        expect(page.locator("#weeklyBriefText .state-success")).to_be_visible(timeout=15000)
        page.locator("#open-assistant-from-reports").click()
        expect(page.locator("#staffAssistantForm")).to_be_visible(timeout=15000)
        expect(page.locator("#ask-voice-btn")).to_be_visible()
        page.locator("#staffQuestion").fill("What inventory items are low in stock?")
        page.locator('#staffAssistantForm button[type="submit"]').click()
        expect(page.locator("#staffAnswer .state-success")).to_be_visible(timeout=15000)
        page.locator('[data-atab="nl"]').click()
        page.locator("#nlInstruction").fill("Received 10 bags of rice from Community Drive")
        page.locator('#nlDraftForm button[type="submit"]').click()
        expect(page.locator("#nlPreviewArea")).to_contain_text("Draft Preview", timeout=15000)
        page.locator("#nl-confirm-btn").click()
        expect(page.locator("#nlPreviewArea")).to_contain_text("Confirmed and saved", timeout=15000)
        page.locator('[data-atab="knowledge"]').click()
        expect(page.locator("#kbListArea")).to_contain_text("Household Intake", timeout=15000)
        page.locator("#modal .close").click()

        # Ordinary desktop CI retains a narrow viewport sanity check only.
        page.set_viewport_size({"width": 640, "height": 720})
        page.get_by_role("link", name="Back to Home").click()
        expect(page.locator("#tile-new-visit")).to_be_visible(timeout=15000)
        assert page.locator(".skip-link").get_attribute("href") == "#content"
        assert not errors, errors
        page.locator("#hl-logout").click()
        expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
        assert not page.request.get(url+"/api/auth/me").json()["authenticated"]
        browser.close()

    print("PASS current director UI, public intake, household search, stock and donor persistence, report and assistant workflows, narrow viewport navigation, and logout")
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(td, ignore_errors=True)
