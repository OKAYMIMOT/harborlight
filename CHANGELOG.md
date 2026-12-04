# Changelog

## 2.0.0 — 2026-12-03

- Added authenticated sessions, CSRF validation, login throttling, account roles, account administration, password change, and audit records.
- Added production fail-closed checks for authentication and secure cookies.
- Disabled fictional demo-data seeding by default in production.
- Made stock movements atomic to prevent race-condition over-distribution.
- Added encrypted SQLite backup/restore scripts, Render and Docker deployment configuration, CI workflow with dependency auditing, Dependabot updates, QA scripts, and deployment gate checklist.
- Production startup now fails closed if authentication is disabled or secure cookies are not enabled.
- Kept AI local by default with remote use opt-in.
- Browser E2E test added; execution in the current sandbox was blocked by Chromium administrator policy and remains to be run in a standard browser runner.