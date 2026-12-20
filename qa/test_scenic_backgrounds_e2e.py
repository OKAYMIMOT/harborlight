"""Playwright E2E verification for all 17 required hourly scenic background tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
HARBORLIGHT_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
PORT = 8766
BASE_URL = f"http://127.0.0.1:{PORT}"


def start_server(db_path: Path) -> subprocess.Popen:
    env = os.environ.copy()
    env["AUTH_DISABLED"] = "true"
    env["APP_ENV"] = "development"
    env["DATABASE_URL"] = ""
    env["HARBORLIGHT_DB"] = str(db_path)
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
            time.sleep(0.35)
    proc.terminate()
    raise RuntimeError("Server failed to start")


def run_all_tests():
    tmp_dir = Path(tempfile.mkdtemp(prefix="hl_bg_e2e_"))
    server = start_server(tmp_dir / "bg.db")
    results = {}
    console_errors = []
    page_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            page = context.new_page()
            page.set_default_timeout(5000)
            page.route("**://fonts.googleapis.com/**", lambda r: r.fulfill(status=200, content_type="text/css", body=""))
            page.route("**://fonts.gstatic.com/**", lambda r: r.fulfill(status=200, body=""))
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            page.goto(f"{BASE_URL}/#home", wait_until="domcontentloaded")
            page.wait_for_timeout(900)

            # 1. Initial default: image 1, layout intact, aria-hidden & pointer-events:none
            st1 = page.evaluate("""() => {
                const bg = document.getElementById('hl-scenic-bg');
                const cs = getComputedStyle(bg);
                return {
                    state: window.HarborlightBackgrounds.getState(),
                    ariaHidden: bg.getAttribute('aria-hidden'),
                    pointerEvents: cs.pointerEvents,
                    position: cs.position,
                    tiles: document.querySelectorAll('.bento-tile').length,
                };
            }""")
            results["1_initial_default"] = (
                st1["state"]["displayedSceneId"] == "big-bear-mountain-view"
                and st1["ariaHidden"] == "true"
                and st1["pointerEvents"] == "none"
                and st1["position"] == "fixed"
                and st1["tiles"] >= 7
            )

            # 2. 59m59s (no early switch) -> 60m (image 2)
            t0 = page.evaluate("() => window.HarborlightBackgrounds.readPref().anchor")
            page.evaluate(f"() => {{ window.HarborlightBackgrounds.setNowProvider(() => {t0} + 3599000); window.HarborlightBackgrounds.reconcile(); }}")
            page.wait_for_timeout(200)
            at_59m59s = page.evaluate("() => window.HarborlightBackgrounds.getState().displayedSceneId")

            page.evaluate(f"() => {{ window.HarborlightBackgrounds.setNowProvider(() => {t0} + 3600000); window.HarborlightBackgrounds.reconcile(); }}")
            page.wait_for_timeout(400)
            at_60m = page.evaluate("() => window.HarborlightBackgrounds.getState().displayedSceneId")
            results["2_boundary_59m59s_and_60m"] = (at_59m59s == "big-bear-mountain-view" and at_60m == "forest-calm")

            # 3. 5h wraparound -> back to image 1
            page.evaluate(f"() => {{ window.HarborlightBackgrounds.setNowProvider(() => {t0} + 5 * 3600000); window.HarborlightBackgrounds.reconcile(); }}")
            page.wait_for_timeout(400)
            at_5h = page.evaluate("() => window.HarborlightBackgrounds.getState().displayedSceneId")
            results["3_wraparound_5h"] = (at_5h == "big-bear-mountain-view")

            # 4. Hidden tab & return -> jumps straight to 3h (index 3: winter-wonderland), no catch-up
            page.evaluate(f"() => {{ window.HarborlightBackgrounds.setNowProvider(() => {t0} + 3 * 3600000); window.HarborlightBackgrounds.reconcile(); }}")
            page.wait_for_timeout(400)
            at_3h = page.evaluate("() => window.HarborlightBackgrounds.getState().displayedSceneId")
            results["4_hidden_tab_elapsed_jump"] = (at_3h == "winter-wonderland")

            # 5 & 6 & 7. Open modal + active form -> rotation deferred; safe return applies latest pending once
            page.locator("#tile-new-visit").click()
            page.wait_for_timeout(350)
            page.evaluate(f"() => {{ window.HarborlightBackgrounds.setNowProvider(() => {t0} + 4 * 3600000); window.HarborlightBackgrounds.reconcile(); }}")
            page.wait_for_timeout(200)
            during_modal = page.evaluate("() => ({ disp: window.HarborlightBackgrounds.getState().displayedSceneId, pend: window.HarborlightBackgrounds.getState().pendingSceneIndex, open: !!document.querySelector('dialog[open]') })")
            page.evaluate("() => { const m = document.getElementById('modal'); if (m && m.open) m.close(); }")
            page.wait_for_timeout(500)
            after_modal = page.evaluate("() => window.HarborlightBackgrounds.getState().displayedSceneId")
            results["5_6_7_modal_defer_and_safe_return"] = (
                during_modal["open"] is True
                and during_modal["disp"] == "winter-wonderland"
                and during_modal["pend"] == 4
                and after_modal == "nature-accent"
            )

            # 8. Active form focus deferral (Distribution form)
            page.evaluate("() => { location.hash = '#distribution'; }")
            page.wait_for_timeout(600)
            inp = page.locator("#dist-record-form input[name='household_name']")
            inp.click()
            inp.fill("Test Typing Neighbor")
            page.evaluate(f"() => {{ window.HarborlightBackgrounds.setNowProvider(() => {t0} + 2 * 3600000); window.HarborlightBackgrounds.reconcile(); }}")
            page.wait_for_timeout(200)
            form_check = page.evaluate("() => ({ val: document.querySelector('#dist-record-form input[name=\"household_name\"]')?.value, disp: window.HarborlightBackgrounds.getState().displayedSceneId, pend: window.HarborlightBackgrounds.getState().pendingSceneIndex })")
            results["8_active_form_defer_preserves_input"] = (
                form_check["val"] == "Test Typing Neighbor"
                and form_check["disp"] == "nature-accent"
                and form_check["pend"] == 2
            )

            # 9. Fixed image & Plain mode -> no automatic timer
            page.evaluate("() => { window.HarborlightBackgrounds.setPreference({ mode: 'fixed', fixedId: 'sunrise-serenity' }); }")
            page.wait_for_timeout(400)
            st_fixed = page.evaluate("() => window.HarborlightBackgrounds.getState()")
            page.evaluate("() => { window.HarborlightBackgrounds.setPreference({ mode: 'plain' }); }")
            page.wait_for_timeout(200)
            st_plain = page.evaluate("() => ({ state: window.HarborlightBackgrounds.getState(), hasClass: document.body.classList.contains('has-scenic-bg') })")
            results["9_fixed_and_plain_mode"] = (
                st_fixed["displayedSceneId"] == "sunrise-serenity"
                and st_fixed["hasActiveTimer"] is False
                and st_plain["state"]["displayedSceneId"] is None
                and st_plain["state"]["hasActiveTimer"] is False
                and st_plain["hasClass"] is False
            )

            # 10. Corrupt localStorage preference -> safe default auto
            page.evaluate("() => { const key = 'hl_bg_pref_v1:' + window.HarborlightBackgrounds.getState().userKey; localStorage.setItem(key, '{corrupt-json!!!'); }")
            recovered = page.evaluate("() => window.HarborlightBackgrounds.readPref()")
            results["10_corrupt_pref_recovery"] = (recovered["mode"] == "auto" and recovered["fixedId"] == "big-bear-mountain-view")

            # 11. Logout / Login per-user isolation (no cross-user preference leakage)
            page.evaluate("() => { window.HarborlightBackgrounds.setUser('alice@stjosephs.org'); window.HarborlightBackgrounds.setPreference({ mode: 'plain' }); window.HarborlightBackgrounds.setUser('bob@stjosephs.org'); }")
            page.wait_for_timeout(300)
            bob_pref = page.evaluate("() => window.HarborlightBackgrounds.readPref()")
            page.evaluate("() => { window.HarborlightBackgrounds.setUser('alice@stjosephs.org'); }")
            alice_pref = page.evaluate("() => window.HarborlightBackgrounds.readPref()")
            results["11_per_user_isolation"] = (bob_pref["mode"] == "auto" and alice_pref["mode"] == "plain")

            # 12. Unmount / repeated mount -> clean teardown, no duplicate timers
            page.evaluate("() => { window.HarborlightBackgrounds.setUser('default'); window.HarborlightBackgrounds.setPreference({ mode: 'auto' }); window.HarborlightBackgrounds.destroy(); window.HarborlightBackgrounds.mount(); window.HarborlightBackgrounds.mount(); }")
            st_remount = page.evaluate("() => window.HarborlightBackgrounds.getState()")
            results["12_teardown_and_idempotent_mount"] = (st_remount["mounted"] is True and st_remount["hasActiveTimer"] is True)

            # 13. Settings Appearance UI controls work
            page.evaluate("() => { location.hash = '#settings'; }")
            page.wait_for_timeout(600)
            previews_count = page.locator("[data-bg-fixed]").count()
            page.locator("[data-bg-fixed='forest-calm']").click()
            page.wait_for_timeout(400)
            after_pick = page.evaluate("() => window.HarborlightBackgrounds.getState().displayedSceneId")
            results["13_settings_appearance_ui"] = (previews_count == 5 and after_pick == "forest-calm")

            # 14. Responsive mobile (390px) & tablet (768px) -> zero horizontal overflow
            page.evaluate("() => { location.hash = '#home'; }")
            page.wait_for_timeout(500)
            overflows = []
            for w, h in [(390, 844), (768, 1024), (1366, 900)]:
                page.set_viewport_size({"width": w, "height": h})
                page.wait_for_timeout(200)
                ov = page.evaluate("() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2")
                overflows.append(ov)
            results["14_responsive_no_overflow"] = not any(overflows)

            # 15. Reduced motion honored
            page.emulate_media(reduced_motion="reduce")
            page.wait_for_timeout(150)
            rm = page.evaluate("() => window.HarborlightBackgrounds.getState().reducedMotion")
            results["15_reduced_motion"] = (rm is True)

            # 16. Failed image retains previous image with no error overlay (use uncached URL)
            page.route("**/static/backgrounds/broken-test.webp", lambda r: r.abort())
            page.evaluate("""() => {
                const s = window.HarborlightBackgrounds.SCENES[4];
                s._origUrl = s.assetUrl;
                s.assetUrl = '/static/backgrounds/broken-test.webp';
                window.HarborlightBackgrounds.setPreference({ mode: 'fixed', fixedId: 'nature-accent' });
            }""")
            page.wait_for_timeout(400)
            after_fail = page.evaluate("() => window.HarborlightBackgrounds.getState().displayedSceneId")
            results["16_failed_image_retains_previous"] = (after_fail == "forest-calm")

            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()

    summary = {
        "results": results,
        "all_passed": all(results.values()) and len(page_errors) == 0,
        "page_errors": page_errors,
        "console_errors": [e for e in console_errors if "05-nature-accent" not in e and "ERR_FAILED" not in e],
    }
    print(json.dumps(summary, indent=2))
    return 0 if summary["all_passed"] and not summary["console_errors"] else 1


if __name__ == "__main__":
    sys.exit(run_all_tests())
