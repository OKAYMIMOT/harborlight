"""Harborlight PR 1.14 — Database changes.

Enforces disciplined, controlled database change governance across Harborlight:
1. Controlled, versioned migrations with deterministic SHA-256 checksums,
   explicit up/down SQL, transactional application, and rollback verification.
2. Static AST + SQL scanner that forbids runtime DDL (CREATE/ALTER/DROP TABLE,
   CREATE/DROP INDEX, TRUNCATE) inside ordinary FastAPI request handlers.
3. Restricted runtime database role verifier (no SUPERUSER, BYPASSRLS, CREATEDB,
   CREATEROLE, or DDL privileges).
4. Live schema constraint & index auditor (foreign keys, indexes, uniqueness,
   check constraints, and tenant org_id index coverage).
5. SQLite-vs-PostgreSQL parity analyzer so SQLite test passes are never mistaken
   for PostgreSQL correctness (types, locking, RLS, upsert syntax).
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/database-changes", tags=["database-changes"])

# ---------------------------------------------------------------------------
# 1. Controlled, versioned migrations
# ---------------------------------------------------------------------------

_VERSION_RE = re.compile(r"^\d{4}_[a-z][a-z0-9_]{2,60}$")

MIGRATIONS_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('applied', 'rolled_back')),
    applied_at TEXT NOT NULL,
    rolled_back_at TEXT
)
"""


@dataclass(frozen=True)
class MigrationSpec:
    version: str
    name: str
    description: str
    up_sql: str
    down_sql: str
    reversible: bool = True
    requires_postgres_verification: bool = True

    @property
    def checksum(self) -> str:
        payload = f"{self.version}\n{self.up_sql.strip()}\n{self.down_sql.strip()}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# Canonical versioned migration specs for Harborlight governance.
MIGRATION_REGISTRY: tuple[MigrationSpec, ...] = (
    MigrationSpec(
        version="0001_schema_migrations_ledger",
        name="Schema migrations ledger",
        description="Creates the controlled schema_migrations ledger table with status check constraint.",
        up_sql=MIGRATIONS_TABLE_DDL.strip(),
        down_sql="DROP TABLE IF EXISTS schema_migrations;",
        reversible=True,
        requires_postgres_verification=True,
    ),
    MigrationSpec(
        version="0002_db_change_audit_log",
        name="Database change audit log",
        description="Tracks controlled migration executions, rollbacks, and operator attribution.",
        up_sql=(
            "CREATE TABLE IF NOT EXISTS db_change_audit_log ("
            "id INTEGER PRIMARY KEY, "
            "version TEXT NOT NULL, "
            "action TEXT NOT NULL CHECK (action IN ('apply', 'rollback', 'verify')), "
            "actor TEXT NOT NULL, "
            "checksum TEXT NOT NULL, "
            "executed_at TEXT NOT NULL"
            ");"
            "CREATE INDEX IF NOT EXISTS idx_db_change_audit_version "
            "ON db_change_audit_log(version);"
        ),
        down_sql=(
            "DROP INDEX IF EXISTS idx_db_change_audit_version;"
            "DROP TABLE IF EXISTS db_change_audit_log;"
        ),
        reversible=True,
        requires_postgres_verification=True,
    ),
)


def validate_migration_registry(
    migrations: Iterable[MigrationSpec] = MIGRATION_REGISTRY,
) -> dict[str, Any]:
    """Validate ordering, naming, uniqueness, and rollback definitions."""
    items = list(migrations)
    errors: list[str] = []
    seen_versions: set[str] = set()
    prev_prefix: int | None = None

    for spec in items:
        if not _VERSION_RE.match(spec.version):
            errors.append(
                f"Invalid migration version '{spec.version}': must match NNNN_snake_case."
            )
        if spec.version in seen_versions:
            errors.append(f"Duplicate migration version '{spec.version}'.")
        seen_versions.add(spec.version)

        prefix_str = spec.version.split("_", 1)[0]
        if prefix_str.isdigit():
            prefix = int(prefix_str)
            if prev_prefix is not None and prefix <= prev_prefix:
                errors.append(
                    f"Migration '{spec.version}' is out of order (follows {prev_prefix:04d})."
                )
            prev_prefix = prefix

        if not spec.up_sql.strip():
            errors.append(f"Migration '{spec.version}' has empty up_sql.")
        if spec.reversible and not spec.down_sql.strip():
            errors.append(
                f"Reversible migration '{spec.version}' is missing down_sql for rollback."
            )

    return {
        "valid": len(errors) == 0,
        "count": len(items),
        "versions": [m.version for m in items],
        "errors": errors,
    }


def _execute_statements(conn: sqlite3.Connection, sql_script: str) -> None:
    """Execute semicolon-separated SQL statements inside the active transaction."""
    for raw in sql_script.split(";"):
        stmt = raw.strip()
        if stmt:
            conn.execute(stmt)


