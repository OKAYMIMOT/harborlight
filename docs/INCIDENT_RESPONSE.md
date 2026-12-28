# Harborlight Production Monitoring & Incident Response Runbook

**Scope:** Actionable alerts, incident detection, rollback, and support procedures (P1 Production Monitoring & Pantry Continuity).

---

## 1. Health & Readiness Signals

| Signal | Endpoint / Source | Actionable Threshold | Immediate Action |
|---|---|---|---|
| **Liveness** | `GET /api/health` | Non-200 or timeout > 5s | Inspect ECS task logs (`correlation_id`), check container healthcheck. |
| **Readiness** | `GET /api/health/ready` | `503` (`status != "ready"`) | Verify PostgreSQL connectivity, RLS status, and runtime role permissions. |
| **Audit Chain** | `GET /api/admin/audit/verify` | `valid: false` | Freeze mutating operations, preserve DB snapshot, investigate tampering. |
| **Pantry Continuity** | `GET /api/admin/operations/status` | `continuity.second_admin_configured == false` | Provision and MFA-enroll a second active Admin immediately. |
| **CI/CD Gate** | `.github/workflows/cd-ecr.yml` | `Harborlight CI` failure | Deployment is automatically blocked; never promote an unverified SHA. |

---

## 2. Incident Severity & Response Steps

1. **SEV-1 (Data Exposure / Auth Bypass / Cross-Tenant Leak):**
   - Revoke all active sessions (`POST /api/auth/sessions/revoke` or increment `users.session_version`).
   - Rotate `APP_SECRET`, `MFA_ENCRYPTION_KEY`, and DB runtime credentials.
   - Roll back ECS task definition to the previous verified revision recorded in CD logs.
2. **SEV-2 (Database Outage / Failed Migration / Stock Corruption):**
   - Switch pantry floor to the printed [Downtime / Paper-Fallback Sheet](st-josephs/ELDER_CONTINUITY_AND_FIELD_VALIDATION.md).
   - Restore from the latest encrypted backup (`scripts/pg_restore.py` or `scripts/restore_db.py`) into a staging target first, verify `audit/verify`, then cut over.
3. **SEV-3 (Admin Lockout / Lost MFA Device):**
   - Use the second active Administrator account if available.
   - Otherwise execute audited offline recovery via `python scripts/recover_admin_mfa.py` (requires operator DB access, logs audit event, and enforces immediate TOTP re-enrollment).

---

## 3. Support Escalation & Post-Incident Checklist

- [ ] Capture `correlation_id` from structured JSON logs (`production_observability.py`).
- [ ] Reconcile any paper-fallback records using End-of-Day Closeout (`POST /api/st-josephs/eod-closeout`).
- [ ] Document root cause, timeline, and regression test added to `qa/`.
