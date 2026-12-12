# Harborlight Production Readiness Checklist

Before processing real beneficiary or donor personal information, complete all items below:

## 1. Infrastructure & Persistence
- [ ] Confirm `DATABASE_URL` points to managed **PostgreSQL** (not ephemeral SQLite).
- [ ] Confirm `APP_ENV=production` and `COOKIE_SECURE=true` are set.
- [ ] Confirm `MFA_REQUIRED_FOR_ADMINS=true` and all admin accounts have TOTP MFA enrolled.

## 2. Backups & Disaster Recovery
- [ ] Configure AWS OIDC / S3 bucket for automated daily encrypted backups (`scripts/backup_db.py`).
- [ ] Run and document one full restore drill (`scripts/restore_db.py`) into a staging database.

## 3. Immutable Audit & Monitoring
- [ ] Configure off-host replication of `audit_events` so a database owner cannot rewrite the SHA-256 hash chain.
- [ ] Verify `GET /api/admin/audit/verify` passes on a scheduled check.

## 4. Privacy, Security & Pilot Validation
- [ ] Complete `docs/PRIVACY_DATA_MAP.md` with organizational/legal sign-off.
- [ ] Complete `docs/THREAT_MODEL.md` residual-risk acceptance.
- [ ] Run a 10-minute fictional-data pilot walkthrough (`POST /api/pilot/seed`) with pantry staff and record feedback (`POST /api/pilot/feedback`).
