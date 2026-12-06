# Harborlight — Community Pantry Operations

Harborlight is an early-stage, local-first operations prototype for a small community pantry. It provides a FastAPI/SQLite backend and browser interface for assistance intake, inventory movements, volunteer/staff records, donor records, message drafting and approval records, operational reporting, staff account administration, and a database-grounded staff assistant.

## Status: development/pilot prototype — not approved for real beneficiary data

The current repository includes authentication, session cookies, CSRF checks, admin/staff roles, encrypted backup/restore scripts, and regression tests. These are baseline controls, not a security certification. Do not process real beneficiary or donor personal information until independent security/privacy review and nonprofit approval are complete.

The codebase is a reconstructed implementation based on the recovered V2 project requirements. It is not yet a byte-for-byte restoration of every original archive asset. GitHub Actions runs an authenticated Chromium browser end-to-end test covering sign-in, navigation, the staff assistant, weekly brief generation, and sign-out. This validates that tested path only, not every UI workflow.

## Current application workflows

- **Assistance intake:** create and review requests, search records, update workflow status and assignments, and export CSV.
- **Inventory:** create stock records, record receipts/distributions, preserve a movement ledger, and prevent negative stock with serialized SQLite transactions.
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
- The application runtime in `main.py` currently uses SQLite. PostgreSQL-native backup/restore tooling and S3 backup routing do not mean the application itself has completed a PostgreSQL runtime migration.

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

Run the same core checks locally:

```bash
python -m py_compile main.py scripts/backup_db.py scripts/restore_db.py scripts/pg_backup.py scripts/pg_restore.py scripts/s3_backup.py scripts/restore_s3_backup.py
node --check static/app.js
python -m unittest discover -s qa -p 'test_*.py' -v
python qa/auth_test.py
python qa/backup_test.py
python qa/concurrency_test.py
python qa/browser_e2e.py
pip-audit -r requirements.txt
```

GitHub Actions runs on pushes to `main` and on pull requests. The current `Harborlight CI` workflow installs dependencies and Chromium, validates Terraform formatting/configuration, audits Python dependencies, checks Python and JavaScript syntax, runs the API/security/backup/concurrency suites, and executes authenticated Chromium browser E2E. A green run applies only to the commit and test coverage shown in that run; it is not a production security certification.

## Remaining production blockers

1. Complete the application runtime migration to managed PostgreSQL, including schema compatibility, migrations, rollback, concurrency tests, and backup/restore integration. The existing PostgreSQL backup utilities alone do not complete this.
2. Implement organization-level tenant isolation before multi-organization use.
3. Independent security review, threat model, penetration testing, and remediation.
4. Durable/distributed login throttling, MFA, secure account recovery, session cleanup, and operational alerting.
5. Tamper-evident off-host audit retention and tested incident response.
6. Privacy/legal review: notice, consent/lawful basis, data minimization, retention, deletion/export, breach response, and vendor review.
7. Broader browser accessibility, mobile/responsive, cross-browser, and full CRUD E2E testing.
8. Outbound communications provider with explicit approval gates, recipient verification, delivery tracking, and opt-out handling. Until then, messages remain drafts/approval records only.
9. Monitoring, encrypted offsite backups, restore ownership, and documented operational support.
10. Reconcile the recovered original V2 archive against the reconstructed committed source and document intentional differences.

## AI and data safeguards

- AI mode defaults to local deterministic rules/templates. The current implementation does not send beneficiary text to a remote AI provider.
- Do not enable external AI processing of personal information without the nonprofit's documented approval, vendor review, and appropriate privacy safeguards.
- Triage is assistive only. Staff must verify details; the system must not decide eligibility or guarantee services.
- The weekly report is an operational summary of entered records, not independently verified impact.
- Use fictional data only until the production blockers are resolved.

## Repository layout

- `main.py` — FastAPI API, SQLite persistence, authentication, session/CSRF middleware, admin controls, audit trail, staff assistant, reporting.
- `static/` — browser application.
- `scripts/backup_db.py`, `scripts/restore_db.py` — encrypted SQLite backup/restore.
- `scripts/pg_backup.py`, `scripts/pg_restore.py` — PostgreSQL-native backup/restore utilities.
- `qa/` — API, auth, production guard, backup, concurrency, and browser tests.
- `.github/workflows/ci.yml` — automated CI gates.
