"""Site-wide Playwright Geometry & Visual Layout Audit (Desktop 1280x860 + iPhone 17 Pro 402x874).

Opens every page and every major modal/popup across Harborlight and checks for:
1. Touching buttons/controls (gap < 6px between adjacent interactive controls, excluding segmented .simple-tab)
2. Overlapping interactive controls
3. Clipped elements extending past container top/left/right bounds (e.g. clipped step pills or buttons)
4. Misaligned horizontal sibling controls (same row, vertical center mismatch > 6px)
5. Horizontal viewport overflow
"""
import json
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
PORT = 8776
BASE = f"http://127.0.0.1:{PORT}"

GEOMETRY_JS = """(scopeSelector) => {
  const root = document.querySelector(scopeSelector);
  if (!root) return { issues: [], checked: 0 };
  const rootRect = root.getBoundingClientRect();
  const issues = [];
  const els = [...root.querySelectorAll('button, a.btn, input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea, .sm-step-pill')]
    .filter(el => {
      if (el.closest('[hidden]')) return false;
      const closedDet = el.closest('details:not([open])');
      if (closedDet && !el.closest('summary')) return false;
      if (el.checkVisibility && !el.checkVisibility()) return false;
      const st = getComputedStyle(el);
      if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) === 0) return false;
      const r = el.getBoundingClientRect();
      if (r.width <= 4 || r.height <= 4) return false;
      // Ignore items clipped/scrolled outside a scrollable ancestor (e.g. max-height:55vh list)
      let p = el.parentElement;
      while (p && p !== root) {
        const ps = getComputedStyle(p);
        if (ps.overflowY === 'auto' || ps.overflowY === 'scroll' || ps.overflow === 'auto' || ps.overflow === 'hidden') {
          const pr = p.getBoundingClientRect();
          if (r.bottom <= pr.top + 2 || r.top >= pr.bottom - 2) return false;
        }
        p = p.parentElement;
      }
      return true;
    });

  const labelOf = el => (el.innerText || el.getAttribute('aria-label') || el.placeholder || el.name || el.id || el.tagName).trim().replace(/\\s+/g, ' ').slice(0, 40);

  // 1. Check container clipping (top/left/right) for modal or content elements
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (scopeSelector === '#modal') {
      if (r.top < rootRect.top + 4) {
        issues.push({ type: 'clipped_top', el: labelOf(el), top: Math.round(r.top), containerTop: Math.round(rootRect.top) });
      }
      if (r.left < rootRect.left + 2 || r.right > rootRect.right - 2) {
        issues.push({ type: 'clipped_horiz', el: labelOf(el), left: Math.round(r.left), right: Math.round(r.right), cLeft: Math.round(rootRect.left), cRight: Math.round(rootRect.right) });
      }
    }
  }

  // 2. Pairwise checks among interactive controls (skipping .sm-step-pill)
  const controls = els.filter(e => !e.classList.contains('sm-step-pill'));
  for (let i = 0; i < controls.length; i++) {
    const a = controls[i];
    const ra = a.getBoundingClientRect();
    for (let j = i + 1; j < controls.length; j++) {
      const b = controls[j];
      if (a.contains(b) || b.contains(a)) continue;
      // Segmented tab groups intentionally share borders
      if (a.classList.contains('simple-tab') && b.classList.contains('simple-tab')) continue;
      const rb = b.getBoundingClientRect();

      // Overlap check
      const overlapX = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
      const overlapY = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (overlapX > 2 && overlapY > 2) {
        issues.push({ type: 'overlap', a: labelOf(a), b: labelOf(b), overlapX: Math.round(overlapX), overlapY: Math.round(overlapY) });
        continue;
      }

      // Same horizontal row? (vertical overlap >= 40% of min height)
      const minH = Math.min(ra.height, rb.height);
      if (overlapY >= minH * 0.4) {
        const horizGap = Math.max(rb.left - ra.right, ra.left - rb.right);
        if (horizGap >= -2 && horizGap < 6) {
          issues.push({ type: 'touching_horizontal', a: labelOf(a), b: labelOf(b), gap: Math.round(horizGap) });
        }
        // Misaligned centers on same row within same parent (exclude modal close button X)
        if (!a.classList.contains('close') && !b.classList.contains('close') && a.parentElement === b.parentElement) {
          const cyA = (ra.top + ra.bottom) / 2;
          const cyB = (rb.top + rb.bottom) / 2;
          if (Math.abs(cyA - cyB) > 6) {
            issues.push({ type: 'misaligned_row', a: labelOf(a), b: labelOf(b), deltaY: Math.round(Math.abs(cyA - cyB)) });
          }
        }
      }

      // Same vertical column? (horizontal overlap >= 40% of min width)
      const minW = Math.min(ra.width, rb.width);
      if (overlapX >= minW * 0.4) {
        const vertGap = Math.max(rb.top - ra.bottom, ra.top - rb.bottom);
        // Only flag touching if they are direct siblings or in same form/list (not separate list cards with borders)
        if (vertGap >= -2 && vertGap < 5 && !a.closest('.simple-card-list') && !a.closest('.bento-attention-list')) {
          issues.push({ type: 'touching_vertical', a: labelOf(a), b: labelOf(b), gap: Math.round(vertGap) });
        }
      }
    }
  }

  const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth + 2;
  if (overflow) {
    issues.push({ type: 'horizontal_overflow', scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth });
  }
  return { issues, checked: els.length };
}"""


