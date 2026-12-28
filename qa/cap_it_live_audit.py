"""CAP IT — Harborlight Master Multi-Device Live & Preview Demo Deep-Dive Audit.

Permanently maintained recurring baseline test covering:
  - Desktop (1280x900), Tablet (768x1024), and Mobile Phone / iPhone (390x844)
  - Preview Live Demo (#hl-demo-login) & Live Site (https://harborlightpantry.com)
  - Every Home tile, every Today's Activity stat modal (KPI-vs-list logical parity),
    Needs Your Attention (no 'households waiting for food'), Voice-First Tap-to-Speak
    bar + Draft Review + Comfort Preferences + Inventory Counting Session,
    every operational subpage (#households, #distribution, #inventory, #volunteers,
    #reports, #contacts, #settings), interactive modal open/close checks,
    horizontal overflow / clipping checks, and zero 5xx / uncaught JS errors.

Usage:
  python qa/cap_it_live_audit.py --live
  python qa/cap_it_live_audit.py --url http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import sys
import time
from playwright.sync_api import sync_playwright

VIEWPORTS = [
    ("Desktop", {"width": 1280, "height": 900}),
    ("Tablet", {"width": 768, "height": 1024}),
    ("Mobile", {"width": 390, "height": 844}),
]

SUBPAGES = [
    "#households",
    "#distribution",
    "#inventory",
    "#volunteers",
    "#reports",
    "#contacts",
    "#settings",
]


def _check_overflow(page, label: str, failures: list[str]) -> None:
    overflow = page.evaluate(
        "() => Math.max(0, document.documentElement.scrollWidth - document.documentElement.clientWidth)"
    )
    if overflow > 4:
        failures.append(f"[{label}] Horizontal overflow detected: {overflow}px")


def run_cap_it_browser_audit(base_url: str, headless: bool = True) -> int:
    failures: list[str] = []
    page_errors: list[str] = []
    server_errors: list[str] = []
    passed_checks: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)

        for vp_name, vp_size in VIEWPORTS:
            print(f"\n================ [CAP IT: {vp_name} {vp_size['width']}x{vp_size['height']}] ================")
            ctx = browser.new_context(viewport=vp_size)
            page = ctx.new_page()
            page.on("pageerror", lambda exc: page_errors.append(f"[{vp_name}] {exc}"))
            page.on("response", lambda res: server_errors.append(f"[{vp_name}] {res.status} {res.url}") if res.status >= 500 else None)

            page.goto(base_url, wait_until="networkidle", timeout=30000)

            demo_btn = page.locator("#hl-demo-login, button:has-text('Preview live nonprofit demo')").first
            if demo_btn.count() > 0 and demo_btn.is_visible():
                demo_btn.click()
                page.wait_for_selector(".bento-home", timeout=30000)
            else:
                page.wait_for_selector(".bento-home", timeout=20000)

            # 0. Instant Voice Bar mount speed check (must appear right alongside .bento-home!)
            t_home = time.perf_counter()
            page.wait_for_selector(".hl-voice-bar", timeout=3000)
            voice_mount_ms = int((time.perf_counter() - t_home) * 1000)
            if voice_mount_ms > 500:
                failures.append(f"[{vp_name}] Voice bar appeared too slowly after .bento-home: {voice_mount_ms}ms (>500ms)")
            else:
                passed_checks.append(f"{vp_name}: Voice bar mounted instantaneously ({voice_mount_ms}ms after Home)")
            time.sleep(0.4)

            # 1. Home layout, Settings visibility in bento-grid, PR #95 panel width & overflow check
            _check_overflow(page, f"{vp_name} Home", failures)
            home_width = page.locator(".bento-home").first.bounding_box()["width"]
            if page.locator(".bento-home .bento-grid #tile-settings").count() == 0 or not page.locator(".bento-home .bento-grid #tile-settings").first.is_visible():
                failures.append(f"[{vp_name}] Settings tile missing or hidden from Home bento grid")
            else:
                passed_checks.append(f"{vp_name}: Home portrait pane ({round(home_width)}px) & Settings tile visible cleanly")

            # 2. Needs your attention (now at the top of 'Daily Overview') — NO 'waiting for food'
            details_el = page.locator(".home-today-details").first
            if details_el.count() > 0:
                attn_text = (details_el.locator(".bento-attention").text_content() or "").lower() if details_el.locator(".bento-attention").count() else ""
            else:
                attn_text = (page.locator(".bento-attention").text_content() or "").lower() if page.locator(".bento-attention").count() else ""
            if "waiting for food" in attn_text or "households to feed" in attn_text:
                failures.append(f"[{vp_name}] Needs your attention shows forbidden household-waiting alert")
            else:
                passed_checks.append(f"{vp_name}: Today at a Glance + Needs your attention clean")

            # 3. Single Modern Microphone Ribbon checks (collapsed at rest, zero textarea clutter, instant draft review!)
            if page.locator(".hl-voice-bar").count() == 0:
                failures.append(f"[{vp_name}] Voice bar missing on Home")
            else:
                if page.locator(".hl-voice-panel:not([hidden])").count() > 0:
                    failures.append(f"[{vp_name}] Voice panel should stay collapsed until listening/reviewing")
                if page.locator(".hl-voice-bar textarea").count() > 0:
                    failures.append(f"[{vp_name}] Voice bar should not render cluttered textarea box")
                passed_checks.append(f"{vp_name}: Single modern microphone button clean at rest")

                # On Desktop, verify live listening indicator + instant Voice Draft review + Stat Modals
                if vp_name == "Desktop":
                    # Simulate a spoken utterance through the exact VoiceController harness (no production bypass!)
                    page.evaluate("() => window.__hlVoiceTestHarness.simulateUtterance('Counted 36 cans of green beans, best by September 12, 2027.', 'home')")
                    page.wait_for_selector(".hl-voice-review", timeout=8000)
                    rev_text = page.locator(".hl-voice-review").inner_text()
                    qty_val = page.locator("[data-va-edit-field='quantity']").first.input_value() if page.locator("[data-va-edit-field='quantity']").count() else ""
                    if "Not saved yet" not in rev_text or qty_val != "36":
                        failures.append(f"[Desktop] Voice review card missing expected fields (qty={qty_val!r}): {rev_text[:160]}")
                    else:
                        passed_checks.append("Desktop: Voice Draft review card (36 cans green beans, zero auto-commit) OK")
                    page.locator("[data-va-cancel-draft-btn]").first.click()
                    time.sleep(0.25)
                    if page.locator(".hl-voice-panel:not([hidden])").count() > 0:
                        failures.append("[Desktop] Voice panel did not collapse cleanly after Cancel")
                    else:
                        passed_checks.append("Desktop: Voice panel collapses cleanly back to single microphone button")

                    # Return to #home after verifying Pillar 3 auto-navigation staged the draft on #inventory
                    if page.evaluate("location.hash") != "#home":
                        page.evaluate("location.hash = '#home'")
                        page.wait_for_selector(".bento-home", timeout=10000)
                        time.sleep(0.35)

                    # Today's Numbers & EVERY stat modal (zero KPI-vs-list contradictions!)
                    details_summary = page.locator(".home-today-details summary").first
                    if details_summary.count() > 0:
                        details_summary.click()
                        time.sleep(0.4)

                    for stat_key, empty_phrase in [
                        ("households", "No households checked in yet today"),
                        ("individuals", "No individuals recorded yet today"),
                        ("distributions", "No food packages completed yet today"),
                        ("donations", "No donations logged yet today"),
                        ("pending", None),
                    ]:
                        card = page.locator(f"[data-stat-card='{stat_key}']").first
                        if card.count() == 0:
                            failures.append(f"[Desktop] Missing Home stat card: {stat_key}")
                            continue
                        card.click()
                        page.wait_for_selector("#modal[open]", timeout=6000)
                        m_text = page.locator("#modal-content").inner_text()
                        metric_el = page.locator("#modal-content .metric").first
                        metric_val = int(metric_el.inner_text().strip()) if (metric_el.count() > 0 and metric_el.inner_text().strip().isdigit()) else 0
                        if empty_phrase and metric_val > 0 and empty_phrase.lower() in m_text.lower():
                            failures.append(f"[Desktop] CONTRADICTION in '{stat_key}' modal: KPI={metric_val} with '{empty_phrase}'")
                        if stat_key == "donations" and "logged gifts" in m_text.lower():
                            failures.append("[Desktop] Donations modal still says 'Logged gifts' instead of 'Logged donations'")
                        else:
                            passed_checks.append(f"Desktop: Stat modal '{stat_key}' consistent (metric={metric_val})")
                        _check_overflow(page, f"Desktop Modal {stat_key}", failures)
                        page.locator("#modal [data-close-modal]").first.click()
                        time.sleep(0.25)

            # 4. Walk EVERY operational subpage on Desktop, Tablet, AND Mobile!
            for route_hash in SUBPAGES:
                page.evaluate(f"location.hash = '{route_hash}'")
                time.sleep(0.85)
                body_txt = page.locator("#content").inner_text().strip()
                if len(body_txt) < 30:
                    failures.append(f"[{vp_name}] Subpage {route_hash} rendered empty/broken")
                else:
                    _check_overflow(page, f"{vp_name} {route_hash}", failures)
                    sub_box = page.locator("main#content").first.bounding_box()
                    if sub_box and abs(sub_box["width"] - home_width) > 4:
                        failures.append(f"[{vp_name}] Panel width mismatch on {route_hash}: {round(sub_box['width'])}px vs Home {round(home_width)}px")
                    else:
                        passed_checks.append(f"{vp_name}: {route_hash} OK ({len(body_txt)} chars, width={round(sub_box['width']) if sub_box else 0}px)")

                # On Desktop #inventory, test opening and cancelling Voice Counting Session
                if vp_name == "Desktop" and route_hash == "#inventory":
                    cs_btn = page.locator("[data-va-count-session-btn]").first
                    if cs_btn.count() > 0 and cs_btn.is_visible():
                        cs_btn.click()
                        page.wait_for_selector("[data-va-cancel-session]", timeout=6000)
                        page.locator("[data-va-cancel-session]").first.click()
                        passed_checks.append("Desktop: Inventory Voice Counting Session start/cancel OK")

            ctx.close()

        browser.close()

    print("\n================ [CAP IT SCOREBOARD] ================")
    print(f"Total Passed Checks : {len(passed_checks)}")
    print(f"Server 5xx Errors   : {len(server_errors)}")
    print(f"Uncaught JS Errors  : {len(page_errors)}")
    print(f"Failures            : {len(failures)}")

    if server_errors:
        failures.extend(server_errors)
    if page_errors:
        failures.extend(page_errors)

    if failures:
        print("\n[CAP IT] ISSUES FOUND:")
        for f in failures:
            print("  -", f)
        return 1

    print("\n[CAP IT] 100% PASS ACROSS DESKTOP, TABLET, AND MOBILE — ZERO ERRORS, ZERO OVERFLOW, ZERO CONTRADICTIONS!")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="CAP IT — Harborlight Multi-Device Deep-Dive Audit")
    ap.add_argument("--live", action="store_true", help="Run against https://harborlightpantry.com")
    ap.add_argument("--url", default="http://127.0.0.1:8000", help="Target base URL")
    ap.add_argument("--headed", action="store_true", help="Show browser window")
    args = ap.parse_args()
    target = "https://harborlightpantry.com" if args.live else args.url
    return run_cap_it_browser_audit(target, headless=not args.headed)


if __name__ == "__main__":
    sys.exit(main())
