"""Focused browser regressions against the real local app; fictional data only."""
import os
import shutil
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
    with tempfile.TemporaryDirectory(prefix="hl-navigation-") as td:
        env = os.environ.copy()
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
                            raise RuntimeError("Test server exited")
                        time.sleep(.3)
                else:
                    raise RuntimeError("Test server failed to start")
                with sync_playwright() as p:
                    engine = os.environ.get("HL_BROWSER_ENGINE", "chromium")
                    browser = getattr(p, engine).launch()
                    # Representative emulations, not physical-device certification.
                    device = os.environ.get("HL_BROWSER_DEVICE", "iPhone 11" if engine == "webkit" else "Galaxy S9+")
                    opts = dict(p.devices[device])
                    opts.pop("default_browser_type", None)
                    context = browser.new_context(**opts)
                    context.tracing.start(screenshots=True, snapshots=True, sources=True)
                    page = context.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    try:
                        page.goto(url, wait_until="domcontentloaded")
                        expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
                        page.locator("#hl-switch-register").click()
                        expect(page.locator("#hl-register-form")).to_be_visible()
                        page.locator("#hl-switch-signin").scroll_into_view_if_needed()
                        page.screenshot(path=str(OUT / "registration.png"), full_page=True)
                        page.locator("#hl-switch-signin").click()
                        page.locator("#hl-login-form input[name=email]").fill(env["ADMIN_EMAIL"])
                        page.locator("#hl-login-form input[name=password]").fill(env["ADMIN_PASSWORD"])
                        page.locator("#hl-login-form button[type=submit]").click()
                        expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)
                        page.screenshot(path=str(OUT / "home.png"), full_page=True)
                        page.locator("#tile-inventory").click()
                        expect(page.get_by_role("heading", name="Inventory & Donations", exact=False)).to_be_visible(timeout=20000)
                        expect(page.get_by_text("Could not load workspace")).to_have_count(0)
                        page.locator("#inventory-expiry summary").click()
                        expect(page.locator("#inv-receive-lot-btn")).to_be_visible()
                        page.get_by_text("Donors & donation history", exact=True).click()
                        page.locator("#add-donor-btn").click()
                        expect(page.locator("#modal-title")).to_have_text("Add Donor")
                        page.locator("#modal .close").click()
                        page.screenshot(path=str(OUT / "inventory.png"), full_page=True)
                        page.get_by_role("link", name="Back to Home").click()
                        page.locator("#tile-households").click()
                        expect(page.locator("#reqSearch")).to_be_visible(timeout=20000)
                        page.get_by_role("link", name="Back to Home").click()
                        for tile, heading in [("distribution", "Distribution"), ("volunteers", "Volunteers"), ("reports", "Reports"), ("contacts", "Contacts"), ("settings", "Settings")]:
                            page.locator("#tile-" + tile).click()
                            expect(page.locator("main").get_by_role("heading", name=heading, exact=False).first).to_be_visible(timeout=20000)
                            expect(page.get_by_text("Could not load workspace")).to_have_count(0)
                            page.screenshot(path=str(OUT / (tile + ".png")), full_page=True)
                            page.get_by_role("link", name="Back to Home").click()
                        page.locator("#hl-logout").click()
                        expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
                        assert not errors, errors
                    finally:
                        page.screenshot(path=str(OUT / "final.png"), full_page=True)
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
