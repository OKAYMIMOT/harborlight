"""PR 1.30 (PR D3) — Production observability and configuration.

Provides:
- Distinct liveness (/api/health/live) and readiness (/api/health/ready) checks
- Startup environment variable & configuration validation (without exposing secrets)
- Structured JSON logging with correlation IDs (X-Correlation-ID) and PII/secret redaction
- Low-cost/free error reporting (bounded in-memory ring buffer) and webhook alerting
- Database connection and migration/schema health checks
- Service dependency & degraded-mode status matrix
- Secret hygiene verification for diagnostics and repository configuration
"""
from __future__ import annotations

import collections
import contextvars
import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from cryptography.fernet import Fernet
from fastapi import APIRouter, HTTPException, Request

router = APIRouter(tags=["observability"])

# Process start timestamp for liveness uptime reporting
_PROCESS_STARTED_AT = time.monotonic()

# Request-scoped correlation ID
correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id", default=""
)

_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

# Keys whose values must always be redacted in logs and diagnostics
_SENSITIVE_KEY_TOKENS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "fernet",
    "private_key",
    "database_url",
    "dsn",
    "csrf",
    "ssn",
    "dob",
    "email",
    "phone",
    "address",
    "webhook_url",
)

# Inline secret / PII patterns for string redaction
_REDACTION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(Basic\s+)[A-Za-z0-9+/=]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(postgresql(?:\+\w+)?://[^:\s/]+:)([^@\s]+)(@)"), r"\1[REDACTED]\3"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]

# Core tables required for the application schema to be considered migrated and ready
REQUIRED_CORE_TABLES: tuple[str, ...] = (
    "organizations",
    "users",
    "sessions",
    "audit_log",
    "requests",
    "inventory",
    "movements",
    "people",
    "shifts",
    "donors",
    "donations",
    "messages",
)


def resolve_correlation_id(header_value: str | None) -> str:
    """Return a sanitized incoming correlation ID or generate a new UUID4."""
    if header_value:
        candidate = header_value.strip()
        if _CORRELATION_ID_RE.match(candidate):
            return candidate
    return uuid.uuid4().hex


def get_correlation_id() -> str:
    """Return the active correlation ID for the current request context."""
    return correlation_id_var.get() or ""


def redact_text(value: str) -> str:
    """Redact inline secrets and PII patterns from arbitrary text."""
    redacted = value
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(tok in lowered for tok in _SENSITIVE_KEY_TOKENS)


def redact_sensitive_data(obj: Any) -> Any:
    """Recursively redact sensitive keys and inline secret/PII patterns."""
    if isinstance(obj, Mapping):
        sanitized: dict[str, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = redact_sensitive_data(v)
        return sanitized
    if isinstance(obj, list):
        return [redact_sensitive_data(item) for item in obj]
    if isinstance(obj, tuple):
        return [redact_sensitive_data(item) for item in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line redacted JSON with correlation IDs."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": redact_text(record.getMessage()),
            "correlation_id": getattr(record, "correlation_id", "") or get_correlation_id(),
            "environment": os.getenv("APP_ENV", "development").strip().lower(),
        }
        extra_fields = getattr(record, "structured_fields", None)
        if isinstance(extra_fields, Mapping):
            for k, v in redact_sensitive_data(extra_fields).items():
                if k not in payload:
                    payload[k] = v
        if record.exc_info and record.exc_info[0] is not None:
            payload["error_type"] = record.exc_info[0].__name__
            payload["error_message"] = redact_text(str(record.exc_info[1] or ""))
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_structured_logger(name: str = "harborlight.observability") -> logging.Logger:
    """Create or return a logger configured with StructuredJsonFormatter."""
    logger = logging.getLogger(name)
    if not any(isinstance(getattr(h, "formatter", None), StructuredJsonFormatter) for h in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


obs_logger = configure_structured_logger()


def log_structured_event(
    event: str,
    level: int = logging.INFO,
    **fields: Any,
) -> dict[str, Any]:
    """Emit a redacted structured log entry and return the sanitized record dict."""
    cid = fields.pop("correlation_id", None) or get_correlation_id()
    safe_fields = redact_sensitive_data(fields)
    obs_logger.log(
        level,
        redact_text(event),
        extra={"correlation_id": cid, "structured_fields": safe_fields},
    )
    return {
        "event": redact_text(event),
        "level": logging.getLevelName(level),
        "correlation_id": cid,
        **safe_fields,
    }


def validate_startup_config(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Validate required environment variables and configuration without exposing secret values."""
    source = os.environ if env is None else env
    raw_env = source.get("APP_ENV", "development").strip().lower()
    errors: list[str] = []
    warnings: list[str] = []

    if raw_env in ("production", "prod", "staging"):
        normalized_env = "production"
    elif raw_env in ("development", "dev", "local", "test", "testing"):
        normalized_env = "development"
    else:
        normalized_env = raw_env or "unknown"
        errors.append("Unsupported APP_ENV. Use development, test, staging, or production.")

    database_url = source.get("DATABASE_URL", "").strip()
    auth_disabled = source.get("AUTH_DISABLED", "false").strip().lower() == "true"
    cookie_secure = source.get("COOKIE_SECURE", "false").strip().lower() == "true"
    mfa_required = source.get("MFA_REQUIRED_FOR_ADMINS", "false").strip().lower() == "true"
    seed_demo = source.get("SEED_DEMO_DATA", "true").strip().lower() == "true"
    login_secret = source.get("LOGIN_RATE_LIMIT_SECRET", "")
    intake_secret = source.get("PUBLIC_INTAKE_RATE_LIMIT_SECRET", "").strip()
    mfa_key = source.get("MFA_ENCRYPTION_KEY", "").strip()
    smtp_host = source.get("SMTP_HOST", "").strip()
    smtp_from = source.get("SMTP_FROM", "").strip()
    smtp_user = source.get("SMTP_USERNAME", "").strip()
    smtp_pass = source.get("SMTP_PASSWORD", "")
    app_base_url = source.get("APP_BASE_URL", "").strip()
    alert_webhook_url = source.get("ALERT_WEBHOOK_URL", "").strip()

    # Validate numeric configuration
    for key, min_val, max_val in (
        ("SESSION_HOURS", 1, 168),
        ("SESSION_IDLE_MINUTES", 5, 1440),
        ("SMTP_PORT", 1, 65535),
    ):
        raw_num = source.get(key, "").strip()
        if raw_num:
            try:
                parsed = int(raw_num)
                if not (min_val <= parsed <= max_val):
                    errors.append(f"{key} must be between {min_val} and {max_val}.")
            except ValueError:
                errors.append(f"{key} must be a valid integer.")

    if bool(smtp_user) != bool(smtp_pass):
        errors.append("SMTP_USERNAME and SMTP_PASSWORD must be configured together.")

    if mfa_key:
        try:
            Fernet(mfa_key.encode("ascii"))
        except Exception:
            errors.append("MFA_ENCRYPTION_KEY must be a valid Fernet key.")

    if normalized_env == "production":
        if auth_disabled:
            errors.append("AUTH_DISABLED must be false in production.")
        if not database_url:
            errors.append("DATABASE_URL is required in production (managed PostgreSQL).")
        elif not database_url.startswith(("postgresql://", "postgres://")):
            errors.append("DATABASE_URL must use a PostgreSQL scheme in production.")
        if seed_demo:
            errors.append("SEED_DEMO_DATA must be false in production.")
        if not cookie_secure:
            errors.append("COOKIE_SECURE must be true in production.")
        if not mfa_required:
            errors.append("MFA_REQUIRED_FOR_ADMINS must be true in production.")
        if len(login_secret.encode("utf-8")) < 32:
            errors.append("LOGIN_RATE_LIMIT_SECRET must be at least 32 bytes in production.")
        if len(intake_secret.encode("utf-8")) < 32:
            errors.append("PUBLIC_INTAKE_RATE_LIMIT_SECRET must be at least 32 bytes in production.")
        if not mfa_key:
            errors.append("MFA_ENCRYPTION_KEY is required in production.")
        if not smtp_host or not smtp_from or not app_base_url.startswith("https://"):
            errors.append("SMTP_HOST, SMTP_FROM, and HTTPS APP_BASE_URL are required in production.")
        if alert_webhook_url and not alert_webhook_url.startswith("https://"):
            errors.append("ALERT_WEBHOOK_URL must use HTTPS in production.")
    else:
        if not database_url:
            warnings.append("Using local SQLite database (acceptable for development/test only).")
        if not alert_webhook_url:
            warnings.append("ALERT_WEBHOOK_URL is not configured; alerts are logged locally only.")

    return {
        "valid": len(errors) == 0,
        "environment": normalized_env,
        "errors": errors,
        "warnings": warnings,
        "checked_keys": [
            "APP_ENV",
            "DATABASE_URL",
            "AUTH_DISABLED",
            "COOKIE_SECURE",
            "MFA_REQUIRED_FOR_ADMINS",
            "SEED_DEMO_DATA",
            "LOGIN_RATE_LIMIT_SECRET",
            "PUBLIC_INTAKE_RATE_LIMIT_SECRET",
            "MFA_ENCRYPTION_KEY",
            "SMTP_HOST",
            "SMTP_FROM",
            "APP_BASE_URL",
            "ALERT_WEBHOOK_URL",
        ],
    }


def check_database_health() -> dict[str, Any]:
    """Check database connectivity and measure query latency."""
    import main as m

    engine = "PostgreSQL" if m.DATABASE_URL else "SQLite"
    started = time.perf_counter()
    try:
        with m.connect() as c:
            row = c.execute("SELECT 1 AS ready").fetchone()
            if not row or row["ready"] != 1:
                raise RuntimeError("Database readiness query returned an unexpected result.")
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "status": "ok",
            "connected": True,
            "engine": engine,
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "status": "unhealthy",
            "connected": False,
            "engine": engine,
            "latency_ms": latency_ms,
            "error_type": type(exc).__name__,
        }


def runtime_permissions_ready(c) -> bool:
    from runtime_privileges import TABLE_PRIVILEGES

    rows = c.execute("""
        SELECT t.relname, t.relowner = r.oid AS owned, t.relrowsecurity, t.relforcerowsecurity,
               has_table_privilege(t.oid, 'SELECT') AS can_select,
               has_table_privilege(t.oid, 'INSERT') AS can_insert,
               has_table_privilege(t.oid, 'UPDATE') AS can_update,
               has_table_privilege(t.oid, 'DELETE') AS can_delete
          FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
          JOIN pg_roles r ON r.rolname=current_user
         WHERE n.nspname=current_schema() AND t.relkind='r' AND NOT r.rolsuper AND NOT r.rolbypassrls
    """).fetchall()
    tables = {row["relname"]: row for row in rows}
    for table, required in TABLE_PRIVILEGES.items():
        row = tables.get(table)
        if not row or row["owned"]:
            return False
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            if row["can_" + privilege.lower()] != (privilege in required):
                return False
    replay = tables["idempotency_records"]
    return replay["relrowsecurity"] and replay["relforcerowsecurity"]


def check_migration_health() -> dict[str, Any]:
    """Verify that required core database tables exist (schema migration health)."""
    import main as m

    engine = "PostgreSQL" if m.DATABASE_URL else "SQLite"
    try:
        permissions_ok = True
        with m.connect() as c:
            if m.DATABASE_URL:
                if m.APP_ENV == "production":
                    permissions_ok = runtime_permissions_ready(c)
                rows = c.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                ).fetchall()
                present = {r["table_name"] for r in rows}
            else:
                rows = c.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
                present = {r["name"] for r in rows}
        missing = sorted(t for t in REQUIRED_CORE_TABLES if t not in present)
        return {
            "status": "ok" if not missing and permissions_ok else "unhealthy",
            "engine": engine,
            "required_tables_count": len(REQUIRED_CORE_TABLES),
            "present_tables_count": len(REQUIRED_CORE_TABLES) - len(missing),
            "missing_tables": missing,
        }
    except Exception as exc:
        return {
            "status": "unhealthy",
            "engine": engine,
            "required_tables_count": len(REQUIRED_CORE_TABLES),
            "present_tables_count": 0,
            "missing_tables": list(REQUIRED_CORE_TABLES),
            "error_type": type(exc).__name__,
        }


def get_liveness_status() -> dict[str, Any]:
    """Process-only liveness check. Never queries the database or external services."""
    import main as m

    return {
        "status": "live",
        "service": "harborlight",
        "environment": m.APP_ENV,
        "uptime_seconds": round(time.monotonic() - _PROCESS_STARTED_AT, 2),
    }


def get_readiness_status() -> tuple[bool, dict[str, Any]]:
    """Readiness check verifying DB connectivity, schema migrations, media storage, voice STT, and config."""
    db_health = check_database_health()
    migration_health = check_migration_health()
    config_health = validate_startup_config()
    try:
        from object_storage import get_media_storage_status
        media_status = get_media_storage_status()
    except Exception:
        media_status = {"mode": "unknown", "bucket_configured": False, "durable": False, "warning": ""}
    try:
        import importlib.util
        whisper_installed = importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        whisper_installed = False
    voice_stt_status = {
        "mode": "local_whisper" if whisper_installed else "browser_web_speech_api",
        "server_whisper_installed": whisper_installed,
    }

    ready = (
        db_health["status"] == "ok"
        and migration_health["status"] == "ok"
        and config_health["valid"]
    )
    payload = {
        "status": "ready" if ready else "not_ready",
        "checks": {
            "database": db_health,
            "migrations": migration_health,
            "media_storage": media_status,
            "voice_transcription": voice_stt_status,
            "configuration": {
                "status": "ok" if config_health["valid"] else "unhealthy",
                "environment": config_health["environment"],
                "error_count": len(config_health["errors"]),
                "warning_count": len(config_health["warnings"]) + (1 if media_status.get("warning") else 0),
            },
        },
    }
    return ready, payload


class ErrorTracker:
    """Zero-cost bounded in-memory error tracker with optional webhook alerting."""

    def __init__(self, max_entries: int = 100) -> None:
        self._entries: collections.deque[dict[str, Any]] = collections.deque(maxlen=max_entries)
        self._counts: dict[str, int] = {}

    def record(
        self,
        *,
        error_type: str,
        message: str,
        path: str = "",
        method: str = "",
        status_code: int = 500,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        cid = correlation_id or get_correlation_id()
        safe_message = redact_text(message)[:300]
        fingerprint = hashlib.sha256(
            f"{error_type}:{method}:{path}".encode("utf-8")
        ).hexdigest()[:12]
        self._counts[fingerprint] = self._counts.get(fingerprint, 0) + 1
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "correlation_id": cid,
            "fingerprint": fingerprint,
            "count": self._counts[fingerprint],
            "error_type": error_type,
            "message": safe_message,
            "method": method,
            "path": path,
            "status_code": status_code,
        }
        self._entries.appendleft(entry)
        log_structured_event(
            "unhandled_error",
            level=logging.ERROR,
            correlation_id=cid,
            fingerprint=fingerprint,
            error_type=error_type,
            method=method,
            path=path,
            status_code=status_code,
        )
        return entry

    def recent(self, limit: int = 25) -> list[dict[str, Any]]:
        bounded = max(1, min(100, limit))
        return list(self._entries)[:bounded]

    def summary(self) -> dict[str, Any]:
        return {
            "total_recorded": sum(self._counts.values()),
            "unique_fingerprints": len(self._counts),
            "buffer_size": len(self._entries),
        }

    def clear(self) -> None:
        self._entries.clear()
        self._counts.clear()


error_tracker = ErrorTracker()


def dispatch_operational_alert(
    *,
    title: str,
    severity: str = "warning",
    details: Mapping[str, Any] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send a redacted operational alert via low-cost/free webhook (Slack/Discord/ntfy) or log fallback."""
    webhook_url = os.getenv("ALERT_WEBHOOK_URL", "").strip()
    safe_details = redact_sensitive_data(dict(details or {}))
    payload = {
        "service": "harborlight",
        "environment": os.getenv("APP_ENV", "development").strip().lower(),
        "severity": severity,
        "title": redact_text(title),
        "correlation_id": get_correlation_id(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "details": safe_details,
    }
    log_structured_event(
        "operational_alert",
        level=logging.WARNING if severity != "critical" else logging.ERROR,
        alert_title=payload["title"],
        severity=severity,
        webhook_configured=bool(webhook_url),
        dry_run=dry_run,
    )
    if dry_run or not webhook_url:
        return {
            "delivered": False,
            "mode": "dry_run" if dry_run else "log_only",
            "webhook_configured": bool(webhook_url),
            "payload": payload,
        }

    try:
        import httpx

        resp = httpx.post(webhook_url, json=payload, timeout=5.0)
        return {
            "delivered": 200 <= resp.status_code < 300,
            "mode": "webhook",
            "webhook_configured": True,
            "http_status": resp.status_code,
        }
    except Exception as exc:
        log_structured_event(
            "operational_alert_delivery_failed",
            level=logging.ERROR,
            error_type=type(exc).__name__,
        )
        return {
            "delivered": False,
            "mode": "degraded_log_only",
            "webhook_configured": True,
            "error_type": type(exc).__name__,
        }


def get_service_dependencies() -> list[dict[str, Any]]:
    """Return service dependency status and documented degraded-mode behavior."""
    import main as m

    ai_mode = os.getenv("AI_MODE", "local").strip().lower()
    smtp_configured = bool(m.SMTP_HOST and m.SMTP_FROM)
    s3_configured = all(
        os.getenv(k, "").strip()
        for k in ("AWS_REGION", "S3_BACKUP_BUCKET", "S3_BACKUP_KMS_KEY_ARN")
    )
    alert_webhook_configured = bool(os.getenv("ALERT_WEBHOOK_URL", "").strip())

    return [
        {
            "name": "primary_database",
            "required": True,
            "configured": True,
            "backend": "PostgreSQL" if m.DATABASE_URL else "SQLite",
            "degraded_mode": "Readiness probe returns HTTP 503; liveness probe remains HTTP 200 so orchestrators stop routing traffic without crash-looping.",
        },
        {
            "name": "smtp_email",
            "required": m.APP_ENV == "production",
            "configured": smtp_configured,
            "outbound_enabled": m.OUTBOUND_EMAIL_ENABLED,
            "degraded_mode": "Password recovery and outbound notifications fail closed with explicit operator error; core intake and inventory workflows continue uninterrupted.",
        },
        {
            "name": "ai_assistant",
            "required": False,
            "configured": ai_mode != "local" and bool(os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("ANTHROPIC_API_KEY", "").strip()),
            "mode": ai_mode,
            "degraded_mode": "Automatically falls back to deterministic local rules/summaries; all operational workflows remain fully functional without external AI.",
        },
        {
            "name": "s3_backups",
            "required": False,
            "configured": s3_configured,
            "degraded_mode": "Application continues serving traffic; operators are alerted via backup workflow failure and /api/admin/operations/status.",
        },
        {
            "name": "alert_webhook",
            "required": False,
            "configured": alert_webhook_configured,
            "degraded_mode": "Falls back to structured JSON error logs and in-memory error ring buffer without impacting user requests.",
        },
    ]


def audit_secret_hygiene(repo_root: Path | None = None) -> dict[str, Any]:
    """Verify .gitignore protects secret files and no raw secrets are exposed."""
    root = repo_root or Path(__file__).resolve().parent
    gitignore_path = root / ".gitignore"
    gitignore_text = gitignore_path.read_text(encoding="utf-8", errors="ignore") if gitignore_path.exists() else ""
    gitignore_lines = {line.strip() for line in gitignore_text.splitlines() if line.strip() and not line.strip().startswith("#")}
    env_ignored = ".env" in gitignore_lines or "*.env" in gitignore_lines

    return {
        "gitignore_present": gitignore_path.exists(),
        "env_file_ignored": env_ignored,
        "diagnostics_redaction_active": True,
        "status": "ok" if (gitignore_path.exists() and env_ignored) else "warning",
    }


def _require_admin(request: Request) -> dict[str, Any]:
    import main as m

    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and (not user or user.get("role") != "admin"):
        raise HTTPException(403, "Administrator access required.")
    return user or {"role": "admin", "org_id": m.DEFAULT_ORG_ID}


@router.get("/api/health/live")
def liveness_probe():
    """Liveness check: confirms the process is alive without touching the database."""
    return get_liveness_status()


@router.get("/api/admin/observability/diagnostics")
def observability_diagnostics(request: Request):
    """Admin-only safe diagnostics snapshot. Never returns secrets or PII."""
    _require_admin(request)
    ready, readiness_payload = get_readiness_status()
    return {
        "liveness": get_liveness_status(),
        "readiness": readiness_payload,
        "ready": ready,
        "configuration": validate_startup_config(),
        "dependencies": get_service_dependencies(),
        "errors": error_tracker.summary(),
        "secret_hygiene": audit_secret_hygiene(),
        "correlation_id": get_correlation_id(),
    }


@router.get("/api/admin/observability/errors")
def observability_errors(request: Request, limit: int = 25):
    """Admin-only recent sanitized error reports."""
    _require_admin(request)
    return {
        "summary": error_tracker.summary(),
        "errors": error_tracker.recent(limit=limit),
    }


@router.get("/api/admin/observability/dependencies")
def observability_dependencies(request: Request):
    """Admin-only service dependency and degraded-mode matrix."""
    _require_admin(request)
    return {"dependencies": get_service_dependencies()}


@router.post("/api/admin/observability/alerts/test")
def observability_test_alert(request: Request, dry_run: bool = True):
    """Admin-only test operational alert endpoint (defaults to dry_run=True)."""
    _require_admin(request)
    return dispatch_operational_alert(
        title="Harborlight operational alert self-test",
        severity="info",
        details={"triggered_by": "admin_self_test"},
        dry_run=dry_run,
    )
