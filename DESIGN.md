# Harborlight Design System (`DESIGN.md`)

## 1. Visual Identity & Color Tokens
- **Primary / Harbor Navy:** `#0F2942` (navigation chrome, primary headings, high-contrast actions)
- **Accent / Beacon Amber:** `#D97706` (urgent assistance badges, low-stock alerts, human-approval callouts)
- **Success / Safe Harbor Green:** `#15803D` (fulfilled requests, active partner links, delivered manifests)
- **Surface / Warm Paper:** `#F8FAFC` background, `#FFFFFF` elevated cards, `#E2E8F0` hairline borders
- **Typography:** System sans-serif stack (`Inter`, `-apple-system`, `Segoe UI`, `sans-serif`), tabular numerals for inventory counts and valuation figures.

## 2. Layout & Navigation
- **Top Workspace Bar:** Active organization indicator, role-aware navigation tabs, Pilot & Impact toolbar, and authenticated user menu.
- **Responsive Grid:** 12-column desktop operational dashboard collapsing cleanly to single-column cards on tablet/mobile.
- **Safety & Governance Pattern:** Every AI/automated recommendation (such as Resource Matching) displays an explicit human-approval banner and requires deliberate staff confirmation before state mutation.

## 3. Phase 5 — Resource Distribution & Nonprofit Network Patterns
- **Universal Resource Engine (`/api/network/resources`):** Dual-mode badges distinguishing quantity-based `lot` rows from individually serialized `asset` records, with condition pills (`New`, `Good`, `Fair`, `Needs Repair`) and expiration warnings.
- **Resource Matching (`/api/network/match/{request_id}`):** Ranked recommendation cards displaying match score, plain-language explanation, and an explicit **Approve Allocation** action.
- **Partner Organization Network (`/api/network/partners`, `/api/network/transfers`):** Permission toggles (`share_inventory_offers`, `share_requests`), relationship status badges (`Pending`, `Active`, `Suspended`), and transfer lifecycle stepper (`Proposed` → `Approved` → `In Transit` → `Received`).
- **Logistics & Delivery (`/api/network/logistics`):** Pickup/delivery manifest drawer with proof-of-delivery capture, failure reason logging, and rescheduling controls.
- **Donation & Impact Reporting (`/api/network/impact-report`):** Three-column valuation reconciliation card explicitly separating **Estimated Market Value**, **Recorded Contribution Value**, and **Actual Financial Transactions**.

## 4. Phase 6 — Intelligence Engine, Command Center & Accessibility Patterns
- **Operational Command Center (`/command-center`, `/api/command-center/summary`):** Role-aware workspace (`admin`, `staff`, `volunteer`, `partner`) surfacing KPIs, urgent assistance queues, low-stock alerts, and pending AI approvals in a responsive auto-fit grid.
- **AI Intelligence Engine (`/api/intelligence/*`):** Provider-independent interface with deterministic fallback (`deterministic-rules-v1`), provenance metadata, and a mandatory **Human-in-the-Loop Governance** banner (`#FEF3C7` surface, `#D97706` border). Autonomous state mutation is blocked server-side (`403`) and in staff Q&A responses.
- **Accessibility (WCAG 2.1 AA Baseline):** Skip-to-content link, semantic landmarks (`banner`, `navigation`, `main`), visible `3px` Beacon Amber (`#D97706`) focus rings on interactive controls, explicit form `<label>` associations, and `aria-live="polite"` status regions for async updates.

## 5. PR 1.3 — 3.3 Food Inventory & FEFO Picking Patterns
- **Food Inventory View (`/food-inventory`, `/api/food-inventory/*`):** Tabular-numeral stock balance table displaying **On Hand**, **Reserved**, and **Available** quantities alongside low-stock status pills (`#FEF3C7` Beacon Amber badge for low stock, `#DCFCE7` Safe Harbor Green badge for healthy stock).
- **FEFO Advisory Banner:** Prominent `#FEF3C7` / `#D97706` notice clarifying that First-Expiring-First-Out (FEFO) ordering is a picking recommendation only and does not establish food safety without staff inspection.
- **Export & Reconciliation:** Direct CSV/JSON export links and ledger reconciliation endpoint (`/api/food-inventory/reconcile`) for authorized staff.

## 6. PR 1.19 (PR B4) — Expiry, Food Safety & Recall Controls
- **Food Safety & Recall Dashboard (`/food-safety`, `/api/food-safety/*`):** Accessible staff workspace (WCAG 2.1 AA landmarks, skip-to-content link, `aria-live="polite"` status) summarizing **Expired Lots**, **Near-Expiry Alerts**, **Active Recalls**, and **Unknown Metadata** counts in tabular-numeral KPI cards.
- **Lot Status & Safety Pills:** Clear semantic status badges (`available` in `#DCFCE7` Safe Harbor Green, `quarantined` in `#FEF3C7` Beacon Amber, `recalled` / `expired` / `disposed` in `#FEE2E2` Alert Red) with explicit `Unknown` labels when lot numbers or expiry dates were not recorded at intake (never fabricated).
- **Recall & Expiry Controls:** Supports dry-run recall simulation (`/api/food-safety/recalls/simulate`), active recall resolution (`/api/food-safety/recalls/{id}/resolve`), and auditable expired-lot sweeps (`/api/food-safety/lots/sweep-expired`).

