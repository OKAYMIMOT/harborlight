# Harborlight Operations Engineering Log

## 2026-12-18 — PR-00: Repository Audit & Baseline Verification
- Audited `main.py`, `static/index.html`, `static/app.js`, `static/styles.css`, `router_registry.py`, `scripts/grant_runtime_permissions.py`, `.github/workflows/`, and `qa/`.
- Published [docs/IMPLEMENTATION_GAP_AUDIT.md](docs/IMPLEMENTATION_GAP_AUDIT.md) classifying PR-00 through PR-13 against existing functionality.
- Baseline `pytest qa/ -q`: 343 passed, 3 failed (`test_connectivity_resilience.py`, `test_pr_d1_ui_accessibility.py`, `test_workflow_action_pins.py`).
- Identified outdated pre-SPEC-01 selectors in `qa/browser_e2e.py` to be updated alongside PR-01..PR-12.

## 2026-12-18 — PR-01 through PR-13: Harborlight Intelligence & Director-First Usability Implementation
- **PR-01 (Shared Design System):** Standardized modal dialogs, `.ui-state` banners, `44px` controls, `16px` text, `:focus-visible` focus rings, and 200% zoom reflow in `static/styles.css`; updated `DESIGN.md`.
- **PR-02 (Director Home Screen):** Added live data-grounded Daily Briefing, pending requests & today's donations metrics, and direct record-level links for every attention item in `static/app.js`.
- **PR-03 (Global Search):** Added org-scoped, auth-enforced, audited `GET /api/search` in `director_intelligence.py` and keyboard-accessible topbar search (`/` / `Ctrl+K`) in `static/index.html` and `static/app.js`.
- **PR-04 (Universal Action Launcher):** Added **"What would you like to do?"** launcher control in topbar and Home linking directly to existing workflows without duplicating forms.
- **PR-05 (Grounded AI Assistant):** Extended `POST /api/assistant` in `main.py` with live inventory shortages, donations, daily activity, source timestamps, and approved Knowledge Center citations while keeping `AI_MODE=local` by default.
- **PR-06 (Natural-Language Operations):** Added `nl_action_drafts` table (org-scoped + RLS + runtime grants), `POST /api/assistant/nl-draft`, `POST /api/assistant/nl-confirm`, and `POST /api/assistant/nl-cancel` with structured previews, explicit human confirmation, idempotency, audit logging, and strict refusal of eligibility/denial/merge instructions.
- **PR-07 (Proactive Attention Queue):** Added `attention_dismissals` table (org-scoped + RLS + runtime grants), deterministic `GET /api/attention-queue`, and dismiss/snooze/restore endpoints with history (no automatic beneficiary merging).
- **PR-08 (Optional Voice Input):** Added Web Speech API voice input in `static/app.js` displaying recognized text for review/edit before submission, never auto-executing and never retaining audio; updated `Permissions-Policy` to `microphone=(self)`.
- **PR-09 (Inventory Intelligence):** Added `PATCH /api/inventory/{iid}` and `GET /api/inventory/intelligence` exposing On-Hand/Reserved/Available, 30-day usage, and estimate-only demand forecasts gated on >=3 historical outbound movements; wired into Inventory & Donations UI.
- **PR-10 (Approved Knowledge Center):** Added `knowledge_documents` table (org-scoped + RLS + runtime grants), admin-managed `/api/knowledge` CRUD + staff search, PII guard, starter SOPs, AI citations, and Knowledge Center UI tab.
- **PR-11 (Daily Briefing & Reporting):** Added deterministic `GET /api/reports/summary` for Today, This Week, This Month, This Year, and Custom ranges with incomplete-data notes; wired real recalculation, Weekly Operations Snapshot, and Printable/PDF output in Reports UI.
- **PR-12 & PR-13 (Accessibility & Production Readiness):** Published `docs/ACCESSIBILITY_VALIDATION_REPORT.md`, pinned all `.github/workflows/cd-ecr.yml` actions to 40-char commit SHAs, updated `scripts/grant_runtime_permissions.py`, added `qa/test_director_intelligence.py`, and updated `qa/browser_e2e.py`.


