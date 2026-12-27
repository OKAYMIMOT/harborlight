# Harborlight Full-Day 200-Person Food Pantry Stress Test & 13-Domain Readiness Critique

**Date:** 2026-12-27  
**Test Harness:** `qa/pantry_day_stress_test.py` (launcher: `scripts/run_pantry_stress_test.ps1`)  
**Dataset:** 100% fictional isolated SQLite database (`SEED_DEMO_DATA=false`) — 1 Director/Admin, 4 Staff/Volunteer accounts (`intake_staff`, `inventory_staff`, 2x `delivery_volunteer`), 72 households (**230 individuals**), 8 inventory lots (including expired & quarantined), 3 donors, 4 grocery/supply receipts ($1,085.00 with receipt photos), 6 home deliveries, and a 2nd independent pantry organization (`Valley Hope Independent Pantry`).  
**Automated Scorecard:** **24 PASS · 2 WARN · 5 FAIL/MISSING · 0 JS Page Errors**

---

## Executive Verdict: Is Harborlight Ready for Live Food Pantry Deployment?

**Verdict: NO — Conditionally Close, But Blocked by 5 Critical Data-Integrity & Operational Gaps.**

Harborlight's **speed, security/privacy, food-safety lot blocking, offline delivery queueing, and mobile accessibility are genuinely strong** — it processed **230 people across 72 households** at **821ms avg UI check-in (38ms avg API)**, meaning pure software overhead for a 200-person rush is **~1 minute out of a 120-minute window**.

However, the stress test exposed **two dangerous "split-brain" data-model bugs** (Inventory and Reporting), **historical report corruption when household sizes change**, **missing duplicate-household and same-day duplicate-distribution guards**, **no operating budget tracking**, and **fragile pop-up-based PDF printing**. Fixing these 5–7 targeted defects will make Harborlight truly deployment-ready for real food pantries.

---

## Critical Defects & Missing Capabilities (Fix Before Launch)

### 1. CRITICAL — Reporting Split-Brain (3 Different Totals for the Same 230-Person Day)
After serving **72 households / 230 individuals** through the real Households & Intake UI (`Check In / Give Bags` -> `/api/requests/{id}/quick-distribute`), Harborlight's three reporting endpoints disagreed:

