# Harborlight — preliminary threat model and security review packet

**Status:** Internal engineering assessment; not an independent security audit  
**Assessment date:** 2026-12-06  
**Scope:** Current application code, CI workflows, PostgreSQL tenant isolation, authentication, public intake, provider coordination, backups, and documented deployment procedures.

This document is a working threat model for engineering and an external reviewer. It does not certify the application, hosting environment, legal compliance, or readiness to process real beneficiary information.

## 1. System purpose and security objectives

Harborlight supports nonprofit assistance operations: public intake, staff case review, inventory/resource fulfillment, provider referrals, donor records, volunteer scheduling, communications, and audit reporting.

Primary security objectives:

1. Keep beneficiary, donor, volunteer, and provider data confidential within the authorized organization.
2. Preserve the integrity and traceability of case, inventory, donation, referral, and fulfillment changes.
3. Ensure only authenticated and appropriately authorized staff can access internal operations.
4. Prevent public intake users from accessing internal records or other submissions.
5. Prevent a compromised application runtime account from disabling PostgreSQL tenant isolation or altering schema controls.
6. Protect backup confidentiality and prove recoverability through isolated restore tests.
7. Minimize unnecessary disclosure to external providers and communication services.

## 2. Assets and data classification

| Asset | Classification | Main concern |
|---|---|---|
| Beneficiary identity, contact details, household information, needs, case notes | Highly sensitive | Exposure, misuse, excessive retention |
| Assistance requests, assessments, assignments, fulfillment history | Highly sensitive | Cross-tenant access, unauthorized modification |
| Donor identity and donation records | Sensitive financial/relationship data | Exposure, accounting integrity |
| Volunteer identity, contact details, shifts, attendance | Sensitive personal data | Exposure, misuse |
| Provider directory and referral records | Confidential operational data | Unauthorized disclosure or inaccurate referrals |
| User credentials, sessions, MFA secrets, recovery tokens | Restricted security data | Account takeover |
| Audit records and integrity keys | Restricted security data | Tampering, loss of accountability |
| PostgreSQL credentials, backup credentials, Fernet and KMS keys | Restricted secrets | Total data compromise |
| Encrypted backups and S3 object versions | Highly sensitive | Key loss, unauthorized restore, deletion |

## 3. Trust boundaries

1. **Public internet → public intake:** Anonymous visitors can load an organization-specific form and submit a limited assistance request. This is the largest unauthenticated input boundary.
2. **Browser → application:** Staff authenticate with password/session controls; state-changing API requests require CSRF validation.
3. **Application → PostgreSQL:** Production uses a restricted runtime role. Schema migration is a separate operator process and credential.
4. **Organization A ↔ Organization B:** PostgreSQL forced row-level security is the primary data isolation boundary for tenant-owned tables.
5. **Application → external provider:** Provider matching is advisory. Referral transmission and communication remain staff-controlled; drafts exclude beneficiary identifiers.
6. **Application → email provider:** Sending requires consent and administrator approval. SMTP acceptance is not proof of recipient delivery.
7. **GitHub Actions → AWS:** Backup automation uses an OIDC role, encrypted payloads, S3 versioning, and KMS. The workflow is disabled until configured.
8. **Production database → backup/recovery:** The backup login is a separate, highly sensitive read-only account that requires BYPASSRLS to include every tenant's records.

## 4. Threat analysis (STRIDE)

### Spoofing and account takeover

**Threats**
- Credential stuffing or password guessing.
- Theft or replay of session cookies.
- Password-reset abuse or account enumeration.
- Loss or compromise of an administrator's MFA device.

**Implemented controls**
- Authenticated sessions, secure cookie configuration, idle expiry, session revocation, CSRF checks.
- Database-backed account/IP login throttling.
- TOTP MFA, encrypted authenticator-secret storage, hashed one-time recovery codes.
- Email password recovery with hashed, short-lived, single-use tokens and non-enumerating responses.
- Production startup requires secure cookies and configured secrets.

**Residual risks**
- Production now requires administrator MFA enrollment before access to operational APIs; the organization must decide whether the same policy applies to all staff.
- A controlled offline administrator MFA recovery command is implemented with two distinct approver references, audit-chain verification, session revocation, target-account traceability, and mandatory re-enrollment. The nonprofit must still approve its independent identity-verification standard, name authorized approvers, and rehearse the procedure; email password recovery does not bypass MFA.
- Production SMTP, alerting, edge rate limits, and account-compromise response are not yet verified.

