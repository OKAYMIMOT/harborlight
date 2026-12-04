# Changelog

## 2.1.0 — 2026-12-04
- Added password-hashed administrator bootstrap, session cookies, session expiry, sign-out, password change, and session revocation.
- Added CSRF enforcement for authenticated mutations, admin/staff role checks, account provisioning/deactivation, and sensitive-read/write audit events.
- Added security response headers, strict script policy, and HTML escaping for user-controlled UI values.
- Added encrypted SQLite backup/restore with authenticated encryption, metadata/checksum validation, schema and integrity checks, atomic file handling, and rollback preservation.
- Added live database-backed staff assistant responses and weekly reporting with resource movement and urgent request metrics.
- Added atomic inventory movement handling and volunteer shift-overlap prevention.
- Added accessible hash-based navigation, authenticated browser workflow, and expanded regression tests.
- GitHub Actions passed dependency audit, Python/JS checks, API tests, auth tests, backup/restore tests, concurrency tests, and authenticated Chromium E2E.
- Production release remains blocked pending independent security/privacy review and the documented operational requirements.

## 2.0.1 — 2026-12-04
- Added initial API regression coverage and reconciled project documentation with the reconstructed committed source.
- Added an initial CI workflow and dependency pin updates.

## 2.0.0 — Initial repository scaffolding
- Added the first reconstructed application source, interface assets, and project documentation.
