# Harborlight QA report

**Verified implementation:** organization-scoped PostgreSQL runtime (PR #20 merged), persistent login throttling and session lifecycle controls (PR #21 merged), with MFA and operator credential recovery in this PR.  
**Test environment:** GitHub Actions, PostgreSQL 16 service, fictional records only.

## Coverage added in this milestone

- Creates a default organization and backfills existing SQLite/PostgreSQL rows into it during application initialization.
- Adds organization ownership to users, sessions, requests, inventory, movements, people, shifts, donors, messages, and audit records.
- Enables and forces PostgreSQL row-level security on every tenant-owned table.
- Derives the tenant context from the authenticated user's organization for each request.
- Restricts user and session lookup bypass to the authentication lookup path; ordinary authenticated requests are scoped.
- Reapplies RLS safely on application restart and backfills legacy null organization IDs before enabling policies.
- Extends the SQLite-to-PostgreSQL migration to include organizations and organization ownership.
- Migration temporarily disables tenant RLS within its own PostgreSQL transaction for complete preflight/import, then restores and forces the policies before commit. A failure rolls back the DDL and imported rows together.
- Updates encrypted SQLite backup/restore validation to require the organization table.

## Required integration checks

- Existing PostgreSQL runtime regression coverage: auth, intake, staff/shifts, inventory, concurrent movements, donors, reports, and audit.
- Cross-tenant access test: create a second organization and admin; verify it cannot read the first organization's request; verify the first organization cannot read or mutate the second organization's request, see its inventory, or list its administrator.
- Migration test: all eleven tables, default organization assignment for legacy null ownership, transactional rollback, dry run, non-empty target refusal, sequence reset, encrypted backup/restore.
- SQLite regression and encrypted backup/restore suites remain enabled.

## Authentication hardening added after the tenant-isolation milestone

- Replaces process-local login throttling with database-backed account and IP buckets.
- Bucket identifiers are HMAC-SHA256 values; raw account names and IP addresses are not stored in the rate-limit table.
- Separate configurable account and IP thresholds are enforced with atomic upserts, so PostgreSQL workers share state.
- Integration tests verify account lockout, IP password-spraying limits, and lockout persistence across process restart.
- Production requires a unique `LOGIN_RATE_LIMIT_SECRET` of at least 32 characters. Edge/WAF protections and alerting remain separate operational requirements.
- Sessions use an absolute expiry, configurable idle expiry, per-user session versions, hashed token/IP/user-agent fingerprints, and revoke-all/password-change invalidation.
- TOTP MFA secrets are encrypted at rest with a stable Fernet `MFA_ENCRYPTION_KEY`; MFA login requires a current authenticator code or an unused high-entropy recovery code.
- Recovery codes are stored as hashes and consumed once. The account security UI supports enrollment and disablement.
- Operator credential recovery resets password and MFA, revokes every session, and writes an audit event without requiring the application MFA encryption key; delivery of the temporary password remains an out-of-band operator responsibility.
- Production startup fails closed if the rate-limit secret or valid MFA Fernet key is missing.

## Operational boundaries

- SQLite is single-organization local development only. Tenant isolation is enforced by PostgreSQL RLS.
- Organization creation and onboarding remain operator-managed; there is no self-service organization administration UI yet.
- Email addresses are globally unique across organizations.
- The migration command must run using a controlled PostgreSQL table-owner migration credential so it can disable RLS only inside its transaction. Runtime credentials must not be superuser or BYPASSRLS.
- A production role-separation review, live multi-tenant penetration test, managed database provisioning, migration/cutover drill, off-host audit integrity, operational monitoring, and independent security/privacy review remain release gates. Self-service email account recovery is not implemented; recovery is operator-managed.

**Not approved for real beneficiary or donor data.** All automated tests use fictional records. Passing CI is not a security certification or production authorization.
