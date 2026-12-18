# Harborlight — Canonical Domain Decisions (PR-00 ADR)

**Date:** 2026-12-18  
**Status:** Accepted (Baseline for PR-01 through PR-14)

---

## Decision Summary: One Authoritative Source of Truth per Domain

| Domain | Canonical Source of Truth | Strategy for Legacy `main.py` Routes & UI |
|---|---|---|
| **Inventory & Stock Ledger** | `food_inventory.py` (`food_inventory_items`, `food_inventory_lots`, `food_inventory_ledger`, `food_inventory_reservations`) + synchronized bridge in `main.py` | Route all stock-changing operations (receive, accept, reserve, fulfill, release, adjust, quarantine, recall, dispose) through a single atomic, idempotent ledger service with transaction locking. Keep `/api/inventory` as a thin compatibility facade backed by the canonical ledger until parity is verified. |
| **Donation Receiving** | `donation_receiving.py` (`donation_receipts`, `donation_receipt_items`, `donation_receiving_events`) wired directly into the canonical inventory ledger | Enforce `received → inspected → accepted / partially_accepted / rejected / quarantined → inventory_posted`. Only accepted quantities post to available stock; idempotency keys prevent double-posting. |
| **Food Safety & Allocation Blocks** | `food_safety_recalls.py` + structured `best_by_date` & `safety_status` on canonical lots | Server-side enforcement blocks reservation and fulfillment of `expired`, `quarantined`, `recalled`, or `disposed` lots across **all** API routes. FEFO ordering applied deterministically when dates exist. |
| **Households, Visits & Distributions** | `household_intake.py` (`households`) + `distribution_fulfillment.py` (`distribution_sessions`, `distribution_completions`, `distribution_household_history`) + distinct `visits` / `assistance_requests` | Separate persistent `Household` identity from dated `Visit`, `Distribution`, and optional `AssistanceRequest`. Returning households are matched and selected without duplicating records. |
| **Volunteers & Daily Tasks** | `volunteer_operations.py` (`volunteer_profiles`, `volunteer_shifts`, `volunteer_assignments`) + simple daily task checklist | Expose today's roster, shift status, check-in/out, and task checklist in `#volunteers` without social/gamification bloat. |
| **Director Home & Reports** | `daily_operations_brief.py` + `director_reporting.py` reconciled directly against canonical ledger & visit/distribution tables | Replace hardcoded `"Pantry Open & Ready"` with truthful, data-driven system status vs pantry operational status and prioritized action links. |
| **Navigation & Design System** | 5 primary nav items (`Home`, `Households & Visits`, `Food & Donations`, `Volunteers`, `Reports`), admin-only `Settings`, secondary `Pantry Assistant` | Standardize CSS tokens in `static/styles.css` and update `DESIGN.md` with every UI change. Preserve existing auth, RBAC, MFA, audit, and backup controls. |
