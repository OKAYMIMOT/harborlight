"""Local Chromium end-to-end test of the authenticated Harborlight browser workflow.
Run in CI after installing Playwright and Chromium. Uses fictional records and a temp DB.
"""
import os,sys,tempfile,subprocess,time,urllib.request,shutil
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="harborlight-browser-"));db=td/"browser.db"
env=os.environ.copy()
env.update({"DATABASE_PATH":str(db),"APP_ENV":"development","AUTH_DISABLED":"false","COOKIE_SECURE":"false","ADMIN_EMAIL":"browser-admin@test.local","ADMIN_PASSWORD":"Browser-Test-Password-2026","SEED_DEMO_DATA":"true"})
proc=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port","8765"],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
try:
    url="http://127.0.0.1:8765"
    for _ in range(60):
        try:
            urllib.request.urlopen(url+"/api/health",timeout=1);break
        except Exception:time.sleep(.5)
    else:raise RuntimeError("Harborlight server did not become ready.")
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        # Anonymous public intake is available without a staff session.
        page.goto(url+"/intake/harborlight-default",wait_until="networkidle")
        expect(page.get_by_role("heading",name="Request assistance")).to_be_visible(timeout=10000)
        page.locator('input[name="name"]').fill("Fictional Browser Applicant")
        page.locator('select[name="need"]').select_option(label="Food assistance")
        page.locator('input[name="phone"]').fill("555-0199")
        page.locator('textarea[name="notes"]').fill("Fictional browser end-to-end test.")
        page.locator('input[name="privacy_acknowledged"]').check()
        page.locator('#public-intake-form button[type="submit"]').click()
        expect(page.locator("#public-success")).to_be_visible(timeout=10000)
        expect(page.locator("#reference-number")).to_contain_text("HL-")
        page.goto(url,wait_until="networkidle")
        page.locator("#hl-login-form").wait_for(timeout=10000)
        page.locator('input[name="email"]').fill("browser-admin@test.local")
        page.locator('input[name="password"]').fill("Browser-Test-Password-2026")
        page.locator('#hl-login-form button[type="submit"]').click()
        expect(page.get_by_role("heading",name="Recent assistance requests")).to_be_visible(timeout=10000)
        assert page.locator("#page-title").inner_text()=="Overview"
        page.locator('[data-view="reports"]').click()
        expect(page.locator("#page-title")).to_have_text("Impact reports",timeout=10000)
        page.locator("#staffAssistantForm").wait_for(timeout=10000)
        page.locator("#staffQuestion").fill("How many urgent requests are open?")
        page.locator("#staffAssistantForm button").click()
        expect(page.locator("#staffAnswer")).to_contain_text("urgent",timeout=10000)
        page.locator("#weeklyBriefButton").click()
        expect(page.locator("#weeklyBriefText")).to_contain_text("Weekly operations snapshot",timeout=10000)
        page.locator('[data-view="requests"]').click()
        expect(page.locator("#page-title")).to_have_text("Assistance intake",timeout=10000)
        expect(page.locator("main")).to_contain_text("Fictional Browser Applicant",timeout=10000)
        page.locator('[data-view="donors"]').click()
        expect(page.locator("main")).to_contain_text("Donor directory",timeout=10000)
        page.locator('[data-view="people"]').click()
        expect(page.locator("main")).to_contain_text("Shift schedule",timeout=10000)
        page.locator('[data-view="providers"]').click()
        expect(page.locator("main")).to_contain_text("Scheduled provider follow-ups",timeout=10000)
        assert not errors,errors
        page.locator("#hl-logout").click()
        page.locator("#hl-login-form").wait_for(timeout=5000)
        browser.close()
    print("PASS Chromium browser: login, authenticated navigation, live staff assistant, weekly report, sign-out.")
finally:
    proc.terminate()
    try:proc.wait(timeout=5)
    except subprocess.TimeoutExpired:proc.kill()
    shutil.rmtree(td,ignore_errors=True)
