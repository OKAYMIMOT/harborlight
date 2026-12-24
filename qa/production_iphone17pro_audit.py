"""Read-only verification of the deployed release on iPhone 17 Pro.

Never sign into the former public administrator demo. No real household data,
production account creation, form submission, or password recovery is performed.
"""
import hashlib,json,os,subprocess,sys,time,urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
URL="https://harborlightpantry.com"
OUT=ROOT/"test-artifacts"/"production-iphone17pro"
OUT.mkdir(parents=True,exist_ok=True)

def fetch(path):
    req=urllib.request.Request(URL+path,headers={"Cache-Control":"no-cache","User-Agent":"Harborlight-release-verifier"})
    with urllib.request.urlopen(req,timeout=20) as r:return r.read()

def wait_release():
    expected={f:hashlib.sha256((ROOT/"static"/f).read_bytes()).hexdigest() for f in ("app.js","styles.css","offline_sync.js","index.html","sw.js")}
    deadline=time.monotonic()+600
    while time.monotonic()<deadline:
        try:
            actual={f:hashlib.sha256(fetch(("/" if f=="index.html" else "/static/"+f)+"?verify="+expected[f][:16])).hexdigest() for f in expected}
            if expected==actual:
                health=json.loads(fetch("/api/health"))
                ready=json.loads(fetch("/api/health/ready"))
                auth=json.loads(fetch("/api/auth/me"))
                assert health.get("status")=="ok" and ready.get("status")=="ready"
                assert not auth.get("authenticated") and not auth.get("demo_login_enabled"),"Unsafe public demo is still enabled"
                proof={"expected":expected,"actual":actual,"health":health.get("status"),"ready":ready.get("status"),"public_admin_demo_disabled":True}
                (OUT/"release-proof.json").write_text(json.dumps(proof,indent=2))
                print(json.dumps(proof,indent=2),flush=True)
                return
        except Exception as exc:
            print("Release not confirmed:",type(exc).__name__,str(exc)[:200],flush=True)
        time.sleep(15)
    raise RuntimeError("Expected deployed assets or healthy/security checks not observed within verification window")

def browser_audit():
    from playwright.sync_api import sync_playwright,expect
    records=[]
    with sync_playwright() as p:
        browser=p.webkit.launch()
        for orientation,w,h in (("portrait",402,874),("landscape",874,402)):
            ctx=browser.new_context(viewport={"width":w,"height":h},screen={"width":w,"height":h},device_scale_factor=3,is_mobile=True,has_touch=True)
            page=ctx.new_page()
            failures=[]
            page.on("pageerror",lambda e:failures.append(str(e)))
            page.on("response",lambda r:failures.append(str(r.status)+" "+r.url.split("?")[0]) if r.status>=500 else None)
            rec={"mode":"WebKit emulation","orientation":orientation,"checks":[],"scope":"public login/registration only"}
            try:
                page.goto(URL+"?release_verify="+hashlib.sha256((ROOT/"static/app.js").read_bytes()).hexdigest()[:16],wait_until="domcontentloaded")
                expect(page.locator("#hl-login-form")).to_be_visible(timeout=20000)
                expect(page.locator("#hl-demo-login")).to_have_count(0)
                page.screenshot(path=str(OUT/(orientation+"-login.png")))
                page.locator("#hl-switch-register").click()
                expect(page.locator("#hl-register-form")).to_be_visible()
                page.screenshot(path=str(OUT/(orientation+"-register.png")))
                page.locator("#hl-switch-signin").click()
                expect(page.locator("#hl-login-form")).to_be_visible()
                page.locator("#hl-login-form input[name=email]").fill("fictional-qa@example.invalid")
                page.locator("#hl-login-form input[name=email]").clear()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
                assert not failures,failures
                rec.update(status="passed",checks=["login visible","registration reachable","return to login","email input editable","no horizontal overflow","no server or page errors","no public admin demo"])
            except Exception as exc:
                rec.update(status="failed",reason=str(exc))
                page.screenshot(path=str(OUT/(orientation+"-failure.png")))
            finally:
                records.append(rec)
                ctx.close()
        browser.close()
    (OUT/"browser-results.json").write_text(json.dumps(records,indent=2))
    print(json.dumps(records,indent=2))
    return int(any(r["status"]!="passed" for r in records))

def native_audit():
    from native_mobile_audit import get_ios_device,wait_url
    from appium import webdriver
    from appium.options.common import AppiumOptions
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    report={"model":"iPhone 17 Pro","mode":"iOS simulator / Mobile Safari","scope":"public login/registration only","checks":[],"status":"not_completed"}
    appium=driver=None
    with (OUT/"appium.log").open("w") as log:
        try:
            device=get_ios_device("iPhone 17 Pro")
            if not device:raise RuntimeError("Exact iPhone 17 Pro runtime unavailable")
            udid,version,actual=device
            report.update(device=actual,os_version=version)
            subprocess.run(["xcrun","simctl","boot",udid],check=False)
            subprocess.run(["xcrun","simctl","bootstatus",udid,"-b"],check=True,timeout=360)
            appium=subprocess.Popen(["appium","--address","127.0.0.1","--port","4723"],stdout=log,stderr=subprocess.STDOUT)
            wait_url("http://127.0.0.1:4723/status",appium)
            caps={"platformName":"iOS","browserName":"Safari","appium:automationName":"XCUITest","appium:udid":udid,"appium:deviceName":actual,"appium:platformVersion":version,"appium:isHeadless":True,"appium:simulatorStartupTimeout":360000,"appium:wdaLaunchTimeout":180000,"appium:wdaConnectionTimeout":180000,"appium:noReset":True,"appium:newCommandTimeout":120}
            driver=webdriver.Remote("http://127.0.0.1:4723",options=AppiumOptions().load_capabilities(caps))
            wait=WebDriverWait(driver,30)
            def el(css):return wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR,css)))
            def tap(css):wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR,css))).click()
            for orientation in ("portrait","landscape"):
                driver.orientation=orientation.upper()
                driver.get(URL+"?release_verify="+hashlib.sha256((ROOT/"static/app.js").read_bytes()).hexdigest()[:16])
                el("#hl-login-form")
                assert not driver.find_elements(By.ID,"hl-demo-login")
                driver.save_screenshot(str(OUT/(orientation+"-native-login.png")))
                tap("#hl-switch-register")
                el("#hl-register-form")
                driver.save_screenshot(str(OUT/(orientation+"-native-register.png")))
                tap("#hl-switch-signin")
                email=el("#hl-login-form input[name=email]")
                email.send_keys("fictional-qa@example.invalid")
                driver.save_screenshot(str(OUT/(orientation+"-native-keyboard.png")))
                email.clear()
                report["checks"].append({"orientation":orientation,"status":"passed","measurement":driver.execute_script("return {width:innerWidth,height:innerHeight,dpr:devicePixelRatio,scrollWidth:document.documentElement.scrollWidth}")})
            report["status"]="passed"
        except Exception as exc:
            report.update(status="failed",reason=str(exc) or repr(exc))
            if driver:
                try:driver.save_screenshot(str(OUT/"native-failure.png"))
                except Exception:pass
        finally:
            if driver:
                try:driver.quit()
                except Exception:pass
            if appium:appium.terminate()
            (OUT/"native-results.json").write_text(json.dumps(report,indent=2))
            print(json.dumps(report,indent=2))
    return int(report["status"]!="passed")

if __name__=="__main__":
    wait_release()
    if sys.argv[1]=="browser":sys.exit(browser_audit())
    if sys.argv[1]=="native":sys.exit(native_audit())
    raise SystemExit("Unknown verification mode")
