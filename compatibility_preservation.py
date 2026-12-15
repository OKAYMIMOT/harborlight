"""Harborlight PR 1.9: Preserve Before Replacing — API Contract & Schema Compatibility Layer.

Enforces the Harborlight engineering principle "Preserve before replacing":
- Verifies that core legacy and platform API contracts remain mounted on the FastAPI app.
- Verifies that core database tables and required columns (including tenant ownership) are preserved.
- Provides a compatibility alias layer (/api/v1/*) so incremental refactoring does not break clients.
- Validates proposed migrations against non-destructive preservation rules (requiring an explicit
  migration plan and rollback strategy before allowing breaking changes).
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from main import connect, query, stamp

router = APIRouter(tags=["compatibility-preservation"])

# Canonical API contracts that must remain preserved across incremental refactors.
REQUIRED_API_CONTRACTS: list[dict[str, str]] = [
    {"method": "GET", "path": "/api/health", "domain": "core"},
    {"method": "GET", "path": "/api/health/ready", "domain": "core"},
    {"method": "GET", "path": "/api/requests", "domain": "intake"},
    {"method": "POST", "path": "/api/requests", "domain": "intake"},
    {"method": "GET", "path": "/api/inventory", "domain": "inventory"},
    {"method": "POST", "path": "/api/inventory", "domain": "inventory"},
    {"method": "GET", "path": "/api/donors", "domain": "donors"},
    {"method": "GET", "path": "/api/people", "domain": "people"},
    {"method": "GET", "path": "/api/shifts", "domain": "scheduling"},
    {"method": "GET", "path": "/api/report", "domain": "reporting"},
    {"method": "GET", "path": "/api/admin/audit", "domain": "audit"},
]

# Core database tables and required columns that must not be silently dropped.
REQUIRED_SCHEMA_TABLES: dict[str, tuple[str, ...]] = {
    "requests": ("id", "ref", "need", "status", "org_id"),
    "inventory": ("id", "name", "category", "quantity", "org_id"),
    "donors": ("id", "name", "org_id"),
    "people": ("id", "name", "org_id"),
    "referrals": ("id", "org_id"),
    "audit_log": ("id", "action", "created_at"),
}

# Active compatibility aliases maintained during incremental refactoring.
COMPATIBILITY_ALIASES: list[dict[str, str]] = [
    {
        "alias": "/api/v1/health",
        "target": "/api/health",
        "status": "active",
        "policy": "preserve-before-replacing",
    },
    {
        "alias": "/api/v1/status",
        "target": "/api/compatibility/contracts",
        "status": "active",
        "policy": "preserve-before-replacing",
    },
]

_DESTRUCTIVE_OPERATIONS = {
    "drop_table",
    "drop_column",
    "remove_endpoint",
    "rewrite_from_scratch",
    "disable_rls",
}


def inspect_api_contracts(app: Any) -> dict[str, Any]:
    """Inspect mounted FastAPI routes and verify all required API contracts exist."""
    mounted: set[tuple[str, str]] = set()
    for route in getattr(app, "routes", []):
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None) or set()
        if path:
            for method in methods:
                mounted.add((method.upper(), path))

    results: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    for contract in REQUIRED_API_CONTRACTS:
        key = (contract["method"].upper(), contract["path"])
        present = key in mounted
        entry = {**contract, "preserved": present}
        results.append(entry)
        if not present:
            missing.append(contract)

    return {
        "checked_at": stamp(),
        "total_contracts": len(REQUIRED_API_CONTRACTS),
        "preserved_count": len(REQUIRED_API_CONTRACTS) - len(missing),
        "missing_count": len(missing),
        "all_preserved": len(missing) == 0,
        "contracts": results,
        "missing": missing,
    }


def inspect_schema_preservation() -> dict[str, Any]:
    """Verify core database tables and required columns are intact."""
    table_reports: list[dict[str, Any]] = []
    missing_items: list[str] = []

    with connect() as c:
        existing_tables = {
            row["name"]
            for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for table, req_cols in REQUIRED_SCHEMA_TABLES.items():
            if table not in existing_tables:
                table_reports.append(
                    {"table": table, "exists": False, "missing_columns": list(req_cols), "preserved": False}
                )
                missing_items.append(f"table:{table}")
                continue
            cols = {row["name"] for row in c.execute(f"PRAGMA table_info({table})").fetchall()}
            missing_cols = [col for col in req_cols if col not in cols]
            preserved = len(missing_cols) == 0
            table_reports.append(
                {"table": table, "exists": True, "missing_columns": missing_cols, "preserved": preserved}
            )
            for col in missing_cols:
                missing_items.append(f"column:{table}.{col}")

    return {
        "checked_at": stamp(),
        "total_tables": len(REQUIRED_SCHEMA_TABLES),
        "all_preserved": len(missing_items) == 0,
        "missing": missing_items,
        "tables": table_reports,
    }


def evaluate_migration_proposal(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate a proposed change against Harborlight's preserve-before-replacing policy."""
    operation = str(payload.get("operation") or "").strip().lower()
    target = str(payload.get("target") or "").strip()
    migration_plan_id = str(payload.get("migration_plan_id") or "").strip()
    rollback_strategy = str(payload.get("rollback_strategy") or "").strip()
    compatibility_layer = bool(payload.get("compatibility_layer", False))

    if not operation or not target:
        raise HTTPException(400, "Both 'operation' and 'target' are required.")

    is_destructive = operation in _DESTRUCTIVE_OPERATIONS
    violations: list[str] = []

    if operation == "rewrite_from_scratch":
        violations.append("Rewriting the application from scratch is prohibited; use incremental refactoring.")
    if operation == "disable_rls":
        violations.append("Disabling RLS or weakening tenant isolation is prohibited.")
    if is_destructive and not migration_plan_id:
        violations.append("Destructive changes require an explicit planned 'migration_plan_id'.")
    if is_destructive and not rollback_strategy:
        violations.append("Destructive changes require a documented 'rollback_strategy'.")
    if operation == "remove_endpoint" and not compatibility_layer:
        violations.append("Removing an endpoint requires an active compatibility_layer or deprecation alias.")

    allowed = len(violations) == 0
    return {
        "operation": operation,
        "target": target,
        "is_destructive": is_destructive,
        "allowed": allowed,
        "violations": violations,
        "policy": "preserve-before-replacing",
    }