## 2026-12-18 — Big Bear Food Pantry Roadmap (PR-00 through PR-14)
- Completed PR-00 baseline workflow map and canonical domain decisions (`docs/architecture/`).
- Integrated donation receiving (`donation_receiving.py`) with canonical `food_inventory` ledger/lots and server-side food-safety allocation blocks (`food_inventory.py`).
- Added canonical pantry operations facade (`pantry_operations.py`) for household search, visits, idempotent guided check-in/distribution, truthful Director Home, volunteer daily task checklist, end-of-day closeout, and reconciled daily summary report.
- Simplified navigation to 5 primary work areas, fixed topbar wrapping overlap, wired all 5 browser views via `static/pantry_workflows.js` with print layouts (`@media print`), and verified E2E + SQLite backup/restore drill (`tests/test_big_bear_roadmap_e2e.py`).


## 2026-12-18 — St. Joseph's Food Pantry Roadmap (PR-00 through PR-23), Camera Item Catalog & Mobile/Tablet UI
- **PR-00 Audit Docs:** Added `docs/st-josephs/workflow-map.md`, `docs/st-josephs/decisions-needed.md`, and `docs/st-josephs/current-state-test-baseline.md`.
- **Canonical St. Joseph's Operations (`st_josephs_ops.py`):** Implemented 8-role backend RBAC, County/ZIP household intake, repeat recognition, immutable historical visit snapshots, eligibility review, neighbor pickup, volunteer delivery, unified donation/purchase inventory with backend food-safety blocks, general household bags, donor-safe pantry needs list, holiday distributions (Easter/Thanksgiving/Christmas), reconciled & partner reporting, expenses, organization contacts, and Director Home priorities.
- **Camera Item Counter & Grouped Catalog:** Added `/api/st-josephs/ai/food-photo-upload`, `/api/st-josephs/ai/catalog/confirm`, and `/api/st-josephs/ai/catalog` with Gemini Vision integration, human-in-the-loop confirmation, and cumulative item grouping (`sj_camera_catalog`).
- **Phone, Tablet & Laptop UI (`static/st_josephs_ui.js`, `static/styles.css`):** Added responsive 44px touch controls, native rear-camera capture (`capture="environment"`), printable Donor Needs List and Neighbor Proxy forms, and verified all workflows in `tests/test_st_josephs_roadmap_pr01_pr23.py`.
- **Deployed:** Pushed to `origin/main` (`c47d45a`) triggering Harborlight CI and CD - Build & Push to ECR.


## 2026-12-20 — Hourly Scenic Big Bear Backgrounds & Saint Joseph's Top-Left Logo
- Added 5 optimized WebP scenic background assets under `static/backgrounds/` (`01-big-bear-mountain-view.webp` 217.9 KB, `02-forest-calm.webp` 212.2 KB, `03-sunrise-serenity.webp` 187.9 KB, `04-winter-wonderland.webp` 252.3 KB, `05-nature-accent.webp` 101.2 KB) plus `static/backgrounds/manifest.json` with documented provenance and focal points.
- Built isolated decorative dual-layer crossfade container (`#hl-scenic-bg`, `aria-hidden="true"`, `pointer-events: none`) and `static/scenic_backgrounds.js` controller:
  - 60-minute elapsed-time rotation (`index = floor(max(0, now - anchor) / 3600000) % 5`), single timer, visibility reconciliation, decode-before-swap, 800 ms crossfade (instant under `prefers-reduced-motion`), high-contrast override, workflow/modal/form deferral, and per-user preference isolation.
  - Added **1. Appearance** panel inside `#settings` (Rotate hourly, Keep one background with 5 previews, Plain background).
