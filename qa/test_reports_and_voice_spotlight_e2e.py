"""End-to-end regression tests for:
1. Reports page atomic load (no Regional Grant Packs flash before KPI totals).
2. Voice Assistant spotlight clarity & clickability on ALL views (home, households,
   distribution, inventory, volunteers, reports, contacts) — never blurred/blocked.
3. Exact user scenario: "add 20 cans of corn to the inventory" + spoken & typed
   expiration dates -> item_name stays "Corn", no optional field marked Required,
   clicking Save commits directly to /api/inventory.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(db_path: Path, log_path: Path) -> tuple[subprocess.Popen, str]:
    port = _free_port()
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.update(
        {
            "DATABASE_PATH": str(db_path),
            "APP_ENV": "development",
            "AUTH_DISABLED": "true",
            "COOKIE_SECURE": "false",
            "SEED_DEMO_DATA": "true",
        }
    )
    log_fh = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        text=True,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=1) as resp:
                if resp.status == 200:
                    return proc, url
        except Exception:
            if proc.poll() is not None:
                break
            time.sleep(0.4)
    proc.terminate()
    raise RuntimeError(f"Server failed to start on {url}")


def test_reports_atomic_load_and_voice_all_views_e2e():
    tmp_root = Path(tempfile.mkdtemp(prefix="hl-reports-voice-e2e-"))
    db_path = tmp_root / "test.db"
    proc = None
    try:
        proc, base_url = _start_server(db_path, tmp_root / "server.log")
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 860})
            page_errors: list[str] = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            # 1. Reports page atomic render: install MutationObserver before navigating
            page.goto(base_url + "/#home", wait_until="networkidle")
            page.evaluate(
                """() => {
                    window.__hlReportFlash = false;
                    const main = document.getElementById("content");
                    const obs = new MutationObserver(() => {
                        if (main.textContent.includes("Regional Grant & Funder Packs")) {
                            const dyn = document.getElementById("report-dynamic-area");
                            if (!dyn || !dyn.querySelector(".simple-kpi-strip") || dyn.textContent.includes("Calculating pantry totals")) {
                                window.__hlReportFlash = true;
                            }
                        }
                    });
                    obs.observe(main, { childList: true, subtree: true });
                }"""
            )
            page.evaluate("() => { location.hash = '#reports'; }")
            expect(page.locator("#downloadBoardPdfBtn")).to_be_visible(timeout=15000)
            assert page.evaluate("() => window.__hlReportFlash") is False, (
                "Reports page flashed Regional Grant Packs before KPI totals loaded!"
            )

            # 2. Test Voice Spotlight clarity & Save button clickability on ALL views
            view_prompts = [
                ("inventory", "add 20 cans of corn to the inventory"),
                ("households", "register new household Maria Lopez zip 92315 family of 4"),
                ("distribution", "prepared 10 bags"),
                ("volunteers", "add volunteer Sam Rivera"),
                ("reports", "spent 45 dollars at Costco"),
                ("contacts", "add contact Stater Bros"),
            ]
            for view_name, prompt in view_prompts:
                page.goto(f"{base_url}/#{view_name}", wait_until="networkidle")
                page.wait_for_selector(".hl-voice-bar", timeout=10000)
                check = page.evaluate(
                    """async ([v, txt]) => {
                        await window.__hlVoiceController.submitTranscript(txt, v, "voice");
                        await new Promise(r => setTimeout(r, 250));
                        const bar = document.querySelector(".hl-voice-bar");
                        const btn = document.querySelector("[data-va-confirm-btn]");
                        if (!bar || !btn) return { ok: false, reason: "missing bar or confirm btn" };
                        btn.scrollIntoView({ block: "center" });
                        const rect = btn.getBoundingClientRect();
                        const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
                        const barCs = getComputedStyle(bar);
                        const parentCs = bar.parentElement ? getComputedStyle(bar.parentElement) : null;
                        const requiredBadges = [...document.querySelectorAll(".hl-voice-src-tag[data-src='missing']")].map(e => e.closest(".hl-voice-field")?.querySelector("label span")?.textContent);
                        return {
                            ok: true,
                            barOpacity: barCs.opacity,
                            barFilter: barCs.filter,
                            barPointerEvents: barCs.pointerEvents,
                            parentFilter: parentCs?.filter,
                            parentPointerEvents: parentCs?.pointerEvents,
                            hitIsConfirmBtn: hit === btn || btn.contains(hit),
                            hitTag: hit ? hit.tagName + "." + hit.className : null,
                            requiredBadges,
                            draft: window.__hlVoiceController.activeDraft,
                        };
                    }""",
                    [view_name, prompt],
                )
                assert check["ok"], f"Voice draft failed on #{view_name}: {check}"
                assert check["barOpacity"] == "1", f"Voice bar dimmed on #{view_name}: {check}"
                assert check["barFilter"] == "none", f"Voice bar blurred on #{view_name}: {check}"
                assert check["barPointerEvents"] != "none", f"Voice bar unclickable on #{view_name}: {check}"
                assert check["parentFilter"] == "none", f"Voice bar parent blurred on #{view_name}: {check}"
                assert check["hitIsConfirmBtn"] is True, (
                    f"Save button blocked by overlay on #{view_name}! hit={check['hitTag']}"
                )

                # For #inventory, test the exact user scenario end-to-end:
                # spoken expiration date -> item stays "Corn" -> click Save -> verify DB!
                if view_name == "inventory":
                    d = check["draft"]
                    assert d["fields"]["item_name"] == "Corn", f"Expected 'Corn', got {d['fields']['item_name']!r}"
                    assert d["fields"]["quantity"] == 20
                    assert d["fields"]["unit"] == "cans"
                    assert not check["requiredBadges"], (
                        f"Optional fields wrongly labeled Required on #inventory: {check['requiredBadges']}"
                    )

                    # Spoken follow-up expiration date via PATCH API (exact same payload as follow-up voice)
                    patched = page.evaluate(
                        """async () => {
                            const d = window.__hlVoiceController.activeDraft;
                            const r = await fetch(`/api/voice/draft/${d.draft_id}`, {
                                method: "PATCH",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({
                                    revision: d.revision,
                                    field_updates: {},
                                    spoken_correction: "October 15 2027"
                                })
                            });
                            const upd = await r.json();
                            window.__hlVoiceController.activeDraft = upd;
                            window.__hlVoiceController.renderDraftReview();
                            return upd;
                        }"""
                    )
                    assert patched["fields"]["item_name"] == "Corn", (
                        f"Expiration date overwrote item_name! Got {patched['fields']['item_name']!r}"
                    )
                    assert patched["fields"]["date_value"] == "2027-10-15"
                    assert patched["fields"]["date_precision"] == "day"

                    # Click the real Save button in Chromium!
                    page.locator("[data-va-confirm-btn]").click()
                    page.wait_for_function(
                        "() => !window.__hlVoiceController.activeDraft && !document.body.classList.contains('hl-voice-spotlight')",
                        timeout=10000,
                    )

                    # Also test typing a natural date directly in the review form & clicking Save once
                    page.evaluate(
                        """async () => {
                            await window.__hlVoiceController.submitTranscript("add 12 cans of peaches to the inventory", "inventory", "voice");
                        }"""
                    )
                    page.wait_for_selector("#va-f-date_value", timeout=10000)
                    page.locator("#va-f-date_value").fill("12/31/2027")
                    page.locator("[data-va-confirm-btn]").click()
                    page.wait_for_function(
                        "() => !window.__hlVoiceController.activeDraft && !document.body.classList.contains('hl-voice-spotlight')",
                        timeout=10000,
                    )

                    # Test Edit existing inventory item by voice ("edit corn to 15 cans")
                    edit_draft = page.evaluate(
                        """async () => {
                            await window.__hlVoiceController.submitTranscript("edit corn to 15 cans", "inventory", "voice");
                            return window.__hlVoiceController.activeDraft;
                        }"""
                    )
                    assert edit_draft["workflow_id"] == "inventory_adjust", f"Expected inventory_adjust, got {edit_draft}"
                    assert edit_draft["fields"]["item_name"].lower() == "corn"
                    assert edit_draft["fields"]["delta"] == -5
                    page.locator("[data-va-confirm-btn]").click()
                    page.wait_for_function(
                        "() => !window.__hlVoiceController.activeDraft && !document.body.classList.contains('hl-voice-spotlight')",
                        timeout=10000,
                    )

                    # Test Delete existing inventory item by voice ("delete peaches from inventory")
                    del_draft = page.evaluate(
                        """async () => {
                            await window.__hlVoiceController.submitTranscript("delete peaches from inventory", "inventory", "voice");
                            return window.__hlVoiceController.activeDraft;
                        }"""
                    )
                    assert del_draft["workflow_id"] == "delete_inventory_item", f"Expected delete_inventory_item, got {del_draft}"
                    assert del_draft["fields"]["item_name"].lower() == "peaches"
                    page.locator("[data-va-confirm-btn]").click()
                    page.wait_for_function(
                        "() => !window.__hlVoiceController.activeDraft && !document.body.classList.contains('hl-voice-spotlight')",
                        timeout=10000,
                    )

                    # Test mid-sentence "scratch that" full redo + "go back" restart command
                    redo_draft = page.evaluate(
                        """async () => {
                            await window.__hlVoiceController.submitTranscript("add 99 cans of spam scratch that add 8 boxes of organic quinoa to the inventory", "inventory", "voice");
                            return window.__hlVoiceController.activeDraft;
                        }"""
                    )
                    assert redo_draft["fields"]["item_name"] == "Organic Quinoa", f"Expected 'Organic Quinoa', got {redo_draft}"
                    assert redo_draft["fields"]["quantity"] == 8
                    # Now say "go back" -> cancels draft without saving!
                    page.evaluate("() => window.__hlVoiceController.submitTranscript('go back', 'inventory', 'voice')")
                    page.wait_for_function("() => !window.__hlVoiceController.activeDraft", timeout=5000)
                else:
                    # Cancel draft cleanly before moving to next view
                    page.evaluate("() => window.__hlVoiceController.cancelDraft()")

            assert not page_errors, f"Unexpected JS page errors: {page_errors}"
            browser.close()

        # Verify raw database state via HTTP API:
        # - Corn added (20) then edited to 15
        # - Peaches added (12) then deleted
        # - Organic Quinoa cancelled via "go back" (NOT saved!)
        inv = httpx.get(f"{base_url}/api/inventory", timeout=10.0).json()
        by_name = {i["name"].lower(): i for i in inv}
        assert "corn" in by_name, f"Corn not saved to inventory! Items: {list(by_name.keys())}"
        assert int(by_name["corn"]["quantity"]) == 15, f"Expected Corn edited to 15, got {by_name['corn']['quantity']}"
        assert "peaches" not in by_name, f"Peaches should have been deleted by voice! Items: {list(by_name.keys())}"
        assert "organic quinoa" not in by_name, "Cancelled 'go back' draft should not have been saved!"
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(tmp_root, ignore_errors=True)
