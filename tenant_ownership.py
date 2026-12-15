"""Harborlight PR 1.13 — Tenant ownership.

Enforces explicit tenant ownership and forced PostgreSQL Row-Level Security (RLS)
governance across all organization-owned records:
1. Canonical table ownership registry separating tenant-owned vs global-system tables.
2. Live database schema & orphan-row audit (detects missing org_id columns,
   unregistered tables, and NULL org_id orphan records).
3. Deterministic forced PostgreSQL RLS DDL generator (ENABLE + FORCE ROW LEVEL
   SECURITY + tenant isolation USING / WITH CHECK policies).
4. Runtime database role restriction verifier (no SUPERUSER, no BYPASSRLS).
5. Application-layer tenant ownership helpers (require, assert, stamp, filter).
"""
from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/tenant-ownership", tags=["tenant-ownership"])

TENANT_COLUMN = "org_id"
RLS_SESSION_SETTING = "app.current_org_id"

_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


@dataclass(frozen=True)
class TableOwnershipSpec:
    table: str
    scope: str  # "tenant_owned" | "global_system"
    tenant_column: str | None = TENANT_COLUMN
    requires_forced_rls: bool = True
    rationale: str = ""


# Canonical registry of Harborlight database tables.
TABLE_OWNERSHIP_REGISTRY: dict[str, TableOwnershipSpec] = {
    # Global / system tables (not tenant-scoped)
    "organizations": TableOwnershipSpec(
        table="organizations",
        scope="global_system",
        tenant_column=None,
        requires_forced_rls=False,
        rationale="Root tenant directory table.",
    ),
    "login_rate_limits": TableOwnershipSpec(
        table="login_rate_limits",
        scope="global_system",
        tenant_column=None,
        requires_forced_rls=False,
        rationale="Pre-authentication IP/account rate-limit buckets.",
    ),
    "public_intake_rate_limits": TableOwnershipSpec(
        table="public_intake_rate_limits",
        scope="global_system",
        tenant_column=None,
        requires_forced_rls=False,
        rationale="Pre-authentication public intake rate-limit buckets.",
    ),
    "schema_migrations": TableOwnershipSpec(
        table="schema_migrations",
        scope="global_system",
        tenant_column=None,
        requires_forced_rls=False,
        rationale="Database migration version tracking.",
    ),
    # Organization-owned tables (explicit org_id + forced PostgreSQL RLS)
    "users": TableOwnershipSpec("users", "tenant_owned", TENANT_COLUMN, True, "Organization staff/member accounts."),
    "requests": TableOwnershipSpec("requests", "tenant_owned", TENANT_COLUMN, True, "Beneficiary assistance requests."),
    "inventory": TableOwnershipSpec("inventory", "tenant_owned", TENANT_COLUMN, True, "Organization inventory catalog."),
    "movements": TableOwnershipSpec("movements", "tenant_owned", TENANT_COLUMN, True, "Inventory stock movements."),
    "people": TableOwnershipSpec("people", "tenant_owned", TENANT_COLUMN, True, "Staff and volunteer directory."),
    "shifts": TableOwnershipSpec("shifts", "tenant_owned", TENANT_COLUMN, True, "Volunteer shift schedules."),
    "volunteer_shift_assignments": TableOwnershipSpec(
        "volunteer_shift_assignments", "tenant_owned", TENANT_COLUMN, True, "Volunteer shift assignments."
    ),
    "donors": TableOwnershipSpec("donors", "tenant_owned", TENANT_COLUMN, True, "Organization donor records."),
    "donations": TableOwnershipSpec("donations", "tenant_owned", TENANT_COLUMN, True, "Monetary and in-kind donations."),
    "messages": TableOwnershipSpec("messages", "tenant_owned", TENANT_COLUMN, True, "Outbound/inbound communications."),
    "communication_consents": TableOwnershipSpec(
        "communication_consents", "tenant_owned", TENANT_COLUMN, True, "Recipient communication consent records."
    ),
    "message_delivery_attempts": TableOwnershipSpec(
        "message_delivery_attempts", "tenant_owned", TENANT_COLUMN, True, "Message provider delivery attempts."
    ),
    "providers": TableOwnershipSpec("providers", "tenant_owned", TENANT_COLUMN, True, "External service providers."),
    "referrals": TableOwnershipSpec("referrals", "tenant_owned", TENANT_COLUMN, True, "Beneficiary provider referrals."),
    "provider_followup_tasks": TableOwnershipSpec(
        "provider_followup_tasks", "tenant_owned", TENANT_COLUMN, True, "Referral follow-up tasks."
    ),
    "provider_communication_logs": TableOwnershipSpec(
        "provider_communication_logs", "tenant_owned", TENANT_COLUMN, True, "Provider communication audit logs."
    ),
    "resource_assets": TableOwnershipSpec(
        "resource_assets", "tenant_owned", TENANT_COLUMN, True, "Tracked resource lots and assets."
    ),
    "partner_organizations": TableOwnershipSpec(
        "partner_organizations", "tenant_owned", TENANT_COLUMN, True, "Partner organization relationships."
    ),
    "partner_transfers": TableOwnershipSpec(
        "partner_transfers", "tenant_owned", TENANT_COLUMN, True, "Inter-organization resource transfers."
    ),
    "logistics_deliveries": TableOwnershipSpec(
        "logistics_deliveries", "tenant_owned", TENANT_COLUMN, True, "Pickup and delivery logistics manifests."
    ),
    "ai_recommendations": TableOwnershipSpec(
        "ai_recommendations", "tenant_owned", TENANT_COLUMN, True, "AI triage and allocation recommendations."
    ),
    "audit_log": TableOwnershipSpec(
        "audit_log", "tenant_owned", TENANT_COLUMN, True, "Organization-scoped security and workflow audit log."
    ),
}