- Installed the Saint Joseph's Food Pantry mountain-cross logo (`static/saint-josephs-logo.png`) in the top-left header.
- Verified with `tests/test_scenic_backgrounds.py`, `tests/test_st_josephs_final_pr_and_ui.py`, `tests/test_smart_workflows_sm00_sm14.py`, and `qa/test_scenic_backgrounds_e2e.py`.


## 2026-12-20 — OKF Summary: Smart Workflows, Clean Slate, Frosted Scenic UI & St. Joseph's Pantry Operations
- **Smart Workflows (`smart_workflows.py`, `static/smart_workflows_ui.js`):** Implemented `SM-00` through `SM-13` (with `SM-14` disabled by default) — Assist Engine, 2-step `FlowRunner` (New Visit, Add New Neighbor, Receive Donation, Add Food Item, Add Volunteer, Paste Shop Codes), 10-second Undo bar, tap/time telemetry, role-checked suggestions, and California ZIP-to-city/county lookup.
- **Playwright Stress & Monkey Testing (`qa/playwright_monkey_stress.py`, `qa/test_scenic_backgrounds_e2e.py`):** Audited all 8 views and 46+ controls in Chromium; fixed 13 CSP-blocked inline modal `onclick` handlers (`data-close-modal`), added `/api/st-josephs/roles` alias with `ROLE_ALIASES`, fixed `#pantry-add-task-btn` empty-input feedback, and updated CSP for Google Fonts.
- **Clean-Slate Production Workspace:** Removed all Load/Delete Pilot Data buttons, Practice Mode, Pilot UI bar, Larger Text button, Help me/Read it to me buttons, and auto-seeding; added one-time clean-slate wipe (`clean_slate_wipe_20261220_v2`) preserving user accounts; added simple 1-click Edit modals & `PATCH` endpoints for Households, Volunteers, and Team User Accounts.
- **Visual & Layout Polish:** Installed the Saint Joseph's Food Pantry logo in the top-left transparent header alongside live date & time; tuned frosted-glass panels (`0.52` alpha) over the 5 hourly Big Bear WebP backgrounds; centered the workspace cleanly at `860px`; simplified Inventory to 2 primary actions + 3 guided tabs; streamlined Settings to Team Accounts & MFA.
- **St. Joseph's Pantry Operations Additions:**
  - **1–4 Week Rotating Household Bag Plans** (`GET`/`PUT /api/st-josephs/rotating-bag-plans/{1..4}`): Week 1 sets base staples inherited across Weeks 2–4, while each week carries its own rotating variety items.
  - **Copy & Paste Shop Serial/Barcode Codes** (`POST /api/assist/donations/parse-codes` & `/commit-codes`): 2-step flow with **Stater Bros.** and **Vons** quick chips; remembers codes automatically in `item_alias`.
  - **Once-a-Month Staple Restock Order** (`GET`/`POST /api/assist/inventory/monthly-order`): Generates and logs the monthly order for always-in-stock staples.
- **Live Production Deployment:** All commits (`3f0c90a` through `be8ad1f`) verified via pytest + Playwright and deployed live via GitHub Actions `CD - Build & Push to ECR`.


