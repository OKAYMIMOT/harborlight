"""Desktop Chromium and mobile WebKit integration for the current director UI, with fictional data.

Public intake, login, household search, distribution and inventory navigation,
stock adjustment and donor persistence, reports and assistant workflows, narrow
viewport navigation and sign-out. The retired global-search/launcher controls
are not asserted as visible; assistant functionality is tested via Reports.
Runs desktop and iPhone 17 Pro portrait/landscape touch emulations.
All mutations use a fresh fictional local SQLite database per profile.
"""
import os, sys, tempfile, subprocess, time, urllib.request, shutil
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {
    "desktop": (1280, 860),
    "iphone17pro-portrait": (402, 874),
    "iphone17pro-landscape": (874, 402),
}
profile = os.environ.get("HARBORLIGHT_BROWSER_PROFILE")
if not profile:
    failures = []
    for selected in PROFILES:
        child_env = dict(os.environ, HARBORLIGHT_BROWSER_PROFILE=selected)
        run = subprocess.run([sys.executable, __file__], cwd=ROOT, env=child_env)
        if run.returncode:
            failures.append(selected)
    if failures:
        raise SystemExit("Failed browser profiles: " + ", ".join(failures))
    sys.exit(0)
assert profile in PROFILES, profile
is_mobile = profile.startswith("iphone17pro")
width, height = PROFILES[profile]
print("RUN_BROWSER_PROFILE", profile, width, height, flush=True)
td = Path(tempfile.mkdtemp(prefix="harborlight-browser-"))
db = td / "browser.db"
env = os.environ.copy()
env.pop("DATABASE_URL", None)  # Never target a configured PostgreSQL/production database.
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
        engine = os.getenv("HARBORLIGHT_BROWSER_ENGINE", "chromium")
        assert engine in ("chromium", "webkit"), engine
        browser = getattr(p, engine).launch(headless=True)
        print("BROWSER_ENGINE", engine, profile, flush=True)
        options = {"viewport": {"width": width, "height": height}}
        if is_mobile:
            options.update(device_scale_factor=3, is_mobile=True, has_touch=True,
                user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1")
        page = browser.new_page(**options)
        layout_failures = []
        def check_layout(label, page=page):
            metrics = page.evaluate("""() => ({
                inner: window.innerWidth, client: document.documentElement.clientWidth,
                root: document.documentElement.scrollWidth, body: document.body.scrollWidth,
                viewport: window.visualViewport ? window.visualViewport.width : window.innerWidth
            })""")
            print("LAYOUT", profile, label, metrics, flush=True)
            if is_mobile and (metrics["inner"] > page.viewport_size["width"] + 2 or max(metrics["root"],metrics["body"]) > metrics["client"] + 2):
                offenders = page.evaluate("""() => Array.from(document.querySelectorAll('body *')).filter(e => {
                    const r=e.getBoundingClientRect(), s=getComputedStyle(e);
                    return r.width>0 && r.height>0 && r.right>document.documentElement.clientWidth+2 &&
                        s.visibility!=='hidden' && s.display!=='none';
                }).slice(0,12).map(e=>({tag:e.tagName,id:e.id,classes:String(e.className).slice(0,100),right:Math.round(e.getBoundingClientRect().right)}))""")
                detail = (profile, label, metrics, offenders)
                print("LAYOUT_FAILURE", detail, flush=True)
                if label.startswith("LIVE-"):
                    raise AssertionError(detail)
                layout_failures.append(detail)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # One-off live public smoke in the QA branch; normal CI stays offline from production.
        # This never signs in, submits intake, creates a tenant or sends recovery email.
        live_failure = None
        live_opt_in = (os.getenv("HARBORLIGHT_TEST_LIVE") == "1"
                       or os.getenv("GITHUB_HEAD_REF") == "qa/iphone17-pro-readiness-20261224")
        if is_mobile and live_opt_in:
            live_page = browser.new_page(**options)
            live_errors = []
            live_page.on("pageerror", lambda e: live_errors.append(str(e)))
            try:
                response = live_page.goto("https://harborlightpantry.com/", wait_until="domcontentloaded", timeout=30000)
                assert response and response.status == 200, "Live sign-in unavailable"
                expect(live_page.locator("#hl-login-form")).to_be_visible(timeout=15000)
                check_layout("LIVE-sign-in", live_page)
                live_page.locator("#hl-switch-register").click()
                expect(live_page.locator("#hl-register-form")).to_be_visible()
                check_layout("LIVE-registration", live_page)
                live_page.locator("#hl-switch-signin").click()
                expect(live_page.locator("#hl-login-form")).to_be_visible()
                response = live_page.goto("https://harborlightpantry.com/intake/harborlight-default", wait_until="domcontentloaded", timeout=30000)
                assert response and response.status == 200, "Live public intake unavailable"
                expect(live_page.get_by_role("heading", name="Request assistance")).to_be_visible(timeout=15000)
                expect(live_page.locator("#public-intake-form")).to_be_visible(timeout=15000)
                check_layout("LIVE-public-intake", live_page)
                expect(live_page.locator("#public-success")).not_to_be_visible(timeout=3000)
                assert not live_errors, live_errors
                print("PASS LIVE PUBLIC SMOKE", profile, flush=True)
            except Exception as exc:
                live_failure = exc
                print("FAIL LIVE PUBLIC SMOKE", profile, type(exc).__name__, str(exc)[:500], flush=True)
            finally:
                live_page.close()

        # Check public sign-in and registration without creating an extra tenant.
        page.goto(url, wait_until="networkidle")
        expect(page.locator("#hl-login-form")).to_be_visible()
        check_layout("sign-in")
        page.locator("#hl-switch-register").click()
        expect(page.locator("#hl-register-form")).to_be_visible()
        check_layout("registration")
        page.locator("#hl-switch-signin").click()
        expect(page.locator("#hl-login-form")).to_be_visible()

        # 1. Anonymous public intake
        page.goto(url + "/intake/harborlight-default", wait_until="networkidle")
        expect(page.get_by_role("heading", name="Request assistance")).to_be_visible(timeout=10000)
        expect(page.locator("#public-intake-form")).to_be_visible(timeout=15000)
        check_layout("public-intake")
        expect(page.locator("#public-success")).not_to_be_visible()
        box = page.locator('input[name="privacy_acknowledged"]').bounding_box()
        assert box and 24 <= box["width"] <= 32, ("Privacy checkbox width", box)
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

        check_layout("director-home")
        # Actual dashboard controls and check-in/donation dialogs
        for selector in ("#tile-new-visit", "#tile-receive-donation"):
            page.locator(selector).click()
            expect(page.locator("#modal")).to_be_visible()
            check_layout("modal-"+selector)
            page.locator("#modal .close").click()
        page.locator("#tile-households").click()
        expect(page.locator("#reqSearch")).to_be_visible(timeout=15000)
        check_layout("households")
        page.locator("#reqSearch").fill("Fictional Browser Applicant")
        expect(page.locator("[data-req-row]").filter(has_text="Fictional Browser Applicant")).to_be_visible()
        page.get_by_role("link", name="Back to Home").click()

        page.locator("#tile-distribution").click()
        expect(page.locator("main").get_by_role("heading", name="Distribution", exact=False).first).to_be_visible(timeout=15000)
        check_layout("distribution")
        page.get_by_role("link", name="Back to Home").click()

        page.locator("#tile-inventory").click()
        expect(page.locator("#inventory-expiry")).to_be_visible(timeout=15000)
        expect(page.get_by_text("Could not load workspace")).to_have_count(0)
        check_layout("inventory")
        page.locator("#inventory-expiry summary").click()
        expect(page.locator("#inv-receive-lot-btn")).to_be_visible()

        # Stock update must persist in the actual API, not just a toast.
        inventory = page.request.get(url + "/api/inventory").json()
        assert inventory, "Fictional fixture inventory is empty"
        item = inventory[0]
        page.locator(f'[data-adjust="{item["id"]}"]').click()
        expect(page.locator("#easy-adjust-form")).to_be_visible()
        check_layout("stock-adjustment")
        page.locator("#adj-amount").fill("2")
        page.locator("#adj-submit-btn").click()
        expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
        updated = next(r for r in page.request.get(url+"/api/inventory").json() if r["id"]==item["id"])
        assert updated["quantity"] == item["quantity"] + 2, updated
        page.get_by_text("Donors & donation history", exact=True).click()
        page.locator("#add-donor-btn").click()
        check_layout("donor-modal")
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
        check_layout("volunteers")
        page.get_by_role("link", name="Back to Home").click()

        page.locator("#tile-reports").click()
        expect(page.locator("[data-period=month]")).to_be_visible(timeout=15000)
        check_layout("reports")
        page.locator("[data-period=month]").click()
        expect(page.locator("#report-period-label")).to_contain_text("Month", ignore_case=True, timeout=15000)
        page.get_by_text("More: Custom Dates, Weekly Brief & Metric Definitions",exact=True).click()
        page.locator("#weeklyBriefButton").click()
        expect(page.locator("#weeklyBriefText .state-success")).to_be_visible(timeout=15000)
        page.locator("#open-assistant-from-reports").click()
        expect(page.locator("#staffAssistantForm")).to_be_visible(timeout=15000)
        check_layout("assistant")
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

        # Change orientation in the same authenticated session.
        page.set_viewport_size({"width": height, "height": width} if is_mobile else {"width": 640, "height": 720})
        page.get_by_role("link", name="Back to Home").click()
        expect(page.locator("#tile-new-visit")).to_be_visible(timeout=15000)
        check_layout("after-orientation-change")
        assert page.locator(".skip-link").get_attribute("href") == "#content"
        assert not errors, errors
        # Provision a fictional volunteer only in the isolated QA database.
        csrf = page.request.get(url + "/api/auth/me").json()["csrf_token"]
        headers = {"X-CSRF-Token": csrf}
        volunteer_email = "browser-volunteer@test.local"
        volunteer_password = "Browser-Volunteer-Test-2026"
        created = page.request.post(url + "/api/admin/users", headers=headers, data={
            "email": volunteer_email, "password": volunteer_password, "role": "staff"})
        assert created.ok, created.status
        assigned = page.request.post(url + "/api/st-josephs/roles", headers=headers, data={
            "user_email": volunteer_email, "role": "distribution_volunteer"})
        assert assigned.ok, assigned.status
        page.locator("#hl-logout").click()
        expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
        assert not page.request.get(url+"/api/auth/me").json()["authenticated"]
        page.locator('#hl-login-form input[name="email"]').fill(volunteer_email)
        page.locator('#hl-login-form input[name="password"]').fill(volunteer_password)
        page.locator('#hl-login-form button[type="submit"]').click()
        expect(page.locator("#tile-inventory")).to_be_visible(timeout=15000)
        assert page.request.get(url+"/api/auth/me").json()["sj_role"] == "distribution_volunteer"
        expect(page.locator("#tile-reports")).to_have_count(0)
        assert page.request.get(url+"/api/admin/users").status == 403
        assert page.request.get(url+"/api/st-josephs/deliveries").status == 403
        check_layout("volunteer-home")
        page.locator("#tile-inventory").click()
        expect(page.locator("#inventory-expiry")).to_be_visible(timeout=15000)
        check_layout("volunteer-inventory")
        page.locator("#hl-logout").click()
        expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
        assert not page.request.get(url+"/api/auth/me").json()["authenticated"]
        assert not errors, errors
        print("PASS VOLUNTEER UI AND PERMISSIONS", profile, engine, flush=True)
        browser.close()
        assert not layout_failures, layout_failures
        if live_failure and os.getenv("HARBORLIGHT_TEST_LIVE") == "1":
            raise RuntimeError("Live public mobile smoke failed") from live_failure
        if live_failure:
            print("LIVE_DEPLOYMENT_BLOCKER",profile,"Candidate CI remains separate from the deployed build.",flush=True)

    print("PASS",profile,"current director UI, public intake, household search, stock and donor persistence, report and assistant workflows, narrow viewport navigation, and logout")
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(td, ignore_errors=True)