def _validate_identifier(name: str) -> str:
    if not isinstance(name, str) or not _SAFE_IDENT_RE.match(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return name


def require_tenant_id(org_id: Any) -> int:
    """Validate and return a positive integer tenant (organization) ID."""
    if isinstance(org_id, bool) or not isinstance(org_id, int) or org_id <= 0:
        raise ValueError("Explicit positive integer org_id is required for tenant-owned records.")
    return org_id


def assert_record_ownership(
    record: dict[str, Any],
    active_org_id: int,
    *,
    tenant_column: str = TENANT_COLUMN,
) -> int:
    """Assert that a record explicitly carries tenant ownership matching active_org_id.

    Raises PermissionError if the tenant column is missing, NULL, invalid, or
    belongs to a different organization.
    """
    expected = require_tenant_id(active_org_id)
    if not isinstance(record, dict):
        raise PermissionError("Record must be a mapping with explicit tenant ownership.")
    if tenant_column not in record or record[tenant_column] is None:
        raise PermissionError(f"Record is missing explicit tenant ownership column '{tenant_column}'.")
    actual = record[tenant_column]
    if isinstance(actual, bool) or not isinstance(actual, int) or actual <= 0:
        raise PermissionError(f"Record has invalid '{tenant_column}' value.")
    if actual != expected:
        raise PermissionError(
            f"Cross-tenant ownership violation: record {tenant_column}={actual} does not match active org {expected}."
        )
    return actual


def stamp_tenant_ownership(
    record: dict[str, Any],
    active_org_id: int,
    *,
    tenant_column: str = TENANT_COLUMN,
) -> dict[str, Any]:
    """Return a copy of record stamped with explicit tenant ownership.

    Refuses to overwrite an existing conflicting org_id belonging to another tenant.
    """
    expected = require_tenant_id(active_org_id)
    if tenant_column in record and record[tenant_column] is not None:
        existing = record[tenant_column]
        if existing != expected:
            raise PermissionError(
                f"Cannot stamp {tenant_column}={expected} on record already owned by {existing}."
            )
    stamped = dict(record)
    stamped[tenant_column] = expected
    return stamped


def filter_records_by_tenant(
    records: list[dict[str, Any]],
    active_org_id: int,
    *,
    tenant_column: str = TENANT_COLUMN,
) -> list[dict[str, Any]]:
    """Filter records to only those explicitly owned by active_org_id."""
    expected = require_tenant_id(active_org_id)
    return [
        rec
        for rec in records
        if isinstance(rec, dict)
        and not isinstance(rec.get(tenant_column), bool)
        and rec.get(tenant_column) == expected
    ]


def get_tenant_owned_tables() -> list[TableOwnershipSpec]:
    return [spec for spec in TABLE_OWNERSHIP_REGISTRY.values() if spec.scope == "tenant_owned"]


def generate_forced_rls_sql(
    tables: list[str] | None = None,
    *,
    session_setting: str = RLS_SESSION_SETTING,
) -> str:
    """Generate idempotent PostgreSQL forced RLS DDL for tenant-owned tables."""
    if tables is None:
        specs = get_tenant_owned_tables()
    else:
        specs = []
        for t in tables:
            _validate_identifier(t)
            spec = TABLE_OWNERSHIP_REGISTRY.get(t)
            if spec is None:
                raise KeyError(f"Table '{t}' is not in TABLE_OWNERSHIP_REGISTRY.")
            if not spec.requires_forced_rls or not spec.tenant_column:
                raise ValueError(f"Table '{t}' is global_system and does not use tenant RLS.")
            specs.append(spec)

    blocks: list[str] = [
        "-- Harborlight PR 1.13 — Forced PostgreSQL Row-Level Security (RLS)",
        "-- Runtime role MUST NOT have SUPERUSER or BYPASSRLS.",
    ]
    for spec in specs:
        tbl = _validate_identifier(spec.table)
        col = _validate_identifier(spec.tenant_column or TENANT_COLUMN)
        policy = f"{tbl}_tenant_isolation"
        predicate = f"{col} = NULLIF(current_setting('{session_setting}', true), '')::bigint"
        blocks.append(
            "\n".join(
                [
                    f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;",
                    f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;",
                    f"DROP POLICY IF EXISTS {policy} ON {tbl};",
                    f"CREATE POLICY {policy} ON {tbl}",
                    f"    USING ({predicate})",
                    f"    WITH CHECK ({predicate});",
                ]
            )
        )
    return "\n\n".join(blocks) + "\n"


def verify_runtime_role_restrictions(role_flags: dict[str, Any]) -> dict[str, Any]:
    """Verify that the PostgreSQL runtime role cannot bypass RLS or escalate privileges."""
    forbidden_true = ("rolsuper", "rolbypassrls", "rolcreaterole", "rolcreatedb")
    violations: list[str] = []
    for flag in forbidden_true:
        if bool(role_flags.get(flag, False)):
            violations.append(f"Runtime database role must not have {flag}=true.")
    role_name = str(role_flags.get("rolname", "harborlight_app"))
    return {
        "role": role_name,
        "compliant": len(violations) == 0,
        "violations": violations,
        "checked_flags": list(forbidden_true),
    }


def audit_sqlite_tenant_ownership(conn: sqlite3.Connection) -> dict[str, Any]:
    """Audit a SQLite database for explicit org_id columns and orphan NULL rows."""
    cur = conn.cursor()
    cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    existing_tables = [row[0] for row in cur.fetchall()]

    missing_tenant_column: list[str] = []
    orphan_row_counts: dict[str, int] = {}
    unregistered_tables: list[str] = []
    compliant_tenant_tables: list[str] = []
    global_tables_present: list[str] = []

    for table in existing_tables:
        spec = TABLE_OWNERSHIP_REGISTRY.get(table)
        if spec is None:
            unregistered_tables.append(table)
            continue
        if spec.scope == "global_system":
            global_tables_present.append(table)
            continue

        col = spec.tenant_column or TENANT_COLUMN
        cur.execute(f"PRAGMA table_info({table})")
        columns = {row[1] for row in cur.fetchall()}
        if col not in columns:
            missing_tenant_column.append(table)
            continue

        cur.execute(f"SELECT COUNT(*) FROM {table} WHERE {col} IS NULL OR {col} <= 0")
        orphans = int(cur.fetchone()[0])
        if orphans > 0:
            orphan_row_counts[table] = orphans
        else:
            compliant_tenant_tables.append(table)

    compliant = (
        len(missing_tenant_column) == 0
        and len(orphan_row_counts) == 0
        and len(unregistered_tables) == 0
    )
    return {
        "compliant": compliant,
        "tables_inspected": len(existing_tables),
        "compliant_tenant_tables": compliant_tenant_tables,
        "global_tables_present": global_tables_present,
        "missing_tenant_column": missing_tenant_column,
        "orphan_row_counts": orphan_row_counts,
        "unregistered_tables": unregistered_tables,
        "rls_policy_tables_count": len(get_tenant_owned_tables()),
    }


def _resolve_default_db_path() -> Path:
    env_path = os.getenv("HARBORLIGHT_DB_PATH") or os.getenv("DB_PATH")
    if env_path:
        return Path(env_path)
    return Path(__file__).resolve().parent / "harborlight.db"


class RoleCheckRequest(BaseModel):
    rolname: str = Field(default="harborlight_app", min_length=1, max_length=64)
    rolsuper: bool = False
    rolbypassrls: bool = False
    rolcreaterole: bool = False
    rolcreatedb: bool = False


class RecordOwnershipCheckRequest(BaseModel):
    active_org_id: int = Field(..., gt=0)
    record: dict[str, Any]
    tenant_column: str = Field(default=TENANT_COLUMN)


@router.get("/registry")
def api_tenant_ownership_registry() -> dict[str, Any]:
    """Return the canonical table ownership classification registry."""
    tenant_tables = [asdict(s) for s in TABLE_OWNERSHIP_REGISTRY.values() if s.scope == "tenant_owned"]
    global_tables = [asdict(s) for s in TABLE_OWNERSHIP_REGISTRY.values() if s.scope == "global_system"]
    return {
        "tenant_column": TENANT_COLUMN,
        "rls_session_setting": RLS_SESSION_SETTING,
        "tenant_owned_count": len(tenant_tables),
        "global_system_count": len(global_tables),
        "tenant_owned": tenant_tables,
        "global_system": global_tables,
    }


@router.get("/audit")
def api_tenant_ownership_audit() -> dict[str, Any]:
    """Run live tenant ownership schema & orphan-row audit on the configured SQLite DB."""
    db_path = _resolve_default_db_path()
    if not db_path.exists():
        raise HTTPException(status_code=404, detail=f"Database not found at {db_path.name}")
    conn = sqlite3.connect(str(db_path))
    try:
        report = audit_sqlite_tenant_ownership(conn)
    finally:
        conn.close()
    return report


@router.get("/rls-sql")
def api_tenant_ownership_rls_sql(
    table: str | None = Query(default=None, description="Optional single tenant-owned table name"),
) -> dict[str, Any]:
    """Return forced PostgreSQL RLS SQL for all or one tenant-owned table."""
    try:
        sql = generate_forced_rls_sql([table] if table else None)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "table": table or "*",
        "session_setting": RLS_SESSION_SETTING,
        "sql": sql,
    }


@router.post("/verify-role")
def api_verify_runtime_role(payload: RoleCheckRequest) -> dict[str, Any]:
    """Verify PostgreSQL runtime role flags comply with non-RLS-bypass policy."""
    return verify_runtime_role_restrictions(payload.model_dump())


@router.post("/verify-record")
def api_verify_record_ownership(payload: RecordOwnershipCheckRequest) -> dict[str, Any]:
    """Verify a record carries explicit tenant ownership matching active_org_id."""
    try:
        owner_id = assert_record_ownership(
            payload.record,
            payload.active_org_id,
            tenant_column=payload.tenant_column,
        )
    except (PermissionError, ValueError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "verified": True,
        "active_org_id": payload.active_org_id,
        "record_org_id": owner_id,
        "tenant_column": payload.tenant_column,
    }
