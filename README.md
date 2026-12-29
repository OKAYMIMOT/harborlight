# Harborlight — Community Pantry Operations

Harborlight is an early-stage, local-first operations prototype for a small community pantry. It provides a FastAPI backend (SQLite by default, with PostgreSQL runtime support through `DATABASE_URL`) and browser interface for assistance intake, inventory movements, volunteer/staff records, donor records, message drafting and approval records, operational reporting, staff account administration, and a database-grounded staff assistant.

## Security review

The internal preliminary threat model, residual-risk register, and external penetration-test scope are documented in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md). This is not an independent security audit or production-readiness certification. The preliminary data inventory and privacy/legal review worksheet are in [docs/PRIVACY_DATA_MAP.md](docs/PRIVACY_DATA_MAP.md); organizational/legal approval is still required.

## Security defaults

Production/staging aliases are normalized to strict production mode; unsupported APP_ENV values fail closed. Production also requires every administrator to enroll in TOTP MFA before using operational APIs. Production responses include HSTS, CSP, anti-framing, MIME-sniffing, referrer, permissions, and cross-origin headers. API responses use no-store/no-cache headers, including early authentication and CSRF failures.

## Audit integrity

New audit events are linked into a per-organization SHA-256 hash chain. Database triggers reject audit-row updates and deletes, legacy rows are chained during startup migration, and administrators can verify the chain through `GET /api/admin/audit/verify`. This is tamper-evident within the application database, not independent immutable storage: a database owner could still rewrite the database and recompute the chain. Off-host replication, immutable retention, alerting, and independent key/control separation remain release requirements.

## Status: development/pilot prototype — not approved for real beneficiary data

The current repository includes working authentication, session cookies, CSRF checks, admin/staff roles, encrypted backup/restore scripts, and regression tests. These are meaningful baseline controls, not a security certification. Do not process real beneficiary or donor personal information until an independent security/privacy review and the nonprofit's own approval are complete.

The codebase is a reconstructed implementation based on the recovered V2 project requirements. It is not yet a byte-for-byte restoration of every original archive asset. The GitHub Actions pipeline now runs an authenticated Chromium end-to-end test covering sign-in, navigation, live staff assistant, weekly brief generation, and sign-out. This validates the tested browser path, not every UI workflow.

## Current application workflows

- **Assistance fulfillment:** record intake, move cases through review and assessment, assign active staff/volunteers, reserve available resources, complete inventory or service-only fulfillment, cancel and release reservations, and inspect a case activity timeline.
- **Intake decision support:** suggest need and urgency categories from staff-entered descriptions, identify missing intake details, and rank relevant inventory by available stock. Suggestions are local rules only and always require staff review.
- **Inventory:** create stock records, record receipts/distributions, preserve a movement ledger, track on-hand/reserved/available quantities, prevent manual depletion of reserved stock, and consume reservations atomically during fulfillment with PostgreSQL row-level locking (SQLite remains supported for local development).
- **People and shifts:** maintain staff/volunteer records, schedule shifts with capacity, assign multiple volunteers, prevent overbooking and overlapping assignments, and record confirmation, check-in, check-out, cancellation, and no-show states.
- **Donors:** maintain donor records and transaction-level monetary/in-kind donation history, restricted purposes, receipt references, lifetime totals, and staff-recorded acknowledgements.
- **External providers and referrals:** maintain an organization-scoped directory of outside service providers, service areas, eligibility notes, contact channels, and referral instructions; rank possible providers by simple keyword overlap with a request's stated need; create and track manual referrals through Draft, Sent, Accepted, Declined, Completed, or Cancelled; schedule follow-ups; and append referral lifecycle events to the original request timeline. Completion requires staff to explicitly verify assistance receipt. The application does not transmit beneficiary data to providers, verify provider eligibility, or guarantee service availability.
- **Communications:** draft and approve messages, record hashed recipient consent/opt-out preferences, and send email only when an administrator explicitly invokes delivery and the feature is enabled. SMTP acceptance is logged separately from confirmed delivery; SMS is not supported.
- **Operations:** expose database readiness and administrator-only audit/backup configuration status; provide a daily S3 backup workflow and manual restore drill, both gated until AWS OIDC, secrets, and infrastructure are configured.
- **Impact reporting:** request status and need summaries, fulfillment rate, recent inventory movements, received/distributed resource counts, urgent open requests, and restock watch.
- **Staff assistant:** answer a limited set of operational questions using live database aggregates. It is deterministic and local; responses are informational and require staff verification.
- **Weekly brief:** generates a local summary from recorded requests, inventory movement, urgent cases, and restock thresholds.
- **Access administration:** admin bootstrap, sign-in, session expiry, password changes, staff/admin account creation, deactivation, session revocation, mandatory administrator TOTP MFA in production, one-time recovery codes, email-based password recovery, audited offline administrator MFA recovery, and admin-only audit access.
- **Audit trail:** successful authenticated API mutations and selected sensitive reads are recorded without copying request payloads or returned beneficiary records into the audit detail.

