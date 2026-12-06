# QA report — current main branch

**Verified main commit:** `53e350dedc6b30b89a60e2864bdeeadd63f6fcbf`  
**GitHub Actions:** Harborlight CI run **#187** — **SUCCESS**  
**Workflow run ID:** `47600134090`

## CI execution model

The workflow in `.github/workflows/ci.yml` runs automatically for pull requests and pushes to `main`. Run #187 executed all 17 job steps successfully, including dependency installation, Chromium setup, Terraform formatting/validation, dependency audit, syntax checks, API tests, authentication/authorization, encrypted backup/restore, inventory concurrency, and authenticated Chromium browser E2E.

This is CI running directly in GitHub Actions against the repository commit. It is not a claim that production hosting, AWS resources, or a live PostgreSQL service have been provisioned.

## Verified checks

| Check | Result |
|---|---|
| Runtime dependency installation | Passed |
| Chromium installation | Passed |
| Terraform formatting | Passed |
| Terraform validation | Passed |
| `pip-audit -r requirements.txt` | Passed |
| Python compilation | Passed |
| JavaScript syntax | Passed |
| API regression suite | Passed |
| Production configuration guard tests | Passed |
| Authentication / authorization integration | Passed |
| Encrypted backup / restore integration | Passed |
| Inventory concurrency integration | Passed |
| Authenticated Chromium browser E2E | Passed |
| Overall GitHub Actions workflow | **Passed** |

## Functional coverage represented by tests

- Intake creation, workflow updates, validation, and CSV export.
- Inventory creation, stock receipts/distributions, ledger integrity, nonnegative stock, and concurrent decrements.
- Volunteer/staff records, shift creation, and overlapping-shift rejection.
- Donor records and aggregate reporting.
- Local triage and message drafting/approval records.
- Live database-backed staff assistant and weekly operational summary.
- Admin bootstrap, sign-in, session revocation, password changes, CSRF enforcement, staff/admin role restrictions, and audit events.
- Fernet-encrypted database backup, authenticated decryption, schema/integrity checks, restore, rollback handling, and wrong-key rejection.
- PostgreSQL-native backup/restore utility tests and S3 backup integration tests.
- Terraform formatting and validation for the AWS backup infrastructure.
- Chromium sign-in, navigation, staff assistant, weekly brief, and sign-out.

All automated application test data is fictional. Database tests use temporary test databases and mocked cloud services where applicable.

## Important implementation boundary

The FastAPI application in `main.py` still uses SQLite at runtime. PostgreSQL-native backup/restore utilities and `DATABASE_URL` routing in S3 backup scripts do **not** establish that the application itself supports PostgreSQL. A complete application database abstraction, PostgreSQL runtime implementation, migration/rollback path, and PostgreSQL integration tests remain a major engineering milestone.

## Remaining release limitations

**Development/pilot prototype only — not approved for real beneficiary or donor data.**

- The original recovered V2 archive has not been restored byte-for-byte. The repository contains a reconstructed application implementation with the principal workflows and controls described above. Original archive UI/assets and code still require deliberate reconciliation.
- Login throttling is process-local; it is not a durable distributed rate limiter.
- No MFA or self-service account recovery.
- Audit events are stored in the same SQLite database; the log is not tamper-evident or independently replicated.
- No organization/tenant isolation.
- No actual email/SMS delivery provider. Message approval is a recorded human approval, not a transmission.
- Staff assistant and weekly brief use deterministic local logic; no external AI provider is enabled by default.
- Browser E2E covers a principal login/report workflow, not full accessibility, mobile, cross-browser, or all CRUD screens.
- Independent security, privacy, legal, accessibility, and operational reviews remain outstanding.

## Cloud and deployment status

The repository contains S3 backup code, IAM/bucket policy templates, and Terraform infrastructure definitions. CI validates the Terraform configuration but does not apply it. No live AWS S3 bucket, KMS key, IAM workload identity, managed PostgreSQL service, or production web host has been provisioned or live-tested in this workflow.

A live deployment smoke test, scheduled offsite backups, restore drill, monitoring/alerts, production secret configuration, and rollback exercise remain outstanding.

## Release decision

CI is green for the verified main commit and its covered regression paths. This is evidence of automated test stability, not a production security certification or authorization to process real beneficiary information. Continue using fictional data until the remaining security, privacy, database, and operational release gates are completed.