def apply_migrations_sqlite(
    conn: sqlite3.Connection,
    migrations: Iterable[MigrationSpec] = MIGRATION_REGISTRY,
    actor: str = "migration-runner",
) -> dict[str, Any]:
    """Apply versioned migrations transactionally to a SQLite connection.

    - Idempotent: already-applied migrations with matching checksums are skipped.
    - Drift-safe: raises ValueError if an applied migration's checksum changed.
    - Atomic: any SQL error rolls back the entire failing migration.
    """
    validation = validate_migration_registry(migrations)
    if not validation["valid"]:
        raise ValueError(f"Invalid migration registry: {validation['errors']}")

    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(MIGRATIONS_TABLE_DDL)
    conn.commit()

    applied: list[str] = []
    skipped: list[str] = []

    for spec in migrations:
        row = conn.execute(
            "SELECT checksum, status FROM schema_migrations WHERE version = ?",
            (spec.version,),
        ).fetchone()
        if row is not None and row[1] == "applied":
            if row[0] != spec.checksum:
                raise ValueError(
                    f"Checksum drift detected for applied migration '{spec.version}': "
                    f"db={row[0][:12]} != code={spec.checksum[:12]}"
                )
            skipped.append(spec.version)
            continue

        now = datetime.now(timezone.utc).isoformat()
        try:
            conn.execute("BEGIN")
            _execute_statements(conn, spec.up_sql)
            conn.execute(
                """
                INSERT INTO schema_migrations (version, name, checksum, status, applied_at, rolled_back_at)
                VALUES (?, ?, ?, 'applied', ?, NULL)
                ON CONFLICT(version) DO UPDATE SET
                    checksum = excluded.checksum,
                    status = 'applied',
                    applied_at = excluded.applied_at,
                    rolled_back_at = NULL
                """,
                (spec.version, spec.name, spec.checksum, now),
            )
            conn.commit()
            applied.append(spec.version)
        except Exception:
            conn.rollback()
            raise

    return {
        "applied": applied,
        "skipped": skipped,
        "actor": actor,
        "postgres_verification_required": any(
            m.requires_postgres_verification for m in migrations
        ),
    }


def rollback_migration_sqlite(
    conn: sqlite3.Connection,
    spec: MigrationSpec,
) -> dict[str, Any]:
    """Transactionally roll back a single reversible migration."""
    if not spec.reversible or not spec.down_sql.strip():
        raise ValueError(f"Migration '{spec.version}' is not reversible.")

    row = conn.execute(
        "SELECT status FROM schema_migrations WHERE version = ?",
        (spec.version,),
    ).fetchone()
    if row is None or row[0] != "applied":
        return {"version": spec.version, "rolled_back": False, "reason": "not_applied"}

    now = datetime.now(timezone.utc).isoformat()
    try:
        conn.execute("BEGIN")
        _execute_statements(conn, spec.down_sql)
        # Only update schema_migrations if it still exists (e.g. rolling back 0001 drops it)
        table_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if table_exists:
            conn.execute(
                "UPDATE schema_migrations SET status = 'rolled_back', rolled_back_at = ? WHERE version = ?",
                (now, spec.version),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {"version": spec.version, "rolled_back": True, "rolled_back_at": now}


# ---------------------------------------------------------------------------
# 2. No runtime DDL in ordinary request handlers
# ---------------------------------------------------------------------------

_DDL_PATTERN = re.compile(
    r"\b(CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|VIEW|TRIGGER)|"
    r"ALTER\s+TABLE|DROP\s+(?:TABLE|INDEX|VIEW|TRIGGER)|TRUNCATE\s+TABLE)\b",
    re.IGNORECASE,
)

_ROUTE_DECORATOR_METHODS = frozenset(
    {"get", "post", "put", "patch", "delete", "options", "head", "api_route"}
)


def _is_route_decorator(decorator: ast.expr) -> bool:
    if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
        return decorator.func.attr in _ROUTE_DECORATOR_METHODS
    return False


def scan_runtime_ddl_violations(source: str, filename: str = "<memory>") -> list[dict[str, Any]]:
    """Scan Python source code for DDL statements inside FastAPI route handlers."""
    tree = ast.parse(source, filename=filename)
    violations: list[dict[str, Any]] = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not any(_is_route_decorator(d) for d in node.decorator_list):
                continue
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    match = _DDL_PATTERN.search(sub.value)
                    if match:
                        violations.append(
                            {
                                "file": filename,
                                "handler": node.name,
                                "line": getattr(sub, "lineno", node.lineno),
                                "ddl": match.group(0).upper(),
                            }
                        )
    return violations


# ---------------------------------------------------------------------------
# 3. Restricted runtime database permissions
# ---------------------------------------------------------------------------

FORBIDDEN_RUNTIME_FLAGS = ("rolsuper", "rolbypassrls", "rolcreatedb", "rolcreaterole")
FORBIDDEN_RUNTIME_PRIVILEGES = frozenset({"CREATE", "ALTER", "DROP", "TRUNCATE", "SUPERUSER"})
ALLOWED_RUNTIME_PRIVILEGES = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})