## Local setup

Requires Python 3.10+.

```bash
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
uvicorn main:app --reload
```

On first run with `AUTH_DISABLED=false`, the app creates the administrator from `ADMIN_EMAIL` and `ADMIN_PASSWORD`. If `ADMIN_PASSWORD` is blank in development, it generates a temporary random password and prints it once to the server console. Set a known secret before first startup if preferred. Change the initial password after sign-in.

Open `http://127.0.0.1:8000`. Keep the development server bound to localhost. Use fictional test records only.

### PostgreSQL runtime

PostgreSQL is the intended hosted runtime; SQLite remains available for local development and the existing SQLite regression suite. In production, `DATABASE_URL` must use a restricted, non-owner PostgreSQL runtime login. Production startup is read-only: it verifies the schema, forced tenant RLS policies, audit trigger, runtime grants, role flags, and audit-chain integrity. It does not create or alter tables.

Use a separate controlled migration login through `SCHEMA_MIGRATION_DATABASE_URL` and run `python scripts/initialize_schema.py` to initialize or migrate the schema. Supply `ADMIN_EMAIL` and a unique `ADMIN_PASSWORD` to that one-shot job for initial administrator bootstrap; do not pass the bootstrap password to the web service. The DBA then creates a dedicated runtime LOGIN role with `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION`, and the migration operator runs `python scripts/grant_runtime_permissions.py` with `HARBORLIGHT_RUNTIME_DB_ROLE` set. Configure the application service's `DATABASE_URL` with only the runtime login. Production requires `MFA_REQUIRED_FOR_ADMINS=true`, and administrators must complete TOTP enrollment before accessing operational APIs. Never put database credentials in source control or give the application process the migration URL.

The CI pipeline verifies both the PostgreSQL migration-owner workflow and a separate production-mode runtime role that cannot own tables or disable RLS. A guarded SQLite-to-PostgreSQL migration utility and runbook are available in docs/DATABASE_MIGRATION.md. The procedure requires an encrypted source backup, a dry run, an empty PostgreSQL target, and explicit confirmation. SQLite remains a single-organization local-development mode.

## Authentication and security configuration

