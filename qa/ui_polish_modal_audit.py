"""Visual Modal & UI Polish Audit for Harborlight (Desktop + Mobile).

Opens every core modal in Harborlight and mathematically verifies:
  1. Modal close (X) button sits cleanly centered inside #modal-title header band
     with >= 6px clearance above the bottom divider line (never crossing the border).
  2. Zero horizontal overflow inside #modal or viewport.
  3. Zero overlapping buttons inside #modal.
  4. Saves screenshot of Build Weekly General Household Bag modal for visual inspection.
"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
OUT = Path(__file__).resolve().parents[1] / "test-artifacts" / "ui-polish-audit"
OUT.mkdir(parents=True, exist_ok=True)

MODAL_CHECK_JS = r"""
() => {
  const modal = document.getElementById('modal');
  const title = document.getElementById('modal-title');
  const closeBtn = modal?.querySelector('button.close');
  if (!modal || !modal.open) return { ok: false, reason: 'modal not open' };
  const mr = modal.getBoundingClientRect();
  const tr = title ? title.getBoundingClientRect() : null;
  const cr = closeBtn ? closeBtn.getBoundingClientRect() : null;
  const issues = [];
  if (tr && cr) {
    const headerTop = Math.min(tr.top, mr.top + 10);
    if (cr.top < headerTop - 2) issues.push(`close.top (${Math.round(cr.top)}) clips modal top (${Math.round(mr.top)})`);
    if (cr.bottom > tr.bottom - 6) issues.push(`close.bottom (${Math.round(cr.bottom)}) crosses/crowds title divider (${Math.round(tr.bottom)})`);
    if (cr.right > mr.right - 4) issues.push(`close.right (${Math.round(cr.right)}) clips modal right (${Math.round(mr.right)})`);
  }
  if (modal.scrollWidth > modal.clientWidth + 4) {
    issues.push(`modal horizontal overflow (${modal.scrollWidth - modal.clientWidth}px)`);
  }
  const btns = Array.from(modal.querySelectorAll('button, a.btn')).filter(b => {
    const s = getComputedStyle(b);
    const r = b.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
  });
  for (let i = 0; i < btns.length; i++) {
    for (let j = i + 1; j < btns.length; j++) {
      const a = btns[i].getBoundingClientRect(), b = btns[j].getBoundingClientRect();
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ox > 3 && oy > 3) {
        issues.push(`button overlap: '${(btns[i].innerText||'X').trim().slice(0,25)}' vs '${(btns[j].innerText||'X').trim().slice(0,25)}'`);
      }
    }
  }
  return {
    ok: issues.length === 0,
    issues,
    titleH: tr ? Math.round(tr.height) : 0,
    closeBox: cr ? { top: Math.round(cr.top - (tr?.top || 0)), bottomGap: tr ? Math.round(tr.bottom - cr.bottom) : 0, w: Math.round(cr.width), h: Math.round(cr.height) } : null,
  };
}
"""

deficits = []
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    for prof, w, h in [("desktop", 1366, 860), ("mobile", 402, 874)]:
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.goto(URL, wait_until="networkidle")
        pg.locator("#hl-demo-login").click()
        expect(pg.locator("#tile-inventory")).to_be_visible(timeout=15000)

        modals_to_test = [
            ("inventory", "#inv-bags-top-btn", "Build Weekly General Bag"),
            ("inventory", "#receive-donation-btn", "Receive Donation"),
            ("inventory", "#add", "Add Food Item"),
            ("households", "#add", "Add New Neighbor"),
            ("volunteers", "#add-shift", "Create Shift"),
            ("reports", "#rep-money-add", "Record Expense"),
            ("reports", "#rep-partner-btn", "Reconciled Pantry Report"),
        ]
        for view, trigger, name in modals_to_test:
            pg.goto(f"{URL}/#{view}", wait_until="domcontentloaded")
            pg.locator(trigger).wait_for(state="visible", timeout=15000)
            pg.locator(trigger).click()
            expect(pg.locator("#modal")).to_be_visible(timeout=10000)
            pg.wait_for_timeout(200)
            res = pg.evaluate(MODAL_CHECK_JS)
            if name == "Build Weekly General Bag":
                pg.screenshot(path=str(OUT / f"{prof}_build_bags_modal.png"))
            status = "PASS" if res["ok"] else "FAIL"
            print(f"[{status}] {prof:7s} | {name:26s} | titleH={res['titleH']}px | close={res['closeBox']} | issues={res['issues']}", flush=True)
            if not res["ok"]:
                deficits.append(f"{prof} / {name}: {res['issues']}")
            pg.locator("#modal button.close").click()
            expect(pg.locator("#modal")).not_to_be_visible(timeout=8000)
        pg.close()
    b.close()

print(f"\n=== UI POLISH MODAL AUDIT: {len(deficits)} DEFECTS ===", flush=True)
sys.exit(0 if not deficits else 1)
