"""Run against actual Mobile Safari / Android Chrome via Appium, not browser emulation.

Use a disposable local Harborlight DB. An Android device must be connected to adb
and have Chrome installed; a macOS host must have Xcode and a usable iOS runtime.
Missing devices are recorded as unavailable, not passed.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from appium import webdriver
from appium.options.common import AppiumOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

ROOT = Path(__file__).resolve().parents[1]

def cmd(*args):
    return subprocess.check_output(args, text=True).strip()

def get_ios_device(model):
    data = json.loads(cmd("xcrun", "simctl", "list", "-j"))
    if model.endswith((" (closed)", " (open)")):
        # Fold state must be explicitly controlled and measured before certification.
        return None
    name = model
    # Match exact phone names, avoid treating iPhone 11 Pro as iPhone 11.
    # Tablet generation names vary by Xcode: unmatched names remain unavailable.
    key = lambda n: re.sub(r"[^a-z0-9]", "", n.lower().replace("generation","gen"))
    kinds = [x for x in data["devicetypes"] if key(x["name"]) == key(name)]
    runtimes = sorted([r for r in data["runtimes"] if r.get("isAvailable") and r["identifier"].startswith("com.apple.CoreSimulator.SimRuntime.iOS")],
                      key=lambda r: tuple(int(x) for x in r["version"].split(".")),reverse=True)
    if not kinds or not runtimes:
        return None
    for rt in runtimes:
        for d in data["devices"].get(rt["identifier"],[]):
            if key(d["name"]) == key(name) and d.get("isAvailable"):
                return d["udid"],rt["version"],d["name"]
        try:
            udid = cmd("xcrun","simctl","create","HL QA "+name,kinds[0]["identifier"],rt["identifier"])
            return udid,rt["version"],name
        except subprocess.CalledProcessError:
            continue
    return None

def wait_url(url, proc=None):
    for _ in range(150):
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status==200: return
        except OSError:
            if proc and proc.poll() is not None:
                raise RuntimeError("Process exited: "+str(proc.returncode))
            time.sleep(.4)
    raise RuntimeError("Service did not start: "+url)

def run(args):
    out = Path(args.output).resolve()
    out.mkdir(parents=True,exist_ok=True)
    report = {"model":args.model,"mode":args.mode,"commit":os.getenv("GITHUB_SHA","local"),"status":"not_completed","checks":[],"measurements":[]}
    driver=server=appium=None
    old_size=old_density=None
    with tempfile.TemporaryDirectory(prefix="hl-native-") as td, (out/"server.log").open("w") as server_log, (out/"appium.log").open("w") as appium_log:
        try:
            if args.mode=="ios_simulator":
                device=get_ios_device(args.model)
                if not device:
                    report.update(status="unavailable",reason="Exact device type/runtime not installed")
                    return 2
                udid,version,actual=device
                report.update(device=actual,os_version=version,udid=udid)
                subprocess.run(["xcrun","simctl","boot",udid],check=False)
                subprocess.run(["xcrun","simctl","bootstatus",udid,"-b"],check=True,timeout=360)
                caps={"platformName":"iOS","browserName":"Safari","appium:automationName":"XCUITest","appium:udid":udid,"appium:deviceName":actual,"appium:platformVersion":version,"appium:showXcodeLog":True,"appium:isHeadless":True,"appium:simulatorStartupTimeout":360000,"appium:wdaLaunchTimeout":180000,"appium:wdaConnectionTimeout":180000,"appium:webviewConnectTimeout":60000,"appium:webviewConnectRetries":20,"appium:noReset":True,"appium:newCommandTimeout":120}
                origin="http://127.0.0.1:8767"
                driver_name="xcuitest"
            else:
                udid=args.udid or cmd("adb","get-serialno")
                def adb(*a):return cmd("adb","-s",udid,*a)
                is_emulator=adb("shell","getprop","ro.kernel.qemu")=="1"
                if args.mode=="samsung_physical" and (is_emulator or adb("shell","getprop","ro.product.manufacturer").lower()!="samsung"):
                    raise RuntimeError("Not a physical Samsung device")
                if args.mode=="android_emulator" and not is_emulator:
                    raise RuntimeError("Not an Android emulator")
                actual=adb("shell","getprop","ro.product.model")
                report.update(device=actual,os_version=adb("shell","getprop","ro.build.version.release"),udid=udid,android_build=adb("shell","getprop","ro.build.fingerprint"))
                if args.mode=="android_emulator" and args.width:
                    old_size=adb("shell","wm","size")
                    old_density=adb("shell","wm","density")
                    adb("shell","wm","size",f"{round(args.width*args.dpr)}x{round(args.height*args.dpr)}")
                    adb("shell","wm","density",str(round(160*args.dpr)))
                adb("reverse","tcp:8767","tcp:8767")
                caps={"platformName":"Android","browserName":"Chrome","appium:automationName":"UiAutomator2","appium:udid":udid,"appium:newCommandTimeout":120}
                origin="http://127.0.0.1:8767"
                driver_name="uiautomator2"
            env=dict(os.environ)
            env.pop("DATABASE_URL",None)
            env.update(DATABASE_PATH=str(Path(td)/"native.db"),APP_ENV="development",AUTH_DISABLED="false",COOKIE_SECURE="false",MFA_REQUIRED_FOR_ADMINS="false",ADMIN_EMAIL="native-qa@test.local",ADMIN_PASSWORD="Native-Fixture-Password-2026",SEED_DEMO_DATA="true")
            server=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port","8767"],cwd=ROOT,env=env,stdout=server_log,stderr=subprocess.STDOUT)
            wait_url("http://127.0.0.1:8767/api/health",server)
            appium_args=["appium","--address","127.0.0.1","--port","4723"]
            if driver_name=="uiautomator2":
                appium_args+=["--allow-insecure=uiautomator2:chromedriver_autodownload"]
            appium=subprocess.Popen(appium_args,stdout=appium_log,stderr=subprocess.STDOUT)
            wait_url("http://127.0.0.1:4723/status",appium)
            options=AppiumOptions().load_capabilities(caps)
            driver=webdriver.Remote("http://127.0.0.1:4723",options=options)
            report["capabilities"]={k:v for k,v in driver.capabilities.items() if k in ("browserName","browserVersion","platformName","platformVersion","deviceName","deviceModel","deviceScreenSize","appium:platformVersion")}
            wait=WebDriverWait(driver,25)
            def el(css):return wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR,css)))
            def tap(css):
                elem=wait.until(EC.presence_of_element_located((By.CSS_SELECTOR,css)))
                driver.execute_script("arguments[0].scrollIntoView({block:'center',inline:'nearest'});",elem)
                wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR,css))).click()
            def capture(name,orientation):
                # Appium capture plus actual browser viewport measurements.
                driver.save_screenshot(str(out/(orientation+"-"+name+".png")))
                m=driver.execute_script("return {width:innerWidth,height:innerHeight,dpr:devicePixelRatio,scrollWidth:document.documentElement.scrollWidth,userAgent:navigator.userAgent,visualViewport:window.visualViewport?{width:visualViewport.width,height:visualViewport.height}:null}")
                report["measurements"].append({"screen":name,"orientation":orientation,**m})
                if m["scrollWidth"]>m["width"]+1: report["checks"].append({"screen":name,"orientation":orientation,"status":"failed","reason":"horizontal document overflow"})
            def passed(name,orientation):report["checks"].append({"screen":name,"orientation":orientation,"status":"passed"})
            for orientation in ("portrait","landscape"):
                driver.orientation=orientation.upper()
                driver.get(origin)
                el("#hl-login-form")
                tap("#hl-switch-register")
                el("#hl-register-form")
                capture("registration",orientation)
                tap("#hl-switch-signin")
                el("#hl-login-form input[name=email]").send_keys(env["ADMIN_EMAIL"])
                capture("keyboard-email",orientation)
                el("#hl-login-form input[name=password]").send_keys(env["ADMIN_PASSWORD"])
                capture("keyboard-password",orientation)
                if args.mode!="ios_simulator":
                    try:driver.hide_keyboard()
                    except Exception:pass
                tap("#hl-login-form button[type=submit]")
                el("#tile-new-visit")
                capture("home",orientation)
                passed("login",orientation)
                for sel,label in [("#tile-new-visit","intake"),("#tile-receive-donation","donation")]:
                    tap(sel)
                    el("#modal")
                    capture(label,orientation)
                    tap("#modal .close")
                    passed(label,orientation)
                for tile,target in [("inventory","#inventory-expiry"),("households","#reqSearch"),("distribution","main h2"),("volunteers","main h2"),("reports","main h2"),("contacts","main h2"),("settings","#settings-signout-btn")]:
                    tap("#tile-"+tile)
                    el(target)
                    assert "Could not load workspace" not in driver.find_element(By.CSS_SELECTOR,"main").text
                    capture(tile,orientation)
                    if tile=="inventory":
                        tap("#inventory-expiry summary")
                        el("#inv-receive-lot-btn")
                    back=wait.until(EC.element_to_be_clickable((By.XPATH,"//a[contains(normalize-space(.),'Back to Home')]")))
                    back.click()
                    el("#tile-new-visit")
                    passed(tile,orientation)
                tap("#hl-logout")
                el("#hl-login-form")
                passed("signout",orientation)
            report["status"]="failed" if any(c["status"]=="failed" for c in report["checks"]) else "passed"
            if args.mode=="samsung_physical" and report["status"]=="passed":
                report["status"]="needs_model_verification"  # Device code must be reconciled with the requested retail model.
            return int(report["status"]!="passed")
        except Exception as exc:
            report.update(status="failed",reason=str(exc) or repr(exc),failure_type=type(exc).__name__,stage="browser_session" if driver is None else "application_checks")
            if driver:
                try:driver.save_screenshot(str(out/"failure.png"))
                except Exception:pass
            return 1
        finally:
            if driver:
                try:driver.quit()
                except Exception:pass
            for proc in (appium,server):
                if proc:
                    proc.terminate()
                    try:proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:proc.kill()
            if args.mode!="ios_simulator" and "udid" in locals():
                subprocess.run(["adb","-s",udid,"reverse","--remove","tcp:8767"],check=False)
                # Restore original emulator overrides, never change physical device metrics.
                for key,prior in (("size",old_size),("density",old_density)):
                    if prior:
                        value=next((s.split(":",1)[1].strip() for s in prior.splitlines() if s.startswith("Override")), "reset")
                        subprocess.run(["adb","-s",udid,"shell","wm",key,value],check=False)
            (out/"result.json").write_text(json.dumps(report,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--model",required=True)
    p.add_argument("--mode",required=True,choices=["ios_simulator","android_emulator","samsung_physical"])
    p.add_argument("--udid")
    p.add_argument("--output",default="test-artifacts/native")
    p.add_argument("--width",type=int)
    p.add_argument("--height",type=int)
    p.add_argument("--dpr",type=float,default=3)
    sys.exit(run(p.parse_args()))