- `AUTH_DISABLED=false` is the default. Do not enable the bypass outside isolated automated tests.
- Passwords are hashed with PBKDF2-HMAC-SHA256 and a per-password random salt.
- Sessions use opaque random tokens; only token hashes are stored. Session cookies are HttpOnly and SameSite=Strict.
- Mutating API requests require the session CSRF token in `X-CSRF-Token`.
- Admin-only routes control account provisioning, activation, and audit access.
- Deactivating a user revokes their sessions; the last active administrator cannot be deactivated.
- Production startup requires `APP_ENV=production`, a managed PostgreSQL `DATABASE_URL` (SQLite is rejected), `AUTH_DISABLED=false`, `COOKIE_SECURE=true`, `SEED_DEMO_DATA=false`, an explicit `ADMIN_PASSWORD` of at least 16 characters, and dedicated 32-character `LOGIN_RATE_LIMIT_SECRET` and `PUBLIC_INTAKE_RATE_LIMIT_SECRET` values.
- Login failures are tracked in the database using keyed hashes of account/IP buckets, with separate account and IP thresholds, configurable rolling windows, and independent lockout duration; PostgreSQL supports shared throttling across application workers. Set a unique `LOGIN_RATE_LIMIT_SECRET` (at least 32 characters) and a different dedicated `PUBLIC_INTAKE_RATE_LIMIT_SECRET` (at least 32 characters) in production. These do not replace edge/WAF controls or alerting.
- Sessions have a 12-hour absolute lifetime by default and a 60-minute idle timeout. Session versioning, hashed session identifiers, and a revoke-all-sessions control invalidate existing sessions after password changes or explicit revocation. Existing sessions are intentionally expired when this session schema upgrade is first applied.
- The audit log is stored in the application database and is not tamper-proof or externally replicated.
- PostgreSQL enforces tenant isolation using forced row-level security on users, sessions, requests, inventory, movements, people, shifts, donors, messages, and audit records. Application startup preserves RLS on already-protected tables rather than disabling it during routine restarts. Authenticated sessions are scoped to the organization assigned to the user. SQLite remains single-organization only.
- Organization creation/onboarding is currently an operator provisioning task; there is not yet a self-service organization administration interface. Email addresses remain globally unique across organizations.
- Optional authenticator-app TOTP MFA, one-time recovery codes, and email-based password recovery are implemented and covered by integration tests. MFA enrollment/enforcement policy, production SMTP delivery, recovery abuse monitoring, and an external identity provider remain deployment and governance decisions.

## Encrypted backup and restore

Generate a Fernet key and store it separately from the database and backup files:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set `BACKUP_ENCRYPTION_KEY` and `DATABASE_PATH`, then create a backup:

```bash
python scripts/backup_db.py --output backups/harborlight-YYYY-MM-DD.enc
```

Restore only after taking a current backup:

```bash
python scripts/restore_db.py --input backups/harborlight-YYYY-MM-DD.enc --destination ./harborlight.db --confirm
```

Restore validates Fernet authentication, SQLite integrity, and required tables. Existing databases are moved to a `.pre-restore` rollback file. Keep encryption keys in a secret manager or offline secure location; do not commit keys or backups. Test restores regularly.

## Tests

```bash
python -m py_compile main.py scripts/backup_db.py scripts/restore_db.py scripts/migrate_sqlite_to_postgres.py scripts/create_organization.py scripts/pg_backup.py scripts/pg_restore.py
node --check static/app.js
python -m unittest discover -s qa -p 'test_*.py' -v
python qa/auth_test.py
python qa/backup_test.py
python qa/concurrency_test.py
python qa/postgres_runtime_test.py  # requires DATABASE_URL to a disposable PostgreSQL database; includes cross-tenant isolation checks
HARBORLIGHT_ALLOW_TEST_DATABASE_RESET=true python qa/postgres_migration_recovery_test.py  # disposable test database only; also requires pg_dump/pg_restore
pip-audit -r requirements.txt
```

GitHub Actions runs dependency auditing, Python/JavaScript syntax checks, API regression tests, production configuration tests, authentication/authorization integration tests, encrypted backup/restore tests, and concurrent inventory movement tests.

GitHub Actions has passed an authenticated Chromium browser E2E path covering sign-in, navigation, staff assistant, weekly brief, and sign-out. Broader CRUD, accessibility, mobile/responsive, and cross-browser testing remain outstanding.

## Remaining production blockers

1. Independent security review, threat model, penetration testing, and remediation.
2. Production identity operations: define the organization's MFA enforcement policy; verify live email recovery delivery and abuse controls; validate session cleanup/revocation monitoring; and configure operational alerting. TOTP MFA, recovery codes, email recovery flows, and database-backed login throttling are implemented, but production configuration and monitoring still require verification.
3. Tamper-evident off-host audit retention and tested incident response.
4. Privacy/legal review: notice, consent/lawful basis, data minimization, retention, deletion/export, breach response, and vendor review.
5. Production PostgreSQL provisioning, an operator-run SQLite-to-PostgreSQL migration and cutover/rollback exercise, organization-level tenant isolation, and load/concurrency validation before multi-operator scale.
6. Browser E2E, accessibility, mobile/responsive, and cross-browser testing.
7. Production outbound-email operations: configure and verify the SMTP provider and sender-domain authentication; test consent verification, administrator approval, manual send, delivery-status reconciliation, bounce/complaint handling, and opt-out procedures. The gated email workflow is implemented, but live production delivery and monitoring are not yet certified.
8. Monitoring, encrypted offsite backups, restore ownership, and documented operational support.

