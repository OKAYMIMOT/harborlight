# Harborlight privacy data map and review worksheet

**Status:** Preliminary engineering inventory for privacy/legal review; not a privacy policy, legal opinion, or compliance certification.  
**Last reviewed:** 2026-12-06

This document identifies the personal and operational data currently represented in the application. The nonprofit must confirm the actual data it intends to collect, the purposes and lawful basis for each use, applicable jurisdictions, retention periods, individual rights, vendor terms, and notification duties with its privacy/legal lead.

Do not enter real beneficiary, donor, or volunteer information in this repository or in development/test environments.

## 1. People and data categories

| Data subject | Data currently represented | Purpose in the application | Access |
|---|---|---|---|
| Applicant / beneficiary | Name, phone, email, household size, assistance need, urgency, free-text notes | Receive and assess an assistance request; coordinate support and record fulfillment | Authorized staff in the same organization; administrators |
| Applicant / beneficiary | Request reference, status, assignment, follow-up date, assessment result/notes, inventory allocation, fulfillment timeline | Case administration and service traceability | Authorized staff in the same organization; administrators |
| Applicant / beneficiary | Provider referral status, referral notes/outcome, follow-up schedule and outcome | Coordinate external service referrals and verify completion | Authorized staff in the same organization; administrators |
| Donor | Name, donor type, email, phone, contribution description, amount, last-gift information, notes | Maintain donor relationships and donation acknowledgements | Authorized staff in the same organization; administrators |
| Donor | Receipt reference, donation type/value/currency, payment method, received date, restricted purpose, in-kind description, acknowledgement status/note | Donation accounting and acknowledgement workflow | Authorized staff in the same organization; administrators |
| Volunteer / staff contact | Name, role, email, phone, availability, status, skills | Staff/volunteer directory and scheduling | Authorized staff in the same organization; administrators |
| Volunteer | Shift date/time/location, assignment, attendance status, check-in/out times, notes | Scheduling and attendance administration | Authorized staff in the same organization; administrators |
| External service provider contact | Provider name, contact name/email/phone, website, services, service areas, eligibility notes, referral instructions | Maintain a local provider directory and coordinate referrals | Authorized staff in the same organization; administrators |
| User / staff account | Email, role, active status, password hash, session version | Authentication, authorization, account administration | User and authorized administrators; application services |
| User / staff account | Encrypted TOTP secret, MFA-enabled flag, hashed recovery codes, hashed reset tokens, session token hash, CSRF token, expiry | MFA, account recovery, session security | Application service; limited account/admin functions |
| User / staff account | Hashed IP/user-agent identifiers, login throttling counters, timestamps | Abuse prevention and security monitoring | Application service; limited operational access |
| Staff / system activity | Actor ID, action, detail, timestamp, organization ID, hash-chain fields | Accountability and audit verification | Authorized administrators and application service |

Free-text fields (case notes, assessment notes, referral notes, donation notes, volunteer notes) can unintentionally contain more sensitive information than their labels imply. Train staff not to enter government identifiers, bank/card data, passwords, detailed medical records, or unrelated sensitive information.

## 2. Collection points and data flows

### Public beneficiary intake
- Anonymous applicant opens an organization-specific public intake page.
- The form collects name, need, household size, and at least one contact method, with optional urgency and limited notes.
- The server validates field lengths, contact details, privacy-notice acknowledgement, honeypot, and database-backed rate limit.
- A valid request is written to the organization's case queue and a fulfillment timeline entry is created.
- The applicant receives only a reference number and generic confirmation; no case record or other applicant information is returned.
- File uploads are not enabled.
- The notice instructs applicants not to submit government identifiers, financial account details, passwords, or medical records.

### Staff and administrative workflows
- Authenticated staff create, assess, assign, and update requests; manage inventory; coordinate provider referrals; record donations; and schedule volunteers.
- PostgreSQL forced RLS scopes tenant-owned records by organization. Production runtime startup checks the policy and role configuration.
- Administrator privacy controls support per-record export and redaction. Redaction does not erase independent copies in backups, exports, messages, or external systems.

### AI processing
- The current staff assistant uses deterministic local rules/templates and database aggregates.
- The default AI mode is local. The current implementation does not send beneficiary text to a remote AI provider.
- Do not add or enable a remote AI provider for beneficiary/case data without a separate data-flow assessment, vendor review, contractual approval, and explicit organizational authorization.

### Email and external providers
- Provider matching is advisory. Staff must verify provider suitability, eligibility, service area, and availability.
- Provider referral records and generic email drafts are maintained internally. Drafts exclude beneficiary names and contact details and are not sent automatically.
- Outbound email is consent-gated and requires administrator approval. Production sender verification, delivery monitoring, bounce/complaint handling, and opt-out procedures remain to be completed.
- Password recovery emails contain a short-lived, single-use reset link for a staff account. The SMTP provider receives the account email address and reset URL.
- Any future transmission of beneficiary-specific details to providers requires a separate privacy review, minimum-necessary rules, authorization, and a secure transfer method.

### Backups and infrastructure
- Production backup design uses a dedicated PostgreSQL backup login, a full database dump, application-level Fernet encryption, S3 SSE-KMS, object versioning, checksums, and a read-back verification.
- The backup contains the full application database, including all organizations. The backup role requires BYPASSRLS for complete multi-tenant dumps and is a highly sensitive credential.
- The actual AWS bucket, KMS key, OIDC role, schedule, retention, alerts, and live restore drill must be provisioned and verified by the organization.
- GitHub repository/Actions metadata and cloud provider audit logs may contain operational/security metadata; they should not contain beneficiary records or secret values.

## 3. Storage and security controls

