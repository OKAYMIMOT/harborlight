# Changelog

## 2.3.0 — 2026-12-18 (Intelligence & Director-First Usability Release — PR-00..PR-13)
- **Director-First Usability & Shared Design System (`c8459be`, `86a1a9f`)**:
  - Standardized dialogs, `.ui-state` status banners, `44px` controls, `16px` readable typography, `:focus-visible` focus rings, 200% zoom reflow, and strict-CSP mobile drawer navigation.
  - Added live deterministic **Today's Data-Grounded Briefing**, Global Search (`GET /api/search`, `/` or `Ctrl+K`), and the Universal **"What would you like to do?"** Action Launcher.
- **Grounded AI Assistant, NL Operations, Voice & Knowledge Center**:
  - Extended `POST /api/assistant` with live shortages, donations, daily activity, source timestamps, and approved Knowledge Center citations (`AI_MODE=local` default).
  - Added human-confirmed, idempotent, audited Natural-Language Operations (`POST /api/assistant/nl-draft`, `/nl-confirm`, `/nl-cancel`), optional Web Speech API voice input (editable before submission, no audio retained), and admin-managed `/api/knowledge` SOP library.
- **Proactive Attention Queue, Inventory Intelligence & Deterministic Reporting**:
  - Added `GET /api/attention-queue` with safe dismiss/snooze/restore history (never auto-merges beneficiary records), `PATCH /api/inventory/{iid}` thresholds, `GET /api/inventory/intelligence` (On-Hand/Reserved/Available, 30d usage, estimate-only forecasts gated on `>=3` outbound movements), and deterministic `GET /api/reports/summary` (Today/Week/Month/Year/Custom + Printable/PDF).
- **PostgreSQL & CI/CD Hardening (`5da6b09`, `e81d3b1`, `32734dc`)**:
  - Fixed `PostgresConnection.executemany` for `psycopg` v3, updated PostgreSQL RLS & `scripts/grant_runtime_permissions.py` for new tables, gated starter `knowledge_documents` seed on `SEED_DEMO_DATA`, and pinned all `.github/workflows/cd-ecr.yml` actions to 40-char commit SHAs.
  - Verified **40/40 Harborlight CI (`50389826147`)** and **CD (`50389826145`)** green; live on `https://harborlightpantry.com`.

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