## Public beneficiary intake

- Each organization can publish an anonymous intake page at `/intake/{organization-slug}`; the default workspace uses `/intake/harborlight-default`.
- Anonymous submissions enter the organization-scoped assistance queue and fulfillment timeline. The public response returns only a reference number, not the submitted record.
- The form limits field lengths, validates contact details, requires a server-validated privacy-notice acknowledgement, uses a hidden honeypot plus a database-backed keyed per-IP submission limit, and avoids file uploads. Configure `PUBLIC_INTAKE_RATE_LIMIT_SECRET` (or `APP_SECRET`) with a strong secret in production.
- Public intake is not an emergency service and does not establish eligibility or guarantee assistance. Applicants are instructed not to submit highly sensitive identity, financial, or medical information.

## Donor and donation ledger

- Donor records are organization-scoped and retain legacy opening/historical contribution totals.
- New monetary and in-kind gifts are recorded as separate donation transactions with unique receipt references, received dates, currency, payment method, and optional restricted purpose.
- Donor directory totals combine the legacy historical amount with recorded ledger transactions.
- Acknowledgement status can be recorded by staff with a delivery note. This is an administrative record only; Harborlight does not send tax receipts or confirm deductibility.
- Organizations must determine applicable receipting, valuation, donor privacy, and record-retention requirements with their own finance/legal advisers.

## Volunteer scheduling and attendance

- Shifts support a volunteer capacity and optional required-skills note.
- Multiple active team members can be assigned to one shift. The API enforces capacity, duplicate assignment prevention, and overlapping-shift checks.
- Assignment lifecycle: Assigned → Confirmed → Checked in → Completed, with permitted cancellation and No-show paths.
- Check-in and check-out timestamps are recorded; cancelled shifts and assignment history remain available.
- This is an internal staff scheduling workflow, not a public volunteer self-signup portal or automated notification service.

## End-to-end operational validation

CI now covers anonymous public intake through staff review and fulfillment, external provider referral and follow-up, privacy-safe provider communication drafts, donor gift accounting, volunteer attendance, case event history, and PostgreSQL tenant isolation for the newly added operational tables. Chromium browser tests cover public form submission and staff workspace navigation. These tests validate scripted scenarios, not a full accessibility audit, penetration test, or production-readiness certification.

## AI and data safeguards

- AI mode defaults to local deterministic rules/templates. The current implementation does not send beneficiary text to a remote AI provider.
- Do not enable any external AI processing of personal information without the nonprofit's documented approval, vendor review, and appropriate privacy safeguards.
- Triage is assistive only. Staff must verify details; the system must not decide eligibility or guarantee services.
- The weekly report is an operational summary of entered records, not independently verified impact.
- Use fictional data only until the production blockers are resolved.

## Repository layout

- `main.py` — FastAPI API, SQLite/PostgreSQL persistence, authentication, session/CSRF middleware, admin controls, audit trail, staff assistant, reporting.
- `static/` — browser application.
- `scripts/backup_db.py`, `scripts/restore_db.py` — encrypted SQLite backup/restore.
- `scripts/migrate_sqlite_to_postgres.py` — guarded one-time SQLite-to-PostgreSQL migration.
- `scripts/pg_backup.py`, `scripts/pg_restore.py` — encrypted PostgreSQL backup/restore.
- `docs/DATABASE_MIGRATION.md` — migration, verification, and rollback runbook.
- `qa/` — API, auth, production guard, backup, and concurrency tests.
- `.github/workflows/ci.yml` — automated CI gates.


---

## Big Bear Director-First UI (PR SPEC-01)

