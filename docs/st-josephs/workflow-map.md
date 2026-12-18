# St. Joseph's Food Pantry — Current-State Workflow Map (PR-00)

**Date:** 2026-12-18  
**Repository:** `https://github.com/OKAYMIMOT/harborlight`  
**Target Organization:** St. Joseph's Food Pantry (Big Bear, California)  
**Canonical Entrypoint:** `uvicorn main:app` (`main.py` + `router_registry.py` + `pantry_operations.py` + `static/index.html` + `static/app.js`)

---

## Feature Classification Matrix (PR-01 through PR-23)

| PR | Capability | Status | Existing Reusable Modules / Tables | Gap / Next Action |
|---|---|---|---|---|
| **PR-01** | Role-Based Access & Permissions (8 St. Joseph's roles) | **Incomplete** | `main.py` auth/MFA, `security_ops.py`, `security_correctness.py` (currently `admin`, `staff`, `volunteer`) | Add granular 8-role RBAC matrix (`director`, `intake_staff`, `inventory_staff`, `distribution_volunteer`, `delivery_volunteer`, `volunteer_coordinator`, `finance_staff`, `partner_auditor`) enforced at backend with audit logging. |
| **PR-02** | Household Intake + County/ZIP Records | **Incomplete** | `household_intake.py` (`households`, `intake_records`), `pantry_operations.py` | Add normalized `county`, `zip_code`, `household_size`, `intake_date` validation & migration without overwriting existing records. |
| **PR-03** | Repeat Household Recognition | **Existing (Enhance)** | `pantry_operations.py` (`/api/pantry/households/search`), `household_intake.py` | Add non-destructive possible-duplicate warnings & full visit/distribution history panel; never auto-merge. |
| **PR-04** | Visit & Individual Counting System | **Incomplete** | `pantry_operations.py` (`pantry_visits`, `pantry_distributions`) | Add `individuals_served` historical snapshot, `package_type`, `package_quantity`, `service_method` on every visit; separate unique households vs visits vs individuals vs packages. |
| **PR-05** | Eligibility & Income Verification | **Awaiting Organizational Policy / Missing** | `assessment_case_workflow.py` | Build configurable digital eligibility review workflow (`awaiting_review`, `approved`, `not_approved`, `additional_info_required`, `renewal_required`) with restricted income/document access; no hardcoded thresholds until St. Joseph's provides approved form. |
| **PR-06** | Authorized Neighbor Pickup | **Missing** | `pantry_operations.py` (`visit_mode`) | Add `neighbor_authorizations` table & pickup verification workflow linking authorized representative to recipient household visit without counting representative as recipient. |
| **PR-07** | Volunteer Delivery Management | **Missing** | `volunteer_operations.py`, `pantry_operations.py` | Add `pantry_deliveries` table & status workflow (`waiting_for_assignment`, `assigned`, `out_for_delivery`, `delivered`, `unsuccessful`, `returned`) with restricted address visibility and courier != recipient rule. |
| **PR-08** | Donation Receiving & Source Traceability | **Existing (Enhance)** | `donation_receiving.py` (`donation_receipts`, `donation_receipt_items`, `monetary_donation_ledger`) | Link every donation receipt item directly to canonical inventory lot & downstream package/distribution traceability while keeping monetary donations separate. |
| **PR-09** | Purchased Food & Inventory Ledger Integration | **Incomplete** | `food_inventory.py` (`food_inventory_items`, `food_inventory_lots`, `food_inventory_ledger`) | Add `source_type` (`donated`, `purchased`, `other`) and link purchased food receipts directly into canonical inventory ledger. |
| **PR-10** | Expiration Date & Food Safety Management | **Existing (Enhance)** | `food_safety_recalls.py`, `food_inventory.py`, `pantry_operations.py` | Add structured `best_by_date`, `sell_by_date`, `use_by_date`, `received_date`, `lot_number`, and backend filters (`expiring_soon`, `expired`, `missing_date`, `quarantined`, `recalled`) with strict backend distribution block. |
| **PR-11** | General Household Bag Management | **Missing** | `pantry_operations.py`, `food_inventory.py` | Add `package_templates` (e.g., Standard Household Bag) & `package_batches` (prepared, distributed, remaining) without requiring per-bag itemization. |
| **PR-12** | Pantry Needs List | **Missing** | `food_inventory.py` | Add director-managed `pantry_needs` targets & priorities computing shortages strictly from available (non-expired, non-quarantined, non-recalled, non-reserved) stock, plus printable donor needs list with zero PII. |
| **PR-13** | Holiday Distribution Management | **Missing** | `pantry_operations.py`, `package_templates` | Add reusable Easter, Thanksgiving, and Christmas event templates, planned vs prepared packages, designated donations/purchases, pickup/delivery tracking, and idempotent closeout. |
| **PR-14** | Household, Individual & Inventory Reports | **Incomplete** | `director_reporting.py`, `impact_reporting.py`, `pantry_operations.py` | Add reconciled reports strictly separating unique households, visits, individuals served, packages distributed, county/ZIP breakdowns, and inventory/donation ledgers. |
| **PR-15** | Feeding America & Partner Reporting | **Awaiting Organizational Policy / Missing** | `director_reporting.py` | Build configurable partner field mapping, validation, missing-data warnings, preview, export, and export history (marked uncertified until validated by receiving partner). |
| **PR-16** | Expense & Budget Tracking | **Missing** | None (separate from `monetary_donation_ledger`) | Add `pantry_expenses` & `pantry_budgets` tables, receipt attachment, category/vendor/period summaries, and food-purchase link to inventory receiving. |
| **PR-17** | Central Organization Contact Directory | **Missing** | `referrals_partner_network.py` (partial) | Add `organization_contacts` directory (suppliers, donors, partners, churches, agencies, service providers) strictly separated from beneficiary households. |
| **PR-18** | Camera-Assisted Food Recognition | **Incomplete** | `movingon_integration.py`, `ai_operations.py` | Add MovingOn-style photo-to-draft inventory suggestion endpoint; human review & confirmation required before posting to inventory. |
| **PR-19** | Camera-Assisted General Bag Counting | **Missing** | `movingon_integration.py` | Add photo-to-draft bag count suggestion linked to `package_batches`; manual count always available, human confirmation required. |
| **PR-20** | Camera Receipt Capture & OCR | **Missing** | `movingon_integration.py` | Add receipt photo/upload OCR draft extraction linked to `pantry_expenses`; human review & authorized confirmation required. |
| **PR-21** | Director Home Screen & Daily Priorities | **Existing (Enhance)** | `pantry_operations.py` (`/api/pantry/home`), `daily_operations_brief.py` | Wire all new priority alerts (needs list, bags needing prep, deliveries waiting assignment, holiday prep, reports awaiting review) with direct action links. |
| **PR-22** | Simplified & Consistent UI/UX (5-Section Nav) | **Existing (Enhance)** | `static/index.html`, `static/app.js`, `DESIGN.md` | Consolidate navigation labels to exact 5 sections (`Home`, `Households & Visits`, `Food & Donations`, `People & Deliveries`, `Reports & Admin`) and standardize modals/forms/print layouts. |
| **PR-23** | Complete Pantry Simulation & Deployment Gate | **Incomplete** | `tests/test_big_bear_roadmap_e2e.py`, `tests/test_pantry_simulation_qa43.py` | Add full 22-step St. Joseph's operating-day E2E simulation test covering all new workflows, permissions, reconciliation, and backup/restore. |

---

## Duplicate / Legacy Data Sources Documented

1. **Legacy `main.py` tables (`people`, `inventory`, `movements`, `donations`, `requests`)** vs. **Canonical modules (`household_intake.py`, `food_inventory.py`, `donation_receiving.py`, `food_safety_recalls.py`, `pantry_operations.py`)**.
   - **Rule:** All new PR-01..PR-23 features build on the canonical `pantry_operations.py` / `food_inventory.py` / `donation_receiving.py` / `food_safety_recalls.py` / `household_intake.py` layer and expose unified `/api/pantry/*` endpoints. Legacy routes remain intact for backward compatibility until migrated.
2. **Secondary FastAPI app (`app/main.py` mounted at `/big-bear`)**: Kept intact for `tests/big_bear_production/`; all primary work targets `main:app`.
