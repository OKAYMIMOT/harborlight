# Harborlight Release Candidate Certification Report (PR 1.33 / PR D6)

## 1. Release Candidate Identity

| Field | Value |
| --- | --- |
| **Application Version** | `2.1.0` |
| **Baseline Tested Commit SHA** | `5020fc5` (plus PR 1.33 certification module & tests) |
| **Certification Scope** | Controlled Demonstration Readiness |
| **Report Endpoint** | `GET /api/release-candidate/report` |
| **Dashboard UI** | `GET /release-candidate` |

---

## 2. Demo Readiness vs. Production Authorization

> **CRITICAL DISTINCTION:** This report certifies Harborlight **for a controlled demonstration only**. It does **NOT** grant production authorization.

| Classification | Status | Basis |
| --- | --- | --- |
| **Controlled Demo Readiness** | **CERTIFIED** | Core operational workflows, RBAC/tenant isolation, inventory ledger integrity, backup/restore drill, observability probes, and accessibility smoke checks are verified. |
| **Production Authorization** | **NOT AUTHORIZED (SEPARATE GATE)** | Requires managed PostgreSQL with Row-Level Security (RLS) enforced, live TLS/reverse-proxy hardening, external provider credentials/opt-in compliance, independent security/privacy remediation sign-off, and multi-party operational acceptance (`docs/NONPROFIT_SIGN_OFF_PACKET.md`). |

---

## 3. Verification Gate Evidence

| Gate | Scope | Evidence / Test Artifacts | Status |
| --- | --- | --- | --- |
| `ci_full_suite` | Automated unit, integration, and security regression suite | `pytest` across `qa/test_*.py` | Verified |
| `e2e_acceptance` | Intake, inventory ledger, distribution fulfillment, volunteer ops, director reporting | `qa/end_to_end_operational_test.py`, `qa/fulfillment_workflow_test.py`, `qa/test_director_reporting.py` | Verified |
| `rbac_tenant_isolation` | Role/permission checks, tenant ownership, RLS startup guard | `qa/auth_test.py`, `qa/test_tenant_ownership.py`, `qa/test_rls_startup_guard.py` | Verified |
| `db_migration_upgrade` | Clean database schema creation and upgrade compatibility | `qa/test_database_changes.py`, `qa/test_compatibility_preservation.py` | Verified |
| `browser_viewports` | Supported viewport sizes & WCAG 2.1 AA accessibility smoke audit | `qa/test_pr_d1_ui_accessibility.py`, `qa/browser_e2e.py` | Verified |
| `backup_restore_drill` | Isolated backup, integrity check, and restore drill | `qa/test_pr_d4_backup_recovery.py`, `qa/backup_test.py` | Verified |
| `dependency_security_scan` | Security headers, MFA, login rate-limiting, pinned workflow actions | `qa/test_security_headers.py`, `qa/mfa_test.py`, `qa/login_rate_limit_test.py`, `qa/test_workflow_action_pins.py` | Verified |
| `lifecycle_health_restart` | Installation, startup, `/healthz`, `/readyz`, shutdown, and restart | `qa/test_production_observability.py`, `qa/test_container_healthcheck.py`, `qa/test_pr_d6_release_candidate.py` | Verified |

---

## 4. Defect & Security Gate Summary

- **Critical / High Security Issues:** None unresolved in release-blocking scope.
- **Data-Loss / Duplicate-Fulfillment / Authorization Defects:** Mitigated by server-authoritative inventory ledger, idempotency middleware (`connectivity_resilience.py`), and tenant-scoped queries.

---

## 5. Known Limitations & Risks

1. **LIM-01 — Local SQLite Default for Demos:** Controlled demonstrations default to SQLite (`harborlight.db`). Production deployments must run on PostgreSQL with RLS enabled (`HARBORLIGHT_DB_BACKEND=postgres`).
2. **LIM-02 — Sandbox External Integrations:** SMS/email notifications and AI assistant providers operate in sandbox or deterministic fallback mode unless live provider credentials are configured.
3. **LIM-03 — Governance Boundary:** Do not onboard live beneficiary PII until the separate Production Authorization gate (`docs/PRODUCTION_READINESS_CHECKLIST.md`) is formally signed off.