Harborlight's primary UI (`static/index.html`, `static/app.js`, `static/styles.css`) has been simplified for Big Bear food pantry operations:
- **Primary Navigation**: Home, Households, Distribution, Inventory & Donations, Volunteers, Reports, and Settings (admin-only).
- **Consolidated Destinations**: Overview + Command Center -> Home; Intake & Requests -> Households; Inventory + Donors + Food Safety -> Inventory & Donations; Volunteers + People & Shifts -> Volunteers; Administration + Connectivity & Recovery -> Settings.
- **Deferred from Primary Navigation**: Referrals, External Providers, and Communications remain accessible via deep links/APIs without cluttering daily pantry workflows.
- **Backend Reuse**: All existing FastAPI endpoints, authentication, RBAC, atomic inventory deductions, idempotency, and audit logging remain intact.

## Harborlight Intelligence & Director-First Usability Suite (PR-00 through PR-13)

- **Repository Audit (PR-00):** Full capability gap audit in [docs/IMPLEMENTATION_GAP_AUDIT.md](docs/IMPLEMENTATION_GAP_AUDIT.md) and engineering log in [log.md](log.md).
- **Shared Design System & Director Home (PR-01, PR-02):** Standardized dialogs, `.ui-state` banners, `44px` controls, `16px` text, 200% zoom reflow, and a data-grounded Daily Briefing on Home.
- **Global Search & Universal Action Launcher (PR-03, PR-04):** Org-scoped server-side `GET /api/search` across households, requests, inventory, donors, donations, volunteers, and shifts (`/` or `Ctrl+K`), plus a **"What would you like to do?"** launcher linking directly to existing workflows.
- **Grounded AI Assistant & Natural-Language Operations (PR-05, PR-06, PR-08):** Extended `POST /api/assistant` with live shortages, donations, daily activity, and Knowledge Center citations (`AI_MODE=local` default; external AI remains disabled until privacy/vendor approval). Added `POST /api/assistant/nl-draft` and `POST /api/assistant/nl-confirm` for previewed, human-confirmed, idempotent, audited actions (never direct AI DB writes, never eligibility/denial decisions), plus optional browser speech-to-text voice input (editable before submission, no audio retained).
- **Proactive Attention Queue & Inventory Intelligence (PR-07, PR-09):** Deterministic `GET /api/attention-queue` with safe dismiss/snooze/restore history (never auto-merges beneficiary records), configurable stock thresholds (`PATCH /api/inventory/{iid}`), and `GET /api/inventory/intelligence` showing On-Hand/Reserved/Available, 30-day usage, and estimate-only forecasts gated on >=3 historical outbound movements.
- **Approved Knowledge Center & Deterministic Reporting (PR-10, PR-11):** Admin-managed `/api/knowledge` procedure library cited by the assistant (never ingests beneficiary records) and deterministic `GET /api/reports/summary` for Today, This Week, This Month, This Year, and Custom date ranges with Printable/PDF output.
- **Accessibility & Production Readiness (PR-12, PR-13):** Validated in [docs/ACCESSIBILITY_VALIDATION_REPORT.md](docs/ACCESSIBILITY_VALIDATION_REPORT.md), `qa/test_director_intelligence.py`, and `qa/browser_e2e.py`. Real beneficiary use remains gated on independent security review, privacy/vendor approval, and nonprofit sign-off.

## St. Joseph's Simple Mode, Safeguards v1.1 & Universal International Platform (2026-12-20 — 2026-12-28)

