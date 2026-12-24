# Harborlight — Universal & St. Joseph's Food Pantry Persona PRD

**Product:** Harborlight ([https://harborlightpantry.com](https://harborlightpantry.com)) — Privacy-First Community & International Food Pantry Operating System (defaulting to **St. Joseph's Food Pantry Simple Mode** in Big Bear, CA, with one-click **International Multi-Pantry Mode**)  
**Repository:** https://github.com/OKAYMIMOT/harborlight  
**Updated:** 2026-12-24

---

## 1. Product Vision & Scope
Harborlight serves both single local community food pantries (anchored by St. Joseph's Food Pantry in Big Bear Valley, California) and independent nonprofit food pantries worldwide. Every pantry runs in a strictly isolated tenant workspace (`org_id` + PostgreSQL forced Row-Level Security + tenant-scoped S3/disk media) with its own branding, `/p/{slug}` login URL, language, currency, units, and role-tailored UI.

---

## 2. Primary Personas & Demographics

### 1. Pantry Director & Treasurer ("Margaret" / "Elena", ages 55–80, non-technical operations lead)
- **Context:** Runs daily food pantry operations, food safety, volunteer staffing, grocery purchasing, homebound delivery coordination, and board/partner reporting on a tablet or laptop with limited tech time.
- **Core Jobs-to-be-Done:**
  - Open **Home** and immediately see truthful, ledger-backed daily priorities (expiring/quarantined lots, low stock, pending requests, unassigned deliveries, pending receipts) without enterprise clutter.
  - Enforce food safety so expired, quarantined, recalled, or Use-By/Infant lots can never be allocated.
  - Track weekly 1–4 week rotating household bags with automatic shelf inventory deduction and generate monthly staple restock orders.
  - Capture grocery store receipts with the live device camera, auto-fill details via Gemini Vision OCR, and export a permanent CSV/PDF **Receipts & Expenses Library** plus reconciled partner/grant reports.
  - Fix typos or adjust team roles in 1 click without deleting and re-entering records.
- **Pain Points Solved:** Multi-tab clutter, technical error flashes (`CSRF validation failed`, snapping tabs, collapsing drawers), lost paper receipts, spreadsheet drift, and painful record corrections.

### 2. Rotating Floor & Senior Pantry Volunteer ("Sam" / "David", ages 55–80, occasional helper)
- **Context:** Volunteers 1–2 shifts a week on a phone or tablet in the stockroom, intake table, or parking lot during busy distribution hours.
- **Core Jobs-to-be-Done:**
  - Check in 30–40 returning neighbors rapidly without re-asking household details or creating duplicate records.
  - Hand out General Household Bags (1–4 bags) in 1–2 guided steps with a 10-second Undo safety net and automatic shelf deduction.
  - Receive grocer donations (via quick forms, live barcode/camera scanning, or remembered codes) and update stock in 2 taps.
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

## 4. Current State vs. Release Gates (Honest Boundaries — 2026-12-24)

- **Successfully Solved & Live (`https://harborlightpantry.com`, commit `efad3f8`):** Full end-to-end pantry operations, 1–4 week rotating bags with auto shelf deduction, backend food-safety blocks, 8-role RBAC + admin-only PII + driver-scoped `My Deliveries`, live camera food/barcode scanning + Gemini Vision receipt OCR & Receipts Library, Director Intelligence & grounded local AI assistant (`AI_MODE=local`), silent CSRF auto-refresh + atomic 0ms view swaps, universal multi-pantry isolation with `/p/{slug}` branding, 6-language/RTL localization, offline-first PWA sync, zero-PII QR cards & regional grant packs, **100% green native Apple Xcode Simulator verification on both `iPhone 17 Pro` & `iPhone 17 Pro Max` (iOS 26.5 Mobile Safari + Appium XCUITest, run `51667892984`)**, and **Playwright + `axe-core` multi-device verification** (`0` `<44px` touch targets, `0` horizontal overflows, `0` page/5xx errors, compact `Households` tile paired beside `Settings` below, `353/353` CI API regression tests passing).
- **Still Partial / Pending Strategy Decision (Process & Technology Safeguards Form v1.1 Alignment) & Governance Sign-Off:**
  - **Pilot Strategy Decisions Pending:** Visible Pilot Build/Config stamp & org-locked Simple Mode; uniform `idempotency_key` deduplication on `give-bags`/expenses/deliveries + traceable correction/void UI + unified closeout screen; aligning 6–8 role dropdown vs. 2-tier Admin/Volunteer + add-on Delivery privilege toggle; explicit Admin approval for expense changes & external AI vendor approval indicator; visible *"Pilot Mode — Fictional Data Only"* banner.
  - **Android Native Emulator & Physical Samsung:** Android 15 emulator + Chrome + Appium verified booting; soft-keyboard login tap & Samsung Remote Test Lab physical-device verification pending.
  - **Organizational Governance:** Formal St. Joseph's / nonprofit leadership sign-off, legal/privacy review, and confirmation of open policy items in `docs/st-josephs/decisions-needed.md` before using Harborlight as a sole system of record for real beneficiary PII.
  - Independent third-party penetration test, off-host immutable audit replication/alerting, live SMTP/SMS certification, external LLM vendor approval (`AI_MODE=local` remains default), external partner report validation (`partner_certified: false`), and live on-site usability walkthrough with St. Joseph's staff.