## 2026-12-21 — Mobile-First Polish, Receipts Library & OCR Auto-Fill, Zero-Flash Transitions, 2-Tab Simplification & Starter Population
- **Removed Legacy Overlapping Panels:** Removed legacy `pantry_workflows.js` injected panels (eliminating the overlapping 500 `Reconciled Daily Summary` panel on Reports) and added clean `.simple-more` spacing.
- **Receipts & Expenses Library + Automatic OCR Auto-Fill:** Replaced native browser `Choose File` inputs globally with clean forest-green styled file controls; added dedicated **Take Photo** and **Upload Photo** buttons in **Record Expense & Receipt**; wired automatic Gemini Vision OCR (`/api/st-josephs/ai/receipt-ocr-upload`) to auto-fill Store/Vendor, Amount, Category, and What Was Bought; added downloadable **Expenses CSV** (`/api/st-josephs/expenses/export.csv`), printable **PDF Receipts Report**, and per-receipt photo View/Download inside **Reports & Money -> 2. Receipts & Expenses Library**.
- **2-Tab Elder-Friendly Simplification & Drawer/Tab Persistence:** Removed Holiday Drives and `Snooze 24h`; simplified Distribution, Inventory, Volunteers, and Reports to 2 clean tabs each; persisted active tabs (`activeTabs`) and open `<details>` drawers + scroll position across background refreshes and actions so nothing ever snaps back or collapses abruptly.
- **Instant 0ms Page Switches:** Moved `.is-home-view` shell toggle to swap atomically with content and switched `liveSync()` to non-destructive background revalidation so the frosted-glass pane never flashes or disappears on `<- Back to Home`.
- **Mobile-First Experience & Interactive Mobile Preview Window:** Polished responsive mobile/tablet layout (Settings cleanly above Needs your attention up to 900px, compact tiles and lighter frosted glass revealing the Big Bear scenic background, uniform `14.5px` body text and refined `40px` buttons, amber `!` alert badge on Needs your attention, green mountain silhouette favicon `/static/favicon-mountain.svg`, and `/static/mobile_preview.html` interactive device frame).
- **Starter Pantry Population & Full-Site Playwright Stress Test:** Added safe idempotent starter population in `main.py` (14 core pantry items including Week 1–4 rotating bag items, today's & tomorrow's volunteer shifts, and local Big Bear donors) and verified 0 failures / 0 console errors / 0 page errors / 0 HTTP errors in `qa/test_full_site_stress.py`. Deployed live to AWS ECS (`5783013`, CD run `50921086988`).

## 2026-12-21 — OKF Summary: Diversified Starter Data, Seamless CSRF Auto-Refresh & Deep Authenticated Playwright Audit
- **CSRF Auto-Refresh & Stale Modal Fix (`static/app.js`, `static/smart_workflows_ui.js`, `static/st_josephs_ui.js`):** Added shared `window.__hlRefreshCsrfToken()` and automatic 403 CSRF refresh + retry across `api()`, `assistFetch()`, and `sjFetch()` so household check-ins and mutations never fail with `CSRF validation failed` after a reload/restart; wired `hashchange` to auto-close `#modal` on navigation.
- **Diversified Starter Pantry Data (`main.py`):** Expanded `_ensure_starter_pantry_population()` with 22 diverse inventory items (including low-stock Baby Formula & Cooking Oil), 8 diverse Big Bear households, 5 active volunteers, 6 multi-day shifts, and 7 local donors.
- **Deep Authenticated Playwright Audit (`qa/test_deep_e2e_audit.py`) & Test Hygiene (`pytest.ini`, `.gitignore`):** Added `pythonpath = .` to `pytest.ini`, ignored local `.terraform.lock.hcl`, made rotating-bag test idempotent (`tests/test_smart_workflows_sm00_sm14.py`), and verified 0 failures / 0 console errors / 0 page errors / 0 HTTP errors with real auth & CSRF enabled (`692875e`, deployed live to AWS ECS).


