# Changelog

## 2.2.0 — 2026-12-18 (Live Production Launch — https://harborlightpantry.com)
- **Live AWS Production Deployment (`444947e`, `fbf4bd8`)**:
  - Deployed Harborlight to AWS ECS Fargate (`harborlight-prod` on `envior-prod`, `us-west-2`) behind `envior-prod-alb` with a free AWS ACM HTTPS certificate on **`https://harborlightpantry.com`** and **`https://www.harborlightpantry.com`** (Cloudflare DNS).
  - Provisioned `harborlight` database on RDS PostgreSQL 16 (`envior-prod-pg`) with `harborlight_migrator`, least-privilege `harborlight_runtime` (`NOSUPERUSER NOBYPASSRLS NOINHERIT`), forced Row-Level Security, and `idempotency_records` table + full DML/sequence grants.
  - Configured private versioned S3 backup bucket (`harborlight-prod-backups-528965473467`), KMS key (`alias/harborlight-backups`), Fernet `BACKUP_ENCRYPTION_KEY`, dedicated Fernet `MFA_ENCRYPTION_KEY`, rate-limit secrets, and Gmail SMTP (`smtp.gmail.com:587`) for account recovery & notifications.
  - Added automated GitHub Actions CD workflow (`.github/workflows/cd-ecr.yml`) with OIDC + ECR + Trivy `CRITICAL` scan + ECS rollout (`HarborlightEcsRollout` IAM policy).
  - Fixed production runtime DDL error (`fbf4bd8`): `PostgresConnection.execute()` in `main.py` now safely no-ops lazy `CREATE TABLE/INDEX IF NOT EXISTS` statements in `APP_ENV=production` so `harborlight_runtime` mutations (e.g. Create Account, `/api/resilience/status`) succeed cleanly.
  - Verified live `/api/health/ready` → `200 OK` (`database: PostgreSQL`, `migrations: 12/12`, `environment: production`, `0` errors, `0` warnings).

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