@router.get("/api/compatibility/contracts")
def get_api_contracts(request: Request) -> dict[str, Any]:
    return inspect_api_contracts(request.app)


@router.get("/api/compatibility/schema")
def get_schema_preservation() -> dict[str, Any]:
    return inspect_schema_preservation()


@router.get("/api/compatibility/aliases")
def get_compatibility_aliases() -> dict[str, Any]:
    return {"aliases": COMPATIBILITY_ALIASES, "policy": "preserve-before-replacing"}


@router.post("/api/compatibility/check-migration")
def check_migration_proposal(payload: dict[str, Any]) -> dict[str, Any]:
    return evaluate_migration_proposal(payload)


@router.get("/api/v1/health")
def v1_health_compat(response: Response) -> dict[str, Any]:
    response.headers["X-Harborlight-Compat-Layer"] = "preserved"
    return {"status": "ok", "compat_alias": "/api/v1/health", "target": "/api/health"}


@router.get("/api/v1/status")
def v1_status_compat(request: Request, response: Response) -> dict[str, Any]:
    response.headers["X-Harborlight-Compat-Layer"] = "preserved"
    contracts = inspect_api_contracts(request.app)
    schema = inspect_schema_preservation()
    return {
        "status": "ok" if (contracts["all_preserved"] and schema["all_preserved"]) else "degraded",
        "compat_alias": "/api/v1/status",
        "contracts_preserved": contracts["all_preserved"],
        "schema_preserved": schema["all_preserved"],
    }
