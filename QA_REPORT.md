# Harborlight QA report

**Verified PR #18 head:** `f0d53e7baad9c7a2baae98fa7629c153e8656826`  
**GitHub Actions run:** #197 — **SUCCESS**  
**Workflow run ID:** `47614298955`

## CI execution

The GitHub Actions workflow runs on pull requests and pushes to main. Run #197 passed all primary steps, including:

| Check | Result |
|---|---|
| Runtime dependency installation | Passed |
| PostgreSQL 16 service startup | Passed |
| Terraform formatting and validation | Passed |
| Python dependency vulnerability audit | Passed |
| Python and JavaScript syntax | Passed |
| API regression suite | Passed |
| Authentication and authorization | Passed |
| Encrypted SQLite backup/restore | Passed |
| Inventory concurrency | Passed |
| Authenticated Chromium browser E2E | Passed |
| PostgreSQL application runtime integration | Passed |
| SQLite migration and PostgreSQL backup/restore recovery | Passed |

## PostgreSQL and migration coverage

The PostgreSQL runtime integration test uses a real PostgreSQL 16 service in CI and exercises authentication, schema initialization, relational records, reporting, audit, and concurrent inventory stock changes.

The migration/recovery integration test uses fictional SQLite fixtures and a disposable PostgreSQL 16 database. It verifies:
- SQLite integrity and foreign-key preflight.
- Dry-run validation against an empty PostgreSQL target.
- Atomic rollback when PostgreSQL rejects invalid source data.
- Migration of all ten application tables and representative relationships.
- Generated-ID sequence reset.
- Refusal to run again against a non-empty target.
- Encrypted PostgreSQL custom-format backup and restore into a separate database.
- Restored record counts, data, and generated-ID sequence behavior.

The CLI migration requires explicit confirmation and a pre-migration encrypted backup file. It validates the backup's Fernet envelope, SQLite integrity, required tables, and table row counts before migration. The SQLite source is read-only and remains unchanged. All target inserts occur in one transaction.

## Functional coverage

- Assistance intake, status updates, and CSV export.
- Inventory, receipts/distributions, movement ledger, and concurrency protection.
- Staff/volunteer records and shift scheduling.
- Donor records and reporting.
- Message drafting and approval records (no outbound delivery provider).
- Staff assistant and weekly operational brief using local deterministic logic.
- Authentication, session handling, CSRF, role restrictions, and audit records.
- Authenticated Chromium sign-in, navigation, assistant, weekly brief, and sign-out.

All CI test records are fictional. The migration test resets only its explicitly designated disposable PostgreSQL service database.

## Scope and release limitations

**Development/pilot prototype only — not approved for real beneficiary or donor data.**

- The PR #18 migration tool and CI recovery test are implemented; no production SQLite database has been migrated.
- No managed PostgreSQL instance, Render service, production AWS S3 bucket, or KMS key has been provisioned by this CI.
- A hosting-specific production migration, cutover, recovery, and rollback drill remains outstanding.
- No organization/tenant isolation.
- Login throttling remains process-local.
- No MFA or self-service account recovery.
- Audit records are stored in the application database and are not tamper-evident or independently replicated.
- No actual email/SMS delivery provider.
- Browser E2E does not yet cover all CRUD flows, accessibility, mobile, or cross-browser behavior.
- The original recovered V2 archive still needs a deliberate reconciliation pass.
- Independent security, privacy, legal, accessibility, and operational reviews remain outstanding.

## Release decision

A green CI run verifies only the code paths exercised by that run. It is not a production security certification or permission to process real beneficiary information. Continue using fictional data until all security, privacy, operational, and deployment gates have been completed and independently reviewed.
