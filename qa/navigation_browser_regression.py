"""Focused browser regressions against the real local app; fictional data only."""
import os
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("HL_BROWSER_ARTIFACTS", str(ROOT / "test-artifacts"))).resolve()

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    use_postgres = os.environ.get("HL_USE_POSTGRES_DATABASE_URL") == "1" and str(os.environ.get("DATABASE_URL", "")).startswith(("postgresql://", "postgres://"))
    with tempfile.TemporaryDirectory(prefix="hl-navigation-", ignore_cleanup_errors=True) as td:
        env = os.environ.copy()
        if use_postgres:
            env.pop("DATABASE_PATH", None)
            env.setdefault("APP_ENV", "production")
            env.setdefault("AUTH_DISABLED", "false")
            env.setdefault("COOKIE_SECURE", "true")
            env.setdefault("MFA_REQUIRED_FOR_ADMINS", "true")
            env.setdefault("SEED_DEMO_DATA", "false")
        else:
            env.pop("DATABASE_URL", None)
            env.update(DATABASE_PATH=str(Path(td) / "qa.db"), APP_ENV="development",
                       AUTH_DISABLED="false", COOKIE_SECURE="false", MFA_REQUIRED_FOR_ADMINS="false",
                       ADMIN_EMAIL="navigation-admin@test.local",
                       ADMIN_PASSWORD="Navigation-Test-Password-2026", SEED_DEMO_DATA="true")
        with (OUT / "server.log").open("w") as log:
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8766"],
                                    cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                url = "http://127.0.0.1:8766"
                for _ in range(100):
                    try:
                        urllib.request.urlopen(url + "/api/health", timeout=1)
                        break
                    except OSError:
                        if proc.poll() is not None:
                            log_text = (OUT / "server.log").read_text(encoding="utf-8", errors="ignore")[-2000:]
                            raise RuntimeError("Test server exited:\n" + log_text)
                        time.sleep(.3)
                else:
                    raise RuntimeError("Test server failed to start")
                with sync_playwright() as p:
                    engine = os.environ.get("HL_BROWSER_ENGINE", "chromium")
                    browser = getattr(p, engine).launch()
                    # Representative emulations, not physical-device certification.
                    device = os.environ.get("HL_BROWSER_DEVICE", "iPhone 11" if engine == "webkit" else "Galaxy S9+")
                    profile_json = os.environ.get("HL_BROWSER_PROFILE")
                    orientation = os.environ.get("HL_BROWSER_ORIENTATION", "portrait")
                    if profile_json:
                        profile = json.loads(profile_json)
                        w, h = profile["width"], profile["height"]
                        if orientation == "landscape":
                            w, h = h, w
                        opts = {"viewport": {"width": w, "height": h},
                                "screen": {"width": w, "height": h},
                                "device_scale_factor": profile["dpr"], "is_mobile": True, "has_touch": True}
                        # Current engine UA, not a fabricated historical OS/browser version.
                    else:
                        profile = {"model": device, "certainty": "Playwright preset"}
                        opts = dict(p.devices[device])
                        opts.pop("default_browser_type", None)
                    context = browser.new_context(**opts)
                    axe = os.environ.get("HL_AXE_SCRIPT")
                    if axe:
                        # Inject the local audit library without weakening server CSP.
                        context.add_init_script(path=axe)
                    context.tracing.start(screenshots=True, snapshots=True, sources=True)
                    page = context.new_page()
                    errors = []
                    failed_requests = []
                    measurements = []
                    accessibility = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("response", lambda r: failed_requests.append({"url": r.url.split("?")[0], "status": r.status}) if "/api/" in r.url and r.status >= 500 else None)
                    audit_errors = []
                    def capture(name):
                        page.screenshot(path=str(OUT / (name + "-viewport.png")))
                        page.screenshot(path=str(OUT / (name + "-full.png")), full_page=True)
                        m = page.evaluate("""() => ({width: innerWidth, height: innerHeight, dpr: devicePixelRatio,
                          scrollWidth: document.documentElement.scrollWidth,
                          smallTargets: [...document.querySelectorAll('button,a,input,select,textarea,summary')].filter(e=>{let r=e.getBoundingClientRect();return r.width>0&&r.height>0&&e.checkVisibility?.()!==false&&(r.width<44||r.height<44)}).map(e=>({label:(e.innerText||e.getAttribute('aria-label')||e.name||e.tagName).trim().slice(0,80),width:Math.round(e.getBoundingClientRect().width),height:Math.round(e.getBoundingClientRect().height)})).slice(0,100)})""")
                        measurements.append({"screen":name, **m, "horizontal_overflow":m["scrollWidth"]>m["width"]+1})
                        if axe:
                            try:
                                if not page.evaluate("typeof window.axe !== 'undefined'"):
                                    page.evaluate(Path(axe).read_text())
                                findings = page.evaluate("async () => (await axe.run({runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa','wcag22aa']}})).violations.map(v=>({id:v.id,impact:v.impact,description:v.description,targets:v.nodes.map(n=>n.target)}))")
                                accessibility.append({"screen":name,"violations":findings})
                            except Exception as exc:
                                audit_errors.append({"screen":name,"error":str(exc)})
                                accessibility.append({"screen":name,"status":"not_completed"})
                    status = "failed"
                    failure = None
                    try:
                        page.goto(url, wait_until="domcontentloaded")
                        expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
                        if page.locator("#hl-switch-register").is_visible():
                            page.locator("#hl-switch-register").click()
                            expect(page.locator("#hl-register-form")).to_be_visible()
                            page.locator("#hl-switch-signin").scroll_into_view_if_needed()
                            capture("registration")
                            page.locator("#hl-switch-signin").click()
                        page.locator("#hl-login-form input[name=email]").fill(env["ADMIN_EMAIL"])
                        page.locator("#hl-login-form input[name=password]").fill(env["ADMIN_PASSWORD"])
                        page.locator("#hl-login-form button[type=submit]").click()
                        if use_postgres:
                            # Wait for session cookie, enroll TOTP MFA if required in production mode, and ensure 1 fictional item exists.
                            for _ in range(40):
                                me = page.request.get(url + "/api/auth/me").json()
                                if me.get("authenticated"):
                                    break
                                time.sleep(0.25)
                            assert me.get("authenticated"), me
                            csrf = me.get("csrf_token", "")
                            if me.get("mfa_enrollment_required"):
                                import base64, hashlib, hmac, struct
                                setup = page.request.post(
                                    url + "/api/auth/mfa/setup",
                                    headers={"X-CSRF-Token": csrf},
                                    data={"password": env["ADMIN_PASSWORD"]},
                                )
                                assert setup.ok, (setup.status, setup.text())
                                secret = setup.json()["secret"]
                                key = base64.b32decode(secret.upper() + "=" * ((8 - len(secret) % 8) % 8))
                                counter = int(time.time() // 30)
                                digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
                                off = digest[-1] & 0x0F
                                code = f"{(struct.unpack('>I', digest[off:off+4])[0] & 0x7FFFFFFF) % 1000000:06d}"
                                conf = page.request.post(
                                    url + "/api/auth/mfa/confirm",
                                    headers={"X-CSRF-Token": csrf},
                                    data={"totp_code": code},
                                )
                                assert conf.ok, (conf.status, conf.text())
                                page.reload(wait_until="domcontentloaded")
                            expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)
                            if not page.request.get(url + "/api/inventory").json():
                                created_item = page.request.post(
                                    url + "/api/inventory",
                                    headers={"X-CSRF-Token": csrf},
                                    data={"name": "Fictional PG Browser Oats", "category": "Food", "quantity": 10, "unit": "boxes"},
                                )
                                assert created_item.ok, created_item.status
                                page.reload(wait_until="domcontentloaded")
                                expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)
                        else:
                            expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)
                        capture("home")
                        page.locator("#tile-new-visit").click()
                        expect(page.locator("#reqSearch")).to_be_visible(timeout=20000)
                        page.locator("#add").click()
                        expect(page.locator("#modal")).to_be_visible()
                        capture("intake")
                        page.locator("#modal .close").click()
                        expect(page.locator("#modal")).not_to_be_visible()
                        page.get_by_role("link", name="Back to Home").click()
                        page.locator("#tile-receive-donation").click()
                        expect(page.locator("#modal")).to_be_visible()
                        capture("receive-donation")
                        page.locator("#modal .close").click()
                        expect(page.locator("#modal")).not_to_be_visible()
                        page.locator("#tile-inventory").click()
                        expect(page.get_by_role("heading", name="Inventory & Donations", exact=False)).to_be_visible(timeout=20000)
                        expect(page.get_by_text("Could not load workspace")).to_have_count(0)
                        page.locator("#inventory-expiry summary").click()
                        expect(page.locator("#inv-receive-lot-btn")).to_be_visible()
                        page.get_by_text("Donors & donation history", exact=True).click()
                        page.locator("#add-donor-btn").click()
                        expect(page.locator("#modal-title")).to_have_text("Add Donor")
                        page.locator("#entry input[name=name]").fill("Fictional Mobile Donor")
                        page.locator("#entry input[name=donor_type]").fill("Food donor")
                        page.locator("#entry input[name=contribution]").fill("Fictional mobile QA")
                        capture("donor-form")
                        page.locator("#entry button[type=submit]").click()
                        expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
                        assert any(d["name"]=="Fictional Mobile Donor" for d in page.request.get(url+"/api/donors").json())
                        capture("inventory")
                        item = page.request.get(url+"/api/inventory").json()[0]
                        page.locator(f'[data-adjust="{item["id"]}"]').click()
                        expect(page.locator("#easy-adjust-form")).to_be_visible()
                        page.locator("#adj-amount").fill("2")
                        capture("stock-adjustment")
                        page.locator("#adj-submit-btn").click()
                        expect(page.locator("#modal")).not_to_be_visible(timeout=15000)
                        updated = next(d for d in page.request.get(url+"/api/inventory").json() if d["id"]==item["id"])
                        assert updated["quantity"]==item["quantity"]+2,updated
                        page.get_by_role("link", name="Back to Home").click()
                        page.locator("#tile-new-visit").click()
                        expect(page.locator("#reqSearch")).to_be_visible(timeout=20000)
                        page.get_by_role("link", name="Back to Home").click()
                        for tile, heading in [("distribution", "Distribution"), ("volunteers", "Volunteers"), ("reports", "Reports"), ("contacts", "Contacts"), ("settings", "Settings")]:
                            page.locator("#tile-" + tile).click()
                            expect(page.locator("main").get_by_role("heading", name=heading, exact=False).first).to_be_visible(timeout=20000)
                            expect(page.get_by_text("Could not load workspace")).to_have_count(0)
                            capture(tile)
                            page.get_by_role("link", name="Back to Home").click()
                        page.locator("#tile-settings").click()
                        expect(page.locator("#settings-signout-btn")).to_be_visible(timeout=15000)
                        page.locator("#settings-signout-btn").click()
                        expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
                        assert not page.request.get(url+"/api/auth/me").json()["authenticated"]
                        assert not errors, errors
                        assert not failed_requests, failed_requests
                        assert not any(m["horizontal_overflow"] for m in measurements), measurements
                        assert not audit_errors, audit_errors
                        status = "passed"
                    except Exception as exc:
                        failure = str(exc)
                        raise
                    finally:
                        try:
                            capture("final")
                        except Exception as exc:
                            audit_errors.append({"screen":"final","error":str(exc)})
                        finally:
                            if audit_errors:
                                status = "failed"
                            report = {"profile":profile,"orientation":orientation,"mode":"postgres_restricted_browser" if use_postgres else "browser_emulation","database_backend":"PostgreSQL" if use_postgres else "SQLite","engine":engine,"browser_version":browser.version,"commit":os.environ.get("GITHUB_SHA","local"),"status":status,"failure":failure,"page_errors":errors,"server_errors":failed_requests,"measurements":measurements,"accessibility":accessibility,"audit_errors":audit_errors}
                            (OUT / "result.json").write_text(json.dumps(report,indent=2))
                            print(json.dumps({"status":status,"failure":failure,"server_errors":failed_requests,"audit_errors":audit_errors,"accessibility_violations":sum(len(x.get("violations",[])) for x in accessibility)},indent=2),flush=True)
                            context.tracing.stop(path=str(OUT / "trace.zip"))
                            browser.close()
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

if __name__ == "__main__":
    main()
