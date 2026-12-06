# Consent-gated communications

## Current capability

Harborlight supports administrator-controlled email delivery for approved message drafts. Delivery is disabled by default and requires an explicit administrator action.

The application currently supports email only. SMS, bulk campaigns, automated reminders, bounce processing, delivery webhooks, and self-service unsubscribe links are not implemented.

## Recipient consent

Before sending, the organization must verify the recipient's email address and record an explicit opt-in through:

\`\`\`http
POST /api/admin/communications/consent
Content-Type: application/json

{
  "recipient": "person@example.org",
  "channel": "email",
  "status": "opted_in",
  "consent_source": "Signed service-contact preference form",
  "verified": true
}
\`\`\`

An opt-out is recorded with \`status: "opted_out"\`. Opt-outs block delivery. Unknown recipients and unverified opt-ins are blocked. The consent table stores a SHA-256 hash of the normalized recipient rather than duplicating the email address, along with the status, source, verification timestamp, updating administrator, and organization. This hash is pseudonymous, not anonymous: email addresses are guessable, so treat the hash as sensitive personal data. Keep the evidence-source field free of beneficiary names and other direct identifiers; use a non-sensitive reference to the organization's separate evidence record.

Consent must be collected and verified through the nonprofit's approved process. An administrator setting \`verified: true\` is an attestation by that operator, not an independent verification performed by Harborlight. The organization must retain its source evidence in its approved records system.

## Delivery controls

- \`OUTBOUND_EMAIL_ENABLED=false\` is the default. Keep it false until the organization completes its privacy/legal review, verifies SMTP provider terms and security, and approves an operational sending policy.
- The sending endpoint is administrator-only: \`POST /api/messages/{message_id}/send\`.
- The message must already have status \`Approved\`.
- The current adapter accepts only message drafts with kind \`Email\`.
- A verified \`opted_in\` recipient preference is mandatory. An opt-out blocks sending.
- SMTP uses STARTTLS by default or SMTP-over-SSL when configured. Credentials must be provided as a pair.
- Each attempt is recorded without storing the raw recipient in the delivery ledger. A pending or accepted attempt blocks duplicate sends through the same message record.
- If a process fails while an attempt is in \`Sending\`, an administrator must reconcile the provider state before retrying. SMTP does not provide a general idempotency guarantee.
- The application records \`Accepted by SMTP\`, not \`Delivered\`. SMTP acceptance does not confirm inbox delivery, reading, or recipient receipt.
- Provider errors are stored as a short error class, not raw exception text that could contain addresses or message content.

## Configuration

Set the existing SMTP settings only after testing with a controlled mailbox:

- \`SMTP_HOST\`
- \`SMTP_PORT\`
- \`SMTP_USERNAME\` and \`SMTP_PASSWORD\` together, when required
- \`SMTP_FROM\`
- \`SMTP_USE_SSL=false\` for STARTTLS, or \`true\` for SMTP-over-SSL
- \`SMTP_TIMEOUT_SECONDS\`
- \`OUTBOUND_EMAIL_ENABLED=true\` only after explicit organizational approval

The SMTP configuration is also used by password recovery. Verify the provider supports both account-recovery and approved organizational messages under its terms and rate limits. Consider separate credentials or a dedicated transactional provider before production.

## Operational limits and required review

- This is a single-recipient transactional send endpoint, not a bulk mailing system.
- There is no delivery-status webhook, bounce processing, suppression synchronization, rate limiting for campaigns, or self-service unsubscribe page.
- The email body currently instructs recipients to contact the organization to change preferences. The nonprofit must provide and staff that process; do not use this for promotional campaigns until compliant unsubscribe handling exists.
- The nonprofit remains responsible for lawful basis, notices, consent evidence, retention, recipient accuracy, safeguarding, opt-out handling, vendor review, and incident response.
- Use fictional data and a controlled test mailbox until independent security/privacy review and organizational approval are complete.
