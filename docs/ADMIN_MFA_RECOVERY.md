# Offline administrator MFA recovery

**Status:** Technical recovery command and test coverage are implemented. The nonprofit must still approve its identity-verification standard, assign named approvers, and maintain restricted escalation contacts before production use.

## 1. Normal recovery comes first

1. The administrator should use one of their single-use recovery codes if available.
2. If the authenticator is lost but a recovery code remains, sign in with the password and recovery code, then enroll a replacement authenticator.
3. If all recovery codes and the authenticator are unavailable, use this offline process. Do not disable `MFA_REQUIRED_FOR_ADMINS`, weaken production configuration, or grant MFA bypass to the account.

Email password recovery changes the password but does not bypass MFA. It is not, by itself, sufficient proof of identity for an MFA reset.

## 2. Required organizational approval

Before running the command:

- Open a restricted incident/service ticket and record the request.
- Verify the administrator's identity using the organization's previously approved, independent identity-verification procedure. Do not rely only on the account's email inbox or a message from the account requesting recovery.
- Obtain approval from two distinct authorized people, normally the organization administrator/supervisor and a second designated officer.
- Record the two approver identifiers, ticket reference, operator, date/time, and a short non-sensitive reason in the restricted ticket.
- If account compromise is suspected, suspend access and follow the incident-response playbook instead of treating the event as routine lost-device recovery.

The repository command checks that two different approver identifiers and a ticket reference are supplied. It cannot independently verify that the organization actually performed the identity checks or that the approvers are authorized; that remains an organizational control.

## 3. Technical behavior

`scripts/recover_admin_mfa.py`:

- Requires `SCHEMA_MIGRATION_DATABASE_URL`, not the application runtime URL.
- Requires a non-superuser, `NOBYPASSRLS` schema-migration role that owns the application user, session, and audit tables.
- Selects one active administrator in one explicitly named organization.
- Refuses to proceed if the administrator does not currently have MFA enabled.
- Verifies the organization's existing audit hash chain before changing the account.
- Clears only that account's MFA secret, enabled flag, counter, and recovery codes.
- Increments the account's session version and deletes all active sessions.
- Appends an `ADMIN_MFA_OFFLINE_RECOVERY` event to the organization's audit chain in the same database transaction, including the target user ID, ticket reference, approver identifiers, and non-sensitive reason.
- Does not change the password, disable the production MFA requirement, or create a privileged session.

After recovery, the administrator may sign in with their existing password or use the normal email password-reset flow if needed. Production middleware restricts an administrator without MFA to the MFA setup/confirmation and logout paths until a new authenticator is enrolled.

## 4. Operator procedure

Use a restricted operator workstation and the organization's approved secret manager. Do not paste database credentials into chat, tickets, shell history, or this repository.

Set `SCHEMA_MIGRATION_DATABASE_URL` in the protected operator environment, then run:

```bash
python scripts/recover_admin_mfa.py \
  --organization-slug example-nonprofit \
  --admin-email admin@example.org \
  --ticket-id SEC-2026-0042 \
  --approver-one operations-lead \
  --approver-two executive-approver \
  --reason "Lost authenticator; identity verified using approved offline procedure." \
  --confirm
```

Replace every example value with the approved values for the actual organization and ticket. The reason must be non-sensitive and 20–500 characters. The command prints the organization slug, user ID, and number of sessions revoked; retain the output in the restricted ticket.

## 5. Verification after recovery

1. Confirm the command completed and the audit event is present.
2. Verify the organization's audit chain remains valid.
3. Confirm the target administrator's previous sessions no longer authenticate.
4. Have the administrator sign in and enroll a new authenticator.
5. Confirm the new TOTP code works and new recovery codes are securely stored.
6. Confirm operational APIs remain blocked until MFA enrollment is complete.
7. Record the operator, two approvers, ticket reference, time, verification results, and closure in the restricted ticket.

Do not copy the authenticator secret or recovery codes into the ticket. Recovery codes are shown once and must be stored by the administrator in an approved secure location.

## 6. Release gate

Before production launch, the organization must:
- Approve and document its independent identity-verification method.
- Name primary and backup approvers and an escalation contact.
- Restrict access to the migration credential and recovery workstation.
- Rehearse this procedure with a synthetic administrator account.
- Retain the test record and confirm that audit-chain verification and mandatory re-enrollment succeed.

The script and CI integration test establish technical behavior only. They do not prove the organization's identity checks, staffing, approvals, or incident response are operational.