## 7. PR 1.18 (PR B3) — Inventory Ledger & Stock Integrity Views
- **Ledger Reconciliation Card (`/food-inventory`, `/api/food-inventory/reconcile`):** Live `aria-live="polite"` integrity status card displaying **Reconciled** (`#DCFCE7` Safe Harbor Green) or **Discrepancy Detected** (`#FEF3C7` Beacon Amber) badge alongside checked item counts, total ledger entries, and aggregate On-Hand / Reserved / Available balances.
- **Transaction History Table (`/food-inventory`, `/api/food-inventory/ledger`):** Filterable tabular-numeral audit table surfacing recent `RECEIVE`, `ADJUST`, `RESERVE`, `RELEASE`, `DISTRIBUTE`, `WRITE_OFF`, `SUBSTITUTE`, and `CORRECTION` ledger entries with signed deltas, reason codes, actor attribution, and UTC timestamps.

## 8. PR 1.23 (PR B8) — Volunteer Scheduling & Operations
- **Volunteer Operations Workspace (`/volunteers`, `/api/volunteers/*`):** Accessible staff dashboard (WCAG 2.1 AA landmarks, skip-to-content link, `aria-live="polite"` KPI grid) displaying **Active Volunteers**, **Daily Shifts**, **Understaffed Shifts**, and **Total Hours Logged** in tabular numerals.
- **Daily Roster & Staffing Pills:** Tabular shift roster with `assigned / capacity (min)` staffing ratios and semantic status pills (`Staffed` in `#DCFCE7` Safe Harbor Green, `Understaffed` in `#FEF3C7` Beacon Amber) plus a dedicated understaffed-shift alert list.
- **Role-Based PII Banner & Hours Summary:** Header badge indicates whether volunteer PII is visible (`Authorized PII View`) or redacted (`PII Redacted (Limited Role)`), paired with a tabular volunteer hours summary (completed, cancelled, no-show, and logged hours).

## 9. PR 1.22 (PR B7) — Food Package Allocation & Fulfillment
- **Distribution & Fulfillment Console (`/distribution`, `/api/distribution/*`):** Clean staff workspace for generating transparent, rule-based food package suggestions (`/api/distribution/suggest-package`) and inspecting appointment reconciliation (`/api/distribution/appointments/{id}/reconciliation`).
- **Transparent Suggestion Table:** Displays each suggested item, suggested quantity, live available stock, and the exact configurable rule formula applied (`base_qty + per_person_qty * household_size`, need-tag match, and stock cap).
- **Requested vs. Distributed Reconciliation Table:** Tabular breakdown showing **Requested**, **Reserved**, **Substituted For**, **Distributed**, and **Unmet** quantities alongside a **Reconciled** status badge confirming before/after inventory balances match the ledger.

## 10. PR 1.24 (PR B9) — Community Partner Referrals
- **Community Partner Referrals Workspace (`/referrals`, `/api/referrals-network/*`):** Accessible staff dashboard (WCAG 2.1 AA landmarks, skip-to-content link, `aria-live="polite"` status region) displaying **Active Partners**, **Stale Directory Reminders**, **Referrals Sent**, **Confirmed Services**, **Unconfirmed Sent**, and **Overdue Follow-Ups** in tabular-numeral KPI cards.
- **Sent vs. Confirmed Reporting Integrity Banner:** Prominent `#FEF3C7` / `#D97706` advisory banner clarifying that a referral being *sent* is strictly distinguished from a *confirmed service received* and that unconfirmed referrals are never counted as completed services.
- **Stale-Directory Reminders & Partner Directory:** Highlights never-verified or overdue partner records with one-click verification (`/api/referrals-network/partners/{id}/verify`) alongside full partner metadata (service categories, service area, contact details, hours, eligibility notes, last-verified date).
- **Referral Lifecycle & Auditable Outcomes:** Displays consent status (`Granted`, `Pending`, `Not Required`), referral status pills, sent-vs-confirmed indicators, follow-up dates, and outcomes recorded via `/api/referrals-network/referrals/{id}/outcome` with immutable audit history.

