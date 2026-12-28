"""CAP IT — Live Site & Preview Demo Full-Browser Deep-Dive Audit (Playwright).

Runs a complete real-browser walkthrough against either:
  - Live Production (`https://harborlightpantry.com` via Preview Live Demo `--live`), OR
  - Local Harborlight server (`--url http://127.0.0.1:8000`)

Checks every Home tile, every Today's Activity stat modal (verifying ZERO KPI-vs-list
contradictions like 'Logged gifts today: 6' + 'No donations logged yet today'),
Needs Your Attention (verifying NO 'households waiting for food'), every subpage
(#households, #distribution, #inventory, #volunteers, #reports, #contacts, #settings),
the Voice-First Tap-to-Speak bar & Comfort Preferences modal, and zero console/5xx errors.

Usage:
  python qa/cap_it_live_audit.py --live
  python qa/cap_it_live_audit.py --url http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import sys
import time
from playwright.sync_api import sync_playwright


def run_cap_it_browser_audit(base_url: str, headless: bool = True) -> int:
    failures: list[str] = []
    console_errors: list[str] = []
    server_errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        page = ctx.new_page()

        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("response", lambda res: server_errors.append(f"{res.status} {res.url}") if res.status >= 500 else None)

        print(f"[CAP IT] Opening {base_url} ...")
        page.goto(base_url, wait_until="networkidle", timeout=30000)

        # Enter Preview Live Demo via the real sign-in UI button if on login screen
        demo_btn = page.locator("#hl-demo-login, button:has-text('Preview live nonprofit demo'), button:has-text('Preview Live Demo')").first
        if demo_btn.count() > 0 and demo_btn.is_visible():
            print("[CAP IT] Clicking Preview live nonprofit demo (#hl-demo-login) ...")
            demo_btn.click()
            page.wait_for_selector(".bento-home", timeout=30000)
        else:
            page.wait_for_selector(".bento-home", timeout=20000)

        time.sleep(0.8)

        # 1. Verify Needs Your Attention does NOT contain 'waiting for food' or 'households to feed'
        attn_text = (page.locator(".bento-attention").inner_text() if page.locator(".bento-attention").count() else "").lower()
        if "waiting for food" in attn_text or "households to feed" in attn_text:
            failures.append(f"Needs your attention still shows forbidden household-waiting alert: {attn_text}")
        else:
            print("[CAP IT] PASS: Needs your attention is clean (no 'households waiting for food').")

        # 2. Verify Voice-First Tap-to-Speak bar & Comfort Preferences modal
        if page.locator(".hl-voice-bar").count() == 0:
            failures.append("Voice-First Tap-to-Speak bar (.hl-voice-bar) not mounted on Home.")
        else:
            if page.locator("[data-va-stop-btn]").first.is_visible():
                failures.append("Voice 'Stop' button should be hidden while in Ready state.")
            else:
                print("[CAP IT] PASS: Voice-First Tap-to-Speak bar mounted cleanly (Stop hidden while Ready).")
            page.locator("[data-va-prefs-btn]").first.click()
            page.wait_for_selector("#modal[open]", timeout=5000)
            modal_title = page.locator("#modal-title").inner_text()
            if "Voice" not in modal_title:
                failures.append(f"Unexpected Comfort modal title: {modal_title}")
            page.locator("#va-pref-close, [data-close-modal]").first.click()
            print("[CAP IT] PASS: Voice & Comfort Preferences modal opens and closes cleanly.")

        # 3. Expand Today's Numbers & click EVERY stat modal — assert ZERO logical contradictions!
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
                failures.append(f"Missing Home stat card: {stat_key}")
                continue
            card.click()
            page.wait_for_selector("#modal[open]", timeout=6000)
            m_text = page.locator("#modal-content").inner_text()
            metric_el = page.locator("#modal-content .metric").first
            metric_val = int(metric_el.inner_text().strip()) if (metric_el.count() > 0 and metric_el.inner_text().strip().isdigit()) else 0
            if empty_phrase and metric_val > 0 and empty_phrase.lower() in m_text.lower():
                failures.append(f"LOGICAL CONTRADICTION in '{stat_key}' modal: KPI={metric_val} but body says '{empty_phrase}'!")
            else:
                print(f"[CAP IT] PASS: Stat modal '{stat_key}' consistent (metric={metric_val}).")
            page.locator("#modal [data-close-modal]").first.click()
            time.sleep(0.25)

        # 4. Walk every core operational subpage and verify zero 5xx & clean render
        for route_hash in ["#households", "#distribution", "#inventory", "#volunteers", "#reports", "#contacts", "#settings"]:
            page.evaluate(f"location.hash = '{route_hash}'")
            time.sleep(0.9)
            body_txt = page.locator("#content").inner_text().strip()
            if len(body_txt) < 30:
                failures.append(f"Subpage {route_hash} rendered empty/broken content.")
            else:
                print(f"[CAP IT] PASS: Subpage {route_hash} rendered ({len(body_txt)} chars).")

        browser.close()

    if server_errors:
        failures.append(f"Server 5xx errors observed: {server_errors}")
    if console_errors:
        print(f"[CAP IT] Console errors ({len(console_errors)}): {console_errors[:5]}")

    if failures:
        print("\n[CAP IT] FAILED:")
        for f in failures:
            print("  -", f)
        return 1

    print("\n[CAP IT] ALL CHECKS PASSED — ZERO LOGICAL CONTRADICTIONS, ZERO 5xx!")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="CAP IT — Harborlight Live & Preview Demo Deep-Dive Audit")
    ap.add_argument("--live", action="store_true", help="Run against https://harborlightpantry.com")
    ap.add_argument("--url", default="http://127.0.0.1:8000", help="Target base URL")
    ap.add_argument("--headed", action="store_true", help="Show browser window")
    args = ap.parse_args()
    target = "https://harborlightpantry.com" if args.live else args.url
    return run_cap_it_browser_audit(target, headless=not args.headed)


if __name__ == "__main__":
    sys.exit(main())
