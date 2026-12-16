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
