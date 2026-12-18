"""Local Chromium end-to-end test of the authenticated Harborlight Director-First workflow.
Run in CI after installing Playwright and Chromium. Uses fictional records and a temp DB.
Covers: public intake, login, Home daily briefing & attention queue, Global Search,
Universal Action Launcher, Grounded AI Assistant, NL Action preview + confirm,
Knowledge Center, Households, Distribution, Inventory & Stock Intelligence,
Volunteers, Reports (Today/Week/Month + Weekly Brief), Accessibility checks, and Sign-out.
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
        page.locator('input[name="email"]').fill("browser-admin@test.local")
        page.locator('input[name="password"]').fill("Browser-Test-Password-2026")
        page.locator('#hl-login-form button[type="submit"]').click()
        expect(page.locator("#page-title")).to_have_text("Home", timeout=10000)
        expect(page.locator("main")).to_contain_text("Welcome to Big Bear Food Pantry", timeout=10000)
        expect(page.locator("main")).to_contain_text("Today's Data-Grounded Briefing", timeout=10000)

        # 3. PR-03 Global Search (keyboard-accessible)
        search = page.locator("#global-search-input")
        search.fill("Fictional Browser")
        expect(page.locator("#global-search-results")).to_be_visible(timeout=10000)
        expect(page.locator("#global-search-results")).to_contain_text("Fictional Browser Applicant")
        search.press("Escape")

        # 4. PR-04 Universal Action Launcher ("What would you like to do?")
        page.locator("#universal-launcher-btn").click()
        expect(page.locator("#modal-title")).to_have_text("What would you like to do?", timeout=10000)
        page.locator("#ln-ask-ai").click()

        # 5. PR-05 Grounded AI Assistant + PR-08 Voice button presence
        expect(page.locator("#staffAssistantForm")).to_be_visible(timeout=10000)
        expect(page.locator("#ask-voice-btn")).to_be_visible()
        page.locator("#staffQuestion").fill("What inventory items are low in stock?")
        page.locator('#staffAssistantForm button[type="submit"]').click()
        expect(page.locator("#staffAnswer")).to_contain_text("Peanut butter", timeout=10000)

        # 6. PR-06 Natural-Language Actions (Preview -> Confirm)
        page.locator('[data-atab="nl"]').click()
        page.locator("#nlInstruction").fill("Received 10 bags of rice from Community Drive")
        page.locator('#nlDraftForm button[type="submit"]').click()
        expect(page.locator("#nlPreviewArea")).to_contain_text("Draft Preview", timeout=10000)
        page.locator("#nl-confirm-btn").click()
        expect(page.locator("#nlPreviewArea")).to_contain_text("Confirmed and saved", timeout=10000)

        # 7. PR-10 Knowledge Center
        page.locator('[data-atab="knowledge"]').click()
        expect(page.locator("#kbListArea")).to_contain_text("Household Intake", timeout=10000)
        page.locator("#modal .close").click()

        # 8. Primary Navigation Views (Households, Distribution, Inventory & Donations, Volunteers, Reports)
        page.locator('[data-view="households"]').click()
        expect(page.locator("#page-title")).to_have_text("Households", timeout=10000)
        expect(page.locator("main")).to_contain_text("Fictional Browser Applicant", timeout=10000)

        page.locator('[data-view="distribution"]').click()
        expect(page.locator("#page-title")).to_have_text("Distribution", timeout=10000)
        expect(page.locator("main")).to_contain_text("Record a Food Distribution", timeout=10000)

        page.locator('[data-view="inventory"]').click()
        expect(page.locator("#page-title")).to_have_text("Inventory & Donations", timeout=10000)
        expect(page.locator("main")).to_contain_text("Food Inventory & Stock Intelligence", timeout=10000)

        page.locator('[data-view="volunteers"]').click()
        expect(page.locator("#page-title")).to_have_text("Volunteers", timeout=10000)
        expect(page.locator("main")).to_contain_text("Shift Schedule", timeout=10000)

        page.locator('[data-view="reports"]').click()
        expect(page.locator("#page-title")).to_have_text("Reports", timeout=10000)
        page.locator('[data-period="month"]').click()
        expect(page.locator("#report-period-label")).to_contain_text("This Month", timeout=10000)
        page.locator("#weeklyBriefButton").click()
        expect(page.locator("#weeklyBriefText")).to_contain_text("Weekly operations snapshot", timeout=10000)

        # 9. Accessibility & 200% zoom reflow check (640px viewport simulates 200% zoom on 1280px)
        page.set_viewport_size({"width": 640, "height": 720})
        page.locator("#mobile-menu").click()
        page.locator('[data-view="home"]').click()
        expect(page.locator("#page-title")).to_have_text("Home", timeout=10000)
        skip_href = page.locator(".skip-link").get_attribute("href")
        assert skip_href == "#content", f"Expected skip link to #content, got {skip_href}"

        assert not errors, errors

        # 10. Sign out
        page.locator("#hl-logout").click()
        page.locator("#hl-login-form").wait_for(timeout=5000)
        browser.close()

    print(
        "PASS Chromium browser: public intake, login, Home briefing, Global Search, "
        "Action Launcher, Grounded AI Assistant, NL Draft Preview/Confirm, Knowledge Center, "
        "all 6 Director views, 200% zoom reflow, and sign-out."
    )
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(td, ignore_errors=True)
