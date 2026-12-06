# Production deployment evidence register

**Purpose:** A controlled checklist for proving that the deployed Harborlight environment meets release gates. This template does not certify production readiness. Complete it with synthetic data and store sensitive evidence references in an access-controlled organizational system.

## Evidence handling rules

- Never enter passwords, API tokens, database URLs, encryption keys, beneficiary data, donor data, or raw sensitive logs here.
- Record evidence references (ticket IDs, restricted document IDs, sanitized report paths), not copies of secrets or personal records.
- Use UTC timestamps. Identify the operator and reviewer separately for high-risk controls.
- Mark an item complete only when evidence exists from the actual target environment. Repository code, passing CI, screenshots of configuration alone, and verbal assurances are not deployment evidence.
- Re-test after material infrastructure, provider, role, policy, or application changes.

## Release gates

| Gate | Required evidence | Owner | Status |
|---|---|---|---|
| Hosting and TLS | Provider, region, ingress diagram, TLS verification, direct-origin access test, rollback procedure | Infrastructure | Not started |
| Trusted proxy | Exact trusted proxy source/ranges, Uvicorn configuration, spoofed-header test, direct-origin denial, rate-limit evidence | Infrastructure/Security | Not started |
| PostgreSQL | Managed service/version, encryption-at-rest and TLS evidence, network restrictions, backup/PITR settings | Database | Not started |
| Database privileges | Separate migration/runtime/backup identities; runtime non-owner, NOBYPASSRLS, no superuser; grants and role-membership evidence | Database/Security | Not started |
| Tenant isolation | Deployed-role cross-tenant read/write denial tests covering requests, inventory, users, and all tenant-owned tables | Security/QA | Not started |
| Authentication | MFA policy, bootstrap/admin lifecycle, recovery/offboarding process, session revocation and throttling tests | Application operations | Not started |
| Secrets | Secret-manager inventory, access policy, rotation owners, separation of DB/AWS/Fernet/KMS credentials | Security | Not started |
| Public intake | Synthetic abuse/rate-limit tests through public ingress, WAF/body limits, notice acknowledgement, no anonymous internal API access | Application/Security | Not started |
| Backups | Successful encrypted PostgreSQL backup, S3 version ID, SSE-KMS evidence, read-back checksum, retention and access policy | Backup owner | Not started |
| Restore | Isolated restore from an actual S3 version, schema/data/tenant/audit verification, elapsed time, RPO/RTO result | Backup owner/QA | Not started |
| Audit retention | Off-host replication, independent immutable retention, alerting and access controls | Security/Operations | Not started |
| Email | Verified sending domain, TLS, SPF/DKIM/DMARC as applicable, consent/approval tests, bounce and delivery monitoring | Communications | Not started |
| Monitoring | Health/error/database/security dashboards, alert routes, thresholds, on-call ownership, test alert evidence | Operations | Not started |
| Incident response | Named roles, approved contacts, tabletop results, escalation and notification decision process | Organization lead | Not started |
| Privacy/legal | Approved notice, lawful basis/consent, minimization, retention/deletion/export, vendor review, notification analysis | Privacy/legal | Not started |
| Independent assessment | External threat-model review, penetration test scope/report, remediation evidence, retest sign-off | Security/organization lead | Not started |
| Accessibility and usability | Keyboard/screen-reader review, mobile/responsive and supported-browser tests, findings and remediation | QA/Product | Not started |
| Operational ownership | Named system, privacy, security, backup, and incident owners; staff training and support process | Organization lead | Not started |

## Environment record

- Environment name:
- Hosting provider / account:
- Region:
- Application release / Git commit:
- Deployment date (UTC):
- Database engine/version:
- Database role verification report:
- Public ingress / trusted proxy configuration reference:
- Secret manager reference (no secret values):
- Backup bucket and prefix:
- KMS key identifier (identifier only):
- Backup encryption-key escrow reference (never the key):
- Monitoring and alerting reference:
- Rollback release / procedure:
- Operator:
- Independent reviewer:

## Backup and recovery evidence

For each backup test, record:
- Run URL or restricted evidence ID:
- Run date/time (UTC):
- Source database environment:
- Backup object key and exact version ID:
- Encryption method and KMS key identifier:
- SHA-256 read-back verification result:
- Retention and deletion protection verified by:
- Restore target (isolated; never production for a drill):
- Restore start/end time and elapsed duration:
- Schema and row-count validation reference:
- Tenant-isolation test reference:
- Audit-chain validation reference:
- Observed recovery point and recovery time:
- Exceptions and corrective actions:

## Security assessment evidence

- Assessor organization and independence:
- Scope and exclusions:
- Test environment and dates:
- Authentication and authorization coverage:
- Tenant isolation coverage:
- Public intake and abuse coverage:
- File upload and injection coverage (if applicable):
- API and browser testing coverage:
- Infrastructure/proxy/cloud configuration coverage:
- Findings by severity:
- Remediation PRs/tickets:
- Retest results:
- Residual risk acceptance authority and date:

## Release decision

- All mandatory gates complete: Yes / No
- Open critical/high findings:
- Privacy/legal approval reference:
- Independent security review reference:
- Recovery drill approval reference:
- Executive/organization approver:
- Decision date (UTC):
- Decision: **Blocked / Approved for limited pilot / Approved for production**
- Scope, conditions, expiry/review date:

A production approval must identify the exact release commit and environment. Any material change to code, infrastructure, data flows, vendors, or access policy requires a documented reassessment. Until approved, use fictional records only.
