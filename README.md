# Harborlight — Community Pantry Operations

Harborlight is an early-stage, local-first operations prototype for a small community pantry. It provides a FastAPI backend with SQLite for local development/tests and PostgreSQL support for persistent deployments, plus a browser interface for assistance intake, inventory movements, volunteer/staff records, donor records, message drafting and approval records, operational reporting, staff account administration, and a database-grounded staff assistant.

## Status: development/pilot prototype — not approved for real beneficiary data

The current repository includes working authentication, session cookies, CSRF checks, admin/staff roles, encrypted backup/restore scripts, and regression tests. These are meaningful baseline controls, not a security certification. Do not process real beneficiary or donor personal information until an independent security/privacy review and the nonprofit's own approval are complete.

The codebase is a reconstructed implementation based on the recovered V2 project requirements. It is not yet a byte-for-byte restoration of every original archive asset. The GitHub Actions pipeline now runs an authenticated Chromium end-to-end test covering sign-in, navigation, live staff assistant, weekly brief generation, and sign-out. This validates the tested browser path, not every UI workflow.

## Current application workflows

- **Assistance intake:** create and review requests, search records, assign staff, update workflow status, and export CSV.
- **End-to-end fulfillment (new):** reserve stock against a request, view available versus reserved quantities, assign an active volunteer/staff member, schedule a delivery, record the outcome, deduct inventory only on completed delivery, release reservations on cancellation, and retain a request event history. Delivery completion is the only supported route to the Fulfilled state.
- **Inventory:** create stock records, record receipts/distributions, preserve a movement ledger, and prevent negative or over-committed stock with serialized transactions (SQLite write transactions locally; PostgreSQL row locks in deployments). Active reservations reduce available stock without reducing on-hand stock until delivery completion.
- **People and shifts:** maintain staff/volunteer records and schedule shifts; overlapping assignments for the same person are rejected.
- **Donors:** maintain donor records.
- **Communications:** draft and save messages, then record staff approval. The application does not send email or SMS. Approval is not transmission.
- **Impact reporting:** request status and need summaries, fulfillment rate, recent inventory movements, received/distributed resource counts, urgent open requests, and restock watch.
- **Staff assistant:** answer a limited set of operational questions using live database aggregates. It is deterministic and local; responses are informational and require staff verification.
- **Weekly brief:** generates a local summary from recorded requests, inventory movement, urgent cases, and restock thresholds.
- **Access administration:** admin bootstrap, sign-in, session expiry, password changes, staff/admin account creation, deactivation, session revocation, and admin-only audit access.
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

## Authentication and security configuration

- `AUTH_DISABLED=false` is the default. Do not enable the bypass outside isolated automated tests.
- Passwords are hashed with PBKDF2-HMAC-SHA256 and a per-password random salt.
- Sessions use opaque random tokens; only token hashes are stored. Session cookies are HttpOnly and SameSite=Strict.
- Mutating API requests require the session CSRF token in `X-CSRF-Token`.
- Admin-only routes control account provisioning, activation, and audit access.
- Deactivating a user revokes their sessions; the last active administrator cannot be deactivated.
- Production startup requires `APP_ENV=production`, `AUTH_DISABLED=false`, `COOKIE_SECURE=true`, `SEED_DEMO_DATA=false`, and an explicit `ADMIN_PASSWORD` of at least 16 characters.
- The current login rate limiter is process-local. It is not sufficient as a distributed rate limiter behind multiple workers.
- The audit log is stored in the same SQLite database and is not tamper-proof or externally replicated.
- No MFA, self-service account recovery, organization/tenant isolation, or external identity provider is included.

## Database backends and migrations

- SQLite remains the default for local development and automated regression tests.
- Set `DATABASE_URL` to a PostgreSQL connection string to use PostgreSQL. The application applies numbered SQL migrations from `migrations/` and records applied versions in `schema_migrations`.
- The initial PostgreSQL schema is `migrations/001_initial_schema.sql`. Future schema changes must be added as new, forward-only numbered migration files; never edit an already-applied migration.
- `DATABASE_URL` takes precedence over `DATABASE_PATH`. Supply it through the deployment secret store/environment, not source control.
- The migration utility copies the ten core application tables plus the three fulfillment tables when present (13 total), from a validated SQLite source into an empty PostgreSQL destination, preserves primary keys and relationships, resets PostgreSQL sequences, and leaves the SQLite source untouched:

```bash
DATABASE_URL='postgresql://USER:PASSWORD@HOST:5432/DBNAME' \\
  python scripts/migrate_sqlite_to_postgres.py --source ./harborlight.db
```

