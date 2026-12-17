# Rollback Procedure — Harborlight Big Bear Food Bank (PR QA-39)

## 1. When to Initiate a Rollback
Trigger an immediate rollback if any of the following occur after a release:
- `GET /health` or `GET /api/v1/monitoring/health` fails consecutively for > 60 seconds.
- Elevated 5xx error rate or authentication failures on intake, inventory, or distribution endpoints.
- Pre-flight readiness check (`GET /api/v1/deployment/preflight?environment=production`) reports `ready: false`.
- Data integrity or migration anomaly detected.

## 2. Application Rollback Steps
1. **Record Incident & Trigger Control Plane Rollback:**
   ```bash
   curl -X POST https://app.harborlight-bigbear.org/api/v1/deployment/releases/rollback \
     -H "Content-Type: application/json" \
     -H "X-User-Role: admin" \
     -d '{
       "environment": "production",
       "reason": "<brief incident summary>",
       "initiated_by": "<operator-name>"
     }'
   ```
2. **Redeploy Previous Known-Good Container Image:**
   - Update the container tag in `docker-compose.prod.yml` (or ECS task definition) to the `previous_version` returned by the rollback response.
   - Restart the service with zero-downtime rolling replacement.
3. **Verify Service Health:**
   - Confirm `GET /health` returns HTTP `200`.
   - Confirm `GET /api/v1/deployment/environments/production` shows `active_version` matches the previous known-good version.
   - Confirm `GET /api/v1/deployment/preflight?environment=production` returns `ready: true`.

## 3. Database Rollback Strategy
- Migrations are designed to be backward-compatible with the prior release whenever possible (expand-and-contract pattern).
- If a destructive schema change occurred:
  1. Enable maintenance mode (`PUT /api/v1/deployment/environments/production` with `{"maintenance_mode": true}`).
  2. Restore the pre-deployment PostgreSQL snapshot from encrypted S3/RDS backup per `docs/production/DISASTER_RECOVERY_PLAN.md`.
  3. Verify row counts and application health against the restored database.
  4. Disable maintenance mode (`{"maintenance_mode": false}`).

## 4. Post-Rollback Audit & Follow-Up
- Verify the rollback event is recorded in `GET /api/v1/deployment/audit`.
- Document root cause and remediation steps before attempting a subsequent release.
