# Harborlight 200-Household (~676 People) Full-Day Stress Test & Efficiency Critique

**Date:** 2026-12-27 (Post-Fix Verification — Round 2)  
**Test Harness:** `qa/pantry_day_stress_test.py` (launcher: `scripts/run_pantry_stress_test.ps1`)  
**Dataset:** 100% fictional isolated SQLite database (`SEED_DEMO_DATA=false`) — 1 Director/Admin, 4 Staff/Volunteer accounts (`intake_staff`, `inventory_staff`, 2x `delivery_volunteer`), **208 households (676 individuals)**, 8 inventory lots (including expired & quarantined), 3 donors, $2,500 monthly budget + 4 grocery/supply receipts ($1,085.00 with receipt photos), 6 home deliveries, and a 2nd independent pantry organization (`Valley Hope Independent Pantry`).  
**Automated Scorecard:** **35 PASS · 0 WARN · 0 FAIL/MISSING · 0 JS Page Errors**  
**Regression Suite:** **28 / 28 pytest tests passed** (`test_director_intelligence.py`, `test_inventory_ledger_integrity.py`, `test_shift_editing.py`, `test_committed_app.py`)

---

## Executive Verdict: READY FOR PILOT FOOD PANTRY DEPLOYMENT

All **7 critical defects** from Round 1 — plus an **8th hole** discovered during our 200-household probe (spouse/household member registering with the same phone number under a different name) — have been fixed and verified at **208 households / 676 people** with **zero failures and zero warnings**:

| Defect / Probe | Round 1 Result | Round 2 (200-Household) Verified Result |
|---|---|---|
| **1. 3-Way Reporting Split-Brain** | 72/232 vs 0/0 vs 73/236 | **PASS — Exact 3-way match:** Truth `208/676` = Core `208/676` = Ops `208/676` = TEFAP Grant Pack `208/676` |
| **2. Historical Size Edit Corruption** | Editing size +2 inflated past report | **PASS — Immutable `distribution_snapshots`:** Editing household size +2 after distribution kept today's reported individuals at exact `676` |
| **3. Inventory Lot-to-Shelf Split-Brain** | Received lots missing from `/api/inventory` | **PASS — Unified sync:** Accepted non-expired lots sync immediately to `/api/inventory`; expired & quarantined lots stay excluded from shelves |
| **4. Duplicate Household & Distribution Guards** | Allowed exact duplicates & double-serves | **PASS — Server-side `409 Conflict`:** Blocks exact/case/whitespace duplicates, **same-phone family duplicates**, and same-day repeat distributions; added **1-click Undo/Void** restoring stock cleanly |
| **5. Operating Budget Tracking** | Missing budget cap / remaining balance | **PASS — Live budget tracking:** `GET/PUT /api/st-josephs/expenses/budget` + `$2,500` cap → `$1,085` spent → `$1,415` remaining (`43.4%` used) in UI & PDF |
| **6. Native PDF Downloads & US TEFAP Visibility** | Pop-up `window.print()` only; TEFAP hidden | **PASS — Zero-dependency server-side PDFs:** `GET /api/reports/board.pdf` (2,834B) & `GET /api/st-josephs/expenses/report.pdf` (2,473B); TEFAP Grant Pack unhidden by default; Partner Preview opens Reconciled Report directly |
| **7. Volunteer Shift Hours & Reports Race** | Hardcoded 3h for 2h shift; dropped early clicks | **PASS — Exact shift duration (`2h` for `09:00–11:00`)** & period filter handlers bound before initial load |
| **8. 200-Household Rush Speed & Stock Guard** | Not previously tested at 200 households | **PASS:** 200 DOM cards rendered in **261ms**, live search filtered in **25ms**, avg UI check-in **751ms** / API **40ms** (**2.6 min** pure software time vs 120-min window), negative stock hard-blocked (`409`), Enter-key instant check-in works |

---

## Next-Wave Efficiency & Ease-of-Use Critique (How to Make Harborlight Even Better)

Even at `35/35 PASS`, poking deeper at real-world elderly-director and busy-volunteer ergonomics reveals **6 high-leverage refinements** worth prioritizing next:

1. **Express "1-Tap Repeat Check-In" Mode for Peak Rush Hours:**
   - *Current:* Returning household check-in takes 2 taps (`Check In / Give Bags` → `Save & Give Bags`) = 400 taps for 200 households.
   - *Improvement:* Add an optional **"Express 1-Tap Mode"** toggle on `#households` during rush hours that immediately records the family's usual bag allocation (1 bag for 1–3, 2 bags for 4+) with a 5-second toast **Undo** button — cutting volunteer taps in half.
2. **Auto-Focus & Auto-Clear `#reqSearch` After Every Check-In:**
   - *Why:* Volunteers checking in 200 households in a row shouldn't have to click back into the search box after every modal closes. Auto-clearing and focusing `#reqSearch` + our new Enter-key shortcut enables pure keyboard/scanner check-ins in under 2 seconds per family.
3. **High-Contrast Dietary & Allergy Pills Directly on Household Cards:**
   - *Why:* Dietary flags (`Halal`, `Kosher`, `Nut Allergy`, `Diabetic`, `Infant Formula`) are stored on the household record, but surfacing them as high-contrast badges right on the check-in card and inside the `Give Bags` modal prevents volunteers from accidentally handing out the wrong bag during a 200-household rush.
4. **Visible Pending Offline Sync Pill & Manual "Sync Now" Button for Drivers:**
   - *Why:* Offline delivery queueing works cleanly (`Delivery update queued — not yet saved on server.`), but rural drivers returning to cell coverage benefit from a persistent banner (`1 update waiting to sync — Sync Now`) so they know with 100% certainty their route uploaded.
5. **List Windowing / Pagination Beyond 500+ Households:**
   - *Why:* At 208 households, rendering took only `261ms` and filtering `25ms`. Over 12 months, an active pantry may accumulate 800–1,500 returning households; showing the top 50 unserved households + instant search across the full dataset will keep older tablets effortless at 5x scale.
6. **Guided Physical-to-System Inventory Count Reconciliation:**
   - *Why:* Volunteers can currently adjust individual items (`+ / - Adjust`), but a dedicated monthly "Physical Shelf Count" mode (enter counted quantity → auto-calculates variance → logs shrinkage/miscount reason in one batch) dramatically reduces manual math errors.

---

## Replay the Visual 200-Household Test Scope Window
```powershell
.\scripts\run_pantry_stress_test.ps1 -Speed watch
```
Or faster visual pacing:
```powershell
.\scripts\run_pantry_stress_test.ps1 -Speed fast
```
