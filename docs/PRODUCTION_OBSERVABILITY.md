# Production Observability and Configuration (PR D3 / PR 1.30)

This document describes Harborlight's production observability signals, startup configuration validation, structured logging & redaction policy, low-cost/free operational alerting, and degraded-mode behavior.

## 1. Liveness vs. Readiness Health Checks

Harborlight strictly separates **liveness** from **readiness**:

| Endpoint | Auth | What it checks | Failure behavior |
| --- | --- | --- | --- |
| `GET /api/health/live` | Public | Process responsiveness and uptime only. **Never** queries the database or external services. | Returns `200 {"status": "live", ...}`. If unreachable, the container/process is dead and should be restarted. |
| `GET /api/health/ready` | Public | Database connectivity (`SELECT 1`), schema migration health (all required core tables exist), and startup configuration validity. | Returns `200 {"status": "ready", "checks": ...}` when ready, or `503 {"status": "not_ready", ...}` when any check fails. Orchestrators stop routing traffic without crash-looping the container. |
| `GET /api/health` | Public | Legacy lightweight status summary (`database` backend, `auth_enabled`, `environment`). | Kept for backward compatibility. |

## 2. Startup Configuration Validation

`production_observability.validate_startup_config()` validates required environment variables without ever returning raw secret values:

- **Production (`APP_ENV=production` / `staging`)**:
  - `AUTH_DISABLED=false`
  - `DATABASE_URL` must be set and use a `postgresql://` or `postgres://` scheme
  - `SEED_DEMO_DATA=false`
  - `COOKIE_SECURE=true`
  - `MFA_REQUIRED_FOR_ADMINS=true`
  - `LOGIN_RATE_LIMIT_SECRET` (>= 32 bytes)
  - `PUBLIC_INTAKE_RATE_LIMIT_SECRET` (>= 32 bytes)
  - `MFA_ENCRYPTION_KEY` (valid Fernet key)
  - `SMTP_HOST`, `SMTP_FROM`, and `APP_BASE_URL` (must start with `https://`)
  - `SMTP_USERNAME` and `SMTP_PASSWORD` must be paired
  - `ALERT_WEBHOOK_URL` (optional; if set, must start with `https://`)

## 3. Structured Logging, Correlation IDs, and Redaction

- **Correlation IDs**: Every HTTP request accepts an incoming `X-Correlation-ID` (or `X-Request-ID`, sanitized to `[A-Za-z0-9._-]{1,64}`) or generates a new UUID4. The correlation ID is returned in the `X-Correlation-ID` response header and included in every structured JSON log line and error report.
- **Structured JSON Format**: Logs are emitted as single-line JSON containing `timestamp`, `level`, `logger`, `event`, `correlation_id`, `environment`, and request telemetry (`method`, `path`, `status_code`, `duration_ms`).
- **Redaction Policy**:
  - Sensitive dictionary keys (`password`, `secret`, `token`, `api_key`, `authorization`, `cookie`, `fernet`, `private_key`, `database_url`, `dsn`, `csrf`, `ssn`, `dob`, `email`, `phone`, `address`, `webhook_url`) are replaced with `"[REDACTED]"`.
  - Inline strings are scrubbed for `Bearer`/`Basic` credentials, PostgreSQL connection passwords, API keys (`sk-...`, `AIza...`), SSNs, and email addresses.

## 4. Error Reporting and Low-Cost/Free Operational Alerts

- **Bounded Error Ring Buffer**: Unhandled 500 errors are captured in `error_tracker` (redacted, fingerprinted, with correlation ID and count) and exposed to administrators at `GET /api/admin/observability/errors`.
- **Optional Webhook Alerts**: Set `ALERT_WEBHOOK_URL` to any free/low-cost webhook receiver (e.g., Slack incoming webhook, Discord webhook, or self-hosted/free `ntfy.sh`). Test with `POST /api/admin/observability/alerts/test?dry_run=true` (admin-only).

## 5. Service Dependencies and Degraded-Mode Behavior

| Dependency | Required | Degraded-Mode Behavior |
| --- | --- | --- |
| Primary Database (PostgreSQL / SQLite) | Yes | `/api/health/ready` returns `503`; `/api/health/live` stays `200` so load balancers drain traffic without crash-looping. |
| SMTP Email | Production only | Password recovery and outbound email fail closed with an explicit error; core intake, inventory, and distribution workflows continue uninterrupted. |
| External AI (Gemini / Anthropic) | No | Falls back to deterministic local rules/summaries; all operational workflows remain functional. |
| S3 Backups | No | Web traffic is unaffected; backup status is surfaced via `/api/admin/operations/status` and GitHub Actions alerts. |
| Alert Webhook | No | Falls back to structured JSON error logs and the in-memory error ring buffer without impacting user requests. |

## 6. Operator Failure Diagnosis Runbook

1. **503 on `/api/health/ready` while `/api/health/live` is 200**: Inspect `checks.database` (DB unreachable or high latency), `checks.migrations` (`missing_tables` non-empty — run schema initialization), or `checks.configuration` (`error_count > 0` — check required env vars).
2. **User reports an error**: Ask for the `X-Correlation-ID` response header (or timestamp + path) and query `GET /api/admin/observability/errors` or grep structured JSON logs by `correlation_id`.
3. **Full safe diagnostics**: Admins can query `GET /api/admin/observability/diagnostics` to inspect liveness, readiness, configuration validation, dependencies, error counts, and secret hygiene without exposing any secrets or PII.
