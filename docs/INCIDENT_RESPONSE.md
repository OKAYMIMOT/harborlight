# Security incident response and service recovery

**Status:** Operational template. The organization must assign named owners, approve contact paths, and rehearse this procedure before production use.

## 1. Purpose and scope

Use this playbook for suspected or confirmed compromise, unauthorized access, beneficiary/donor/volunteer data exposure, cross-organization access, credential or encryption-key loss, destructive changes, backup failure, ransomware, and material service disruption.

This document is an operational aid, not legal advice or a substitute for the organization's approved incident-response policy, cyber-insurance conditions, contracts, or applicable reporting duties.

## 2. Required roles — assign before launch

Record named primary and backup contacts in the restricted operational contact register. Do not place personal phone numbers, credentials, or sensitive incident details in this public repository.

| Role | Responsibility |
|---|---|
| Incident commander | Declares severity, coordinates response, maintains decision log |
| Technical lead | Containment, investigation, recovery, evidence preservation |
| Privacy/legal lead | Determines affected data, legal/contractual duties, notices and regulator engagement |
| Executive/organization lead | Authorizes material service suspension, external statements, and return to service |
| Communications lead | Coordinates approved internal and external messages |
| Vendor contacts | Hosting, database, email, AI, AWS, and other affected service providers |

One person may initially cover multiple roles in a small organization, but the incident commander must explicitly assign privacy/legal and executive decisions. Technical responders must not independently decide whether notification is legally required.

## 3. Severity and activation

Treat an event as at least **SEV-2** until triaged if it plausibly involves unauthorized access to sensitive data or a security control failure.

- **SEV-1 — Critical:** confirmed or strongly suspected cross-tenant access, active attacker control, broad sensitive-data exposure, destructive database activity, compromised production administrator or encryption keys, or material ongoing exfiltration.
- **SEV-2 — High:** suspected sensitive-data exposure, compromised staff account, public intake abuse causing material disruption, production database/backup integrity concern, or prolonged loss of a critical workflow.
- **SEV-3 — Moderate:** contained single-account issue, limited service degradation, isolated failed backup with a verified recent recovery point, or a security alert with no evidence of access.
- **SEV-4 — Low:** routine vulnerability report, blocked attack, or non-sensitive defect with no evidence of compromise.

Escalate immediately when scope is unknown and sensitive information may be involved. Record the event time in UTC and local time, reporter, detection source, affected environment, initial severity, and assigned incident commander.

## 4. First response — preserve, contain, coordinate

1. Open a restricted incident record and start a timestamped decision/action log.
2. Notify the incident commander, technical lead, privacy/legal lead, and organization lead using the approved contact path.
3. Preserve relevant logs, cloud audit events, database audit records, GitHub Actions run metadata, S3 object/version metadata, and provider notifications. Record source, collection time, collector, and integrity hash where practical.
4. Do not post beneficiary information, credentials, tokens, raw database dumps, or unredacted logs in GitHub issues, pull requests, chat channels, or ordinary email.
5. Avoid destructive cleanup, log rotation, database reset, or ad hoc restore until evidence and recovery options are preserved.
6. Contain proportionately. Examples include disabling public intake, revoking affected sessions, disabling a compromised account or integration, restricting ingress, rotating exposed credentials, or isolating an affected service.
7. For suspected active exfiltration or cross-tenant exposure, prioritize containment over service availability. Record who authorized each disruptive action and why.
8. Do not contact affected individuals, providers, media, or regulators until the privacy/legal and communications leads coordinate an approved plan, unless an applicable rule or emergency requires immediate action.

## 5. Scenario-specific containment

### Suspected account or session compromise
- Disable or suspend the affected account through the approved administrator process.
- Revoke active sessions and recovery tokens; require credential reset and MFA re-enrollment where appropriate.
- Review sign-in throttling, session, audit, password-recovery, and administrator activity.
- Check whether the account had access to other organizations, exports, donor records, or provider communications.

### Suspected cross-tenant access or authorization bypass
- Disable public intake and/or affected application routes if needed to stop exposure.
- Preserve application, database, proxy, and audit evidence.
- Restrict the affected service or database role; do not disable PostgreSQL RLS as a workaround.
- Identify affected organizations, records, operations, time window, and whether data was viewed, changed, exported, or transmitted.
- Require independent verification of the fix and regression tests before restoring access.

### Suspected credential, secret, or encryption-key exposure
- Identify the exact secret and every system that can use it.
- Revoke/rotate it through the relevant provider; do not paste the value into the incident record.
- Assess whether rotation affects decryption of historical backups. Never discard the only working backup decryption key.
- Verify dependent services with new credentials and review provider audit logs for use of the exposed credential.

