# Harborlight Version 2 — QA and Readiness Report

**Assessment date:** 2026-12-03  
**Build:** Version 2 pilot candidate  
**Scope:** API regression, authentication/authorization, production configuration, live Uvicorn HTTP smoke test, attempted Chromium E2E.

## Summary

- Python compilation: PASS.
- JavaScript syntax check: PASS.
- API regression suite: **47/47 passed**.
- Authentication/security suite: **17/17 passed**.
- Production configuration test: PASS (no demo records seeded; authentication remains enabled; startup fails closed if auth is disabled or cookies are insecure).
- Encrypted backup/restore integration test: PASS (Fernet encryption, decryption, SQLite integrity/schema validation, and restore).
- Live Uvicorn HTTP smoke test: PASS (homepage, unauthenticated API rejection, login, authenticated API, CSRF-protected write, CSV export, security headers).
- Dependency vulnerability scan: configured in GitHub Actions with `pip-audit`; not executed in this sandbox.
- Chromium browser E2E: **not completed in this execution environment**. Both HTTP localhost and file-based browser navigation were blocked by the environment's Chromium administrator policy (`ERR_BLOCKED_BY_ADMINISTRATOR`). A reusable Playwright test is included and CI is configured to run it on GitHub Actions.

**Verified automated checks: 65 passed (47 API + 17 auth + 1 backup integration), plus 3 production-configuration assertions and the live-server smoke test. Browser checks: pending a normal browser-enabled runner.**

## Version 2 implementation

1. Password authentication using PBKDF2-HMAC-SHA256 with per-user random salts.
2. Server-side session tokens stored as SHA-256 hashes; HttpOnly, SameSite=Strict cookies; 12-hour default expiry.
3. CSRF token required for authenticated state-changing API requests.
4. In-memory sign-in throttling after eight failed attempts per source IP in a 15-minute window.
5. Admin/staff roles; admins can create accounts, disable accounts, and inspect audit records.
6. Password change revokes active sessions.
7. Activity-linked audit events for operational changes and request CSV export.
8. Security headers and API no-store policy; OpenAPI docs disabled in production.
9. Production defaults to no fictional demo-data seeding.
10. Atomic conditional inventory decrement/update to avoid negative stock under concurrent movements.
11. Encrypted local backup/restore scripts, Render Blueprint, persistent-disk configuration, Dockerfile, and GitHub Actions CI workflow.
12. AI stays local by default; remote provider use is opt-in.

## Test results

### API regression — 47/47

Covers homepage/static/API routes, seed data in test mode, request creation/search/filter/status updates and validation, inventory create/receive/distribute/negative-stock/zero-movement/history, volunteer and shift validation, donor creation/amount validation, local AI triage and input limits, draft/report endpoints, CSV export formula neutralization, static frontend checks, and default AI-off behavior.

### Authentication — 17/17

Covers anonymous access rejection, public health endpoint, invalid and valid login, authenticated read, CSRF rejection and acceptance, audit event creation, admin-created staff account, admin user listing, logout/session revocation, staff login, staff denial from admin endpoints, password change, password-change session revocation, and new-password login.

### Production configuration — PASS

Starts the app with `APP_ENV=production`, `SEED_DEMO_DATA=false`, and authentication enabled. Confirms the requests table remains empty instead of inserting fictional sample households. Also verifies startup fails if authentication is disabled or secure cookies are off.

### Live server — PASS

Ran Uvicorn on loopback and exercised HTTP requests with an independent HTTP client. Homepage returned 200; anonymous `/api/summary` returned 401; valid login returned 200; authenticated summary and CSRF-protected request creation returned 200; CSV export worked; security headers were present.

### Browser E2E — pending

`qa/browser_e2e.py` launches Chromium and tests sign-in, anonymous API denial, dashboard load, request creation, inventory creation, team-member creation, donor creation, insights rendering, JS runtime errors, mobile viewport, and sign-out. Execution was attempted here but Chromium navigation to both `http://127.0.0.1` and `file://` returned `ERR_BLOCKED_BY_ADMINISTRATOR`. This is an execution-environment restriction, not a passing browser test. GitHub Actions installs Chromium and runs the test in a standard runner; it must be observed passing before calling the UI browser-verified.

## Remaining blockers before real beneficiary data

Harborlight V2 is **not yet a fully deployable production case-management product**. It is a materially hardened pilot candidate, but the following remain:

- Browser E2E and visual/accessibility verification in an unrestricted browser runner; dependency audit must pass in CI.
- Independent security review and penetration test.
- Offsite encrypted-backup retention and a scheduled restore drill (the project now includes tested encrypted local backup/restore scripts).
- Formal data-retention, deletion, and complete data-export controls.
- Full audit coverage for reads, failed access, all record edits, and admin changes; centralized/immutable audit storage.
- MFA/SSO and account recovery/succession procedure.
- Managed PostgreSQL for concurrent or larger deployments; organization/tenant isolation before multi-organization use.
- Accessibility testing with keyboard and screen reader; browser/device matrix.
- Dependency vulnerability scan, load/concurrency testing, monitoring, incident response, and operational support ownership.
- Nonprofit leadership/privacy review of collection, consent, data minimization, legal obligations, and vendor agreements.
- Remote Claude integration is not tested; keep `AI_MODE=local` unless approved and separately validated.

## Deployment boundary

The included Render blueprint targets a **single-organization, single-instance pilot** on a persistent disk. Do not scale horizontally, expose an unauthenticated server, disable auth, or enter live beneficiary data before the remaining controls and organizational approval are complete. A green test suite is not a compliance certification or penetration test.