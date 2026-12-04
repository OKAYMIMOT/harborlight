# Harborlight V2 — Deployment Gate

This checklist distinguishes a successful software deployment from authorization to process real beneficiary records.

## Before creating the service

- [ ] A named nonprofit owner accepts responsibility for the workspace.
- [ ] The organization approves the purpose, data fields, access list, retention period, and staff process.
- [ ] A privacy/security reviewer approves the data collection and hosting arrangement.
- [ ] A private source repository is used; `.env`, database files, exports, and credentials are not committed.
- [ ] Hosting region and vendor terms are acceptable to the organization.

## Initial deployment

- [ ] `APP_ENV=production`.
- [ ] `AUTH_DISABLED=false`.
- [ ] `COOKIE_SECURE=true` behind HTTPS.
- [ ] `SEED_DEMO_DATA=false`.
- [ ] `AI_MODE=local` until remote processing is explicitly approved.
- [ ] `ADMIN_EMAIL` is a controlled organizational account.
- [ ] A unique generated or managed `ADMIN_PASSWORD` is used; do not reuse the sample/test password.
- [ ] Persistent disk is attached at `/var/data` and `DATABASE_PATH=/var/data/harborlight.db`.
- [ ] `/api/health` returns healthy status without exposing secrets.
- [ ] Administrator signs in and changes the initial password.
- [ ] Only named staff accounts are created; staff access is disabled promptly when no longer needed.
- [ ] API docs are disabled in production.

## Before any real data

- [ ] Playwright browser E2E test passes on the deployed build.
- [ ] Keyboard-only, screen-reader, contrast, and mobile tests pass.
- [ ] A security review and penetration test are completed.
- [ ] `BACKUP_ENCRYPTION_KEY` is stored in a separate secret manager and encrypted backups are created.
- [ ] Encrypted backups are copied offsite with retention controls.
- [ ] A restore drill is completed and documented.
- [ ] Retention, deletion, and subject-access/export procedures are implemented and tested.
- [ ] Audit log coverage and retention are reviewed; access to logs is restricted.
- [ ] Incident response and account recovery/succession procedures are documented.
- [ ] Concurrency/load expectations are validated; migrate to PostgreSQL before scaling beyond a small single-instance pilot.
- [ ] Organization-specific legal/privacy/vendor review is signed off.
- [ ] A staff training and support owner is named.

## Pilot controls

- [ ] Begin with fictional data and a small staff usability pilot.
- [ ] Do not use the demo data to make service decisions.
- [ ] Staff independently verify requests and inventory before action.
- [ ] AI suggestions are reviewed; no automated eligibility or allocation decisions are permitted.
- [ ] Review error reports, access logs, workflow fit, and staff feedback before expanding.

**Stop condition:** If any security, privacy, backup, recovery, or ownership control is unclear, keep the deployment on fictional data only.