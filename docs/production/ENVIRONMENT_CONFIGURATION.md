# Environment Configuration — Harborlight Big Bear Food Bank (PR QA-39)

## 1. Environment Separation
Harborlight enforces strict isolation between `staging` and `production` environments:

| Setting | Staging | Production |
| --- | --- | --- |
| `APP_ENV` | `staging` | `production` |
| Base URL | `https://staging.harborlight-bigbear.org` | `https://app.harborlight-bigbear.org` |
| Replicas | `1` | `2` (minimum) |
| TLS Enforced | `true` | `true` |
| Beneficiary Data | Synthetic test data only | Authorized live data (post-certification only) |

> **Rule:** Never deploy or seed real beneficiary data during infrastructure testing or staging verification.

## 2. Core Application & Database Variables
| Variable | Required | Description |
| --- | --- | --- |
| `APP_ENV` | Yes | Runtime environment (`staging` or `production`). |
| `DATABASE_URL` | Yes (Secret) | PostgreSQL connection URI with `sslmode=require`. |
| `SESSION_SIGNING_KEY` | Yes (Secret) | 256-bit random key for signing session tokens. |
| `KMS_BACKUP_KEY_ID` | Yes (Secret) | KMS key ARN/ID used for encrypting backups. |
| `SMTP_CREDENTIALS` | Yes (Secret) | Mail relay credentials for operational notifications. |
| `BACKUP_S3_BUCKET` | Yes | Encrypted S3 bucket name for automated backups. |
| `LOG_LEVEL` | No | Structured JSON log level (default: `INFO`). |
| `WORKERS` | No | Uvicorn worker count per replica (default: `2`). |
| `MAINTENANCE_MODE` | No | Set to `true` only during planned maintenance windows. |

## 3. Secrets & Rotation Policy
- Secrets are injected at container startup via the secret manager (AWS Secrets Manager / KMS or Vault) and never baked into Docker images or `.env` files in Git.
- Metadata and rotation schedules are tracked via `GET /api/v1/deployment/secrets` and rotated via `POST /api/v1/deployment/secrets/{key_name}/rotate`.
- Standard rotation cadence:
  - `DATABASE_URL` credentials: every 90 days
  - `SESSION_SIGNING_KEY`: every 90 days
  - `SMTP_CREDENTIALS`: every 90 days
  - `KMS_BACKUP_KEY_ID`: annual automatic key rotation enabled in KMS

## 4. Health Checks & Pre-Flight Verification
Before any deployment is promoted:
1. Run `GET /api/v1/deployment/preflight?environment=production` and verify `ready: true`.
2. Confirm `GET /health` returns HTTP `200`.
3. Confirm `maintenance_mode` is `false` and `tls_enforced` is `true`.
