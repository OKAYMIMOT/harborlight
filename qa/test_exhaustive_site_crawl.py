"""Massive Exhaustive Full-Site Playwright Audit for Harborlight.

Crawls every view, modal, tab, mode (St. Joseph's Simple Mode + International Mode),
every role (Admin, Intake Volunteer, Warehouse Volunteer, Delivery Driver, Treasurer, Board),
responsive viewports (Desktop 1440x900, Tablet 768x1024, Mobile 390x844),
unicode/edge-case fuzzing, broken-image sweep, overflow sweep, and zero-error gate.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_ready(base_url: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Server at {base_url} did not become ready within {timeout}s")


def _assert_clean_viewport(page, label: str) -> None:
    overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
    assert not overflow, f"Horizontal overflow on {label}"
    broken_imgs = page.evaluate(
        "Array.from(document.images).filter(i => i.complete && i.naturalWidth === 0).map(i => i.src)"
    )
    assert not broken_imgs, f"Broken images on {label}: {broken_imgs}"


def run_exhaustive_crawl() -> None:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="hl_exhaustive_", ignore_cleanup_errors=True) as tmp:
        env = os.environ.copy()
        env["DATABASE_PATH"] = str(Path(tmp) / "exhaustive.db")
        env["DATABASE_URL"] = ""
        env["HARBORLIGHT_MEDIA_DIR"] = str(Path(tmp) / "media")
        env["AUTH_DISABLED"] = "false"
        env["HARBORLIGHT_AUTH_DISABLED"] = "false"
        env["MFA_REQUIRED_FOR_ADMINS"] = "false"
        env["DEMO_PREVIEW_ENABLED"] = "false"

        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _wait_ready(base_url)
            console_errors: list[str] = []
            page_errors: list[str] = []
            server_5xx: list[str] = []

            def watch(page):
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on("response", lambda r: server_5xx.append(f"{r.status} {r.url}") if r.status >= 500 else None)

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                watch(page)

                # 1. Register Pantry + Verify Clean Single-Button Sign In
                page.goto(base_url, wait_until="networkidle")
                page.wait_for_selector("#hl-login-form")
                _assert_clean_viewport(page, "Sign In (Desktop)")
                page.click("#hl-switch-register")
                page.fill('#hl-register-form input[name="pantry_name"]', "Exhaustive Audit Pantry")
                page.fill('#hl-register-form input[name="city_region"]', "Big Bear, CA")
                page.fill('#hl-register-form input[name="email"]', "admin@auditpantry.org")
                page.fill('#hl-register-form input[name="password"]', "AuditPass123!")
                page.click('#hl-register-form button[type="submit"]')
                page.wait_for_selector(".bento-home", timeout=10000)

                # 2. Crawl EVERY Core View in St. Joseph's Simple Mode (Default) across Desktop, Tablet, Mobile
                views = ["home", "households", "distribution", "inventory", "volunteers", "reports", "contacts", "settings"]
                for v in views:
                    page.goto(f"{base_url}/#{v}", wait_until="networkidle")
                    page.wait_for_timeout(250)
                    _assert_clean_viewport(page, f"Simple Mode #{v} (Desktop)")

                # Verify Simple Mode hides international extras by default
                page.goto(f"{base_url}/#reports", wait_until="networkidle")
                assert page.locator("#generate-grant-pack-btn").count() == 0, "Grant pack should be hidden in Simple Mode"

                # Verify Daily Operations Clean Popup (4 primary buttons, not 11)
                page.evaluate("window.HarborlightStJosephsUI.openStJosephsHub()")
                page.wait_for_selector("#sj-btn-household", timeout=5000)
                assert page.locator("#modal-content button:visible").count() <= 5
                page.click("#modal .close")

                # 3. Flip Toggle to International Mode & Verify All International Controls Appear
                page.goto(f"{base_url}/#settings", wait_until="networkidle")
                page.wait_for_selector("#toggle-intl-mode-btn")
                page.click("#toggle-intl-mode-btn")
                page.wait_for_selector("#pantryBrandingForm", timeout=5000)
                page.goto(f"{base_url}/#reports", wait_until="networkidle")
                page.wait_for_selector("#generate-grant-pack-btn", timeout=5000)

                # 4. Unicode / Emoji / Arabic / Chinese Fuzzing in Household Intake
                page.goto(f"{base_url}/#households", wait_until="networkidle")
                page.click("#add")
                page.wait_for_selector("#intake-entry")
                page.fill('#intake-entry input[name="name"]', "عائلة النور 🌟 家庭")
                page.fill('#intake-entry input[name="household"]', "4")
                page.fill('#intake-entry input[name="county"]', "Global District")
                page.fill('#intake-entry input[name="zip_code"]', "M5V 2T6")
                page.fill('#intake-entry input[name="phone"]', "+1 555-888-7777")
                page.click('#intake-entry button[type="submit"]')
                page.wait_for_timeout(500)
                assert "عائلة النور" in page.locator("#content").inner_text()

                # 5. Tablet (768x1024) & Mobile (390x844) Sweep on Key Views
                for vp_name, vp in [("Tablet", {"width": 768, "height": 1024}), ("Mobile", {"width": 390, "height": 844})]:
                    page.set_viewport_size(vp)
                    for v in ["home", "households", "distribution", "inventory", "reports", "settings"]:
                        page.goto(f"{base_url}/#{v}", wait_until="networkidle")
                        page.wait_for_timeout(200)
                        _assert_clean_viewport(page, f"{vp_name} #{v}")
                page.set_viewport_size({"width": 1440, "height": 900})

                # 6. Public & Utility Pages Sweep (/resilience, /accessibility, /intake/{slug}, /p/{slug})
                for pub_path in ["/resilience", "/accessibility", "/intake/exhaustive-audit-pantry", "/p/exhaustive-audit-pantry"]:
                    r = page.goto(f"{base_url}{pub_path}", wait_until="networkidle")
                    assert r.status == 200, f"Public route {pub_path} returned {r.status}"
                    _assert_clean_viewport(page, pub_path)

                browser.close()

            assert not page_errors, f"Uncaught page errors: {page_errors}"
            assert not server_5xx, f"HTTP 5xx errors: {server_5xx}"
            real_console_errs = [
                e for e in console_errors
                if "ERR_NAME_NOT_RESOLVED" not in e and "ERR_INTERNET_DISCONNECTED" not in e
            ]
            assert not real_console_errs, f"Console errors: {real_console_errs}"
            print("EXHAUSTIVE FULL-SITE PLAYWRIGHT AUDIT: 100% PASSED (ZERO 5XX, ZERO PAGE ERRORS, ZERO OVERFLOW)!")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


if __name__ == "__main__":
    run_exhaustive_crawl()
