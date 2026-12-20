"""Harborlight Playwright AI Monkey-Testing & Full-UI Stress Test.

Starts a local isolated Harborlight server, opens Chromium via Playwright,
systematically clicks every interactive button/tab/modal across all views,
runs end-to-end CRUD + Edit + Smart Workflows, and performs rapid random
monkey-clicking to catch console errors, page crashes, 4xx/5xx API errors,
and dead buttons.
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
HARBORLIGHT_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
PORT = 8765
BASE_URL = f"http://127.0.0.1:{PORT}"

VIEWS = ["home", "households", "distribution", "inventory", "volunteers", "reports", "contacts", "settings"]

# Buttons we skip during blind clicking (destructive or session-ending or OS file/print dialogs)
SKIP_BUTTON_PATTERNS = (
    "sign out",
    "delete",
    "remove",
    "redact",
    "print",
    "download",
    "export",
    "voice",
    "camera",
    "scan with camera",
    "mfa",
    "turn off mfa",
    "set up mfa",
    "close dialog",
)


def start_server(db_path: Path) -> subprocess.Popen:
    env = os.environ.copy()
    env["AUTH_DISABLED"] = "true"
    env["APP_ENV"] = "development"
    env["HARBORLIGHT_DB"] = str(db_path)
    env["DATABASE_URL"] = ""
    proc = subprocess.Popen(
        [str(HARBORLIGHT_PYTHON), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 25
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=2) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.4)
    out = proc.stdout.read() if proc.stdout else ""
    proc.terminate()
    raise RuntimeError(f"Harborlight server failed to start on {BASE_URL}:\n{out[:2000]}")


def run_stress_test() -> Dict[str, Any]:
    tmp_dir = Path(tempfile.mkdtemp(prefix="hl_monkey_"))
    db_path = tmp_dir / "monkey.db"
    print("[monkey] Starting local Harborlight server...", flush=True)
    server = start_server(db_path)
    print("[monkey] Server UP! Launching headless Chromium...", flush=True)

    report: Dict[str, Any] = {
        "console_errors": [],
        "page_errors": [],
        "http_errors": [],
        "dead_buttons": [],
        "buttons_tested": 0,
        "monkey_clicks": 0,
        "crud_checks": {},
        "views_checked": [],
    }

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            page = context.new_page()
            page.set_default_timeout(4000)

            # Fulfill external font requests locally so offline runs never stall or log ERR_FAILED
            page.route("**://fonts.googleapis.com/**", lambda route: route.fulfill(status=200, content_type="text/css", body=""))
            page.route("**://fonts.gstatic.com/**", lambda route: route.fulfill(status=200, body=""))

            # Prevent print() / window.open() from blocking headless runs
            page.add_init_script("window.print = () => { window.__hlPrintCalled = true; };")

            dialog_events: List[str] = []
            net_events: List[Dict[str, Any]] = []

            def on_dialog(d):
                dialog_events.append(f"{d.type}:{d.message[:80]}")
                try:
                    d.dismiss()
                except Exception:
                    pass

            def on_console(msg):
                if msg.type == "error":
                    report["console_errors"].append({"url": page.url, "text": msg.text})

            def on_pageerror(err):
                report["page_errors"].append({"url": page.url, "error": str(err)})

            def on_response(resp):
                net_events.append({"url": resp.url, "status": resp.status, "method": resp.request.method})
                if resp.status >= 400 and "/favicon" not in resp.url:
                    report["http_errors"].append({
                        "url": resp.url,
                        "method": resp.request.method,
                        "status": resp.status,
                        "page": page.url,
                    })

            page.on("dialog", on_dialog)
            page.on("console", on_console)
            page.on("pageerror", on_pageerror)
            page.on("response", on_response)

            print("[monkey] Server ready, navigating to /#home...", file=sys.stderr, flush=True)
            page.goto(f"{BASE_URL}/#home", wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(1200)
            print("[monkey] Loaded Home, starting Phase 1...", file=sys.stderr, flush=True)

            # ---------------------------------------------------------------
            # Phase 1: Structured Full-Coverage Click Audit Across Every View
            # ---------------------------------------------------------------
            for view_name in VIEWS:
                page.evaluate(f"() => {{ const m = document.getElementById('modal'); if (m && m.open) m.close(); location.hash = '#{view_name}'; }}")
                page.wait_for_timeout(700)
                report["views_checked"].append(view_name)

                # Expand any <details> summaries so nested buttons are tested too
                summaries = page.locator("#content details > summary")
                for idx in range(summaries.count()):
                    try:
                        if summaries.nth(idx).is_visible():
                            summaries.nth(idx).click(timeout=1500)
                            page.wait_for_timeout(150)
                    except Exception:
                        pass

                # Collect visible buttons inside #content and header topbar (on home)
                selector = "#content button, header.topbar button" if view_name == "home" else "#content button"
                unique_indices = page.evaluate(
                    """(sel) => {
                        const nodes = Array.from(document.querySelectorAll(sel));
                        const seen = new Set();
                        const out = [];
                        nodes.forEach((el, idx) => {
                            if (el.disabled) return;
                            const rect = el.getBoundingClientRect();
                            if (rect.width === 0 || rect.height === 0) return;
                            const label = (el.innerText || el.getAttribute('aria-label') || el.id || '').trim();
                            if (!label) return;
                            const key = (el.id || '') + '|' + label;
                            if (seen.has(key)) return;
                            seen.add(key);
                            out.push({ idx, label, id: el.id || '', type: (el.getAttribute('type') || '').toLowerCase() });
                        });
                        return out;
                    }""",
                    selector,
                )
                print(f"[monkey] View #{view_name}: {len(unique_indices)} unique visible buttons", flush=True)

                for item in unique_indices:
                    i = item["idx"]
                    label = item["label"]
                    btn_id = item["id"]
                    btn_type = item["type"]
                    low = label.lower()
                    if any(pat in low for pat in SKIP_BUTTON_PATTERNS):
                        continue
                    if btn_type == "submit":
                        continue

                    # Re-navigate if previous button switched view
                    if not page.url.endswith(f"#{view_name}"):
                        page.evaluate(f"() => {{ location.hash = '#{view_name}'; }}")
                        page.wait_for_timeout(400)
                        for idx in range(page.locator("#content details > summary").count()):
                            try:
                                s_el = page.locator("#content details > summary").nth(idx)
                                if s_el.is_visible():
                                    s_el.click(timeout=1000)
                            except Exception:
                                pass

                    # Close modal if open
                    page.evaluate("() => { const m = document.getElementById('modal'); if (m && m.open) m.close(); }")
                    page.wait_for_timeout(50)

                    btns_now = page.locator(selector)
                    if i >= btns_now.count():
                        continue
                    btn = btns_now.nth(i)
                    try:
                        if not btn.is_visible() or btn.is_disabled():
                            continue
                    except Exception:
                        continue

                    # Snapshot state before click
                    before_hash = page.url
                    before_modal = page.evaluate("() => !!(document.getElementById('modal') && document.getElementById('modal').open)")
                    before_net = len(net_events)
                    before_dlg = len(dialog_events)
                    before_body_len = page.evaluate("() => document.body.innerHTML.length")
                    before_pressed = btn.get_attribute("aria-pressed") or ""
                    before_class = btn.get_attribute("class") or ""
                    before_toast = page.evaluate("() => (document.getElementById('toast')?.textContent || '').trim()")

                    report["buttons_tested"] += 1
                    try:
                        btn.click(timeout=2500)
                        page.wait_for_timeout(350)
                    except Exception as exc:
                        report["dead_buttons"].append({
                            "view": view_name,
                            "label": label,
                            "id": btn_id,
                            "reason": f"Click threw error: {exc}",
                        })
                        continue

                    after_hash = page.url
                    after_modal = page.evaluate("() => !!(document.getElementById('modal') && document.getElementById('modal').open)")
                    after_net = len(net_events)
                    after_dlg = len(dialog_events)
                    after_body_len = page.evaluate("() => document.body.innerHTML.length")
                    after_toast = page.evaluate("() => (document.getElementById('toast')?.textContent || '').trim()")
                    try:
                        after_pressed = btn.get_attribute("aria-pressed") or ""
                        after_class = btn.get_attribute("class") or ""
                    except Exception:
                        after_pressed = before_pressed
                        after_class = before_class

                    had_effect = (
                        after_hash != before_hash
                        or after_modal != before_modal
                        or after_net != before_net
                        or after_dlg != before_dlg
                        or abs(after_body_len - before_body_len) > 5
                        or after_pressed != before_pressed
                        or after_class != before_class
                        or after_toast != before_toast
                        or ("simple-tab" in before_class and "is-active" in before_class)
                    )
                    if not had_effect:
                        report["dead_buttons"].append({
                            "view": view_name,
                            "label": label,
                            "id": btn_id,
                            "reason": "Clicked but produced no visible UI, modal, state, or network change.",
                        })

                    # Reset Practice Mode or Large Text if toggled on
                    if "practice: on" in (after_toast.lower() + " " + label.lower()):
                        page.evaluate("() => { if (window.HarborlightSmart?.isPracticeMode?.()) window.HarborlightSmart.togglePracticeMode(false); }")
                    page.evaluate("() => { const m = document.getElementById('modal'); if (m && m.open) m.close(); }")

            print("[monkey] Phase 1 done, starting Phase 2 (CRUD & Edit)...", flush=True)
            # ---------------------------------------------------------------
            # Phase 2: Real End-to-End CRUD & Edit Workflows
            # ---------------------------------------------------------------
            # 2A. Household Create -> Edit
            page.evaluate("() => { location.hash = '#households'; }")
            page.wait_for_timeout(600)
            page.locator("#add").click()
            page.wait_for_timeout(300)
            page.fill("#intake-entry input[name='name']", "Monkey Test Family")
            page.fill("#intake-entry input[name='household']", "3")
            page.fill("#intake-entry input[name='zip_code']", "92315")
            page.locator("#intake-entry button[type='submit']").click()
            page.wait_for_timeout(700)
            edit_hh_btn = page.locator("[data-edit-hh]").first
            if edit_hh_btn.is_visible():
                edit_hh_btn.click()
                page.wait_for_timeout(300)
                page.fill("#edit-hh-form input[name='name']", "Monkey Edited Family")
                page.fill("#edit-hh-form input[name='household']", "5")
                page.locator("#edit-hh-form button[type='submit']").click()
                page.wait_for_timeout(700)
                report["crud_checks"]["household_create_edit"] = "Monkey Edited Family" in page.content()
            else:
                report["crud_checks"]["household_create_edit"] = False

            # 2B. Volunteer Create -> Edit
            page.evaluate("() => { location.hash = '#volunteers'; }")
            page.wait_for_timeout(600)
            page.locator("#add").click()
            page.wait_for_timeout(300)
            page.fill("#entry input[name='name']", "Monkey Volunteer")
            page.fill("#entry input[name='phone']", "909-555-7777")
            page.locator("#entry button[type='submit']").click()
            page.wait_for_timeout(700)
            page.locator("[data-vtab='directory']").click()
            page.wait_for_timeout(300)
            edit_vol_btn = page.locator("[data-edit-vol]").first
            if edit_vol_btn.is_visible():
                edit_vol_btn.click()
                page.wait_for_timeout(300)
                page.fill("#edit-vol-form input[name='name']", "Monkey Volunteer Edited")
                page.locator("#edit-vol-form button[type='submit']").click()
                page.wait_for_timeout(700)
                page.locator("[data-vtab='directory']").click()
                page.wait_for_timeout(300)
                report["crud_checks"]["volunteer_create_edit"] = "Monkey Volunteer Edited" in page.content()
            else:
                report["crud_checks"]["volunteer_create_edit"] = False

            # 2C. Team User Create -> Edit in Settings
            page.evaluate("() => { location.hash = '#settings'; }")
            page.wait_for_timeout(700)
            monkey_email = f"monkey.{int(time.time())}@stjosephs.org"
            page.fill("#newTeamUser input[name='email']", monkey_email)
            page.fill("#newTeamUser input[name='password']", "MonkeyPass123!")
            page.locator("#newTeamUser button[type='submit']").click()
            page.wait_for_timeout(800)
            edit_usr_btn = page.locator("#teamUserList [data-edit-user]").last
            if edit_usr_btn.is_visible():
                edit_usr_btn.click()
                page.wait_for_timeout(300)
                page.select_option("#edit-user-form select[name='sj_role']", "inventory_staff")
                page.locator("#edit-user-form button[type='submit']").click()
                page.wait_for_timeout(700)
                report["crud_checks"]["team_user_create_edit"] = monkey_email in page.content()
            else:
                report["crud_checks"]["team_user_create_edit"] = False

            # 2D. Smart Workflows 3-tap Returning Check-In
            page.evaluate("() => { location.hash = '#home'; }")
            page.wait_for_timeout(600)
            page.locator("#tile-new-visit").click()
            page.wait_for_timeout(500)
            pick_btn = page.locator("[data-pick-hh]").first
            if pick_btn.is_visible():
                pick_btn.click()
                page.wait_for_timeout(350)
                page.locator("#sm-ci-confirm").click()
                page.wait_for_timeout(600)
                report["crud_checks"]["smart_3tap_checkin"] = "All done!" in page.content()
                page.evaluate("() => { const m = document.getElementById('modal'); if (m && m.open) m.close(); }")
            else:
                report["crud_checks"]["smart_3tap_checkin"] = False

            print("[monkey] Phase 2 done, starting Phase 3 (Rapid Monkey Clicks)...", flush=True)
            # ---------------------------------------------------------------
            # Phase 3: Rapid Random Monkey-Clicking (40 rapid actions)
            # ---------------------------------------------------------------
            rng = random.Random(42)
            for _ in range(40):
                target_view = rng.choice(VIEWS)
                page.evaluate(f"() => {{ const m = document.getElementById('modal'); if (m && m.open) m.close(); location.hash = '#{target_view}'; }}")
                page.wait_for_timeout(250)
                candidates = page.locator("#content button:not([type='submit']), #content a.simple-tab, #content .bento-tile")
                cnt = candidates.count()
                if cnt == 0:
                    continue
                chosen = candidates.nth(rng.randrange(cnt))
                try:
                    if not chosen.is_visible() or chosen.is_disabled():
                        continue
                    txt = (chosen.inner_text(timeout=500) or "").lower()
                    if any(pat in txt for pat in SKIP_BUTTON_PATTERNS):
                        continue
                    chosen.click(timeout=1200)
                    report["monkey_clicks"] += 1
                    page.wait_for_timeout(150)
                except Exception:
                    pass

            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()

    return report


if __name__ == "__main__":
    result = run_stress_test()
    print(json.dumps(result, indent=2))
    has_failures = bool(
        result["console_errors"]
        or result["page_errors"]
        or result["http_errors"]
        or result["dead_buttons"]
        or not all(result["crud_checks"].values())
    )
    sys.exit(1 if has_failures else 0)
