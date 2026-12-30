# Product Requirements Document (PRD)
## Harborlight — St. Joseph's Food Pantry Daily Operating System

**Target Organization:** St. Joseph's Food Pantry (Big Bear, California)  
**Repository:** `https://github.com/OKAYMIMOT/harborlight`  
**Live Production URL:** `https://harborlightpantry.com` (`build.commit_sha: e983a25`, `v=20261229safari7`, `pilot_mode: true`)  
**Status:** Engineering & Ops Complete (PR-00..PR-23, Codex Acceptance Fixes, Voice Continuity, 4-Phase Modularization PR #101–#104, Live RDS Migration, Live S3 Backup & Restore Drill, Mentor Hardening, 1,000-HH Pilot Showcase, Power-Outage Sync/Restore, Six-Pillar Hardening, Natural Voice AI + iOS Mic & Predictive ZIP, Instant Load, HMAC Invite Links, and iOS 26 Safari Full-Bleed Scenic Backgrounds Behind Top Status Bar & Bottom Liquid Glass Toolbar) · Awaiting St. Joseph's Director, Partner & Legal Sign-Off  
**Last Updated:** 2026-12-30

---

## 1. Product Goal & Principles
Harborlight is the simple, reliable daily operating system for St. Joseph's Food Pantry. It reduces paperwork, prevents mistakes, maintains accurate records, and simplifies reporting across phones, tablets, and laptops.

- **Simple Daily Interface:** 5-section navigation (`Home`, `Households & Visits`, `Food & Donations`, `People & Deliveries`, `Reports & Admin`) with 44px touch targets for phones and tablets.
- **One Source of Truth:** Canonical tables for households, visits, inventory lots, donations, purchases, deliveries, and reports.
- **Human-Controlled AI:** AI assists with identifying and counting items from photos and drafting records, but never auto-commits inventory, approves expenses, or decides eligibility.
- **Accurate Counting:** Strictly separates unique households, visits, individuals served (immutable historical snapshots), packages distributed, authorized representatives, and volunteer couriers.
- **Privacy & Security:** Backend-enforced 8-role RBAC; sensitive income, eligibility, and delivery addresses are restricted by role.

---

## 2. User Roles (PR-01)
1. **Director / Administrator** — Full operational, financial, reporting, and role management access.
2. **Intake Staff** — Household intake, repeat search, eligibility review, neighbor pickup, and visit recording.
3. **Inventory & Receiving Staff** — Donated/purchased food receiving, expiration/food-safety controls, bag batches, needs list, and camera item catalog.
4. **Distribution Volunteer** — Household lookup, visit recording, neighbor pickup, and bag preparation (no income/financial access).
5. **Delivery Volunteer** — Views only assigned deliveries and updates delivery status (no visibility into other households' addresses).
6. **Volunteer Coordinator** — Delivery assignments, volunteer coordination, and holiday event staffing.
7. **Finance & Reporting Staff** — Expense tracking, receipts, budget summaries, and partner reporting exports.
8. **Partner / Auditor (Read-Only)** — Reconciled aggregate reports only.

---

## 3. Core Functional Requirements

| Module | Key Requirements | Implementation |
|---|---|---|
| **Households & Visits (PR-02–04)** | County & ZIP validation, repeat household search, non-destructive duplicate warnings, immutable `individuals_served` snapshot per visit. | `st_josephs_ops.py` (`/api/st-josephs/households`, `/visits`) |
| **Eligibility (PR-05)** | Configurable digital review workflow (`awaiting_review`, `approved`, `not_approved`, `additional_info_required`, `renewal_required`), restricted from volunteers, zero hardcoded income thresholds. | `st_josephs_ops.py` (`/api/st-josephs/eligibility`) |
| **Neighbor Pickup (PR-06)** | Link authorized representative to recipient household visit; block expired authorizations; never count representative as recipient; printable proxy form. | `st_josephs_ops.py` (`/neighbor-authorizations`, `/neighbor-pickups`), `st_josephs_ui.js` |
| **Volunteer Deliveries (PR-07)** | Status lifecycle (`waiting_for_assignment` → `assigned` → `out_for_delivery` → `delivered` / `unsuccessful` / `returned`); assigned-only visibility; courier never counted as recipient. | `st_josephs_ops.py` (`/deliveries`) |
| **Inventory & Food Safety (PR-08–10)** | Unified donated & purchased food ledger with idempotency, structured `best_by_date` / `sell_by_date` / `use_by_date`, and strict HTTP `409` backend block on expired, quarantined, and recalled stock. | `st_josephs_ops.py` (`/inventory/receive`, `/inventory/lots`, `/inventory/allocate`) |
| **General Bags & Needs List (PR-11–12)** | Reusable package templates & batches (no per-bag itemization required); director-managed Needs List excluding prohibited stock with printable zero-PII donor view. | `st_josephs_ops.py` (`/package-batches`, `/needs`), `st_josephs_ui.js` |
| **Holiday Distributions (PR-13)** | Reusable Easter, Thanksgiving, and Christmas event templates with configurable dates, planned/prepared/distributed tracking, and idempotent closeout. | `st_josephs_ops.py` (`/holidays`) |
| **Reporting, Expenses & Contacts (PR-14–17)** | Reconciled household/individual/inventory reports; multi-partner reporting exports (marked `partner_certified: false` until validated); expense tracking; separate organization contact directory. | `st_josephs_ops.py` (`/reports/*`, `/expenses`, `/contacts`) |
| **Camera Item Counter & Catalog (PR-18–20)** | Rear-camera capture on phones/tablets (`capture="environment"`) + Gemini Vision to identify single items, count quantities, group identical items, and build a cumulative catalog (`sj_camera_catalog`) after human confirmation. | `st_josephs_ops.py` (`/ai/food-photo-upload`, `/ai/catalog/confirm`, `/ai/catalog`), `st_josephs_ui.js` |
| **Director Home & Responsive UI (PR-21–22)** | Real-time operational priorities (today's visits, pending inspections, expiring soon, unassigned deliveries) with 44px touch targets for phones, tablets, and laptops. | `st_josephs_ops.py` (`/home`), `static/st_josephs_ui.js`, `static/styles.css` |

---

## 4. Architecture & Modularization (Completed 2026-12-28)
- **Phase 1 (PR #101):** `server/audit.py`, `server/crypto.py`, `server/build_info.py`, `server/models.py` behind backward-compatible `main.py` facade.
- **Phase 2 (PR #102):** `st_josephs/rbac.py`, `st_josephs/schemas.py`, `st_josephs/idempotency.py` behind `st_josephs_ops.py` facade.
- **Phase 3 (PR #103):** `voice_pkg/schemas.py` & `smart_workflows_pkg/schemas.py` behind `voice_accessibility.py` and `smart_workflows.py` facades.
- **Phase 4 (PR #104):** `static/js/core_utils.js` extracted from `static/app.js`, cache-busters bumped to `v=20261228phase4` in `static/index.html` and `static/sw.js`.
- **Voice Continuity & Accessibility:** Continuous listening preserved across speculative navigation (`#home` → `#households`), dynamic `barEl` binding, `5.2s` intake EOU patience, `tryStart(3)` subpage mic restart, and Chromium Playwright verification across 5 viewports.
- **Mobile Keyboard, Canonical Modal Close & Overscroll Hardening (Completed 2026-12-29, `0693ab6`):** Canonical immutable `40×40px` square modal `×` close button across every view/viewport, `visualViewport` mobile keyboard-aware modal positioning (`hl-kb-open` + `interactive-widget=resizes-content`), `.hl-scenic-bg` overscroll/bleed protection (`100lvh + 300px`, `#1a2c24` fallback), and mobile UI polish across Households, Distribution, Reports, Inventory, and Settings (`v=20261229polish1`, `674/674` pytest passing, live on `https://harborlightpantry.com`).
- **Six-Pillar End-to-End Hardening & Independent Verification (Completed 2026-12-29, `345df31`):**
  - Unified `/api/st-josephs/home`, Voice Q&A, `/api/report`, `/api/impact/grant-summary`, and `/api/reports/summary` onto canonical `service_report_totals()` with zero double-counting and exact cross-endpoint parity; restored bags on delivery void and wired "Couldn't Deliver" to `/deliveries/{id}/exception` (`return_bags_to_stock: true`).
  - Closed server-side food-safety bypass on `quick-distribute`, cross-checked `food_safety_lots` recalls in `consume_safe_lots_fefo()`, recorded accepted lots on `create_package_batch`, and kept recalled/rejected lots visible and labeled in Inventory.
  - Hardened RBAC & PII redaction across `/api/requests/*`, `/api/st-josephs/households/{id}/history`, `/api/search`, `/api/attention-queue`, `/api/assistant/nl-draft|confirm`, `/api/reports/summary`, and `/api/assist/undo/*`.
  - Expanded offline queuing to proxy pickups/visits/St. Joseph's modals, persisted scoped offline read cache in `localStorage` across tab closes in dead zones, upgraded Neighbor Pickup to a household dropdown selector, raised delivery/action touch targets to `44px+`, wired Receipt OCR auto-fill (`store_tenant_media`), excluded voided expenses from Expense PDF, and added Feeding America / TEFAP pounds, meal equivalents, county/ZIP breakdowns, and `GET /api/reports/grant-pack.csv`.
  - Verified with fresh independent 6-pillar E2E suite (`qa/test_six_pillars_e2e_verification.py`, `6/6 passed`, zero SQL shortcuts, 4 real authenticated roles), `Harborlight CI` (`52596226624`), `CD - Build & Push to ECR` (`52596839778`), and live production `https://harborlightpantry.com` (`345df31`, `v=20261229sixpillars1`).
- **Instant Load, Natural Voice AI (33 Workflows), HMAC Invites & Universal iOS/Tablet Safari Full-Bleed (Completed 2026-12-29 Evening, `0ce6467`, `v=20261229safari6`):**
  - Synchronous `0ms` Home Bento + Harborlight Assistant paint with stale-while-revalidate refresh cache hydration (`offline_sync.js`), hover-prefetching, Reports initial preload, and 7-second auto-removal for cancelled volunteer shifts (`qa/test_volunteer_shifts_e2e.py`).
  - Expanded Voice AI to 33 workflows (adding `delete_inventory_item` + voice edit + full-redo `"restart"`/`"go back"`), 5s initial wait + 2.5s no-command-keyword auto-stop, full 58-county CA + US ZIP/county lookup + predictive 4→5-digit ZIP recovery, natural phrasing across intake/check-in/donations/deliveries/expenses, batch delivery driver assignment (`specific` / `all` / `remaining`), persistent `"What I heard"`, stricter selective hearing (`autoGainControl: false`), and iOS WebKit mic-conflict fix (`continuous = false`, no competing `getUserMedia` on iOS).
  - Fixed production PostgreSQL `500` on `POST /api/admin/invites` using 72-hour HMAC-SHA256 signed invite tokens (`hlv1....`) with graceful DB fallback and a clean read-only copyable invite URL box; fixed `Launch Live Pilot` visibility on sign-out via authenticated `/api/auth/me`.
  - Delivered universal mobile/tablet Safari polish: removed modal `autofocus` bottom-scroll bug, enabled native pull-to-refresh, vertically centered frosted-glass Sign-In, styled list-row primary buttons (`1-Tap Check In`, `+ Assign Volunteer`) in crisp emerald-green outlined tactile style matching `Edit` & `Details`, pre-blurred all 5 scenic backgrounds (`-soft.webp`, 12–16 KB) applied identically to `<html>` & `.hl-scenic-layer` with `filter: none`, removed root `overflow-x` clip, and synced dynamic per-scene sky `theme-color` + `html` `background-color` (`#3c94e4`).
- **iOS 26 Safari Liquid Glass Full-Bleed Hardening (Completed 2026-12-30, `e983a25`, `v=20261229safari7`):**
  - Extended `.hl-scenic-bg` past all four viewport edges (`top: -160px; bottom: -260px; min-height: calc(100lvh + 420px); overflow: visible; transform: none;`) removing the `100lvh` and `translateZ(0)` clip that previously cut off across the floating bottom Safari toolbar, made `.auth-backdrop` transparent, extended the mobile WebView canvas (`min-height: calc(100lvh + 100px)`) while keeping Sign-in centered in `100dvh`, removed the stale `#222226` `theme-color` override in `static/app.js` & `static/manifest.json`, and synced both `<html>` and `<body>` synchronously on first paint with `<meta name="theme-color">` node replacement on dynamic scene switches (`qa/test_mobile_modal_polish.py::test_ios_safari_full_bleed_scenic_background_no_bars`, Playwright WebKit `393×852` & `1366×900`, CD run `52679114063`, verified live on `https://harborlightpantry.com`).
- **Live Production Verification & DR:**
  - Encrypted S3 backup verified inside VPC (`harborlight-verified-backup:2`, `s3://harborlight-prod-backups-528965473467/harborlight/database/harborlight-20261228T210609780496Z-f28f2ad1.enc`).
  - Controlled operational RDS schema migration & least-privilege runtime grants verified (`harborlight-db-init:5`, `exitCode: 0`).
  - Live ECS `harborlight-prod` rolled out (`COMPLETED`, 1/1 healthy) serving `build.commit_sha: 0345e53` and `v=20261228phase4`.
  - Isolated S3 encrypted restore drill passed end-to-end on PostgreSQL 17 (`GitHub Actions run 52388638649`).

---

## 5. Release Gate & Open Organizational Decisions
Before switching off `PILOT MODE — Fictional Data Only` and entering real beneficiary or donor personal information:
1. Confirm St. Joseph's approved paper eligibility form, service-area rules, food-safety best-by policy, browser speech consent policy, and partner report templates (see `docs/st-josephs/decisions-needed.md`) and provision a second active Administrator with MFA.
2. Complete physical-device 10-minute fictional-data walkthrough with 55–80+ volunteers (`docs/st-josephs/ELDER_CONTINUITY_AND_FIELD_VALIDATION.md`).
3. Configure live production SMTP/SMS credentials and off-host `audit_log` replication target on ECS if required for launch.
4. Complete Feeding America / receiving food bank partner template certification (`partner_certified: false` until approved) and independent third-party security review.