## 2026-12-21 — OKF Summary: Mobile UX Overhaul, Performance, Volunteer Shifts E2E & Auto General Bag Inventory Deduction
- **Eliminated Load & Navigation Error Flash (`3df2ebd`, `51a2943`):** Deferred initial `render()` until `initAuth()` completes (`authReady` guard), added `_renderSeq` concurrency guard so stale renders never flash `Could not load workspace`, and made `applyViewShell()` atomic with `content.innerHTML` so the frosted glass pane never disappears when returning to Home.
- **Elderly-Friendly Home & Subpage Simplification (`ef22172`, `8eddee2`, `d5206c6`, `e7f5bd0`, `99f90e5`, `9784eaa`, `9de67c8`, `6cdf1f3`, `082febf`, `537a54f`):**
  - Removed duplicate **Needs Attention** panel from Home dropdown and opened **Today's Numbers & Volunteer Schedule** by default.
  - Color-coded all 5 **Today's Activity** stat cards to match Home tiles and made each card clickable with a 1–2 step overview pop-up (including 1-tap **Mark Fulfilled** on Pending Requests).
  - Updated **Today's Volunteer Schedule** heading to high-contrast deep pine (`#153c32`), removed the redundant **Full schedule** button, and displayed all shifts inline.
  - Renamed **New visit** → **Intake** (supporting returning and new households).
  - Dedicated **Distribution** exclusively to **Home Deliveries** with Recipient Name, Address, clickable `tel:` Phone Number, and inline Volunteer Driver Assignment (`43cf80f`).
  - Removed **Holiday Event / Holiday Bags** completely, moved **Prepare General Bags** into **Inventory**, removed **More tools: Paste Shop Codes** and **Needs List & Expiring** tab from Inventory, right-aligned **+ / − Adjust** on mobile, removed redundant **+ Add Stock** button in Adjust Stock modal, matched mobile subpage margins to Home, and moved **+ Record Expense / Receipt** to top-right of Reports.
- **Speed Upgrades (`f689255`):** Added hover/touch prefetching, in-flight GET deduplication, targeted cache invalidation on mutations, instant Adjust Stock modal from cache, and `touch-action: manipulation`.
- **Volunteer Shift Assignment, Check-In, Check-Out & Cancellation (`30ab300`):** Fixed backend transitions in `main.py` and `volunteer_operations.py`, upgraded Attendance modal with live capacity and filtered volunteer dropdown, and added `qa/test_volunteer_shifts_e2e.py` (Playwright E2E verified end-to-end across reload).
- **Automatic General Bag Inventory Deduction (`632ffd1`):** Updated `give-bags` in `st_josephs_ops.py` so handing out General Bags without pre-packed batches automatically subtracts every item and quantity in the active General Bag directly from shelf `inventory`.
- **Deployed:** All changes verified, pushed to `origin/main` (`632ffd1`), and rolled out live via `CD - Build & Push to ECR`.


## 2026-12-22 — OKF Summary: Admin-Only PII Privacy, Driver-Scoped Routes, Live Camera Receipts, Universal Multi-Pantry & International Platform
- **Admin-Only Recipient PII & Role-Tailored UI (`73cd087`):** Enforced strict backend RBAC and PII redaction (`phone`, `email`) on `/api/requests` for non-admin volunteers, restricted CSV exports and delivery scheduling to Admin, scoped Delivery Drivers strictly to their own personally assigned stops (`GET/PATCH /api/st-josephs/deliveries`), and built a clutter-free role-tailored UI (dedicated **My Deliveries** route view for drivers, privacy-protected Households view for volunteers). Verified in `tests/test_role_privacy_access.py`.
- **Live Device Camera for Receipt Capture (`9f2797f`):** Upgraded **Take Photo** in **Record Expense & Receipt** (`static/st_josephs_ui.js`) to open the live device camera (`getUserMedia`) inline with **Snap Receipt Photo**, automatic OCR pre-fill, and automatic embedding into the Director's printable Expense & Receipt Report.
- **Universal Multi-Pantry Isolation & Custom Branding (`54ec1d2`, `bd0e78e`):** Fixed all SQLite/PostgreSQL `org_id` isolation gaps across `admin/users`, `export/requests`, `inventory`, `shifts`, `donors`, and `report`; added self-service **Register New Pantry** on the Sign In screen; added per-pantry branding (`org_name`, `tagline`, `city_region`, `primary_color`, `logo_data`, `custom_domain`), branded `/p/{slug}` pre-login URLs, S3/tenant-scoped media storage (`object_storage.py` with cross-tenant `403` protection), PostgreSQL RLS on all 17 `sj_*` tables, composite tenant indexes, and multi-pantry volunteer workspace switching (`GET /api/auth/workspaces`, `POST /api/auth/switch-workspace`). Verified in `tests/test_multi_pantry_isolation.py`.
- **Universal International Platform (`PR-INTL-01` through `PR-INTL-06`, `55e3bfc`, `5cdabbb`):**
  - 6-language i18n engine (`en`, `es`, `fr`, `pt`, `ar` with full RTL, `zh`) across app UI and public `/intake/{slug}`, configurable currencies (`USD`, `EUR`, `GBP`, `CAD`, `MXN`, `AED`, `INR`), metric/imperial units, and international postal codes (`SW1A 1AA`, `M5V 2T6`, etc.).
  - Offline-first installable PWA (`manifest.json`, `sw.js`, `offline_sync.js` with concurrency lock and mobile sync banner).
  - Live camera Barcode Scanner (`/api/st-josephs/barcode/{code}` + Open Food Facts) & zero-PII opaque Household QR Pantry Cards (`HLQ-…`).
  - One-time self-serve Team Invite Links (`/invite/{token}`), optional household age-bracket & dietary flags (`halal`, `kosher`, `vegetarian`, `infant_formula`, `gluten_free`), zero-PII Regional Grant Packs (`us_tefap`, `ca_foodbanks`, `uk_trussell`, `intl_ngo`), and Super-Admin zero-PII Platform Overview.