### Tampering and privilege escalation

**Threats**
- Staff or compromised application process alters another organization's records.
- A runtime database credential disables RLS or rewrites audit records.
- Unauthorized changes to schema, policies, triggers, or database roles.

**Implemented controls**
- PostgreSQL forced RLS on tenant-owned tables, with cross-organization integration tests.
- Production runtime role is checked for non-owner status, NOBYPASSRLS, no superuser/admin attributes, no inherited memberships, no schema CREATE, and no database/table/sequence ownership.
- Production startup is read-only and validates RLS policies, audit trigger, grants, and audit-chain integrity.
- Schema changes use a separate controlled migration credential.
- Audit table is protected by an append-only database trigger; the application runtime role receives SELECT/INSERT only.
- Inventory movement and fulfillment workflows have state/inventory invariants covered by tests.

**Residual risks**
- The separate roles still need to be provisioned in the actual production database.
- A privileged database owner or administrator can still alter database objects and data.
- Legacy data backfills and schema changes require controlled operator procedures and tested rollback.

### Repudiation and audit integrity

**Threats**
- A user disputes a case, donation, inventory, referral, or fulfillment action.
- A privileged operator changes audit records.
- Audit history is lost with the primary database.

**Implemented controls**
- Per-organization chained audit entries, append-only trigger, startup integrity verification, and administrator verification endpoint.
- Audit events record relevant workflow transitions and successful API access without storing full request/response payloads.

**Residual risks**
- Database-local hash chains do not protect against a privileged database owner rewriting both records and hashes.
- Off-host replication with independent retention/immutability and alerting is not yet configured.
- Audit retention and access-review policy require organizational approval.

### Information disclosure

**Threats**
- Cross-tenant access.
- Anonymous access to staff endpoints or other applicants' cases.
- Sensitive data exposed in provider emails, browser caches, logs, exports, or backups.
- Stored/reflected script injection through user-controlled fields.

**Implemented controls**
- Forced PostgreSQL RLS and cross-tenant tests.
- Internal API authentication; public intake endpoints are narrowly scoped and return only a reference/confirmation.
- Public intake requires server-validated notice acknowledgement, field limits, a honeypot, and database-backed keyed rate limiting.
- Provider email drafts exclude beneficiary identifiers and are not sent automatically.
- API responses use no-store/no-cache headers; production responses include CSP, HSTS, anti-framing, MIME, referrer, permissions, and cross-origin headers.
- Privacy export/redaction controls are administrator-gated.
- File uploads are not enabled in public intake.

**Residual risks**
- Production database encryption-at-rest, TLS enforcement, secret-manager integration, and backup-key custody must be verified in the chosen hosting account.
- Retention/deletion must account for backups, exports, email systems, and external providers; case redaction does not erase independent copies.
- A dedicated external application-security review should test stored/reflected XSS, authorization boundaries, and sensitive-data leakage.
- Privacy notice, lawful basis/consent, vendor terms, and data-subject procedures require legal/organizational review.

### Denial of service

**Threats**
- Public intake spam or automated login attempts.
- Expensive or repeated API requests.
- Malicious traffic through a reverse proxy that obscures client IP.

**Implemented controls**
- Database-backed login and public-intake rate limiting.
- Field size limits and honeypot on public intake.
- Production API no-store headers and readiness endpoint.

**Residual risks**
- Configure WAF/edge rate limiting, request/body limits, traffic alerts, and abuse response.
- Verify the hosting proxy passes the real client IP only from trusted proxy addresses. Do not blindly trust arbitrary X-Forwarded-For headers.
- Set database connection limits, worker limits, and operational alerts in the hosting environment.

### Elevation of privilege and supply chain

**Threats**
- Runtime database credential inherits owner/admin privileges.
- Dependency or GitHub Action compromise.
- Direct pushes bypass required review and CI checks.
- Secrets exposed through logs, workflow artifacts, or repository settings.

**Implemented controls**
- Separate migration/runtime role workflow and CI test using a non-owner NOBYPASSRLS account.
- Dependency vulnerability audit runs in CI.
- Bootstrap administrator passwords supplied to the schema initializer are not printed.
- AWS backup workflow uses OIDC rather than static AWS access keys.

**Residual risks**
- Verify branch protection/required checks, secret scanning, Dependabot alerts, and Actions permissions in repository settings. These settings could not be independently verified through the available repository integration.
- Review/pin third-party Actions to immutable commit SHAs where operationally practical.
- Bandit static Python security analysis now runs in CI at medium severity and high confidence thresholds. Broader SAST/DAST coverage and independent penetration testing remain pending.
- Review repository access, Actions secrets, environments, and deployment approvals before production.

