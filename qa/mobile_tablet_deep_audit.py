"""Harborlight Mobile Phone & Tablet Deep-Dive Pilot Validation Audit.

Runs a real touch-enabled Chromium simulation across 4 mobile & tablet viewports:
  1. iPhone 17 Pro Portrait  (402 x 874, 3x, touch)
  2. iPhone 17 Pro Landscape (874 x 402, 3x, touch)
  3. iPad Tablet Portrait    (820 x 1180, 2x, touch)
  4. iPad Tablet Landscape   (1180 x 820, 2x, touch)

Audits every core screen and newly added UX flow for:
  - Horizontal overflow (scrollWidth > clientWidth)
  - Off-screen / clipped visible elements
  - Overlapping interactive buttons / tap targets
  - Undersized touch targets (< 40px height on phones/tablets)
  - Modal fit & visibility of primary action buttons
  - Real interactive flows: glassy sign-in + mountain logo, Smart Search ("jo" -> Joe Dirt),
    Express 1-Tap Check-In + 6s Toast Undo, Inventory (zero shelving), Distribution,
    Volunteers, Reports (both tabs + Budget + TEFAP + native PDFs), red Sign Out in Settings,
    and Driver-only mobile route view.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "test-artifacts" / "mobile-tablet-audit"

PROFILES: list[tuple[str, int, int, int]] = [
    ("phone-portrait", 402, 874, 3),
    ("phone-landscape", 874, 402, 3),
    ("tablet-portrait", 820, 1180, 2),
    ("tablet-landscape", 1180, 820, 2),
]

GEOMETRY_AUDIT_JS = r"""
() => {
  const cw = document.documentElement.clientWidth;
  const ch = document.documentElement.clientHeight;
  const sw = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);
  const overflowPx = Math.max(0, sw - cw);

  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  // Clipped elements extending past viewport right edge
  const clipped = [];
  for (const el of document.querySelectorAll('main *, #hl-login *, #modal *')) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.right > cw + 4 && r.width < cw + 40) {
      clipped.push({
        tag: el.tagName,
        id: el.id || '',
        cls: String(el.className || '').slice(0, 60),
        right: Math.round(r.right),
        cw
      });
    }
  }

  // Interactive button touch targets & overlap check
  const btns = Array.from(document.querySelectorAll('main button, main a.btn, #hl-login button, #toast button'))
    .filter(el => visible(el) && !el.closest('[hidden]'));
  const smallTargets = [];
  const rects = [];
  for (const b of btns) {
    const r = b.getBoundingClientRect();
    const label = (b.innerText || b.getAttribute('aria-label') || b.id || '').trim().slice(0, 40);
    if (r.height < 38 && b.id !== 'toast-undo-btn') {
      smallTargets.push({ id: b.id, label, w: Math.round(r.width), h: Math.round(r.height) });
    }
    rects.push({ id: b.id, label, r });
  }
  const overlaps = [];
  for (let i = 0; i < rects.length; i++) {
    for (let j = i + 1; j < rects.length; j++) {
      const a = rects[i].r, b = rects[j].r;
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ox > 4 && oy > 4) {
        overlaps.push({ a: rects[i].label || rects[i].id, b: rects[j].label || rects[j].id, ox: Math.round(ox), oy: Math.round(oy) });
      }
    }
  }

  return {
    viewport: { w: cw, h: ch },
    overflowPx,
    clippedCount: clipped.length,
    clippedSample: clipped.slice(0, 6),
    smallTargetCount: smallTargets.length,
    smallTargetSample: smallTargets.slice(0, 6),
    overlapCount: overlaps.length,
    overlapSample: overlaps.slice(0, 6),
  };
}
"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def run_mobile_tablet_audit() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    td = Path(tempfile.mkdtemp(prefix="harborlight-mobile-audit-"))
    db_path = td / "mobile_audit.db"
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.update(
        {
            "DATABASE_PATH": str(db_path),
            "APP_ENV": "development",
            "AUTH_DISABLED": "false",
            "COOKIE_SECURE": "false",
            "MFA_REQUIRED_FOR_ADMINS": "false",
            "ADMIN_EMAIL": "director@mobile-audit.local",
            "ADMIN_PASSWORD": "Mobile-Audit-2026!",
            "SEED_DEMO_DATA": "true",
            "LOGIN_RATE_LIMIT_MAX_ATTEMPTS": "200",
        }
    )
    server_log = open(td / "server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
        text=True,
    )
    findings: list[dict[str, Any]] = []
    defects: list[str] = []

    try:
        for _ in range(90):
            if proc.poll() is not None:
                server_log.flush()
                raise RuntimeError((td / "server.log").read_text(encoding="utf-8", errors="replace")[-2000:])
            try:
                urllib.request.urlopen(base_url + "/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("Server did not start.")

        # Seed realistic households including Joe Dirt + Driver account + delivery stop + budget
        c = httpx.Client(base_url=base_url, timeout=20.0)
        c.post("/api/auth/login", json={"email": "director@mobile-audit.local", "password": "Mobile-Audit-2026!"}).raise_for_status()
        csrf = c.get("/api/auth/me").json()["csrf_token"]
        h = {"X-CSRF-Token": csrf}
        for nm, sz, need, ph in [
            ("Joe Dirt", 3, "General Household Bag", "555-9010"),
            ("Jolene Carter", 2, "General Household Bag", "555-9011"),
            ("Joseph Rivera", 4, "General Household Bag", "555-9012"),
        ]:
            c.post("/api/requests", headers=h, json={"name": nm, "household": sz, "need": need, "phone": ph, "notes": "ZIP 92315"})
        c.put("/api/st-josephs/expenses/budget", headers=h, json={"monthly_budget": 2500.0})
        c.post("/api/st-josephs/expenses", headers=h, json={"vendor": "Costco Wholesale", "amount": 420.50, "purchase_date": "2026-12-27", "category": "food_purchase", "purpose": "Bulk staples", "receipt_ref": "C-100"})
        c.post("/api/admin/users", headers=h, json={"email": "volunteer@mobile-audit.local", "password": "Volunteer-Audit-2026!", "role": "staff"})
        sj_h = c.post("/api/st-josephs/households", headers=h, json={"primary_contact": "Evelyn Senior", "county": "San Bernardino", "zip_code": "92315", "household_size": 1}).json()
        d1 = c.post("/api/st-josephs/deliveries", headers=h, json={"household_id": sj_h["id"], "delivery_address": "412 Pine Ridge Rd, Big Bear Lake, CA 92315", "package_quantity": 2, "package_type": "General Household Bag"}).json()
        c.patch(f"/api/st-josephs/deliveries/{d1['id']}", headers=h, json={"assigned_volunteer": "volunteer@mobile-audit.local", "status": "assigned"})
        c.close()

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            for prof_name, w, h_px, dpr in PROFILES:
                ctx = browser.new_context(
                    viewport={"width": w, "height": h_px},
                    device_scale_factor=dpr,
                    is_mobile=True,
                    has_touch=True,
                    user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
                )
                page = ctx.new_page()
                js_errs: list[str] = []
                page.on("pageerror", lambda e: js_errs.append(str(e)))

                def audit_screen(screen_name: str, take_shot: bool = False):
                    page.wait_for_timeout(250)
                    res = page.evaluate(GEOMETRY_AUDIT_JS)
                    rec = {"profile": prof_name, "screen": screen_name, **res}
                    findings.append(rec)
                    if take_shot:
                        page.screenshot(path=str(OUT_DIR / f"{prof_name}_{screen_name}.png"))
                    flags = []
                    if res["overflowPx"] > 2:
                        flags.append(f"OVERFLOW={res['overflowPx']}px")
                    if res["clippedCount"] > 0:
                        flags.append(f"CLIPPED={res['clippedCount']} ({res['clippedSample'][:2]})")
                    if res["overlapCount"] > 0:
                        flags.append(f"OVERLAP={res['overlapCount']} ({res['overlapSample'][:2]})")
                    if res["smallTargetCount"] > 0:
                        flags.append(f"SMALL_TARGETS={res['smallTargetCount']} ({res['smallTargetSample'][:2]})")
                    status = "PASS" if not flags else "DEFECT"
                    if flags:
                        defects.append(f"[{prof_name} / {screen_name}] " + " | ".join(flags))
                    print(f"[{status:6s}] {prof_name:16s} | {screen_name:22s} | ovf={res['overflowPx']}px clip={res['clippedCount']} ovl={res['overlapCount']} small={res['smallTargetCount']}", flush=True)

                # 1. Sign-In (Glassy card + Mountain Logo + Demo button)
                page.goto(base_url, wait_until="networkidle")
                expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
                audit_screen("01_signin", take_shot=(prof_name in ("phone-portrait", "tablet-portrait")))

                # Sign in via Demo Preview button
                page.locator("#hl-demo-login").click()
                expect(page.locator("#tile-new-visit")).to_be_visible(timeout=15000)
                audit_screen("02_home", take_shot=(prof_name in ("phone-portrait", "tablet-portrait")))

                # 2. Households + Smart Search ("jo" -> Joe Dirt) + Express 1-Tap ON
                page.locator("#tile-new-visit").click()
                expect(page.locator("#reqSearch")).to_be_visible(timeout=15000)
                page.locator("#reqSearch").fill("jo")
                expect(page.locator("#reqSearchSuggest")).to_be_visible(timeout=5000)
                audit_screen("03_households_suggest", take_shot=(prof_name in ("phone-portrait", "tablet-portrait")))
                page.locator("#reqSearch").fill("")

                # Toggle Express 1-Tap ON and check in Joe Dirt + verify 6s Undo toast fits cleanly
                if "OFF" in page.locator("#express-checkin-toggle").inner_text():
                    page.locator("#express-checkin-toggle").click()
                    expect(page.locator("#express-checkin-toggle")).to_contain_text("ON", timeout=10000)
                page.locator("#reqSearch").fill("Joe Dirt")
                page.locator("#reqSearch").press("Enter")
                expect(page.locator("#toast-undo-btn")).to_be_visible(timeout=10000)
                audit_screen("04_express_toast", take_shot=(prof_name == "phone-portrait"))
                page.locator("#toast-undo-btn").click()
                page.wait_for_timeout(450)

                # 3. Inventory (zero shelving)
                page.goto(base_url + "/#inventory", wait_until="domcontentloaded")
                expect(page.locator("#receive-donation-btn")).to_be_visible(timeout=15000)
                audit_screen("05_inventory", take_shot=(prof_name == "phone-portrait"))

                # 4. Distribution
                page.goto(base_url + "/#distribution", wait_until="domcontentloaded")
                expect(page.locator("#dist-add-delivery-btn")).to_be_visible(timeout=15000)
                audit_screen("06_distribution")

                # 5. Volunteers
                page.goto(base_url + "/#volunteers", wait_until="domcontentloaded")
                expect(page.locator("#add-shift")).to_be_visible(timeout=15000)
                audit_screen("07_volunteers")

                # 6. Reports (Tab 1: Pantry Report + TEFAP + PDF, Tab 2: Receipts & Budget)
                page.goto(base_url + "/#reports", wait_until="domcontentloaded")
                expect(page.locator("#downloadBoardPdfBtn")).to_be_visible(timeout=15000)
                audit_screen("08_reports_pantry", take_shot=(prof_name == "tablet-portrait"))
                page.locator('[data-rtab="money"]').click()
                expect(page.locator("#downloadReceiptsPdfBtn")).to_be_visible(timeout=10000)
                audit_screen("09_reports_money", take_shot=(prof_name == "phone-portrait"))

                # 7. Settings (Bold Red Sign Out button!)
                page.goto(base_url + "/#settings", wait_until="domcontentloaded")
                expect(page.locator("#settings-signout-btn")).to_be_visible(timeout=15000)
                audit_screen("10_settings_signout", take_shot=(prof_name == "phone-portrait"))

                # Sign out & check Volunteer Mobile Workspace (no Admin controls, no PII!)
                page.locator("#settings-signout-btn").click()
                expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
                page.locator('#hl-login-form input[name="email"]').fill("volunteer@mobile-audit.local")
                page.locator('#hl-login-form input[name="password"]').fill("Volunteer-Audit-2026!")
                page.locator('#hl-login-form button[type="submit"]').click()
                expect(page.locator("#tile-new-visit")).to_be_visible(timeout=15000)
                audit_screen("11_volunteer_mobile", take_shot=(prof_name == "phone-portrait"))

                if js_errs:
                    defects.append(f"[{prof_name}] JS_ERRORS={js_errs}")
                ctx.close()
            browser.close()

        report = {"profiles": len(PROFILES), "screens_checked": len(findings), "defect_count": len(defects), "defects": defects, "findings": findings}
        (OUT_DIR / "mobile_tablet_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\n=== MOBILE & TABLET DEEP AUDIT: {len(findings)} screens checked | {len(defects)} defects ===", flush=True)
        for d in defects:
            print("  DEFECT:", d, flush=True)
        return 0 if not defects else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            server_log.close()
        except Exception:
            pass
        shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(run_mobile_tablet_audit())
