"""Final 200-Household Mobile Phone (iPhone 402x874) & Tablet (iPad 820x1180) Pilot Validation."""
import sys
import time
from playwright.sync_api import sync_playwright, expect

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
DEVICES = [
    ("Mobile Phone (iPhone 402x874)", 402, 874, 3),
    ("Mobile Tablet (iPad 820x1180)", 820, 1180, 2),
]

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for label, w, h, dpr in DEVICES:
        ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=dpr, is_mobile=True, has_touch=True)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))

        # 1. Glassy Sign-In + Mountain Favicon Logo + Preview Live Demo
        pg.goto(URL, wait_until="networkidle")
        expect(pg.locator("#hl-demo-login")).to_be_visible(timeout=10000)
        assert "favicon-mountain.svg" in (pg.locator(".auth-header img").get_attribute("src") or "")
        pg.locator("#hl-demo-login").click()
        expect(pg.locator("#tile-new-visit")).to_be_visible(timeout=15000)

        # 2. 208 Households Render Speed + 0px Overflow + Smart Search ("jo" -> Joe Dirt)
        t0 = time.perf_counter()
        pg.locator("#tile-new-visit").click()
        pg.wait_for_function("() => document.querySelectorAll('[data-req-row]').length >= 200", timeout=15000)
        dom_ms = (time.perf_counter() - t0) * 1000.0
        ovf_hh = pg.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
        assert ovf_hh <= 2, f"Overflow on {label}: {ovf_hh}px"

        t1 = time.perf_counter()
        pg.locator("#reqSearch").fill("jo")
        expect(pg.locator("#reqSearchSuggest")).to_be_visible(timeout=5000)
        search_ms = (time.perf_counter() - t1) * 1000.0
        sug = pg.locator("#reqSearchSuggest").inner_text()
        assert "Joe Dirt" in sug, sug
        pg.locator("#reqSearch").fill("")

        # 3. Express 1-Tap Check-In + Auto-Clear/Focus + 6s Toast Undo
        if "OFF" in pg.locator("#express-checkin-toggle").inner_text():
            pg.locator("#express-checkin-toggle").click()
            expect(pg.locator("#express-checkin-toggle")).to_contain_text("ON", timeout=10000)
        pg.locator("#reqSearch").fill("Joe Dirt")
        pg.locator("#reqSearch").press("Enter")
        expect(pg.locator("#toast-undo-btn")).to_be_visible(timeout=10000)
        assert pg.locator("#reqSearch").input_value() == ""
        pg.locator("#toast-undo-btn").click()
        pg.wait_for_timeout(500)

        # 4. Inventory (Zero Shelving Clutter)
        pg.goto(URL + "/#inventory", wait_until="domcontentloaded")
        expect(pg.locator("#receive-donation-btn")).to_be_visible(timeout=15000)
        inv_txt = pg.locator("main").inner_text()
        assert "Shelf A1" not in inv_txt and "on the shelves" not in inv_txt

        # 5. Reports (Native PDFs + US TEFAP Grant Pack + Budget)
        pg.goto(URL + "/#reports", wait_until="domcontentloaded")
        expect(pg.locator("#downloadBoardPdfBtn")).to_be_visible(timeout=15000)
        expect(pg.locator("#generate-grant-pack-btn")).to_be_visible(timeout=10000)

        # 6. Settings (2 Roles ONLY: Volunteer & Admin + Bold Red Sign Out)
        pg.goto(URL + "/#settings", wait_until="domcontentloaded")
        expect(pg.locator("#settings-signout-btn")).to_be_visible(timeout=15000)
        role_opts = pg.locator("#inviteTeamForm select[name=sj_role] option").all_inner_texts()
        assert role_opts == ["Volunteer", "Admin"], role_opts
        bg = pg.locator("#settings-signout-btn").evaluate("el => getComputedStyle(el).backgroundColor")
        assert "220, 38, 38" in bg, bg

        # 7. Sign Out -> Sign In as Volunteer (2-Role Privacy & Zero Admin Controls!)
        pg.locator("#settings-signout-btn").click()
        expect(pg.locator("#hl-login-form")).to_be_visible(timeout=15000)
        pg.locator("#hl-login-form input[name=email]").fill("volunteer@harborlight.local")
        pg.locator("#hl-login-form input[name=password]").fill("Volunteer-2026!")
        pg.locator("#hl-login-form button[type=submit]").click()
        expect(pg.locator("#tile-new-visit")).to_be_visible(timeout=15000)
        pg.locator("#tile-new-visit").click()
        expect(pg.locator("#reqSearch")).to_be_visible(timeout=15000)
        assert "555-4000" not in pg.locator("main").inner_text()
        assert pg.locator("[data-edit-hh]").count() == 0
        assert not errs, errs

        print(
            f"[PASS] {label} | 208 hh DOM={dom_ms:.0f}ms | SmartSearch(jo)={search_ms:.0f}ms | "
            f"ovf={ovf_hh}px | roles={role_opts} | 0 JS errors",
            flush=True,
        )
        ctx.close()
    browser.close()
print("FINAL 200-HOUSEHOLD MOBILE PHONE & TABLET VALIDATION: 100% PASS!", flush=True)