## 5. Backup and recovery risks

**Implemented in code/CI**
- PostgreSQL custom-format dump workflow, application-level Fernet encryption, S3 SSE-KMS, bucket versioning, checksums, and read-back verification.
- Separate backup role is designed to be read-only but requires BYPASSRLS for complete multi-tenant dumps.
- Manual restore-drill workflow restores an exact S3 object version into disposable PostgreSQL 16 and verifies schema/data/audit integrity.
- Backup automation is disabled by default.

**Not yet proven in a real AWS account**
- Terraform now defines the private versioned S3 bucket, rotating KMS key, exact-repository/branch GitHub OIDC provider, and separate backup/restore IAM roles. The AWS resources have not yet been applied; CloudTrail review, retention approval, alerting, and a real backup/restore drill remain outstanding.
- A scheduled production backup has completed.
- An isolated restore drill has succeeded using an actual encrypted S3 object.
- Recovery time and recovery point objectives have been measured and approved.
- Fernet key and KMS key recovery/escrow procedures have been tested.

The backup role's BYPASSRLS privilege is an intentional exception and a high-value credential. It must not be reused by the application runtime or given write access.

## 6. Release-blocking residual risks

| Priority | Residual risk | Required evidence before release |
|---|---|---|
| P0 | Independent security review and penetration test | External report, remediation evidence, retest |
| P0 | Actual production PostgreSQL and role setup | Runtime/migration/backup roles provisioned and verified; TLS and encryption-at-rest confirmed |
| P0 | Privacy/legal/vendor review | Approved notice, consent/lawful basis, retention, deletion, incident response, vendor review |
| P1 | MFA and account recovery operations | Approve the identity-verification standard, name two authorized recovery approvers, and rehearse the implemented offline recovery command; decide whether to extend MFA to all staff |
| P1 | Production backup and restore | Real S3 backup plus isolated restore drill, measured RPO/RTO, key escrow |
| P1 | Off-host audit protection | Independent immutable audit export and alerting |
| P1 | Email delivery | Verified sender/domain, TLS, consent/approval tests, bounce/complaint/opt-out handling |
| P1 | WAF, proxy, monitoring, and alerting | Trusted proxy configuration, edge controls, operational alerts and named owners |
| P1 | Retention and deletion | Automated/operational retention schedule covering database, backups, exports, messages, and providers |
| P2 | Browser/accessibility coverage | Keyboard/screen-reader, mobile, cross-browser, and full CRUD E2E results |
| P2 | Repository supply chain | Required branch checks, secret scanning, Dependabot, Action pinning, SAST/DAST evidence |

## 7. Evidence currently available

- GitHub Actions CI: API regression, browser E2E, dependency audit, PostgreSQL 16 integration, tenant-isolation tests, backup/restore tests, and end-to-end operational workflow.
- Production configuration guard tests.
- Production runtime role smoke test proving a non-owner NOBYPASSRLS account can use the application but cannot disable RLS.
- Audit integrity and startup integrity tests.
- Deployment checklist: `DEPLOYMENT_CHECKLIST.md`.
- PostgreSQL migration/role runbook: `docs/DATABASE_MIGRATION.md`.
- Backup/recovery runbook: `docs/AWS_S3_BACKUPS.md` and `docs/OPERATIONS_BACKUP_RECOVERY.md`.

## 8. External reviewer scope

The independent reviewer should receive a controlled staging deployment with synthetic records and test accounts for at least two organizations. The review should explicitly test:

1. Cross-tenant reads/writes through every API route and direct database connection.
2. Authentication, MFA enrollment/enforcement, recovery, session revocation, CSRF, and role changes.
3. Public intake abuse, rate-limit correctness behind the production proxy, and enumeration resistance.
4. Stored/reflected XSS, injection, IDOR, mass assignment, request-size abuse, and cache leakage.
5. Database runtime role privileges, RLS policies, migration-role separation, backup-role restrictions, and audit tamper controls.
6. Sensitive data in logs, email drafts/sends, exports, backups, browser storage, and error responses.
7. Backup key recovery, exact-version restore, data integrity, and incident response.
8. Operational monitoring, alerting, access review, and secure deployment configuration.

**Release rule:** Do not process real beneficiary or donor data until P0 items are closed, P1 controls have named owners and approved operating procedures, and the independent reviewer has verified remediation.
