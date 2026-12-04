# QA report — current committed repository

**Latest tested application commit:** `f8a25e93391f4a31f6fcf8109a704f4271e500fd`  
**GitHub Actions run #149:** [Harborlight CI — SUCCESS](https://github.com/OKAYMIMOT/harborlight-nonprofit-ops/actions/runs/47427645556)  
**Note:** This is the application commit tested by CI. Later documentation-only edits do not change the tested application code.

## Verified checks

| Check | Result |
|---|---|
| Runtime dependency installation | Passed |
| `pip-audit -r requirements.txt` | Passed |
| Python compilation | Passed |
| JavaScript syntax | Passed |
| API regression suite | Passed |
| Production configuration guard tests | Passed |
| Authentication / authorization integration | Passed |
| Encrypted backup / restore integration | Passed |
| Concurrent inventory movement test | Passed |
| Authenticated Chromium browser E2E | Passed |
| Overall GitHub Actions workflow | **Passed** |

### Functional coverage

- Intake creation, workflow updates, validation, and CSV export.
- Inventory creation, stock receipts/distributions, ledger integrity, nonnegative stock, and concurrent decrements.
- Volunteer/staff records, shift creation, and overlapping-shift rejection.
- Donor records and aggregate reporting.
- Local triage and message drafting/approval records.
- Live database-backed staff assistant and weekly operational summary.
- Admin bootstrap, sign-in, session revocation, password changes, CSRF enforcement, staff/admin role restrictions, and audit events.
- Fernet-encrypted database backup, authenticated decryption, schema/integrity checks, restore, rollback handling, and wrong-key rejection.
- Chromium sign-in, navigation, staff assistant, weekly brief, and sign-out.

All test data is fictional. CI uses disposable temporary SQLite databases and a disposable PostgreSQL 16 service; no production database is used.

## Remaining release limitations

**Development/pilot prototype only — not approved for real beneficiary or donor data.**

- The original recovered V2 archive has not been restored byte-for-byte. The repository contains a reconstructed application implementation with the principal workflows and controls described above. Original archive UI/assets and code still need a deliberate reconciliation pass.
- Login throttling is process-local; it is not a durable distributed rate limiter.
- No MFA or self-service account recovery.
- Audit events are stored in the same SQLite database; the log is not tamper-evident or independently replicated.
- SQLite is single-instance/local-first; managed PostgreSQL and organization-level tenant isolation are required before multi-organization or scaled deployment.
- No actual email/SMS delivery provider. Message approval is a recorded human approval, not a transmission.
- Staff assistant and weekly brief use deterministic local logic; no external AI provider is enabled by default.
- Browser E2E now covers sign-in, navigation, staff assistant, weekly brief, volunteer creation, assistance intake, resource reservation, delivery scheduling, delivery completion, request closure, and sign-out. Accessibility, mobile, cross-browser, and broader CRUD coverage remain outstanding.
- Independent security, privacy, legal, accessibility, and operational reviews remain outstanding.

## Assistance fulfillment workflow — PR #11

- Added request event history beginning at intake and recording staff assignment/triage, resource reservations, delivery scheduling, delivery progress, completion, and cancellation.
- Added reservation records that distinguish on-hand stock from reserved/available stock. Inventory adjustments cannot consume stock already reserved for an open request.
- Added transactional resource reservation with SQLite write serialization and PostgreSQL row locks; concurrent requests cannot reserve more stock than is available.
- Added delivery assignment and scheduling with conflict checks against other deliveries and volunteer/staff shifts. Assignment checks lock the team-member row in PostgreSQL.
- Completing a delivery atomically consumes active reservations, writes inventory ledger movements, records the outcome, and marks the request Fulfilled. Direct request edits cannot bypass this completion step.
- Cancelling a request releases its reservations and cancels active deliveries. Failed deliveries remain open for follow-up.
- Added browser controls for staff assignment, resource reservation, delivery scheduling, and delivery outcome updates.
- Added SQLite end-to-end workflow regression and PostgreSQL integration coverage for the fulfillment lifecycle.
- GitHub Actions run #149 (ID 47430247390): **SUCCESS**. The end-to-end fulfillment test, PostgreSQL migration/application/fulfillment integration, API regression, authentication, backup/restore, inventory concurrency, Terraform validation, dependency audit, syntax checks, and authenticated Chromium browser E2E, including the full fulfillment journey, all passed.

PR #11 remains draft and is based on PR #10's PostgreSQL branch. PR #10 in turn depends on PR #9. The changes are tested in CI but are not merged into main or deployed. Continue using fictional data only.

## Release decision

CI is green for the tested commit. This is evidence of regression stability for the covered workflows, not a production security certification or permission to process real beneficiary information. Continue using fictional data until the outstanding review and operational controls are completed.

## AWS S3 backup milestone — pull request #9

- Added Fernet-encrypted SQLite backup upload to S3 using SSE-KMS and required bucket versioning.
- Upload verification checks server-side encryption, configured KMS key, object SHA-256 metadata, version ID, and full read-back digest.
- Restore supports an exact S3 version and validates the downloaded SHA-256 before existing Fernet and SQLite validation/rollback logic.
- Added least-privilege IAM and bucket policy templates, lifecycle configuration, and operating/staging runbook.
- Mocked S3 tests cover successful upload/restore, disabled versioning, interrupted upload exception, wrong KMS key, corrupted read-back/download, and missing encryption/checksum metadata.
- GitHub Actions run 47401707430: **SUCCESS** (dependency audit, syntax, API regression including S3 tests, auth, backup/restore, concurrency, Chromium E2E).

This is code/CI verification only. No live AWS account resources, S3 bucket, KMS key, IAM role, scheduler, monitoring/alerts, or AWS integration test have been provisioned. The pull request remains unmerged pending AWS configuration and review. Do not use real beneficiary/donor data.

## AWS backup infrastructure-as-code verification — PR #9

- Terraform module added for private S3 bucket, all Block Public Access controls, ACL-disabled bucket ownership, versioning, dedicated rotating KMS key, TLS/KMS bucket policy, lifecycle retention, and least-privilege runtime IAM policy.
- KMS IAM use is constrained to S3 in the configured region and the Harborlight bucket encryption context.
- Terraform formatting and validation are now included in CI.
- GitHub Actions run #114 (ID 47403412913): **SUCCESS**. Terraform formatting, Terraform validation, dependency audit, Python/JS syntax, API regression tests, authentication/authorization, encrypted backup/restore tests, inventory concurrency, and authenticated Chromium E2E all passed.
- A prior run #112 failed only on Terraform formatting; the exact formatting issue was corrected and the subsequent run #114 passed.

No Terraform apply was performed and no AWS account resources were created. AWS account ID, region, globally unique bucket name, hosting provider workload identity, and credentials/authorization are not connected to this environment. Live AWS staging tests, scheduling, monitoring/alerts, and independent security/privacy review remain release gates. Continue fictional data only.