def audit(page, profile, label, findings):
    page.wait_for_timeout(200)
    scope = "#modal" if page.locator("#modal").is_visible() else "#content"
    res = page.evaluate(GEOMETRY_JS, scope)
    if res["issues"]:
        findings.append({"profile": profile, "screen": label, "scope": scope, "issues": res["issues"]})


def run_profile(browser, profile, viewport, is_mobile, findings):
    opts = {"viewport": viewport}
    if is_mobile:
        opts.update(device_scale_factor=3, is_mobile=True, has_touch=True)
    ctx = browser.new_context(**opts)
    page = ctx.new_page()
    page.on("dialog", lambda d: d.accept())

    page.goto(BASE, wait_until="domcontentloaded")
    expect(page.locator("#hl-login-form")).to_be_visible(timeout=15000)
    page.locator('#hl-login-form input[name="email"]').fill("geo-admin@test.local")
    page.locator('#hl-login-form input[name="password"]').fill("Geo-Audit-Password-2026!")
    page.locator('#hl-login-form button[type="submit"]').click()
    expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)

    # 1. Home (closed & open disclosure)
    audit(page, profile, "home-closed", findings)
    page.locator(".home-today-details summary").click()
    audit(page, profile, "home-open", findings)

    # 2. Pending Requests modal
    page.locator('[data-stat-card="pending"]').click()
    expect(page.locator("#modal")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-pending-requests", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    # 3. Receive Donation modal (Step 1 & Step 2)
    page.locator("#tile-receive-donation").click()
    expect(page.locator("#modal")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-receive-donation-step1", findings)
    if page.locator("#sm-don-next1").is_visible():
        page.locator("#sm-don-new").fill("Audit Market")
        page.locator("#sm-don-next1").click()
        page.wait_for_timeout(250)
        audit(page, profile, "modal-receive-donation-step2", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    # 4. Households & Intake + modals (Add New Neighbor, Give Bags, Edit, Details)
    page.locator("#tile-new-visit").click()
    expect(page.locator("#reqSearch")).to_be_visible(timeout=15000)
    audit(page, profile, "households", findings)

    page.locator("#add").click()
    expect(page.locator("#modal")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-add-neighbor-step1", findings)
    if page.locator("#sm-nn-name").is_visible():
        page.locator("#sm-nn-name").fill("Geo Test Neighbor")
        page.locator("#sm-nn-next1").click()
        page.wait_for_timeout(250)
        audit(page, profile, "modal-add-neighbor-step2", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    page.locator("[data-quick-give]").first.click()
    expect(page.locator("#quick-give-form")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-give-bags", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    page.locator("[data-edit-hh]").first.click()
    expect(page.locator("#edit-hh-form")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-edit-household", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    page.locator("[data-open-workflow]").first.click()
    expect(page.locator("#wf-give-food-btn")).to_be_visible(timeout=15000)
    audit(page, profile, "modal-household-details", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    # 5. Inventory + modals (Prepare General Bags, Add Item, Adjust Stock, Receive Lot, Add Donor)
    page.get_by_role("link", name="Back to Home").click()
    page.locator("#tile-inventory").click()
    expect(page.locator("#inventory-search")).to_be_visible(timeout=15000)
    audit(page, profile, "inventory", findings)

    page.locator("#inv-bags-top-btn").click()
    expect(page.locator("#modal")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-weekly-bag-builder", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    page.locator("#add").click()
    expect(page.locator("#modal")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-add-item-step1", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    page.locator("[data-adjust]").first.click()
    expect(page.locator("#easy-adjust-form")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-adjust-stock", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    # 6. Distribution + Add Home Delivery modal
    page.get_by_role("link", name="Back to Home").click()
    page.locator("#tile-distribution").click()
    expect(page.locator("#dist-add-delivery-btn")).to_be_visible(timeout=15000)
    audit(page, profile, "distribution", findings)

    page.locator("#dist-add-delivery-btn").click()
    expect(page.locator("#modal")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-add-delivery", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    # 7. Volunteers & Shifts + Create Shift + Edit Shift + Assign/Attendance modal + Add Volunteer
    page.get_by_role("link", name="Back to Home").click()
    page.locator("#tile-volunteers").click()
    expect(page.locator("#add-shift")).to_be_visible(timeout=15000)
    audit(page, profile, "volunteers", findings)

    page.locator("#add-shift").click()
    expect(page.locator("#shift-editor-form")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-create-shift", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    if page.locator("[data-edit-shift]").first.is_visible():
        page.locator("[data-edit-shift]").first.click()
        expect(page.locator("#shift-editor-form")).to_be_visible(timeout=10000)
        audit(page, profile, "modal-edit-shift", findings)
        page.locator("#modal .close").click()
        expect(page.locator("#modal")).not_to_be_visible()

    if page.locator("[data-shift-roster]").first.is_visible():
        page.locator("[data-shift-roster]").first.click()
        expect(page.locator("#roster-assign-form")).to_be_visible(timeout=10000)
        audit(page, profile, "modal-shift-roster", findings)
        page.locator("#modal .close").click()
        expect(page.locator("#modal")).not_to_be_visible()

    # 8. Reports & Money + Record Expense modal
    page.get_by_role("link", name="Back to Home").click()
    page.locator("#tile-reports").click()
    expect(page.locator('[data-rtab="money"]')).to_be_visible(timeout=15000)
    audit(page, profile, "reports", findings)
    page.locator('[data-rtab="money"]').click()
    audit(page, profile, "reports-money", findings)
    page.locator("#rep-money-add").click()
    expect(page.locator("#modal")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-record-expense", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    # 9. Contacts + Add Contact modal
    page.get_by_role("link", name="Back to Home").click()
    page.locator("#tile-contacts").click()
    expect(page.locator("#contactSearch")).to_be_visible(timeout=15000)
    audit(page, profile, "contacts", findings)
    page.locator("#contacts-add-btn").click()
    expect(page.locator("#modal")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-add-contact", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    # 10. Settings (including open disclosures!) + CSV import modal
    page.get_by_role("link", name="Back to Home").click()
    page.locator("#tile-settings").click()
    expect(page.locator("#settings-signout-btn")).to_be_visible(timeout=15000)
    audit(page, profile, "settings", findings)
    for sum_el in page.locator("#content summary.hl-disclosure").all():
        sum_el.click()
    audit(page, profile, "settings-disclosures-open", findings)
    page.locator("#settings-import-csv").click()
    expect(page.locator("#csv-import-form")).to_be_visible(timeout=10000)
    audit(page, profile, "modal-csv-import", findings)
    page.locator("#modal .close").click()
    expect(page.locator("#modal")).not_to_be_visible()

    ctx.close()


def main():
    td = Path(tempfile.mkdtemp(prefix="hl-geo-audit-"))
    db = td / "geo.db"
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.update({
        "DATABASE_PATH": str(db),
        "APP_ENV": "development",
        "AUTH_DISABLED": "false",
        "COOKIE_SECURE": "false",
        "MFA_REQUIRED_FOR_ADMINS": "false",
        "ADMIN_EMAIL": "geo-admin@test.local",
        "ADMIN_PASSWORD": "Geo-Audit-Password-2026!",
        "SEED_DEMO_DATA": "true",
    })
    server_log = (td / "server.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=ROOT,
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
    )
    findings = []
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(BASE + "/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Geometry audit server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            run_profile(browser, "desktop-1280x860", {"width": 1280, "height": 860}, False, findings)
            run_profile(browser, "iphone17pro-402x874", {"width": 402, "height": 874}, True, findings)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            server_log.close()
        except Exception:
            pass
        shutil.rmtree(td, ignore_errors=True)

    print(json.dumps({"total_screens_with_issues": len(findings), "findings": findings}, indent=2), flush=True)
    if findings:
        raise SystemExit(1)
    print("PASS: 0 geometry, spacing, overlap, clipping, or alignment defects across desktop and iPhone 17 Pro!")


if __name__ == "__main__":
    main()
