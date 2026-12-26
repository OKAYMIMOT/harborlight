# Harborlight Schema, Runtime Grants & Destructive-Operation Audit (PR #92 / PR #96)

**Date:** 2026-12-26  
**Scope:** Production PostgreSQL least-privilege runtime (`harborlight_runtime`, `NOSUPERUSER NOBYPASSRLS NOINHERIT`), `runtime_privileges.TABLE_PRIVILEGES`, `scripts/initialize_schema.py`, `scripts/grant_runtime_permissions.py`, and mounted routes in `router_registry.py` / `main.py`.

---

## 1. Confirmed Runtime Grant & Transaction Fixes

| Area | Root Cause | Resolution | Verification |
|---|---|---|---|
| `idempotency_records` (`POST /api/inventory/{id}/movement`) | Table missing from owner initialization and `TABLE_PRIVILEGES`, causing `psycopg.errors.InsufficientPrivilege` (HTTP 500). | Owner initialization + forced tenant RLS in `scripts/initialize_schema.py`; `SELECT, INSERT, UPDATE` in `runtime_privileges.py`; atomic stock + replay commit under tenant RLS in `connectivity_resilience.py` and `main.py`. | `qa/postgres_production_runtime_test.py` (10→12, concurrent same-key replay, 409 payload mismatch, 401/403/cross-tenant isolation, rollback). |
| Pantry registration & branding (`POST /api/auth/register-pantry`, `PATCH /api/pantry/branding`) | `organizations` has `SELECT`-only runtime grant and `users` enforces forced tenant RLS; registration previously wrote outside tenant context and swallowed membership errors. | Narrow `SECURITY DEFINER` SQL functions `public.hl_create_pantry` and `public.hl_update_pantry_branding` in `scripts/grant_runtime_permissions.py`; atomic org + admin + membership + session + audit transaction in `main.py`. | `qa/postgres_production_runtime_test.py` (flag 403, audit failure rollback with no session cookie, concurrent race 201+409, MFA gate, cross-tenant branding denial). |
| `DELETE /api/requests/{rid}` | Executed hard `DELETE` across 7 tables (`requests`, `referrals`, `fulfillment_allocations`, `fulfillment_events`, `request_assessments`, `provider_followup_tasks`, append-only `provider_communication_logs`) without `DELETE` grants. | Replaced with traceable soft-archive (`status='Archived'`), cancelling open allocations/referrals/tasks, preserving append-only logs, and recording `request.archived` audit event. | `qa/postgres_production_runtime_test.py` + `tests/test_monday_readiness.py`. |
| `DELETE /api/people/{person_id}` | Executed hard `DELETE` on `volunteer_shift_assignments` and `people` without `DELETE` grants. | Replaced with traceable soft-deactivate (`status='Inactive'`), cancelling open assignments, clearing `shifts.person_id`, and recording `person.deactivated` audit event. | `qa/postgres_production_runtime_test.py` + `tests/test_st_josephs_final_pr_and_ui.py`. |
| Swallowed errors & runtime DDL in `admin_create_user`, `add_request`, `record_donation` | `admin_create_user` ran `ensure_platform_schema(c)` DDL on PostgreSQL and swallowed membership errors; `add_request` retried SQL inside an aborted PostgreSQL transaction; `record_donation` split insert/update across two transactions. | Removed runtime DDL on PostgreSQL, unified `users` + `organization_memberships` and `donations` + `donors.last_gift` into atomic transactions, synced `organization_memberships` on `PATCH /api/admin/users/{uid}`, and removed unsafe `try/except` fallback in `add_request`. | `qa/postgres_production_runtime_test.py` + `qa/auth_test.py`. |

---

## 2. Classification of Non-Manifest Tables (Do Not Blindly Grant)

The live frontend (`static/index.html`) loads only `i18n.js`, `offline_sync.js`, `scenic_backgrounds.js`, `app.js`, `st_josephs_ui.js`, and `smart_workflows_ui.js`. It does **not** load `pantry_workflows.js` or call any of the legacy/prototype routers below. Per least-privilege policy, these tables are intentionally **excluded** from `TABLE_PRIVILEGES` and not granted to `harborlight_runtime`:

| Module | Tables | Classification | Active Canonical Replacement |
|---|---|---|---|
| `donation_receiving.py` | `donation_receipts`, `donation_receipt_items`, `monetary_donation_ledger`, `donation_receiving_events` | Legacy / Superseded (0 UI refs) | `donors`, `donations`, `sj_inventory_lots`, `sj_inventory_ledger` |
| `household_intake.py` | `households`, `household_consents`, `intake_records`, `intake_history` | Legacy / Superseded (0 UI refs) | `requests`, `sj_households`, `sj_visits`, `communication_consents` |
| `distribution_fulfillment.py` | `distribution_sessions`, `distribution_package_templates`, `distribution_appointments`, `distribution_package_lines`, `distribution_completions`, `distribution_household_history`, `distribution_operating_config`, `distribution_session_staff`, `distribution_allocation_rules` | Legacy / Superseded (0 UI refs) | `fulfillment_allocations`, `fulfillment_events`, `sj_package_templates`, `sj_package_batches`, `sj_deliveries` |
| `food_inventory.py` | `food_inventory_items`, `food_inventory_lots`, `food_inventory_reservations`, `food_inventory_ledger`, `food_inventory_ledger_new` | Legacy / Superseded (0 active UI refs) | `inventory`, `movements`, `sj_inventory_lots`, `sj_inventory_ledger` |
| `volunteer_operations.py` | `volunteer_profiles`, `volunteer_shifts`, `volunteer_assignments` | Legacy / Superseded (0 UI refs) | `people`, `shifts`, `volunteer_shift_assignments` |
| `pantry_operations.py` | `pantry_visits`, `pantry_distributions`, `pantry_volunteer_tasks`, `pantry_distribution_closeouts` | Legacy / Superseded (`pantry_workflows.js` unmounted) | `requests`, `sj_visits`, `sj_deliveries`, `shifts` |
| `food_safety_recalls.py`, `communications_consent.py`, `referrals_partner_network.py`, `daily_operations_brief.py`, `movingon_integration.py`, `donation_inventory_rules.py`, `intelligence_ux.py`, `smart_fulfillment.py` | Module-specific SQLite/local tables | Optional / Local-only / Unmounted in production UI | Core `main.py` + `st_josephs_ops.py` + `director_intelligence.py` tables |
| `production_certification.py`, `database_changes.py`, `evidence_verification.py`, `release_candidate_certification.py`, `pilot_sandbox.py`, `demo_environment.py` | Certification / QA / Pilot / Demo tables | Operator/Dev-only (never granted to production runtime) | Managed out-of-band or disabled in `APP_ENV=production` |

---

## 3. Append-Only & Least-Privilege Guarantees Preserved
- `audit_log`, `sj_audit_log`, `movements`, `sj_inventory_ledger`, `provider_communication_logs`, `attention_dismissals`, `sj_partner_exports`, `assist_event`, `flow_telemetry`: **never** granted `UPDATE` or `DELETE`.
- `organizations`: **SELECT-only** at table level; creation and admin branding are strictly mediated by `SECURITY DEFINER` functions with `SET search_path=pg_catalog,pg_temp`, explicit session/MFA/membership verification, and tenant RLS context.
- `harborlight_runtime`: `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT`, owns zero tables and zero sequences.
