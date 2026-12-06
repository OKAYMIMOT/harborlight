# Privacy and data-subject operations

## Status and limits

Harborlight provides an administrator workflow for exporting an individual assistance-intake record together with its associated assessment, resource-allocation, and activity-history records, and redacting direct identifiers and free-text workflow notes. This is an operational control, not a legal-compliance certification or a complete records-management program.

Use fictional data until the organization completes its privacy/legal review and an independent security review. The nonprofit remains responsible for determining the applicable lawful basis, notices, consent where required, identity verification, retention periods, legal holds, disclosure authority, and response deadlines.

## Subject-access export

1. Receive and log the request through the nonprofit's approved case-management process. Do not put beneficiary names, contact details, or request narratives in tickets, email subject lines, or the application audit detail.
2. Verify the requester's identity and authority outside Harborlight using the organization's approved procedure.
3. An administrator signs in and requests the individual record export:
   `GET /api/admin/privacy/requests/{request_id}/export`
4. The response contains the selected assistance-intake record plus associated assessment outcomes/notes, resource allocations, and workflow event notes. It is marked `Cache-Control: no-store`. Handle the returned JSON as sensitive data: save it only to an approved encrypted location, limit access, transmit securely, and delete working copies according to policy.
5. Before disclosure, review the export for third-party information, safeguarding concerns, legal restrictions, and information that should not be disclosed.

The endpoint is administrator-only. It does not independently authenticate the data subject or decide whether disclosure is lawful.

## Redaction of an assistance-intake record

Redaction is irreversible through the application. Before using it:

- Verify the subject and the requester's authority outside the application.
- Check legal holds, safeguarding obligations, grant/funder requirements, financial record rules, and the organization's retention schedule.
- Determine that the record is eligible for redaction and obtain the required internal approval.
- Create a non-sensitive verification reference in the organization's approved case log. Do not use the subject's name, email, phone number, or other direct identifier as the reference.

Then an administrator submits:

```http
POST /api/admin/privacy/requests/{request_id}/redact
Content-Type: application/json
X-CSRF-Token: <session CSRF token>

{
  "confirm": true,
  "verification_reference": "verified-case-ref-2026-001"
}
```

The endpoint removes/replaces the assistance record's reference, name, phone, email, notes, and follow-up text; clears assessment free-text notes; and replaces each workflow event's free-text note with a generic redaction marker. It retains assessment outcomes, resource-allocation quantities/statuses, event types/actors/timestamps, household size, need category, urgency, status, assignment, and timestamps for operational continuity and aggregate reporting. It writes a tamper-evident audit event containing the record ID and a SHA-256 hash of the verification reference, not the subject's direct identifiers or the reference itself. Repeat redaction is rejected.

This is pseudonymization/redaction of one assistance-intake record and its current workflow assessment/event notes, not deletion of every copy or every related record. It does not scan or redact donor, volunteer, staff, message, backup, exported-file, email, or external-system records. Those systems require their own reviewed procedures. The application does not currently implement configurable retention schedules, legal-hold management, automated expiry, bulk deletion, or full-subject discovery across all record types.

## Operational safeguards

- Keep audit records append-only. Do not delete or rewrite audit history to satisfy a data request; audit entries must avoid direct beneficiary identifiers.
- Keep backups encrypted, access-restricted, and subject to a documented retention and expiry schedule. A redaction applied to the live database may still exist in older backups until those backups expire under policy.
- Record who approved and performed each request in the organization's external case log. The application audit trail records the authenticated administrator and action, but does not replace a complete case-management register.
- Do not use the endpoint as a substitute for an independent privacy assessment, legal advice, or an organization's approved records-retention policy.
- Test with fictional records only in development and CI.

## API behavior

| Operation | Endpoint | Access | Result |
|---|---|---|---|
| Export one assistance record | `GET /api/admin/privacy/requests/{id}/export` | Administrator | Sensitive JSON for the selected record |
| Redact direct identifiers | `POST /api/admin/privacy/requests/{id}/redact` | Administrator + CSRF | Irreversible redaction with explicit confirmation and verification reference |

Both operations are tenant-scoped by the authenticated organization. PostgreSQL row-level security remains enforced by the existing organization context.