### Backup failure, corruption, or ransomware
- Preserve existing backup object versions and cloud audit evidence; do not delete suspicious versions.
- Suspend destructive retention/lifecycle actions if safe and authorized.
- Confirm whether the backup encryption key and KMS key remain available and uncompromised.
- Restore only into an isolated environment first. Validate schema, expected records, tenant boundaries, and every organization's audit chain.
- Before production recovery, take and verify a fresh backup of the current database when it is safe to do so; obtain explicit executive and technical approval for cutover.
- Record the chosen backup key/version ID, checksum, recovery point, restore start/end, validation results, and rollback decision.

## 6. Investigation and impact assessment

Establish, with evidence and clearly marked uncertainty:

- Earliest known and latest possible event times.
- Systems, environments, organizations, accounts, integrations, and vendors involved.
- Data categories potentially affected: beneficiary identity/contact/household/needs/case notes, donor records, volunteer records, provider referrals, credentials, audit records, exports, and backups.
- Whether data was accessed, altered, deleted, copied, or transmitted; distinguish confirmed facts from inference.
- Whether any external party received information, including email, AI, hosting, analytics, or provider services.
- Availability, integrity, and confidentiality impact.
- Containment actions, remaining exposure, and confidence in the findings.

Do not infer that no data was accessed solely because application audit records are absent. Consider proxy, hosting, database, cloud control-plane, email, and vendor logs. Record evidence gaps explicitly.

## 7. Notification and communications

The privacy/legal lead must determine applicable legal, regulatory, contractual, grant, insurer, and partner notification duties based on the organization's jurisdiction, data, agreements, and facts. Do not hard-code a generic notification deadline into this runbook.

Maintain a notification decision record with:
- Decision owner and date/time.
- Relevant jurisdictions, data types, and agreements considered.
- Whether notice is required, not required, or still under assessment.
- Required recipients, deadlines, delivery method, and approved content.
- Advice received from counsel, insurer, vendors, or regulators, where applicable.

External communications must be factual, approved, and limited to confirmed information. Do not speculate about cause, scope, or affected individuals.

## 8. Recovery and return to service

1. Confirm containment and document the root cause or the remaining uncertainty.
2. Patch or reconfigure through reviewed changes; require CI and targeted security regression tests.
3. Rotate affected credentials and verify least privilege, MFA, proxy trust, TLS, RLS, and audit controls as applicable.
4. Restore data only from a known-good, integrity-checked backup in an isolated environment first.
5. Validate tenant isolation, application startup checks, schema/data integrity, audit chains, and critical workflows.
6. Obtain technical and organizational approval before production cutover.
7. Re-enable public intake and integrations in stages, using synthetic tests and monitoring.
8. Monitor elevated authentication failures, unusual exports, database activity, rate-limit events, error rates, and vendor alerts.
9. Keep an explicit rollback plan and decision owner available during the recovery window.

## 9. Closure and lessons learned

Do not close the incident until:
- Containment and recovery decisions are documented.
- Required notifications and follow-up obligations have owners and due dates.
- Credentials and keys have been rotated or explicitly dispositioned.
- Evidence is stored in an access-controlled location with retention rules.
- Root cause, contributing factors, scope, and unresolved uncertainty are documented.
- Corrective actions have owners, priorities, and verification criteria.
- The organization has reviewed whether the response plan, training, contracts, and controls need changes.

Conduct a blameless post-incident review. Track corrective actions to completion and test the revised runbook.

## 10. Incident record template

Store completed records only in an approved restricted system, never in this repository.

- Incident ID:
- Reporter / detection source:
- Detected at (UTC):
- Incident commander:
- Initial severity / current severity:
- Affected environment and systems:
- Organizations / accounts potentially affected:
- Data categories potentially affected:
- Known event timeline:
- Confirmed facts:
- Hypotheses / unknowns:
- Evidence locations and integrity references:
- Containment actions, authorizer, and timestamps:
- Impact assessment:
- Legal/privacy notification decision and owner:
- Recovery point / backup object version (if relevant):
- Restore and validation evidence:
- Return-to-service approvals:
- Corrective actions, owners, due dates:
- Closure approval and date:

## 11. Rehearsal requirement

Before production launch, run a tabletop exercise covering at minimum:
1. A staff account with MFA is suspected compromised.
2. A proxy misconfiguration causes incorrect client-IP attribution and intake abuse.
3. A backup exists but the encryption key is unavailable.
4. A suspected cross-tenant data exposure requires intake suspension and notification assessment.

Record participants, decisions, elapsed time, evidence gaps, and resulting corrective actions. Repeat after material changes and at an organization-approved cadence.