def verify_runtime_role_permissions(role_profile: dict[str, Any]) -> dict[str, Any]:
    """Verify a runtime database role obeys least-privilege restrictions."""
    violations: list[str] = []

    role_name = str(role_profile.get("role_name", "unknown"))
    for flag in FORBIDDEN_RUNTIME_FLAGS:
        if bool(role_profile.get(flag, False)):
            violations.append(f"Runtime role '{role_name}' must not have {flag}=true.")

    if bool(role_profile.get("owns_tables", False)):
        violations.append(
            f"Runtime role '{role_name}' must not own application tables (use separate migration role)."
        )

    raw_privs = role_profile.get("privileges", [])
    privs = {str(p).strip().upper() for p in raw_privs}
    bad_privs = sorted(privs & FORBIDDEN_RUNTIME_PRIVILEGES)
    if bad_privs:
        violations.append(
            f"Runtime role '{role_name}' has forbidden DDL/admin privileges: {', '.join(bad_privs)}."
        )

    return {
        "role_name": role_name,
        "compliant": len(violations) == 0,
        "violations": violations,
        "allowed_privileges": sorted(privs & ALLOWED_RUNTIME_PRIVILEGES),
    }


# ---------------------------------------------------------------------------
# 4. Foreign keys, indexes, uniqueness, and check constraints audit
# ---------------------------------------------------------------------------

def audit_schema_constraints_sqlite(conn: sqlite3.Connection) -> dict[str, Any]:
    """Audit foreign keys, indexes, uniqueness, and CHECK constraints in SQLite."""
    fk_enabled = bool(conn.execute("PRAGMA foreign_keys").fetchone()[0])
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]

    table_reports: list[dict[str, Any]] = []
    warnings: list[str] = []

    if not fk_enabled:
        warnings.append("SQLite PRAGMA foreign_keys is OFF; foreign key constraints are not enforced.")

    for table in tables:
        ddl_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        ddl_sql = ddl_row[0] if ddl_row and ddl_row[0] else ""

        cols = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        col_names = [c[1] for c in cols]
        has_pk = any(c[5] > 0 for c in cols)

        fks = conn.execute(f'PRAGMA foreign_key_list("{table}")').fetchall()
        indexes = conn.execute(f'PRAGMA index_list("{table}")').fetchall()
        unique_indexes = [idx[1] for idx in indexes if idx[2] == 1]
        indexed_cols: set[str] = set()
        for idx in indexes:
            for info in conn.execute(f'PRAGMA index_info("{idx[1]}")').fetchall():
                if info[2]:
                    indexed_cols.add(info[2])

        check_count = len(re.findall(r"\bCHECK\s*\(", ddl_sql, re.IGNORECASE))

        if not has_pk:
            warnings.append(f"Table '{table}' has no PRIMARY KEY.")
        if "org_id" in col_names and "org_id" not in indexed_cols:
            warnings.append(f"Tenant table '{table}' has org_id column without an index.")

        table_reports.append(
            {
                "table": table,
                "has_primary_key": has_pk,
                "foreign_key_count": len(fks),
                "index_count": len(indexes),
                "unique_index_count": len(unique_indexes),
                "check_constraint_count": check_count,
                "has_org_id": "org_id" in col_names,
                "org_id_indexed": "org_id" in indexed_cols,
            }
        )

    return {
        "engine": "sqlite",
        "foreign_keys_enabled": fk_enabled,
        "table_count": len(tables),
        "tables": table_reports,
        "warnings": warnings,
        "postgres_note": (
            "SQLite constraint audit does not prove PostgreSQL RLS, locking, or type parity."
        ),
    }


# ---------------------------------------------------------------------------
# 5. SQLite-vs-PostgreSQL parity guard
# ---------------------------------------------------------------------------

SQLITE_PG_PITFALLS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "sqlite_autoincrement",
        re.compile(r"\bAUTOINCREMENT\b", re.IGNORECASE),
        "AUTOINCREMENT is SQLite-specific; use GENERATED BY DEFAULT AS IDENTITY or SERIAL in PostgreSQL.",
    ),
    (
        "sqlite_insert_or_ignore",
        re.compile(r"\bINSERT\s+OR\s+(?:IGNORE|REPLACE)\b", re.IGNORECASE),
        "INSERT OR IGNORE/REPLACE is SQLite-specific; use INSERT ... ON CONFLICT (...) DO NOTHING/UPDATE in PostgreSQL.",
    ),
    (
        "sqlite_pragma",
        re.compile(r"\bPRAGMA\b", re.IGNORECASE),
        "PRAGMA statements are SQLite-only and will fail on PostgreSQL.",
    ),
    (
        "sqlite_strftime",
        re.compile(r"\bstrftime\s*\(", re.IGNORECASE),
        "strftime() is SQLite-specific; use to_char() or date_trunc() in PostgreSQL.",
    ),
    (
        "untyped_datetime",
        re.compile(r"\bDATETIME\b", re.IGNORECASE),
        "DATETIME is not a native PostgreSQL type; use TIMESTAMPTZ in PostgreSQL.",
    ),
)


