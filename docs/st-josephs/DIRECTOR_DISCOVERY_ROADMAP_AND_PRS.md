# Harborlight — Director Discovery Gap Audit, Roadmap & Step-by-Step PR Plan

**Target:** St. Joseph's Food Pantry (Big Bear, CA)  
**Repository:** https://github.com/OKAYMIMOT/harborlight  
**Design Standard:** Harborlight 2.0 — Calm Daylight (senior-friendly, WCAG AAA, zero clutter, plain English)  
**Date:** 2026-12-18

---

## 1. Honest Audit: Does Current Harborlight Solve All 20 Discovery Problems?

| # | Discovery Area | Current Status | Exact Gap / Issue Found | Target PR |
|---|---|---|---|---|
| 1–4 | Daily pain points, morning priorities, volunteer onboarding | **Live in Main UI** | Minor polish: ensure every alert on Home links directly to the exact fix screen. | `PR-D8` |
| 5–6 | Multi-source files, Excel/Google Sheets binders, paper forms | **Missing** | **Gap:** No 1-click **Spreadsheet / CSV Importer** (Households, Inventory, Donors, Contacts) with preview & duplicate detection to migrate existing files cleanly. | `PR-D1` |
| 7 | Duplicate data entry across screens | **Mostly Live** | **Gap:** `Add Household` in `app.js` still lacks structured **County & ZIP** fields and doesn't sync with `sj_households`. | `PR-D2` |
| 8 | Pantry expenses, receipts & treasurer exports | **Backend Only** | **Gap:** `/api/st-josephs/expenses` exists in backend, but has **no visible UI** in the main 6-tab navigation after removing the topbar button. | `PR-D6` |
| 9 | County / ZIP service-area capture & reporting | **Backend Only** | **Gap:** Main **Households** intake form does not capture County/ZIP or display ZIP breakdowns in **Reports**. | `PR-D2` |
| 10 | Paper eligibility form digitization & review | **Backend Only** | **Gap:** `/api/st-josephs/eligibility` exists in backend, but is not reachable from a household's **Details & History** popup. | `PR-D2` |
| 11 | Authorized Neighbor Pickup & Volunteer Deliveries | **Backend Only** | **Gap:** Neighbor Pickup (`/neighbor-pickups`) and Delivery Assignments (`/deliveries`) are not surfaced inside **Households / Distribution / Volunteers**. | `PR-D3` |
| 12 | Food Safety: Best-By vs. Use-By / Quarantine / Recall | **Backend Only** | **Gap:** Main **Inventory** table shows a generic text badge instead of structured `Best-By` / `Use-By` dates and 1-click **Quarantine / Recall** controls. | `PR-D4` |
| 13 | General Household Bags (batch counting, no per-can entry) | **Backend Only** | **Gap:** `/api/st-josephs/bags` exists in backend, but volunteers have **no simple "Prepare Bags" card** in **Inventory & Donations / Distribution**. | `PR-D4` |
| 14 | Holiday Drives (Easter, Thanksgiving, Christmas) | **Backend Only** | **Gap:** `/api/st-josephs/holidays` exists in backend, but has **no visible card** inside **Distribution**. | `PR-D5` |
| 15 | Feeding America / Partner Reporting Export | **Partial** | **Gap:** Needs a clean **Partner Report Preview, Missing-Field Check & CSV/PDF Export** panel inside **Reports**. | `PR-D6` |
| 16 | Role-Based Privacy (8 roles, driver-only addresses, hidden income) | **Backend Only** | **Gap:** **Settings → Account Administration** only offers `Staff` / `Administrator` instead of all St. Joseph's roles (Delivery Volunteer, Intake Staff, Finance, etc.). | `PR-D7` |
| 17 | Voice & Plain-English Chat to Manage the App | **Live (Needs Expansion)** | **Gap:** Chat supports Q&A + stock add/remove/set + give food + add household + donations, but does **not yet** handle scheduling deliveries, logging expenses, preparing bag batches, or adding volunteer tasks via voice/text. | `PR-D7` |
| 18 | Phone Camera Food Counter, Bag Counter & Receipt OCR | **Backend Only** | **Gap:** `/api/st-josephs/ai/*` exists in backend, but there is **no big "Scan with Camera" button** in **Inventory & Donations** or **Expenses**. | `PR-D5` |
| 19 | One-Click Printable Reports & Donor Needs List | **Live in Main UI** | **Gap:** Needs a 1-click **Manage Needs Targets** button right next to **Print Most Needed Items**. | `PR-D4` |
| 20 | End-to-end Monday readiness & zero console/API errors | **Live (Needs Full E2E)** | **Gap:** Needs automated verification covering every newly surfaced PR-D1..PR-D7 workflow in one pass. | `PR-D8` |

