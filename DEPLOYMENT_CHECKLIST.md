# Deployment checklist — release approval blocked

The current committed build has baseline authentication, CSRF protection, admin/staff roles, audit events, encrypted backup/restore tooling, and passing API/security/browser CI. It remains a development/pilot prototype. A green CI run does not authorize production processing of real beneficiary or donor information.

## Verified in GitHub Actions
- [x] Application source and static UI committed.
- [x] Production Docker image runs as a non-root user, uses an exec-started Uvicorn process, exposes database readiness through a container health check, and builds in CI.
- [x] Dependency vulnerability audit passes.
- [x] Bandit static Python security analysis runs in CI with medium severity and high confidence thresholds.
- [x] Python and JavaScript syntax checks pass.
- [x] API regression suite passes.
- [x] Authentication, session revocation, CSRF, role restrictions, and production configuration tests pass.
- [x] Encrypted backup/restore, schema/integrity validation, wrong-key rejection, and restore safety tests pass.
- [x] Concurrent inventory movements preserve nonnegative stock.
- [x] Authenticated Chromium E2E covers login, navigation, staff assistant, weekly brief, and sign-out.
- [x] PostgreSQL application runtime is exercised against PostgreSQL 16 in CI.
- [x] SQLite-to-PostgreSQL migration utility, encrypted pre-migration backup gate, verification manifest, and rollback runbook are implemented.
- [x] CI verifies migration atomicity, all application table copies, foreign-key relationships, sequence reset, and encrypted PostgreSQL backup/restore.
- [x] PostgreSQL forced row-level security scopes tenant-owned records by the authenticated user's organization.
- [x] Application startup no longer disables RLS on already-protected tenant tables during schema initialization. Legacy data backfills must be handled through a controlled migration.
- [x] Production application startup is read-only and validates database role privileges, forced RLS, policy presence, audit trigger, and audit-chain integrity without running schema DDL.
- [x] Production and staging environment aliases normalize to strict production mode; unknown APP_ENV values fail closed.
- [x] HSTS, CSP, frame, MIME, referrer, permissions, and cross-origin response headers apply to normal and early authentication-error responses.
- [x] Configured bootstrap administrator passwords are no longer printed to application logs.
- [x] PostgreSQL integration tests verify that a second organization cannot read or modify the first organization's requests, inventory, or user list.
- [x] Documentation reflects the current committed source.

