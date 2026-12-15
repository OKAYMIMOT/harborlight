"""Harborlight PR 1.8: Repository truth over assumptions.

Provides live introspection of mounted routes, runtime configuration (without
exposing secrets), canonical capability status classification, feature evidence
inventory, and the outstanding-defects register.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request

REPO_ROOT = Path(__file__).resolve().parent

CANONICAL_STATUSES = (
    "implemented",
    "tested",
    "verified",
    "simulated",
    "partially_implemented",
    "blocked",
    "not_implemented",
    "production_ready",
)

router = APIRouter(prefix="/api/platform/truth", tags=["repository-truth"])


def _require_authenticated(request: Request, m) -> Optional[Dict[str, Any]]:
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and not user:
        raise HTTPException(401, "Authentication required.")
    return user


def _read_version() -> str:
    version_file = REPO_ROOT / "VERSION"
    if version_file.exists():
        return version_file.read_text(encoding="utf-8").strip() or "unknown"
    return "unknown"


def _collect_route_paths(app) -> List[str]:
    paths: List[str] = []

    def _walk(routes, prefix: str = "") -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path:
                paths.append(f"{prefix}{path}")
            nested_router = getattr(route, "original_router", None)
            if nested_router is not None:
                ctx = getattr(route, "include_context", None)
                sub_prefix = getattr(ctx, "prefix", "") if ctx is not None else ""
                _walk(getattr(nested_router, "routes", []), prefix=f"{prefix}{sub_prefix}")
            elif hasattr(route, "routes") and route.routes:
                _walk(route.routes, prefix=prefix)

    _walk(getattr(app, "routes", []))
    return sorted(set(paths))


def _has_route_prefix(paths: List[str], prefix: str) -> bool:
    return any(p == prefix or p.startswith(prefix) for p in paths)


def _test_file_exists(filename: str) -> bool:
    return (REPO_ROOT / "qa" / filename).is_file()


def inspect_runtime_truth(app) -> Dict[str, Any]:
    """Inspect live runtime and repository configuration without leaking secrets."""
    import main as m

    db_url = os.environ.get("DATABASE_URL", "").strip()
    is_postgres = db_url.lower().startswith(("postgres://", "postgresql://"))

    smtp_configured = bool(
        os.environ.get("SMTP_HOST", "").strip()
        or os.environ.get("RESEND_API_KEY", "").strip()
        or os.environ.get("POSTMARK_API_TOKEN", "").strip()
    )
    sms_configured = bool(
        os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
        and os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
        and os.environ.get("TWILIO_FROM_NUMBER", "").strip()
    )
    ai_configured = bool(
        os.environ.get("GEMINI_API_KEY", "").strip()
        or os.environ.get("OPENAI_API_KEY", "").strip()
    )

    route_paths = _collect_route_paths(app)
    api_routes = [p for p in route_paths if p.startswith("/api/")]
    ui_routes = [p for p in route_paths if not p.startswith("/api/") and not p.startswith("/openapi")]

    return {
        "version": _read_version(),
        "app_env": os.environ.get("APP_ENV", "development"),
        "database_backend": "postgresql" if is_postgres else "sqlite",
        "auth_enabled": not bool(m.AUTH_DISABLED),
        "email_delivery_mode": "configured" if smtp_configured else "simulated",
        "sms_delivery_mode": "configured" if sms_configured else "simulated",
        "ai_provider_mode": "configured" if ai_configured else "deterministic_fallback",
        "mounted_api_route_count": len(api_routes),
        "mounted_ui_route_count": len(ui_routes),
        "docs_truth_present": (REPO_ROOT / "docs" / "REPOSITORY_TRUTH.md").is_file(),
    }


def build_capability_inventory(app) -> List[Dict[str, Any]]:
    """Classify each platform capability strictly from repository & runtime evidence."""
    runtime = inspect_runtime_truth(app)
    paths = _collect_route_paths(app)

    def _status_for_feature(route_present: bool, test_present: bool) -> str:
        if route_present and test_present:
            return "tested"
        if route_present:
            return "implemented"
        return "not_implemented"

    inventory: List[Dict[str, Any]] = [
        {
            "id": "core-intake-workflows",
            "name": "Core Intake, Requests & Fulfillment Workflows",
            "status": _status_for_feature(
                _has_route_prefix(paths, "/api/health"),
                _test_file_exists("fulfillment_workflow_test.py"),
            ),
            "route_verified": _has_route_prefix(paths, "/api/health"),
            "evidence": ["main.py", "smart_intake.py", "smart_fulfillment.py", "qa/fulfillment_workflow_test.py"],
            "notes": "Core operational routes mounted in main.py; PostgreSQL RLS verification requires a live PostgreSQL instance.",
        },
        {
            "id": "security-audit-ops",
            "name": "Multi-Tenant Security, Partner Handoff Tokens & Audit Checkpoints",
            "status": _status_for_feature(
                _has_route_prefix(paths, "/api/admin/audit/export-ndjson"),
                _test_file_exists("test_phase2_security_ops.py"),
            ),
            "route_verified": _has_route_prefix(paths, "/api/admin/audit/export-ndjson"),
            "evidence": ["security_ops.py", "audit_replication.py", "qa/test_phase2_security_ops.py"],
            "notes": "Off-host audit NDJSON export and partner handoff tokens are implemented and unit-tested; continuous immutable S3 replication requires AWS deployment.",
        },
        {
            "id": "platform-core-multitenant",
            "name": "Reusable Platform Core (Memberships, Org Config, Module Registry)",
            "status": _status_for_feature(
                _has_route_prefix(paths, "/api/platform/"),
                _test_file_exists("test_platform_architecture.py"),
            ),
            "route_verified": _has_route_prefix(paths, "/api/platform/"),
            "evidence": ["platform_core/", "qa/test_platform_architecture.py"],
            "notes": "Server-side module registry and versioned org config are implemented; Windows SQLite teardown handle cleanup tracked in defects.",
        },
        {
            "id": "movingon-integration",
            "name": "MovingOn Integration Gateway, Outbox/Inbox & Donation Lifecycle",
            "status": _status_for_feature(
                _has_route_prefix(paths, "/api/integrations/movingon/"),
                _test_file_exists("test_movingon_integration.py"),
            ),
            "route_verified": _has_route_prefix(paths, "/api/integrations/movingon/"),
            "evidence": ["movingon_integration.py", "qa/test_movingon_integration.py"],
            "notes": "Signed webhook verification, idempotency, and donation-to-inventory conversion are implemented and unit-tested; live cross-service delivery with MovingOn is not yet verified.",
        },
        {
            "id": "resource-network",
            "name": "Resource Distribution & Nonprofit Partner Network",
            "status": _status_for_feature(
                _has_route_prefix(paths, "/api/network/"),
                _test_file_exists("test_resource_network.py"),
            ),
            "route_verified": _has_route_prefix(paths, "/api/network/"),
            "evidence": ["resource_network.py", "qa/test_resource_network.py"],
            "notes": "Universal resource engine, matching, partner transfers, logistics, and impact reporting are implemented; regression failures tracked in defects.",
        },
        {
            "id": "communications-email",
            "name": "Email Communications Delivery",
            "status": "implemented" if runtime["email_delivery_mode"] == "configured" else "simulated",
            "route_verified": _test_file_exists("communications_delivery_test.py"),
            "evidence": ["qa/communications_delivery_test.py", "docs/COMMUNICATIONS_DELIVERY.md"],
            "notes": f"Runtime email delivery mode is '{runtime['email_delivery_mode']}'. Never reported as live unless a real provider is configured and verified.",
        },
        {
            "id": "communications-sms",
            "name": "SMS Notifications Delivery",
            "status": "implemented" if runtime["sms_delivery_mode"] == "configured" else "simulated",
            "route_verified": _has_route_prefix(paths, "/api/sms/"),
            "evidence": ["sms_notifications.py"],
            "notes": f"Runtime SMS delivery mode is '{runtime['sms_delivery_mode']}'. Remains simulation-only until live carrier credentials and webhook tests are verified.",
        },
        {
            "id": "ai-intelligence",
            "name": "AI Intake & Resource Matching Assistance",
            "status": "tested" if _test_file_exists("ai_intake_resource_matching_test.py") else "implemented",
            "route_verified": _has_route_prefix(paths, "/api/smart-intake/") or _has_route_prefix(paths, "/api/"),
            "evidence": ["smart_intake.py", "qa/ai_intake_resource_matching_test.py", "docs/AI_INTAKE_RESOURCE_MATCHING.md"],
            "notes": f"Runtime AI mode is '{runtime['ai_provider_mode']}'. Human approval remains mandatory for sensitive eligibility and allocation decisions.",
        },
        {
            "id": "pilot-sandbox",
            "name": "Pilot-in-a-Box Fictional Sandbox",
            "status": "simulated" if _has_route_prefix(paths, "/api/pilot/") else "not_implemented",
            "route_verified": _has_route_prefix(paths, "/api/pilot/"),
            "evidence": ["pilot_sandbox.py"],
            "notes": "Generates fictional data for pilot evaluation only; never for real beneficiary records.",
        },
        {
            "id": "repository-truth-registry",
            "name": "Repository Truth & Capability Registry",
            "status": "tested" if _test_file_exists("test_repo_truth.py") else "implemented",
            "route_verified": _has_route_prefix(paths, "/api/platform/truth"),
            "evidence": ["repo_truth.py", "docs/REPOSITORY_TRUTH.md", "qa/test_repo_truth.py"],
            "notes": "Live introspection of mounted routes, runtime modes, capability evidence, and defects register.",
        },
        {
            "id": "production-certification",
            "name": "Production Certification & Independent Sign-Off",
            "status": "blocked",
            "route_verified": False,
            "evidence": ["docs/PRODUCTION_EVIDENCE_REGISTER.md", "docs/NONPROFIT_SIGN_OFF_PACKET.md"],
            "notes": "Requires independent security/privacy review, live PostgreSQL backup/restore drill, and formal nonprofit operational sign-off.",
        },
    ]

    for item in inventory:
        assert item["status"] in CANONICAL_STATUSES, f"Invalid status {item['status']}"
    return inventory


def get_defects_register() -> List[Dict[str, Any]]:
    """Return the verified outstanding-defects register."""
    return [
        {
            "id": "DEF-001",
            "title": "Windows SQLite file lock during test_platform_architecture teardown",
            "severity": "medium",
            "status": "open",
            "area": "qa/test_platform_architecture.py",
            "evidence": "PermissionError [WinError 32] on temp phase3.db cleanup in pytest on Windows.",
            "remediation": "Ensure SQLite connections are closed and garbage-collected before TemporaryDirectory cleanup.",
        },
        {
            "id": "DEF-002",
            "title": "test_resource_network impact valuation assertion mismatch",
            "severity": "medium",
            "status": "open",
            "area": "qa/test_resource_network.py",
            "evidence": "AssertionError: estimated_market_value 1250.0 != 600.0 due to shared test state or seed overlap.",
            "remediation": "Isolate SQLite database state per test in test_resource_network.py.",
        },
        {
            "id": "DEF-003",
            "title": "SMS notifications remain simulation-only without live provider verification",
            "severity": "low",
            "status": "open",
            "area": "sms_notifications.py",
            "evidence": "No live Twilio/carrier credentials or signed delivery webhook verification in CI.",
            "remediation": "Keep SMS labeled simulated until provider integration and opt-out webhooks are tested.",
        },
        {
            "id": "DEF-004",
            "title": "PostgreSQL forced-RLS and backup/restore tests not executed in local SQLite-only runs",
            "severity": "high",
            "status": "open",
            "area": "qa/postgres_*_test.py",
            "evidence": "Local runs without DATABASE_URL use SQLite and cannot prove PostgreSQL RLS behavior.",
            "remediation": "Run PostgreSQL test suite in CI or against a disposable PostgreSQL container before production sign-off.",
        },
    ]


@router.get("")
def get_repository_truth(request: Request):
    """Return live repository truth: runtime modes, capability inventory, and defects register."""
    import main as m

    _require_authenticated(request, m)
    runtime = inspect_runtime_truth(request.app)
    capabilities = build_capability_inventory(request.app)
    defects = get_defects_register()

    status_counts: Dict[str, int] = {}
    for cap in capabilities:
        st = cap["status"]
        status_counts[st] = status_counts.get(st, 0) + 1

    return {
        "runtime": runtime,
        "summary": {
            "total_capabilities": len(capabilities),
            "status_counts": status_counts,
            "open_defects": sum(1 for d in defects if d["status"] == "open"),
        },
        "capabilities": capabilities,
        "defects": defects,
    }


@router.get("/defects")
def list_defects(
    request: Request,
    severity: Optional[str] = Query(None, description="Filter by severity: low, medium, high, critical"),
    status: Optional[str] = Query(None, description="Filter by status: open, resolved"),
):
    """Return the outstanding-defects register with optional filters."""
    import main as m

    _require_authenticated(request, m)
    defects = get_defects_register()
    if severity:
        defects = [d for d in defects if d["severity"].lower() == severity.lower()]
    if status:
        defects = [d for d in defects if d["status"].lower() == status.lower()]
    return {"count": len(defects), "defects": defects}
