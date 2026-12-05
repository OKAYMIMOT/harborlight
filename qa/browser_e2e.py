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
        # Browser-level fulfillment journey using fictional records.
        page.locator('[data-view="people"]').click()
        expect(page.locator("#page-title")).to_have_text("People & shifts",timeout=10000)
        page.locator("#add").wait_for(timeout=10000)
        page.locator("#add").click()
        page.locator('#entry input[name="name"]').fill("Browser QA Volunteer")
        page.locator('#entry input[name="role"]').fill("Volunteer")
        page.locator('#entry input[name="email"]').fill("browser-volunteer@test.local")
        page.locator('#entry input[name="availability"]').fill("Weekdays")
        page.locator('#entry input[name="skills"]').fill("Packing")
        page.locator("#entry button").click()
        expect(page.get_by_text("Browser QA Volunteer")).to_be_visible(timeout=10000)

        page.locator('[data-view="requests"]').click()
        expect(page.locator("#page-title")).to_have_text("Assistance intake",timeout=10000)
        try:
            page.get_by_role("button", name="New intake").wait_for(timeout=10000)
        except Exception:
            print("DEBUG page_errors:", errors)
            print("DEBUG toast:", page.locator("#toast").inner_text())
            print("DEBUG page_title:", page.locator("#page-title").inner_text())
            print("DEBUG content_html:", page.locator("#content").inner_html()[:500])
            raise
        page.get_by_role("button", name="New intake").click()
        page.locator('#entry input[name="name"]').fill("Browser QA Household")
        page.locator('#entry input[name="need"]').fill("Food assistance")
        page.locator('#entry input[name="household"]').fill("2")
        page.locator('#entry input[name="urgency"]').fill("Standard")
        page.locator('#entry input[name="phone"]').fill("5550101000")
        page.locator('#entry input[name="email"]').fill("browser-household@test.local")
        page.locator('#entry input[name="notes"]').fill("Fictional browser workflow test")
        page.locator("#entry button").click()
        expect(page.get_by_text("Browser QA Household")).to_be_visible(timeout=10000)

        page.locator('[data-fulfill]').last.click()
        page.locator("#reserve-form").wait_for(timeout=10000)
        page.locator('#reserve-form select[name="inventory_item_id"]').select_option(index=0)
        page.locator('#reserve-form input[name="quantity"]').fill("2")
        page.locator("#reserve-form button").click()
        expect(page.locator("#toast")).to_contain_text("Resources reserved",timeout=10000)

        page.locator('#delivery-form select[name="assigned_person_id"]').select_option(index=1)
        page.locator('#delivery-form input[name="scheduled_date"]').fill("2026-12-05")
        page.locator('#delivery-form input[name="start_time"]').fill("10:00")
        page.locator('#delivery-form input[name="end_time"]').fill("11:00")
        page.locator('#delivery-form input[name="location"]').fill("Fictional QA route")
        page.locator("#delivery-form button").click()
        expect(page.locator("#toast")).to_contain_text("Delivery scheduled",timeout=10000)

        page.once("dialog",lambda dialog:dialog.accept("Fictional browser delivery completed"))
        page.locator('[data-delivery][data-status="Completed"]').click()
        expect(page.locator("#modal-content")).to_contain_text("Status: Fulfilled",timeout=10000)
        expect(page.locator("#modal-content")).to_contain_text("delivery completed",timeout=10000)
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