## Mandatory before real-data use or production release
- [x] Internal preliminary threat model and external-review packet documented in docs/THREAT_MODEL.md.
- [ ] Independent threat model validation, security review, penetration test, and remediation by a qualified external reviewer.
- [x] Enforce TOTP MFA enrollment for every administrator in production before access to operational APIs; retain encrypted authenticator-secret storage and one-time hashed recovery codes.
- [x] Build email password recovery with non-enumerating responses, hashed 20-minute single-use tokens, account/IP throttling, session revocation, and transaction audit events.
- [x] Implement a controlled offline administrator MFA recovery command with session revocation, audit-chain verification, and mandatory re-enrollment; PostgreSQL integration tests exercise the flow. See `docs/ADMIN_MFA_RECOVERY.md`.
- [ ] Approve the organization's identity-verification method, assign two distinct recovery approvers and backups, and rehearse the offline MFA recovery procedure before production.
- [x] Replace process-local login throttling with database-backed account/IP rate limits; SQLite persists local attempts and PostgreSQL shares limits across workers. Tests cover lockout persistence across process restart and separate account/IP buckets.
- [ ] Configure production `LOGIN_RATE_LIMIT_SECRET`, edge/WAF controls, monitoring, and alerting.
- [ ] Configure Uvicorn `FORWARDED_ALLOW_IPS` with only the hosting provider's verified ingress proxy ranges; test spoofed forwarded headers and prevent direct public access to the app service. See `docs/PROXY_AND_EDGE_SECURITY.md`.
- [x] Add `/api/health/ready` database readiness and administrator-only operations status checks. The status panel reports configuration only; it does not prove a recent backup or successful restore.
- [ ] Configure a verified transactional SMTP sender with TLS and canonical HTTPS `APP_BASE_URL`; monitor delivery failures and test recovery emails before launch.
- [x] Add per-organization SHA-256 chained audit records, database-enforced append-only triggers, legacy audit-chain backfill, and an administrator integrity-verification endpoint.
- [ ] Replicate audit records off-host with independent retention/immutability controls; database-local hash chains do not protect against a privileged database owner rewriting the database and chain.
- [x] Build the end-to-end request workflow: intake, review, recorded assessment, staff/volunteer assignment, stock reservation, fulfillment/service-only completion, cancellation release, and event timeline; automated API tests cover state and inventory invariants.
- [x] Internal privacy data map and legal review worksheet documented in docs/PRIVACY_DATA_MAP.md.
- [ ] Complete nonprofit privacy/legal review: notice, consent/lawful basis, minimization, retention, deletion/export, incident response, and vendor review.
- [x] Production startup now fails closed unless a PostgreSQL DATABASE_URL is supplied, demo seeding is disabled, and a dedicated 32-character public-intake rate-limit secret is configured.
- [ ] Provision managed PostgreSQL and perform the operator-run migration/cutover using a real encrypted backup; verify recovery and rollback in the target hosting environment.
- [ ] Build and review organization provisioning/onboarding and lifecycle administration; the current first-organization bootstrap and additional organization setup are operator-managed.
- [x] Implement separate PostgreSQL schema-migration and restricted runtime-role workflows; CI verifies production startup with a non-owner, NOBYPASSRLS runtime role that cannot disable tenant RLS.
- [ ] Provision those separate roles in the actual production database, store credentials separately, and verify that the hosted application uses only the runtime login.
- [ ] Complete broader browser accessibility, mobile/responsive, cross-browser, and full CRUD E2E testing.
- [x] Add administrator-only email delivery for approved drafts, verified recipient opt-in/opt-out records, hashed consent identifiers, and SMTP acceptance logging. SMS, bounce/webhook processing, and self-service unsubscribe remain unimplemented.
- [x] Add database readiness and administrator operations-status endpoints, a daily encrypted S3 backup workflow (disabled by default), and a manual restore drill into disposable PostgreSQL with audit-chain verification.
- [x] Define Terraform-managed GitHub OIDC federation with exact repository/branch trust and separate backup-write and restore-read roles; see `infra/aws/terraform/README.md`.
- [ ] Provision the Terraform AWS resources in the chosen account, configure repository variables/secrets, enable the scheduled workflow, and confirm successful backup runs.
- [ ] Provision the separate PostgreSQL backup LOGIN with BYPASSRLS and SELECT-only grants; verify it has no write, DDL, ownership, or inherited role privileges.
- [ ] Run and document the isolated restore drill against a real S3 backup; establish failure alert ownership, offsite key escrow, retention review, and operational rollback procedures.
- [ ] Reconcile the recovered original V2 archive against the reconstructed committed source and document any intentional differences.


- [ ] Assign named incident-response roles and approve restricted escalation contacts; rehearse the procedure and retain the exercise record outside this repository. See `docs/INCIDENT_RESPONSE.md`.
- [ ] Complete the production evidence register with actual target-environment evidence and independent review; repository CI is not a substitute. See `docs/PRODUCTION_EVIDENCE_REGISTER.md`.

## Deployment constraints
- Render account and browser provisioning functionality are not part of this task.
- Do not use real beneficiary/donor records during testing.
- Do not expose a local development server publicly.
- Keep `AUTH_DISABLED=false`, `COOKIE_SECURE=true`, `MFA_REQUIRED_FOR_ADMINS=true`, and `SEED_DEMO_DATA=false` in the web runtime. Supply a unique `ADMIN_PASSWORD` (16+ characters) only to the one-shot schema initialization job, not the application service.
- Store `BACKUP_ENCRYPTION_KEY` separately from database and backup storage.
- Do not enable remote AI processing of personal information without explicit organizational approval and vendor/privacy review.

## Current decision

**Not approved for production.** The current branch has a passing automated test pipeline, but production authorization depends on the unchecked security, privacy, scale, and operational requirements above.
