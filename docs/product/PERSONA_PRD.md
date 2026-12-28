# Harborlight — Universal & St. Joseph's Food Pantry Persona PRD

**Product:** Harborlight ([https://harborlightpantry.com](https://harborlightpantry.com)) — Privacy-First Community & International Food Pantry Operating System (defaulting to **St. Joseph's Food Pantry Simple Mode** in Big Bear, CA, with one-click **International Multi-Pantry Mode**)  
**Repository:** https://github.com/OKAYMIMOT/harborlight  
**Updated:** 2026-12-27

---

## 1. Product Vision & Scope
Harborlight serves both single local community food pantries (anchored by St. Joseph's Food Pantry in Big Bear Valley, California) and independent nonprofit food pantries worldwide. Every pantry runs in a strictly isolated tenant workspace (`org_id` + PostgreSQL forced Row-Level Security + tenant-scoped S3/disk media) with its own branding, `/p/{slug}` login URL, language, currency, units, and role-tailored UI.

---

## 2. Primary Personas & Demographics

### 1. Pantry Director & Treasurer ("Margaret" / "Elena", ages 55–80, non-technical operations lead)
- **Context:** Runs daily food pantry operations, food safety, volunteer staffing, grocery purchasing, homebound delivery coordination, and board/partner reporting on a tablet or laptop with limited tech time.
- **Core Jobs-to-be-Done:**
  - Open **Home** (a responsive frosted-glass 4-column Bento on desktop / 2-column on tablet & mobile) and tap **Daily Overview** (with an inline amber alert badge) to immediately see truthful, ledger-backed daily priorities (**Needs your attention** without the cluttered "households waiting for food" alert, **Today's Activity** KPI cards including `Logged donations today`, and **Volunteer Schedule**) with zero timezone or counter contradictions.
  - Tap the Bento-matched **Speak to Harborlight** microphone ribbon (clean outline mic icon, real-time voice-reactive waveform, no subtitle clutter) to auto-fill any routine task from a single natural sentence (expenses, stock counts, donations, shifts, check-ins, or navigation) with accent/dialect/Spanglish tolerance, conversational Review & Confirm before any write, and per-user Voice & Comfort accessibility preferences (`Guided` / `Assisted` / `Independent`, text size, language, pause tolerance, reduced motion, opt-in readback) — while keeping manual/touch workflows 100% equally capable and camera strictly for receipt photos (no camera+voice coupling).
  - Enforce food safety so expired, quarantined, recalled, or Use-By/Infant lots can never be allocated.
  - Track weekly 1–4 week rotating household bags with per-week ready counts (`Week 1`..`Week 4`) and automatic shelf inventory deduction, set an editable **low-stock minimum threshold** per item that automatically feeds the **Low Inventory** and **Pantry Needs** lists (without expiration-lot clutter or priority badges), and generate monthly staple restock orders.
  - Capture paper grocery receipts with the native mobile or desktop camera and save the photo directly alongside manually entered expense details (no OCR/scanning friction — confirming shows `Saved · Confirmed` for 2.5s then reveals `View / Download / Saved`), manage a **Monthly Operating Budget** with remaining-balance tracking, and download native server-side **Board Impact PDF** (`board.pdf`) and **Receipts & Expenses PDF** (`report.pdf`) without pop-up blocker failures.
  - Manage team accounts with a clean **2-role model (`Admin` and `Volunteer`)**, create/edit volunteer shifts with accurate shift-duration hours, and sign out safely via a bold crimson red **Sign Out** button at the bottom of Settings.
  - Fix typos or adjust team roles in 1 click without deleting and re-entering records.
- **Pain Points Solved:** Multi-tab clutter, technical error flashes (`CSRF validation failed`, snapping tabs, collapsing drawers), lost paper receipts, spreadsheet drift, and painful record corrections.

### 2. Rotating Floor & Senior Pantry Volunteer ("Sam" / "David", ages 55–80, occasional helper)
- **Context:** Volunteers 1–2 shifts a week on a phone or tablet in the stockroom, intake table, or parking lot during busy distribution hours.
- **Core Jobs-to-be-Done:**
  - Check in **200+ returning or first-time households** during a 2-hour rush from a single unified **Households & Intake** screen using **Speak to Harborlight** (one-tap natural speech with accent/Spanglish/phonetic name matching → instant Review & Confirm → sub-second save), **Instant Smart Search** (typing `"jo"` immediately recommends `Joe Dirt` with highlighted matches & Enter-key selection), **Express 1-Tap Check-In** with a **6-second Toast Undo** that restores stock cleanly, and automatic `#reqSearch` auto-clear & auto-focus for hands-free flow.
  - Build **General Household Bags** from 4 weekly recipes (automatically deducting every ingredient from inventory and tracking per-week counts) and monitor the live **General Household Bags** counter pinned **above all other inventory items** — with a clean 50/50 `+ Add / − Remove` **Adjust Stock** modal (including editable low-stock minimum), zero shelving/expiration-lot clutter, and a server-side `409` guard preventing check-in when 0 bags remain.
  - Assign recurring weekly home delivery stops in 1 tap (via driver chips, batch assign, or deduplicated driver route filter pills) with automatic Monday weekly resets and right-aligned action buttons (`Change Driver` → `Couldn't Deliver` → `Out for Delivery` → `Delivered`).
  - Receive grocer donations (with **Recent Donors** loaded on first click, automatic Inventory addition, and automatic Donor History logging) without camera/barcode/AI scanning friction.
  - Check in/out of shifts cleanly without backend transition blocks or shift overlaps.
- **Pain Points Solved:** Clipboard line bottlenecks, tiny desktop buttons on phones, accidental double-deductions, exposure to sensitive recipient phone numbers/home addresses, and complex multi-field forms.

### 3. Volunteer Delivery Driver ("Hannah" / "Marcus", community driver on rural/mountain routes)
- **Context:** Delivers food boxes to homebound neighbors and seniors across mountain or rural routes with spotty cell service.
- **Core Jobs-to-be-Done:**
  - Open **My Deliveries** on a phone and see **only** personally assigned delivery stops, one-tap Maps directions, clickable `tel:` numbers, and big one-tap status buttons (`Out for delivery`, `Delivered`, `Unsuccessful`, `Returned`).
  - Update delivery statuses even in cell dead zones via the offline-first PWA sync queue.
- **Pain Points Solved:** Paper route sheets, admin dashboard clutter, accidental exposure of other families' addresses/income/eligibility, dead-zone app failures, and miscounting couriers as recipients.

### 4. Vulnerable Clients, Low-Income Families & Homebound Neighbors (Public Applicants & Recipients)
- **Context:** Local families, seniors, and multilingual community members seeking food assistance with dignity and privacy.
- **Core Jobs-to-be-Done:**
  - Submit assistance requests anonymously via `/intake/{org-slug}` without creating an account.
  - Receive consistent weekly staples paired with rotating variety items (preventing bag fatigue), plus optional dietary/cultural support (`halal`, `kosher`, `vegetarian`, `infant_formula`, `gluten_free`).
  - Rely on authorized neighbor pickups (with proxy verification) or homebound deliveries when unable to travel, and use dignity-first zero-PII opaque QR Pantry Cards (`HLQ-…`).
- **Pain Points Solved:** PII exposure in shared spreadsheets, loss of dignity at check-in, weekly bag fatigue, mobility barriers, and language/RTL exclusion.

### 5. Donors, Partner Food Banks & Grantmakers
- **Context:** Local grocers, community donors, regional food banks (e.g., Feeding America), and grant authorities.
- **Core Jobs-to-be-Done:**
  - View printable, zero-PII **Most Needed Items** lists driven by live inventory.
  - Receive reconciled, print-friendly CSV/PDF impact reports and zero-PII regional grant packs (`us_tefap`, `ca_foodbanks`, `uk_trussell`, `intl_ngo`) strictly separating unique households, visits, immutable historical individuals-served snapshots, packages, proxies, and couriers.
- **Pain Points Solved:** Stale wishlists, accidental PII leaks in donor/grant reports, and double-counted recipient metrics.

### 6. International & Multi-Pantry Coordinator ("Amina" / "Carlos", global nonprofit leaders)
- **Context:** Operates an independent pantry outside the US (UK, Canada, Europe, Latin America, Middle East, Asia) or volunteers across multiple pantries.
- **Core Jobs-to-be-Done:**
  - Self-register an isolated pantry in seconds with custom branding, logo, colors, and a dedicated `/p/{slug}` login URL.
  - Operate in local language (`en`, `es`, `fr`, `pt`, `ar` with full RTL, `zh`), local currency (`USD`, `EUR`, `GBP`, `CAD`, `MXN`, `AED`, `INR`), metric/imperial units, and international postal codes, onboarding staff via one-time `/invite/{token}` links.
- **Pain Points Solved:** US-only/English-only/single-tenant software lock-in, manual tenant onboarding, and cross-pantry data leakage.

---

## 3. Comprehensive Problem Statements (World, Sector & Demographics)

1. **Fragmented Operations & Spreadsheet Traps:** Disconnected clipboards and spreadsheets split intake, inventory, donations, shifts, expenses, and reports into conflicting silos.
2. **Vulnerable Recipient Privacy Risk Without an IT Department:** Legacy tools expose beneficiary addresses, phone numbers, income, and eligibility to every volunteer/driver; Harborlight enforces 8-role RBAC, admin-only PII redaction, driver-scoped routes, mandatory production TOTP MFA, SHA-256 hash-chained audit logs, and PostgreSQL forced RLS.
3. **Food Safety & Inventory Drift:** Unstructured notes cannot block expired/quarantined/recalled stock or distinguish Best-By guidance from strict Use-By/Infant blocks; concurrent fulfillment and bag handouts risk double-allocation and shelf drift without atomic row-locking, idempotency, and automatic bag stock deduction.
4. **Elder & Volunteer Cognitive Load + Zero Friction Tolerance:** 55–80-year-old non-technical directors and volunteers cannot work reliably with nested enterprise tabs, tiny mobile controls, CSRF errors, pre-auth render flashes, or background refreshes that snap tabs and collapse drawers.
5. **Receipt, Expense & Reconciled Reporting Burden:** Directors lose paper grocery receipts and spend hours reconciling manual counts for boards, donors, and food banks without camera OCR, a permanent Receipts & Expenses Library, and reconciled zero-PII exports.
6. **Unsafe or Unaccountable AI & Outbound Messaging:** Pantries need triage, OCR, barcode/photo counting, and operational Q&A without leaking beneficiary PII to external AI providers, allowing automated aid denials/eligibility decisions, or sending unapproved/unconsented messages.
7. **The "One-Pantry, US-Only, Always-Online" Trap:** Independent pantries worldwide need strict multi-tenant isolation, self-service registration, localization (6 languages + Arabic RTL, currencies, metric units, global postal codes), and an offline-first installable PWA for church basements and rural delivery routes.

---

## 4. Current State vs. Release Gates (Honest Boundaries — 2026-12-27)

- **Successfully Solved, Stress-Tested at 200-Household Pilot Scale & Live (`https://harborlightpantry.com`, commit `3e62805`, `v=20261227mic1`):**
  - **2026-12-27 Late Evening Voice-First Adaptive Accessibility (VA-00..VA-11), Single Modern Mic UX, KPI/Modal Parity & "CAP IT" Recurring Baseline (`5502465` → `3e62805`, `v=20261227mic1`):**
    - **Voice-First Adaptive Accessibility Engine (`voice_accessibility.py`, `docs/VOICE_ACCESSIBILITY_AUDIT.md`):** Built 13 allowlisted canonical `/api/voice/*` workflows (returning check-in, new household with leading-zero ZIPs, inventory count vs. receive vs. distribute with month/day/year precision & multi-lot splits, multi-item counting sessions with `event_id` deduplication & incremental spoken corrections, donations, bag prep, self-scoped shifts, driver-scoped deliveries, admin expenses, pantry needs, and read-only help/navigation), safe-by-default flags (`external_speech_provider_enabled=False`, `external_llm_enabled=False`, Director kill switch), permanent Section 11 camera+voice exclusion (`400`), prompt-injection defense, live commit-time role re-verification, production PostgreSQL DDL guard with tenant-scoped fallback, and broad accent/dialect/Spanglish/phonetic NLU (`normalize_accent_and_asr`, `_phonetic_key`).
    - **Single Modern Microphone Ribbon & 0ms Instant Mount (`static/voice_accessibility.js`, `static/voice_accessibility.css`):** Replaced cluttered text-box/button chrome with one sleek **Speak to Harborlight** microphone button (collapsed at rest, unmistakable `LIVE` pulsing orb + animated soundwave + live caption while listening, instant Review & Confirm card, sub-second save + auto-collapse), continuous speech capture preserving interim words, and 0ms instant mount via `sessionStorage` hydration + synchronous `MutationObserver`.
    - **Logical Consistency, Demo Parity & "CAP IT" Multi-Device Baseline (`8f52882`, `97621b3`, `3e62805`):** Removed `"households waiting for food"` from **Needs your attention**, eliminated KPI-vs-modal & PST-vs-UTC contradictions (`Donations Recorded Today` displays `"Logged donations today"` + exact matching records from `/api/reports/summary` `details`), mirrored all 200 demo households into `sj_households`, and saved **"CAP IT"** (`tests/test_cap_it_baseline.py`, `tests/test_voice_accents_and_e2e.py`, `tests/test_voice_accessibility_va00_va11.py` **31/31 PASS**; `qa/cap_it_live_audit.py --live` **40/40 PASS** across Desktop, Tablet, and Mobile on `https://harborlightpantry.com`).
  - **2026-12-27 Evening Live Demo, Unified Frosted Glass, Simplified Camera & Ops Polish Releases (`299e71a` → `ba628ed`, `v=20261227y`):**
    - **Isolated Live Nonprofit Demo Replica (`299e71a`, `ca4e2ac`, `81d11d6`, `08fac5e`):** Enabled **Preview live nonprofit demo** on `https://harborlightpantry.com` (`DEMO_PREVIEW_ENABLED=true`) backed by an isolated `st-josephs-demo-pantry` tenant and idempotent zero-duplicate seeder (`st_josephs_demo_seed.py`: 200 unique fictional Big Bear households, 12 volunteers, 5 shifts, 9 inventory items incl. 450 General Household Bags, 4 donors + linked history, 8 contacts, $2,500 budget + 4 expenses, 4 recurring deliveries, 3 holidays, 4 needs); fixed PostgreSQL restricted-role DDL 500s on 1-Tap Check-In (`quick-distribute`), `give-general-bags`, `void-distribution`, and `/expenses/summary`.
    - **Unified Opaque Frosted Glass, Performance, Studio Logo & Zero Native Popups (`299e71a`, `c8bd9cf`, `0b2a282`, `11aaf4f`, `e77631c`, `baacdff`):** Matched Sign-In, Home, Subpages, and Modals to a single 3-tier frosted glass palette with sleek `2px` bottom accent lines, calm `500` Segoe UI typography, studio-grade `1024px`-sourced Harborlight mountain logo + multi-size `favicon.ico`, zero native browser `prompt()`/`confirm()`/`alert()` dialogs (replaced with frosted glass Harborlight modals & in-card Forgot Password), and snappy cached transitions (removed nested `backdrop-filter` GPU lag + post-login prefetch).
    - **Camera Strictly for Receipt Photos (`c130b73`, `08fac5e`, `ba628ed`):** Removed Gemini receipt OCR, inventory Camera Scan / AI food photo recognition, barcode camera scanning, and QR camera scanning so the camera is used **only** to take & save plain receipt photos (native mobile camera + viewport zoom reset + 2.5s `Saved · Confirmed` → `View / Download / Saved` flow).
    - **Inventory, Donor History & Recurring Weekly Deliveries (`fb2bfc9`, `bf14fe7`, `7755327`, `03f0799`):** Removed expiration-lots section & Pantry Needs priority badges, removed duplicate `Prepare General Bags`, added per-week General Bag counts (`Week 1..4`) and editable low-stock minimum threshold (`PATCH /api/inventory/{iid}/threshold`) driving Low Stock & Pantry Needs, synced live donations automatically into Donor History + loaded Recent Donors on first click, and added automatic Monday ISO-week delivery resets + right-aligned delivery buttons.
  - **2026-12-27 Afternoon Pilot Validation, 2-Role Simplification & UX Polish Releases (`f8cff45` → `b2280aa`, `v=20261227g`):**
    - **200-Household Visual Stress Test & 13-Domain Readiness Sign-Off (`f8cff45` → `dfa69f7`):** Built [qa/pantry_day_stress_test.py](qa/pantry_day_stress_test.py) (**39/39 PASS**, 208 households / 676 individuals, 0 JS errors) and [qa/final_200hh_mobile_tablet_check.py](qa/final_200hh_mobile_tablet_check.py) (**100% PASS** on iPhone `402×874` and iPad `820×1180`, 171ms–212ms 208-household render, 53ms–54ms Smart Search, 0px overflow).
    - **Data Integrity & Accountability Hardening (`e284a59`):** Added immutable `distribution_snapshots` so later household size edits never corrupt historical totals; unified 3-way reporting reconciliation (`Core = Ops = US TEFAP Grant Pack = 208/676`); unified lot-to-shelf inventory sync (excluding expired/quarantined lots); added server-side `409` duplicate household (name + same-phone family) & same-day repeat distribution guards; added Monthly Operating Budget (`GET/PUT /api/st-josephs/expenses/budget`); added zero-dependency server-side PDFs (`board.pdf`, `report.pdf`); unhid US TEFAP Grant Pack by default; fixed exact shift-duration volunteer hours and Reports period button binding race.
    - **Rush-Hour Volunteer Ergonomics, 2-Role Simplicity & General Bags Guard (`0d44ca0` → `b2280aa`):** Added **Express 1-Tap Check-In** with clickable 6-second Toast Undo, **Instant Smart Search** type-ahead recommendations (`"jo"` → `Joe Dirt`), auto-clear/auto-focus `#reqSearch`, removed shelving/storage-location clutter, simplified Team Roles to **2 roles (`Admin` & `Volunteer`)** with strict backend RBAC (`qa/volunteer_rbac_ux_test.py` **52/52 PASS**), pinned **General Household Bags** in a top hero card above all other inventory items with a `409` 0-bag stock guard, upgraded Sign In to translucent frosted glass with the Mountain Favicon logo, styled a bold crimson red **Sign Out** button (`#dc2626`) at the bottom of Settings, and aligned modal `×` close buttons cleanly inside the header band (`qa/ui_polish_modal_audit.py` **14/14 PASS · 0 defects**).
  - Full end-to-end pantry operations on AWS ECS Fargate + private PostgreSQL 16 RDS with forced tenant RLS, least-privilege `harborlight_runtime` role, mandatory Admin TOTP MFA, tamper-evident audit chain, idempotent inventory movements, atomic RLS-safe pantry provisioning & branding (`SECURITY DEFINER` SQL functions), traceable soft-archive/deactivate flows (zero raw `DELETE` 500s), and 8 `RETURNING id` PostgreSQL fixes across St. Joseph's and smart workflows.
  - **2026-12-26 → 2026-12-27 UX, Scheduling, Frosted Glass & Clean-Slate Releases (`f7b8a1a` → `eb6fd8a`):**
    - Unified **Households & Intake** hero button and screen (unserved at top, `✓ Checked In Today` + bag counts at bottom, 1-tap `Clear search`), **Settings** full-width above compact **Needs your attention** (with **Today's Numbers & Volunteer Schedule** collapsed by default), **Weekly General Household Bag Builder** with automatic item-by-item inventory + FEFO lot deduction, **1-tap Distribution driver assignment**, and single-entry donation receiving (duplicate `POST /api/inventory` removed).
    - **Simplified Director Shift Scheduling & Auto-Close Modals (`88d55db`):** Full shift creation & editing (`PATCH /api/shifts/{id}` for shift name, date, start/end time, volunteers needed) with 1-tap preset chips, 1-tap volunteer assignment chips, inline card `Check In` / `Check Out`, and automatic modal dismissal on every save/check-in/confirmation with a crisp bottom-right `#toast`.
    - **Frosted Glass & Site-Wide Visual Consistency (`53e06ad` → `eb6fd8a`):** Smooth translucent frosted glass panes across the Home dashboard, all subpages, and the single-panel Sign In screen over the blurred rotating mountain backdrop; verified **0 geometry/spacing/overlap/clipping/alignment defects** across 52 Desktop + iPhone 17 Pro screens & modals (`qa/ui_geometry_audit.py`).
    - **Clean Production Slate (`2b41fd4`):** All fictional/pilot operational data wiped cleanly from live production RDS (`129` rows deleted via `harborlight-db-init:5` task `3bfda70cd4844c14aa4faa08e8225eb0`, `0` skipped) and local SQLite (`800` rows deleted), preserving all real user accounts, organizations, MFA, roles, and audit logs.
  - **Verified Live Operator Gate:** In-VPC encrypted S3 backup (`cdfe281e9df2404690f9b9ea89ad70bd`), isolated S3 restore drill (`c646c7ccfd024f80b6fde905ab1b48a1`, `129` relations, `58` RLS relations), in-VPC least-privilege migration (`03db659696864cd99cdd7c4f6904312f`), **46/46 live production workflow checks PASSED**, and **`0` CloudWatch HTTP 500 errors**.
  - **Verified CI/CD & Multi-Role iPhone 17 Pro (`674763f` → `eb6fd8a`):** `Harborlight CI` & `CD - Build & Push to ECR` **PASSED**; `qa/iphone17pro_deep_dive_e2e.py` (**20/20 screens across Admin, Intake Volunteer & Delivery Driver on WebKit + `axe-core`**: `0` errors, `0` overflow, `0` `<44px` targets, `0` WCAG AA violations) **PASSED**; `qa/run_mobile_audit.py` portrait & landscape (`13/13` each) **PASSED**; `pytest qa/` (**355+ passed**) **PASSED**.
- **Remaining Non-Technical / Organizational Sign-Offs Before Real Beneficiary PII:**
  - **Pantry Policy Confirmation (`docs/st-josephs/decisions-needed.md`):** Confirm eligibility rules/thresholds, service-area rules, document/photo retention schedule, and Feeding America / partner report certification (`partner_certified: false` until validated).
  - **Nonprofit Privacy & Risk Sign-Off (`docs/PRIVACY_DATA_MAP.md`, `docs/THREAT_MODEL.md`):** Leadership acceptance before entering real beneficiary PII, plus off-host `audit_log` replication and independent security review if required.
  - **10-Minute In-Person Walkthrough & Fictional-Data Voice Pilot on Real Phones:** Real iPhone/Android walkthrough with pantry director/volunteers using fictional data first (measuring real-device audio/microphone accuracy across accents/noisy rooms, verifying privacy sign-off for browser/external speech providers before any real beneficiary PII voice capture, and confirming live SMTP password-reset email if enabled).

---

## December 26, 2026 — Approved mobile workspace refinement

The approved mobile/tablet design and bug-fix requirements are recorded as a separate source: [Mobile UI/UX review and implementation handoff](UI_REVIEW_SESSION_2026-12-26.md).

The colorful Bento home and scenic glass panels remain the product identity. Every operational subpage uses consistent light headers, a plain < Home link, clear task controls and readable record lists. Use restrained system typography, sharp small-radius controls, generous touch targets and no avoidable horizontal scroll. Keep Settings above the full-width attention panel, and put sign out only in Settings (account-only for non-admin users).

Intake uses a labeled search and actual served/bag counts, not a waiting queue KPI; household CSV import is admin-only in Settings. Inventory search combines with low-stock filtering. Expandable sections use one aligned chevron, dialogs have working close controls, and pending request counts must match active records after fulfillment, cancellation or deletion. Preserve all pre-existing tenant and role limitations.

Treat the linked handoff as the acceptance criteria and next-agent test checklist for this UI increment. Do not treat a standalone mock review or a successful commit as evidence of a verified deployment.