- **Clean UI & Production Hardening (`3208a62`, `1153b6d`, `213b1be`, `86a2f6f`, `c6862f9`, `569acda`, `8be9fd3`):**
  - Simplified Sign In card to a single primary button with hidden MFA field until required; widened TOTP tolerance to ±60s and handled `NULL` `mfa_last_counter`.
  - Cleaned up Daily Operations popup to a 2×2 grid of 4 actions and added a one-click **St. Joseph's Simple Mode ↔ International Mode** toggle in Settings (defaulting to clean St. Joseph's Simple Mode).
  - Added production PostgreSQL fallbacks across all new columns and `logistics_deliveries` + one-shot migration script (`scripts/migrate_production_postgres.py`).
  - Fixed all 6 stale CI tests (`353/353` API regression tests passing) and ran exhaustive Playwright full-site audits (`qa/test_universal_international_e2e.py`, `qa/test_exhaustive_site_crawl.py`), catching and fixing RTL overflow, mobile offline banner visibility, `intlOn` Households scope bug, and `/intake/{slug}` overflow. Live on `https://harborlightpantry.com`.


## 2026-12-23 — OKF Summary & PRD Persona / Problem Statements / Persona Story Refresh
- **Comprehensive Problem & Current-State Audit:** Synthesized every world, nonprofit-sector, and demographic problem Harborlight was built to solve (directors/treasurers ages 55–80, rotating/senior floor volunteers, offline rural/mountain delivery drivers, vulnerable clients/homebound seniors, donors/food banks, and international multi-pantry coordinators) alongside an honest boundary matrix separating live verified capabilities from remaining governance/certification gates (`docs/st-josephs/decisions-needed.md`, independent security review, live SMTP/SMS provider certification, `partner_certified: false` exports, and on-site staff walkthrough).
- **Updated Canonical Product & OKF Docs:** Refreshed `docs/product/PERSONA_PRD.md`, `docs/product/PERSONA_STORY_PRD.md`, `knowledge/log.md`, and `README.md` to reflect all `2026-12-20` through `2026-12-22` milestones (St. Joseph's Simple Mode, 2-tab elder-friendly mobile UX, auto bag deduction, live camera receipt OCR & Receipts Library, admin-only PII RBAC, driver-scoped offline `My Deliveries`, universal multi-pantry `/p/{slug}` isolation, and 6-pillar international platform with 6 languages/RTL, PWA sync, barcode/QR cards, self-serve invites, and regional grant packs).
- **NotebookLM Sync:** Published the 2026-12-23 OKF summary and refreshed `start` persona/problem-statements/story source to the `Harborlight` NotebookLM notebook.