| Source | Households Served | Individuals Served | Notes |
|---|---:|---:|---|
| **Ground Truth (Actual Handouts)** | **72** | **230** | Exact count distributed during the 2-hour rush |
| `/api/reports/summary?period=today` | 72 | **232** | Inflated by +2 due to retroactive household edit (#2) |
| `/api/st-josephs/reports/summary` | **0** | **0** | Completely blind to core `/quick-distribute` distributions! |
| `/api/reports/grant-pack?template=us_tefap` | **73** | **236** | Overcounts compared to actual completed distributions |

**Impact:** A director generating a Feeding America, TEFAP, or board report gets conflicting numbers depending on which button they click.

### 2. CRITICAL — Historical Reporting Retroactively Corrupted When Household Size Changes
Editing a household's size from `2` to `4` *after* they already received food today immediately changed today's reported `Individuals Served` from **230 → 232**. Reports aggregate the mutable `requests.household` field instead of snapshotting `household_size_at_distribution` on each distribution record.

### 3. CRITICAL — Inventory Split-Brain Between Expiration Lots and Main Shelf Stock
Food received via `/api/st-josephs/inventory/receive` (`Halal Chicken Broth`, `Low-Sodium Oats (Diabetic)`) **never appeared in the main `/api/inventory` shelf list**. Volunteers checking shelf availability see a completely different inventory from the Expiration Lots drawer, and distributing bags from `/api/inventory` does not decrement lot quantities in `/api/st-josephs/inventory/lots`.

### 4. HIGH — Duplicate Household & Same-Day Duplicate Distribution Guards Missing Server-Side
- **Duplicate Households:** Creating an exact duplicate `Rosa Alvarez` (same name, phone `555-0201`, ZIP `92315`) succeeded (`HTTP 200`) on both `/api/requests` and `/api/st-josephs/households` with no duplicate block or merge prompt.
- **Duplicate Distributions:** Calling `/api/requests/{id}/quick-distribute` twice on the same day for the same household succeeded silently (`HTTP 200`). The UI only mitigates this visually by moving checked-in rows to the bottom — two volunteers on two tablets can easily double-serve a family.

### 5. HIGH — No Operating Budget Cap / Remaining Balance Tracking (Domain 7)
`/api/st-josephs/expenses` and receipt photo uploads work well (`$1,085.00` logged across 4 receipts with embedded photos and CSV export), **but** `/api/st-josephs/expenses/summary` only returns `total_spending` and `by_category`. There is **no monthly/annual budget target, remaining balance, or overspend alert**.

### 6. MEDIUM-HIGH — PDF Reports Depend on Browser Pop-Ups (`window.open` + `window.print`)
- Clicking **Print / Save PDF Report** or **Print / Save PDF Receipts Report** uses `window.open("", "_blank")` + `w.print()` instead of generating a real downloadable `.pdf` file. On tablets/phones or browsers with pop-ups blocked, it fails with a toast asking the user to enable pop-ups.
- **Hidden Feeding America Grant Pack:** The `Regional Grant & Funder Packs (US TEFAP / Feeding America)` section in `#reports` is gated behind `isInternationalMode()` (`localStorage.hl_intl_mode === "1"`), hiding US TEFAP/Feeding America reporting from standard US pantries!
- **Miswired Button:** Clicking `Partner / Feeding America Preview` on `#reports` opens the generic St. Joseph's Quick Actions hub instead of jumping straight to the partner export preview.

### 7. MEDIUM — Volunteer Shift Hours Hardcoded to 3 Hours & Reports Period Button Race Condition
- **Volunteer Hours:** Even for a **2-hour shift (`09:00–11:00`)** where the volunteer was checked in and checked out via UI, the Board Pantry Report printed **3 Estimated Volunteer Hours** (`"estimated at 3 hours per shift assignment"`).
- **UI Race Condition:** On `#reports`, the `Today / This Week / This Month / This Year` buttons render before `await loadReportPeriod("week")` finishes, and their `onclick` handlers are not bound until after that await resolves — early clicks are silently ignored.

---

## 13-Domain Problem Scorecard

| # | Domain | Status | Evidence from 200-Person Full-Day Stress Test |
|---|---|---|---|
| **1** | **Households & Intake** | **PARTIAL** | 72 households / 230 people checked in fast (821ms UI / 38ms API); eligibility & neighbor proxy pickup passed; **GAP:** exact duplicate households allowed on both endpoints. |
| **2** | **Inventory & Food Management** | **PARTIAL** | Expired milk (`409`) and quarantined cans (`409`) hard-blocked; write-offs work; 10 parallel concurrent stock edits held exact count (`240`); **GAP:** split-brain between `/api/inventory` and `/st-josephs/inventory/lots`. |
| **3** | **Food Distribution** | **PARTIAL** | Size-scaled bag handouts, rotating weekly bag plans, and holiday events work; **GAP:** no server-side same-day duplicate distribution guard or 1-click distribution void/undo in main list. |
| **4** | **Donations** | **PASS** | Monetary ($2,500) & in-kind donations logged by donor; pantry need targets & shortage math (`Infant Formula Stage 1`: 4 on hand, 20 short) accurate. |
| **5** | **Home Deliveries** | **PASS** | Admin dispatched 6 stops across 2 drivers; Elena saw *only* her 4 stops (Marcus's 2 hidden); completed & missed deliveries logged; **offline dead-zone update queued cleanly**. |
| **6** | **Volunteer Management** | **PARTIAL** | 4 volunteers with RBAC roles created; overlapping shift double-booking blocked (`409`); inline check-in/out works; **GAP:** report hardcodes 3h estimate instead of using actual shift duration/timestamps. |
| **7** | **Finances & Expenses** | **PARTIAL** | 4 expenses ($1,085.00) with receipt photos, confirmation workflow, CSV export, and printable receipts library work; **MISSING:** operating budget limits & remaining balance tracking. |
| **8** | **Reporting & Accountability** | **FAIL** | Three reporting endpoints returned three different totals (72/232 vs 0/0 vs 73/236); post-visit household size edit retroactively inflated historical totals; PDF relies on pop-ups; TEFAP pack hidden behind International Mode. |
| **9** | **Privacy & Security** | **PASS** | Volunteers cannot see phone/address in UI or API and get `403` on `/api/admin/audit`; zero PII in Feeding America & TEFAP exports; tamper-evident audit chain verified (`329/329` valid). |
| **10** | **Daily Operations & Organization** | **PASS** | Unified workspace, attention alerts, donor/supplier contacts, and 0 JS page errors across a full day. |
| **11** | **Accessibility & Ease of Use** | **PASS** | Mobile 390px viewport had `0px` horizontal overflow and `0` buttons under 40px tall; large touch targets and clean layouts. |
| **12** | **Growth & International Use** | **PASS** | Self-service 2nd pantry (`Valley Hope`) saw `0` requests and `0` inventory from pantry #1 (strict tenant isolation); currency & unit system branding present. |
| **13** | **Responsible Tech & AI** | **PASS** | AI Assistant responded (`HTTP 200`) without exposing household phone numbers or addresses; natural-language actions require explicit human confirmation. |

---

## Generated Test Artifacts
All artifacts from the stress test run are saved under `test-artifacts/pantry-stress-test/`:
- `board_pantry_report.pdf` — Generated Admin Board Pantry Report PDF
- `receipts_expenses_report.pdf` — Generated Admin Receipts & Expenses Library PDF (with embedded receipt photos)
- `stress_test_results.json` — Full machine-readable metrics and 31 automated check results
- `01_admin_home.png` through `11_final_scope_summary.png` — Visual screenshots of every phase (Admin, Volunteer Intake, Inventory, Delivery Dispatch, Driver Route, Reports, Mobile)

## How to Watch the Visual Test Scope Window Anytime
```powershell
.\scripts\run_pantry_stress_test.ps1 -Speed watch
```
Or faster visual pacing:
```powershell
.\scripts\run_pantry_stress_test.ps1 -Speed fast
```