| Data store / system | Data held | Current control | Deployment verification still required |
|---|---|---|---|
| PostgreSQL | Application records and credentials | Forced tenant RLS; separate migration and runtime role workflow; append-only audit trigger; TLS connection configuration | Actual managed service encryption-at-rest, TLS enforcement, network restrictions, role provisioning, backups/PITR |
| SQLite | Local development/test records only | Local single-organization development mode | Must not be used for production |
| Browser session | Session cookie, CSRF cookie, UI state | HttpOnly/Secure/SameSite session cookie in production; CSRF header; API no-store headers | Browser/device testing, supported-browser review, CSP validation |
| SMTP provider | Staff account recovery email; approved outbound messages | TLS configuration, single-use reset tokens, consent/approval gates | Sender-domain authentication, vendor terms, delivery monitoring, retention and region |
| AWS S3/KMS | Encrypted full database backups | Private/versioned bucket design, SSE-KMS, Fernet envelope, checksums, exact-version restore tooling | Actual resource configuration, IAM/OIDC policy, key custody/escrow, retention, immutable logging, real restore |
| GitHub | Source code, CI results, deployment metadata | Private repository, restricted Actions permissions, OIDC design | Branch protection, required checks, repository access review, secret scanning, environment approvals |

## 4. Data minimization and retention

The application enforces input limits and asks applicants to provide only information needed to understand their request. The organization must still define the minimum necessary fields for its service model and train staff on appropriate notes.

**No retention periods are set by this engineering inventory.** The nonprofit must approve a schedule for each record class, considering:
- Service delivery and case follow-up needs.
- Grant/funder and accounting obligations.
- Applicable privacy, charity, employment, tax, and recordkeeping rules.
- Legal holds, complaints, safeguarding incidents, and audit requirements.
- The impact of retention on beneficiaries and other data subjects.

The schedule must cover:
- Active and closed assistance requests, assessments, notes, and fulfillment timelines.
- Provider directory and referral records.
- Donor, donation, acknowledgement, and receipt records.
- Volunteer/staff contact and attendance records.
- User accounts, sessions, login-rate-limit metadata, MFA and password-reset artifacts.
- Messages, delivery attempts, consent records, and provider communication logs.
- Audit records, exports, application logs, and support/incident records.
- Database backups, S3 object versions, local copies, and offsite archives.

Deletion/redaction must be coordinated across the primary database, backups and backup expiry, exports, email systems, and any authorized external recipient. A case redaction operation is not equivalent to erasure from every copy.

## 5. Individual rights and privacy operations

Before launch, define how the organization will:
- Receive and authenticate access, correction, deletion, objection, or other applicable requests.
- Verify the authority of a family member or representative submitting an intake request on someone else's behalf.
- Handle minors or applicants who may lack capacity, if relevant to the service.
- Explain that submitting a request does not guarantee assistance or establish eligibility.
- Export records and provide a response within applicable time limits.
- Apply legal holds and document reasons when a request cannot be fulfilled.
- Record and review administrator export/redaction activity.
- Handle complaints, suspected misuse, and requests from external agencies.

The current administrator privacy center supports per-record export and redaction. The organization must approve the process, access roles, identity verification, response timelines, exceptions, and backup-copy handling.

## 6. Vendor and cross-border review

Complete a vendor register before using real information. At minimum, identify:
- Hosting provider and region.
- Managed PostgreSQL provider and region.
- SMTP/transactional email provider and processing region.
- AWS account, S3 region, KMS key, CloudTrail, and support access.
- GitHub repository/Actions processing and access.
- Any future analytics, AI, customer support, monitoring, or file-storage provider.

For each vendor, record purpose, data categories, processing location, subprocessors, security controls, retention/deletion, breach notification terms, support access, encryption, contract/DPA status, and whether the vendor may use submitted data for its own purposes.

## 7. Decisions required from the nonprofit and privacy/legal lead

| Decision | Current state |
|---|---|
| Controller/organization responsible for each data flow | Not approved |
| Lawful basis and consent language for each collection/use | Legal review required |
| Approved public intake privacy notice and notice versioning | Draft notice exists; legal/organizational approval required |
| Minimum necessary intake fields and free-text guidance | Review required |
| Retention periods and automated/manual deletion procedures | Not set |
| Legal holds and backup expiry after deletion/redaction | Procedure required |
| Staff roles and least-privilege access policy | Application roles exist; organizational policy required |
| Whether MFA applies to all staff in addition to administrators | Production enforces admin MFA; staff policy decision open |
| Lost-device/offline MFA recovery and identity verification | Procedure required |
| Approved external providers and permitted referral disclosures | Organization-controlled review required |
| Approved SMTP vendor, sender, region, and message retention | Not configured/verified |
| Remote AI use, if ever proposed | Disabled by current local implementation; separate approval required |
| Breach assessment and notification process | Use docs/INCIDENT_RESPONSE.md; legal approval required |
| Data-subject request handling and complaint escalation | Procedure required |
| Vendor agreements and data-processing terms | Review required |

## 8. Review sign-off

Complete this section in an access-controlled organizational record, not in a public repository issue.

- Organization / legal entity:
- Jurisdictions served:
- Privacy/legal reviewer:
- Service/program owner:
- Approved privacy notice/version:
- Approved lawful basis/consent record:
- Approved retention schedule:
- Approved vendor register / agreements:
- Approved data-subject request procedure:
- Approved incident/breach notification procedure:
- Outstanding exceptions and risk acceptance authority:
- Approval date and review date:

**Release rule:** Do not process real beneficiary or donor data until the nonprofit has approved the collection purposes, notice, retention, vendor flows, rights handling, and incident procedures; production security gates and independent review must also be complete.
