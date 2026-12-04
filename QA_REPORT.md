# QA report — current committed repository

**Verified commit:** `0ebe6d6522ea24b2ac5d27324493e6ef714312f1`  
**GitHub Actions run:** [Harborlight CI — SUCCESS](https://github.com/OKAYMIMOT/harborlight-nonprofit-ops/actions/runs/47399821510)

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

All test data is fictional and all database tests use temporary SQLite files.

## Remaining release limitations

**Development/pilot prototype only — not approved for real beneficiary or donor data.**

- The original recovered V2 archive has not been restored byte-for-byte. The repository contains a reconstructed application implementation with the principal workflows and controls described above. Original archive UI/assets and code still need a deliberate reconciliation pass.
- Login throttling is process-local; it is not a durable distributed rate limiter.
- No MFA or self-service account recovery.
- Audit events are stored in the same SQLite database; the log is not tamper-evident or independently replicated.
- SQLite is single-instance/local-first; managed PostgreSQL and organization-level tenant isolation are required before multi-organization or scaled deployment.
- No actual email/SMS delivery provider. Message approval is a recorded human approval, not a transmission.
- Staff assistant and weekly brief use deterministic local logic; no external AI provider is enabled by default.
- Browser E2E covers the principal login/report workflow, not full accessibility, mobile, cross-browser, or all CRUD screens.
- Independent security, privacy, legal, accessibility, and operational reviews remain outstanding.

## Release decision

CI is green for the tested commit. This is evidence of regression stability for the covered workflows, not a production security certification or permission to process real beneficiary information. Continue using fictional data until the outstanding review and operational controls are completed.
