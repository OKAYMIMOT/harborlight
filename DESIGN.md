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
