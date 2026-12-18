# Harborlight — Current Workflow Map (PR-00 Baseline Audit)

**Date:** 2026-12-18  
**Production Entrypoint:** `Dockerfile` → `uvicorn main:app` (`main.py` + `router_registry.py` + `static/index.html` + `static/app.js` + `static/pilot_ui.js`)  
**Baseline Test Run:** `pytest -q tests/ --ignore=tests/big_bear_production` → **154 passed, 2 failed** (`test_pr_spec_01_director_ui.py::test_app_js_aliases_and_director_workflows`, `test_qa23_operational_discovery.py::test_discovery_summary_api`)

---

## 1. End-to-End Workflow Mapping (UI → API → Service → Tables → Reports)

| Core Workflow | Primary Browser UI (`static/app.js` / `index.html`) | Current API Routes Called | Backing Tables (Legacy `main.py`) | Parallel Specialized Module (Mounted via `router_registry.py`) | Discrepancy & Severity |
|---|---|---|---|---|---|
| **1. Inventory & Stock** | `#inventory` (`Inventory & Donations` view) | `GET/POST/PATCH /api/inventory`, `/api/movements` | `inventory`, `movements`, `fulfillment_allocations` | `food_inventory.py` (`food_inventory_items`, `food_inventory_lots`, `food_inventory_ledger`, `food_inventory_reservations`, 16 routes) | **P0 Critical:** Two parallel stock models. UI mutates legacy `inventory`; specialized lot/ledger tables are bypassed. |
| **2. Donation Receiving** | `#inventory` / Quick Actions (`Record Donation`) | `GET/POST /api/donations`, `/api/donors` | `donations`, `donors` | `donation_receiving.py` (`donation_receipts`, `donation_receipt_items`, `donation_receiving_events`, `monetary_donation_ledger`, 12 routes) | **P0 Critical:** Legacy form records donations without inspection/acceptance gate or posting to canonical inventory ledger. |
| **3. Food Safety & Expiry** | `#inventory` filter chips | Text/category filter on `/api/inventory` | None (unstructured text on `inventory`) | `food_safety_recalls.py` (`food_safety_lots`, `food_safety_inspections`, `food_safety_recalls`, `food_safety_lot_reservations`, 13 routes) | **P0 Critical:** Expiry/quarantine/recall blocks are not enforced on legacy `/api/inventory` allocation or distribution paths. |
| **4. Households, Visits & Distribution** | `#households`, `#distribution` (`Quick Distribution`) | `GET/POST /api/clients`, `/api/requests`, `/api/fulfillment/*` | `people`, `requests`, `fulfillment_allocations`, `fulfillment_events` | `household_intake.py` (`households`, `intake_records`, `intake_history`, 12 routes) & `distribution_fulfillment.py` (`distribution_sessions`, `distribution_completions`, `distribution_household_history`, 24 routes) | **P0 Critical:** Household identity, visit check-in, assistance request, and distribution are conflated in `people` + `requests`. |
| **5. Volunteers** | `#volunteers` | `GET/POST /api/volunteers`, `/api/shifts` | `people`, `shifts`, `volunteer_shift_assignments` | `volunteer_operations.py` (`volunteer_profiles`, `volunteer_shifts`, `volunteer_assignments`, 11 routes) | **P1 High:** Parallel volunteer/shift tables; UI does not expose daily task checklists or overlap/capacity enforcement from `volunteer_operations.py`. |
| **6. Director Home & Reports** | `#home`, `#reports` | `/api/summary`, `/api/reports/*`, `/api/impact/grant-summary` | Aggregates from legacy `main.py` tables | `daily_operations_brief.py` (7 routes), `director_reporting.py` (5 routes), `director_intelligence.py` (12 routes) | **P1 High:** Home displays hardcoded `"Pantry Open & Ready"` badge rather than data-driven operational status; reports read legacy tables only. |
| **7. Pantry Assistant** | `#open-assistant-btn` modal | `/api/ai/*`, `/api/intake/parse` | Read-only + `nl_action_drafts` | `ai_operations.py`, `ai_safety_reliability.py` | **P2 Medium:** Must be strictly bound to canonical read queries with date/source context and explicit human confirmation. |

---

## 2. Secondary / Unmounted Entrypoint Note
- `app/main.py` (`create_app()`) is a separate FastAPI app used by `tests/big_bear_production/` and is **not** the container entrypoint (`Dockerfile` runs `uvicorn main:app`). All production fixes and canonical integrations must target `main:app` and its mounted modules while keeping `app/` intact for backward compatibility.