def check_sqlite_postgres_parity(sql_text: str) -> dict[str, Any]:
    """Detect SQLite-specific SQL patterns that diverge from PostgreSQL."""
    findings: list[dict[str, str]] = []
    for code, pattern, advice in SQLITE_PG_PITFALLS:
        if pattern.search(sql_text):
            findings.append({"code": code, "advice": advice})

    return {
        "portable": len(findings) == 0,
        "findings": findings,
        "reminder": "Never assume SQLite behavior proves PostgreSQL correctness.",
    }


# ---------------------------------------------------------------------------
# FastAPI endpoints
# ---------------------------------------------------------------------------

class DdlCheckRequest(BaseModel):
    python_source: str = Field(default="", description="Optional Python handler source to scan for runtime DDL.")
    sql_text: str = Field(default="", description="Optional SQL text to check for SQLite/PostgreSQL parity.")


class RoleCheckRequest(BaseModel):
    role_name: str = Field(..., min_length=1)
    rolsuper: bool = False
    rolbypassrls: bool = False
    rolcreatedb: bool = False
    rolcreaterole: bool = False
    owns_tables: bool = False
    privileges: list[str] = Field(default_factory=lambda: ["SELECT", "INSERT", "UPDATE", "DELETE"])


def _get_sqlite_path() -> Path | None:
    db_url = os.getenv("DATABASE_URL", "").strip()
    if db_url.startswith(("postgresql://", "postgres://")):
        return None
    candidate = Path(os.getenv("HARBORLIGHT_DB_PATH", "harborlight.db"))
    return candidate if candidate.exists() else None


@router.get("/migrations")
def get_migrations_status() -> dict[str, Any]:
    validation = validate_migration_registry()
    return {
        "validation": validation,
        "migrations": [
            {
                "version": m.version,
                "name": m.name,
                "description": m.description,
                "checksum": m.checksum,
                "reversible": m.reversible,
                "requires_postgres_verification": m.requires_postgres_verification,
            }
            for m in MIGRATION_REGISTRY
        ],
    }


@router.get("/constraints")
def get_constraints_audit() -> dict[str, Any]:
    db_path = _get_sqlite_path()
    if db_path is None:
        return {
            "engine": "non-sqlite-or-missing",
            "table_count": 0,
            "tables": [],
            "warnings": ["Local SQLite database file not found; run PostgreSQL constraint audit directly."],
        }
    with sqlite3.connect(str(db_path)) as conn:
        return audit_schema_constraints_sqlite(conn)


@router.post("/check-ddl")
def check_ddl_and_parity(payload: DdlCheckRequest) -> dict[str, Any]:
    ddl_violations: list[dict[str, Any]] = []
    if payload.python_source.strip():
        try:
            ddl_violations = scan_runtime_ddl_violations(payload.python_source)
        except SyntaxError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid Python source: {exc}") from exc

    parity = check_sqlite_postgres_parity(payload.sql_text) if payload.sql_text.strip() else {
        "portable": True,
        "findings": [],
        "reminder": "Never assume SQLite behavior proves PostgreSQL correctness.",
    }
    return {
        "runtime_ddl_compliant": len(ddl_violations) == 0,
        "runtime_ddl_violations": ddl_violations,
        "sqlite_postgres_parity": parity,
    }


@router.post("/verify-role")
def verify_role(payload: RoleCheckRequest) -> dict[str, Any]:
    return verify_runtime_role_permissions(payload.model_dump())


@router.get("/summary")
def get_database_changes_summary() -> dict[str, Any]:
    validation = validate_migration_registry()
    return {
        "pr": "PR 1.14",
        "title": "Database changes",
        "principles": [
            "Controlled, versioned migrations with deterministic checksums and rollback SQL",
            "No runtime DDL in ordinary request handlers",
            "Restricted runtime database permissions (no SUPERUSER/BYPASSRLS/DDL)",
            "Foreign keys, indexes, uniqueness, and CHECK constraints audited",
            "Transactional migration boundaries and rollback safety",
            "SQLite-vs-PostgreSQL parity guard",
        ],
        "migration_registry_valid": validation["valid"],
        "registered_migrations": validation["count"],
    }
