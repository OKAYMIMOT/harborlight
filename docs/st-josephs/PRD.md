# Product Requirements Document (PRD)
## Harborlight — St. Joseph's Food Pantry Daily Operating System

**Target Organization:** St. Joseph's Food Pantry (Big Bear, California)  
**Repository:** `https://github.com/OKAYMIMOT/harborlight`  
**Status:** Implemented (PR-00 through PR-23) · Awaiting St. Joseph's Policy Sign-Off  
**Last Updated:** 2026-12-18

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

## 4. Release Gate & Open Organizational Decisions
Before entering real beneficiary or donor personal information:
1. Confirm St. Joseph's approved paper eligibility form, service-area rules, food-safety best-by policy, and partner report templates (see `docs/st-josephs/decisions-needed.md`).
2. Complete St. Joseph's leadership pilot sign-off.