Use a verified copy of the source database and a dedicated empty destination first. Do not run a migration against production until a maintenance window, pre-migration backup, restore rehearsal, row-count comparison, and application smoke test have been completed. The migration intentionally refuses a non-empty destination.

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
python -m py_compile main.py scripts/backup_db.py scripts/restore_db.py
node --check static/app.js
python -m unittest discover -s qa -p 'test_*.py' -v
python qa/auth_test.py
python qa/backup_test.py
python qa/concurrency_test.py
python qa/fulfillment_test.py
pip-audit -r requirements.txt
```

GitHub Actions runs dependency auditing, Python/JavaScript syntax checks, API regression tests, production configuration tests, authentication/authorization integration tests, encrypted backup/restore tests, concurrent inventory movement tests, end-to-end fulfillment workflow tests, and PostgreSQL migration/fulfillment integration tests.

The CI pipeline runs an authenticated Chromium journey covering sign-in, navigation, staff assistant, weekly brief generation, volunteer creation, assistance intake, resource reservation, delivery scheduling, delivery completion, request closure, and sign-out. This verifies the primary fulfillment path in a browser; broader accessibility, mobile, cross-browser, and CRUD coverage remain outstanding.

## Remaining production blockers

1. Independent security review, threat model, penetration testing, and remediation.
2. Durable/distributed login throttling, MFA, secure account recovery, session cleanup, and operational alerting.
3. Tamper-evident off-host audit retention and tested incident response.
4. Privacy/legal review: notice, consent/lawful basis, data minimization, retention, deletion/export, breach response, and vendor review.
5. Production PostgreSQL operations: managed backups/point-in-time recovery, migration rollback plan, connection-pool sizing, and load/concurrency validation before multi-operator scale. Existing encrypted SQLite backup scripts do not yet back up PostgreSQL.
6. Browser E2E, accessibility, mobile/responsive, and cross-browser testing.
7. Outbound communications provider with explicit approval gates, recipient verification, delivery tracking, and opt-out handling. Until then, messages remain drafts/approval records only.
8. Monitoring, encrypted offsite backups, restore ownership, and documented operational support.

## Claude-assisted intake (opt-in, not enabled by default)

- The `/api/ai/intake-extract` endpoint can request a structured extraction from Claude for staff review. It does not create or modify an assistance request.
- The `/api/assistant` endpoint can use Claude to answer staff questions using server-built aggregate operational context only. It does not pass applicant names, contact details, free-text case notes, or individual case records to Claude. `CLAUDE_ASSISTANT_ENABLED=true` is a separate opt-in switch; if disabled, the endpoint returns a limited local database summary.
- External processing is blocked unless both `CLAUDE_INTAKE_ENABLED=true` and `CLAUDE_EXTERNAL_DATA_APPROVED=true` are explicitly set, and `ANTHROPIC_API_KEY` is supplied through the deployment secret store. The model can be selected with `ANTHROPIC_MODEL`.
- The provider uses a fixed system prompt with bounded input and applicant text treated as untrusted data, bounds the input and returned fields, rejects malformed output, and marks every result as requiring staff verification. It must never determine eligibility or promise services.
- API keys must never be committed, pasted into issue comments, or included in logs. Do not enable external processing until the nonprofit has approved the data categories, Anthropic's applicable terms/retention controls, privacy notice, and vendor review. Keep both flags false for development and all tests.
- Automated tests mock the provider; they do not call Anthropic or prove a live account is configured.

## AI and data safeguards

- Claude intake and staff-assistant features are disabled by default. The local deterministic triage and message templates remain available when external AI is disabled.
- Do not enable any external AI processing of personal information without the nonprofit's documented approval, vendor review, and appropriate privacy safeguards.
- Triage is assistive only. Staff must verify details; the system must not decide eligibility or guarantee services.
- The weekly report is an operational summary of entered records, not independently verified impact.
- Use fictional data only until the production blockers are resolved.

## Repository layout

- `main.py` — FastAPI API, authentication, session/CSRF middleware, admin controls, audit trail, staff assistant, reporting.\n- `database.py` — SQLite/PostgreSQL connection adapter and schema migration runner.\n- `migrations/` — numbered PostgreSQL schema migrations.\n- `scripts/migrate_sqlite_to_postgres.py` — guarded, non-destructive data migration utility.
- `static/` — browser application.
- `scripts/backup_db.py`, `scripts/restore_db.py` — encrypted backup/restore.
- `qa/` — API, auth, production guard, backup, and concurrency tests.
- `.github/workflows/ci.yml` — automated CI gates.