- **Elder-Friendly 2-Tab & Mobile-First Operations (`log.md`, `docs/product/PERSONA_PRD.md`, `docs/product/PERSONA_STORY_PRD.md`):** Simplified workspaces to 2 calm tabs with 1–2 step guided flows, `44px–48px` touch targets, hourly Big Bear scenic frosted-glass backgrounds, atomic 0ms view swaps, silent CSRF auto-refresh, 10-second Undo, 1–4 week rotating household bags with automatic shelf inventory deduction, and manual receipt photo attachment + downloadable CSV/PDF Receipts & Expenses Library (no camera OCR or barcode scanning in active UI; combined camera + voice is permanently excluded under Section 11).
- **100% Local Zero-Cloud Harborlight Assistant (`local_voice_engine.py`, `voice_accessibility.py`, `static/voice_accessibility.js`):** Hands-free voice assistant with loopback-only local `faster-whisper` (`tiny.en`) STT and local Ollama (`qwen2.5:3b`) NLU fallback — zero cloud LLM or cloud STT calls. Features 4-pass volunteer & household name extraction, spoken ZIP-code incremental **Speak to update**, view-aware predictive ASR verb repair, strict **2.5-second silence cutoff**, no post-task auto-relistening, and dual-table `sj_households` + `requests` sync with human-confirmed Save before any write.
- **Offline Power-Outage & Zero-Reception Operation (`static/offline_sync.js`, `static/sw.js`, `static/app.js`, `static/voice_accessibility.js`):** Session-scoped offline read cache (`sessionStorage`, auto-wiped on logout/account switch for privacy) lets staff search and check in neighbors with zero bars, while an in-browser offline voice parser queues entries via `HarborlightOffline.enqueue(...)` and automatically resyncs when connectivity returns.
- **Automated 3-Layer Voice Simulation & Visual Verification (`tests/test_voice_simulation_matrix.py`, `qa/test_voice_ribbon_browser.py`):** 49 automated tests covering ASR/name extraction, real HTTP API persistence and cross-endpoint parity, 8 spoken ZIP-update formats, zero-cloud guardrails, Chromium 2.5s cutoff/no-relisten, Chromium computed-style dropdown checks, and 50-case fuzzing.
- **2-Role UI (`Admin` / `Volunteer`) & Driver-Scoped Routes (`tests/test_role_privacy_access.py`):** Simplified UI exposes `Admin` and `Volunteer` workspaces while backend RBAC redacts recipient phone/email for non-admin volunteers, restricts CSV imports/exports and delivery scheduling to admins, and scopes Delivery Drivers strictly by stable user ID (`assigned_driver_user_id`, with exact-email fallback for legacy rows) without `GET` mutation side effects.
- **Safeguards v1.1 & Food-Safety Lot Integrity:** Includes visible `PILOT MODE — Fictional Data Only` banner and Build/Commit SHA stamp, server-locked org-level St. Joseph's Simple Mode (`GET/PATCH /api/st-josephs/safeguards`), Admin-only External AI Vendor Approval status toggle, uniform `idempotency_key` deduplication across `give-bags`, expenses, and delivery updates, traceable Void/Correction flows for expenses and deliveries, Admin expense-change approvals, unified End-of-Day Closeout/Reconciliation, FEFO food-safety lot blocking across all consumption paths, and strictly separated `unique_people_served` vs. `individuals_served_events` reporting (`partner_certified: false` until formal partner approval).
- **Universal Multi-Pantry Isolation & International Platform (`PR-INTL-01`..`PR-INTL-06`, `tests/test_multi_pantry_isolation.py`, `docs/UNIVERSAL_INTERNATIONAL_ROADMAP.md`):** Self-service pantry registration, branded `/p/{slug}` login URLs, PostgreSQL forced RLS across core and `sj_*` tenant tables, tenant-scoped media storage, multi-pantry workspace switching, 6 languages (`en`, `es`, `fr`, `pt`, `ar` RTL, `zh`), configurable currencies/units/international postal codes, offline-first installable PWA (`manifest.json`, `sw.js`, tenant- and user-scoped `localStorage` queue `hl_offline_queue_v2_<org>_<user>` with conflict handling and session-expiry lock), zero-PII opaque Household QR Pantry Cards, `/invite/{token}` self-serve team invites, optional dietary/age-bracket flags, zero-PII regional grant packs (`partner_certified: false`), and Super-Admin zero-PII overview. Live on `https://harborlightpantry.com` (**pilot prototype — fictional data only; real beneficiary PII cutover remains gated on independent security audit, off-host immutable audit replication, live SMTP/SMS verification, DR rehearsal, and organizational/legal sign-off**).