---

## 2. Step-by-Step PR Plan (Execute in Order in `agy`)

### `PR-D1` — 1-Click Smart File & Spreadsheet Importer (Multi-Source Migration)
- **Problem:** The director's existing records live across Excel/CSV spreadsheets, paper binders, and donor lists. Typing them manually takes days.
- **Build:**
  - Backend: `POST /api/import/preview` and `POST /api/import/commit` supporting CSV uploads for **Households**, **Inventory**, **Donors**, and **Organization Contacts** — with automatic column-name matching (e.g., `Family Name` → `name`, `Qty` → `quantity`), duplicate warnings, validation preview, and atomic rollback-safe commit.
  - UI: Clean **"Import Spreadsheet (CSV)"** button in **Settings** (and **Households / Inventory**) with 3-step guided wizard (`1. Pick File → 2. Review Preview → 3. Import`).
- **Acceptance:** Uploading sample CSVs previews exact row counts & duplicates, never auto-merges duplicates, and commits cleanly with audit log + pytest coverage.

### `PR-D2` — Households Upgrade: County/ZIP, Eligibility Review & Unified DB Sync
- **Problem:** Main `Add Household` form lacks County/ZIP and Eligibility review status, and doesn't expose St. Joseph's eligibility records inside **Details & History**.
- **Build:**
  - Add structured **County** (default `San Bernardino`) and **ZIP Code** (5-digit validation) to `Add Household` and Household Details.
  - Add a clean **Eligibility Status** badge + reviewer panel inside **Details & History** (restricted to authorized roles; hidden from general volunteers) with printable paper-form view.
  - Sync household creation/updates seamlessly so there is one single source of truth.
- **Acceptance:** Invalid ZIPs are flagged, eligibility is hidden from unauthorized roles, and existing household records remain intact.

### `PR-D3` — Authorized Neighbor Pickup & Volunteer Home Deliveries (In Main UI)
- **Problem:** Neighbor pickups and volunteer deliveries exist in `st_josephs_ops.py` but aren't accessible from the main **Households**, **Distribution**, or **Volunteers** screens.
- **Build:**
  - In **Households → Give Food** modal: add a simple toggle **"Picked up by an authorized neighbor?"** (captures representative name + authorization note, links to household without counting the neighbor as a recipient, offers 1-click printable proxy form).
  - In **Volunteers**: add a clean **"Home Deliveries"** panel to assign a volunteer driver, track status (`Waiting → Assigned → Out for Delivery → Delivered / Unsuccessful`), and restrict delivery addresses to authorized staff + the assigned driver only.
- **Acceptance:** Couriers and neighbors are never double-counted as food recipients; delivery status transitions and address privacy pass automated tests.

### `PR-D4` — Structured Food Safety (Best-By / Use-By), General Bags & Needs Targets
- **Problem:** Inventory needs structured expiration dates, 1-click Quarantine/Recall blocking, a fast **General Household Bags** batch counter, and editable **Pantry Needs** targets.
- **Build:**
  - In **Inventory & Donations**: add optional **Best-By / Use-By Date** & **Lot #** when adding/receiving food, structured filter tabs (`All`, `Low Stock`, `Expiring Soon`, `Quarantined / Expired`), and 1-click **Quarantine** button (backend blocks quarantined/expired items from distribution).
  - Add a clean **"General Household Bags"** card (pick bag type, tap prepared count `10 / 25 / 50`, save batch in 2 clicks — no per-can itemizing).
  - Add **"Edit Target"** inline on the Pantry Needs / Restock Watch list next to **Print Most Needed Items**.