## 11. PR 1.27 (PR C3) — Daily Operations Brief & Exception Queue
- **Daily Operations Brief Workspace (`/operations-brief`, `/api/operations-brief/daily`):** Accessible staff dashboard (WCAG 2.1 AA landmarks, skip-to-content link, `aria-live="polite"` status banner) surfacing deterministic KPIs across **Today's Appointments & Distributions**, **Unresolved Urgent Requests**, **Low Stock Alerts**, **Near-Expiry & Held Stock**, **Volunteer Shift Gaps**, **Overdue Follow-Ups**, and **Failed Communications**.
- **Deterministic-First & Grounded AI Summary:** Prominent `#FEF3C7` / `#D97706` banner guarantees the brief is always available without AI. Optional AI summary panel (`#EFF6FF` / `#0F2942`) is strictly grounded in deterministic counts and preserves every authorized source link.
- **Exception Queue Table (`/api/operations-brief/exceptions`):** Tabular queue displaying **Severity** (`critical`/`high` in `#FEE2E2`, `medium` in `#FEF3C7`, `low` in `#DCFCE7`), **Status**, **Owner**, **Age**, **Next Action**, and direct **Source** links, backed by auditable assignment, resolution, and reopen endpoints.

## 11. PR 1.26 (PR C2) — Director Dashboard & Operational Reports
- **Director Dashboard Workspace (`/director-dashboard`, `/api/director-reporting/*`):** Accessible leadership reporting view (WCAG 2.1 AA landmarks, skip-to-content link, `aria-live="polite"` period status) with date-range (`start_date`, `end_date`) and timezone (`tz`) filter controls.
- **Entity Separation Summary:** Dedicated tabular-numeral KPI strip explicitly distinguishing **Requests**, **Households Requesting**, **Households Served**, **People Served**, **Visits**, and **Distributions** so leadership never conflates entity counts.
- **Operational Pillars & Documented Metrics:** Summarizes open requests and aging, partial fulfillment and unmet demand, inventory risk (low stock, expired/near-expiry, quarantined), donations, volunteer shift coverage (`coverage_rate_pct`) and hours, and confirmed vs. sent referrals, paired with a live table of documented metric formulas and denominators (`/api/director-reporting/metric-definitions`) and source-record reconciliation (`/api/director-reporting/reconcile`).
- **Role-Gated, PII-Minimized Exports:** Direct CSV (`/api/director-reporting/export.csv`) and JSON (`/api/director-reporting/export.json`) download actions restricted to authorized leadership roles (`Admin` / `Director`) with aggregate-only, zero-PII payloads.


## 11. PR 1.28 (PR D1) — UI/UX & Accessibility Completion
- **Task-Based Navigation (`/`, `/api/ui/navigation`):** Reorganized sidebar navigation into **Core Operations** (`Overview`, `Intake & requests`, `Inventory`, `Donations`, `Distribution`, `Volunteers`, `Referrals`, `People & shifts`, `Communications`) and **Reports & Admin** (`Reports`, `Command center`, `Food safety`, `External providers`, `Administration`, `Accessibility`) with `aria-current="page"` tracking and zero dead links.
- **Standardized UI States (`.ui-state`):** Explicit high-contrast patterns for `empty`, `loading`, `success`, `validation`, `permission_denied`, and `failure` states paired with `aria-live` status regions; forms preserve user input after recoverable errors.
- **Keyboard & Screen-Reader Accessibility (`/accessibility`, `/api/ui/accessibility-audit`):** Skip-to-content links on both staff and public intake pages, Escape-key drawer dismissal with focus return, `aria-modal="true"` dialogs, visible `3px` Beacon Amber (`#D97706`) `:focus-visible` rings, responsive laptop/tablet/phone breakpoints, and documented known limitations.
- **Connectivity Resilience & Safe Recovery (`/resilience`, `/api/resilience/*`):** Live connection/service status badge (`online` / `degraded` / `offline`) in the topbar and sidebar, explicit `Pending`, `Saved`, and `Failed` action states on form submissions (never showing success before server confirmation), safe session-scoped unsent draft preservation for non-sensitive fields, `Idempotency-Key` action-state verifier, and server-authoritative inventory workflow matrix.
- **Backup, Restore & Disaster Recovery (`/backup-recovery`, `/api/admin/backup-recovery/*`):** Operational DR status view displaying IAM least-privilege and S3/KMS policy compliance badge, RPO/RTO metric cards, documented restore and rollback procedures, and admin-gated isolated restore drill and demo-isolation validation endpoints.
- **Release Candidate Certification (`/release-candidate`, `/api/release-candidate/*`):** Certification status dashboard displaying the exact tested commit SHA and application version, side-by-side status cards explicitly distinguishing **Controlled Demo Readiness** from **Production Authorization**, release-blocking verification gates table, and documented known limitations and risks backed by `docs/RELEASE_CANDIDATE_REPORT.md`.
- **Big Bear Guided Demo Environment (`/demo`, `/api/demo/*`):** Dedicated demonstration view featuring a high-contrast amber Demo Environment Banner (`#fef3c7` / `#d97706` / `#78350f`), role-specific non-production demo account table (`@demo.harborlight.invalid`), guarded one-click dataset reset button (disabled outside demo mode), 5-step guided walkthrough (household journey, donation-to-inventory, distribution, low-stock exception, deterministic director report), and an explicit Visible Known Limitations panel.