- **Acceptance:** Quarantined/expired items cannot be distributed via UI or API; bag counts reconcile cleanly; needs shortages recalculate automatically.

### `PR-D5` — Phone Camera Scanner (Food, Bags, Receipts) & Holiday Drives
- **Problem:** Camera AI draft endpoints and Holiday templates (Easter, Thanksgiving, Christmas) exist in backend but aren't surfaced where staff actually work.
- **Build:**
  - In **Inventory & Donations**: add a prominent **"Scan Food / Bags with Camera"** button opening a simple touch-friendly photo upload/camera capture → AI draft review → human **Confirm & Save** into inventory or bag batches.
  - In **Distribution**: add a clean **"Holiday Distributions"** card with 1-click templates for **Easter**, **Thanksgiving**, and **Christmas** (event date, planned boxes, prepared count, households/individuals served, safe closeout).
- **Acceptance:** AI camera results remain drafts until human confirmation; holiday events reconcile without double-deducting inventory.

### `PR-D6` — Pantry Expenses, Receipt Capture, Organization Contacts & Partner Reports
- **Problem:** Finance/expense tracking, organization contacts (suppliers, churches, donors), and Feeding America / partner report exports need clean homes inside **Reports**.
- **Build:**
  - In **Reports**: add 3 clean sub-panels (role-gated where appropriate):
    1. **Pantry Expenses & Receipts** (record food/supply purchase, optional camera receipt OCR draft, link purchased food to inventory, export CSV for treasurer).
    2. **Partner / Feeding America Report** (configurable period + field mapping preview + missing-data warnings + CSV/PDF export + export history).
    3. **Organization Contact Directory** (donors, suppliers, churches, agencies — strictly separated from beneficiary households, with search & deactivate).
- **Acceptance:** Financial records are blocked from non-finance/volunteer roles; export totals match on-screen totals; contacts never mix with households.

### `PR-D7` — Full 8-Role Access Control & Upgraded Voice/Chat Operations
- **Problem:** Settings only creates `Staff` / `Administrator`, and the Home Voice/Text chat doesn't yet handle deliveries, expenses, bag batches, or volunteer tasks.
- **Build:**
  - In **Settings → Account Administration**: support all St. Joseph's roles (`Director/Admin`, `Intake Staff`, `Inventory Staff`, `Distribution Volunteer`, `Delivery Volunteer`, `Volunteer Coordinator`, `Finance/Reporting`, `Read-Only Auditor`) with backend enforcement and audit logging.
  - Upgrade **Home "What would you like to do?"** chat + `/api/assistant/nl-draft` to also parse:
    - *"Prepared 30 standard household bags"*
    - *"Spent $145.50 at Stater Bros for produce"*
    - *"Assign delivery for Maria Garcia to Marcus"*
    - *"Add volunteer task Sort canned goods"*
- **Acceptance:** Unauthorized API calls return `403`; every new plain-English voice/text command previews cleanly and saves on 1-click confirmation.

### `PR-D8` — Full Synthetic Operating-Day Verification, Polish & Live Deployment Gate
- **Problem:** Guarantee zero regressions, zero broken buttons, zero console errors, and clean tablet/desktop readability across the entire rebuilt app.
- **Build:**
  - Run complete automated API + browser E2E simulation covering `PR-D1` through `PR-D7` (all 20 discovery items).
  - Verify backup/restore, audit chain integrity, print layouts, and live ECR deployment.
  - Update `DESIGN.md`, `knowledge/log.md`, `PERSONA_PRD.md`, `PERSONA_STORY_PRD.md`, and NotebookLM.
- **Acceptance:** 100% of pytest + Playwright checks pass; live deployment verified `HTTP 200` and ready for St. Joseph's director walkthrough.
