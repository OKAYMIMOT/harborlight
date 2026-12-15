"""Harborlight Phase 7 (PR 1.7): Production Certification & Operational Acceptance.

Covers:
- PR 35: Full-System Integration & Certification Verification
- PR 36: Performance & Scale SLO Validation
- PR 37: Independent Security & Privacy Assessment Remediation Gate
- PR 38: Production Deployment, Backup/Restore & Rollback Drill Validation
- PR 39: Final Operational Acceptance & Multi-Party Sign-Off
"""
from __future__ import annotations

import json
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from main import DEFAULT_ORG_ID, _current_org_id, connect, one, query, stamp

router = APIRouter(prefix="/api/certification", tags=["production-certification"])

VALID_ASSESSMENT_TYPES = {"security", "privacy"}
VALID_SEVERITIES = {"Critical", "High", "Medium", "Low"}
VALID_FINDING_STATUSES = {"Open", "Remediated", "Retested", "Accepted"}
VALID_DRILL_TYPES = {"backup_restore", "rollback", "tls_validation", "failover", "least_privilege"}
REQUIRED_SIGNOFF_ROLES = (
    "pilot_organization",
    "security_privacy",
    "backup_recovery",
    "support_ownership",
    "incident_escalation",
)
VALID_SIGNOFF_STATUSES = {"Approved", "Pending", "Rejected"}

DEFAULT_SLO_TARGETS = {
    "api_p95_latency_ms": {"target": 250.0, "unit": "ms", "comparator": "lte"},
    "concurrent_reservation_success_rate": {"target": 100.0, "unit": "percent", "comparator": "gte"},
    "event_throughput_eps": {"target": 25.0, "unit": "events/sec", "comparator": "gte"},
    "report_generation_ms": {"target": 500.0, "unit": "ms", "comparator": "lte"},
}


def _org_id() -> int:
    return _current_org_id.get() or DEFAULT_ORG_ID


def _actor(request: Request) -> str:
    return (getattr(request.state, "user", None) or {}).get("email", "local-development")


def _clean(payload: dict[str, Any], key: str, limit: int = 240, required: bool = False) -> str:
    val = str(payload.get(key, "") or "").strip()
    if required and not val:
        raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} is required.")
    if len(val) > limit:
        raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} must be {limit} characters or fewer.")
    return val


def ensure_certification_tables() -> None:
    """Ensure Phase 7 certification tables exist (idempotent for SQLite/Postgres)."""
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS certification_benchmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                organization_id INTEGER NOT NULL,
                metric_name TEXT NOT NULL,
                target_value REAL NOT NULL,
                measured_value REAL NOT NULL,
                unit TEXT NOT NULL,
                comparator TEXT NOT NULL DEFAULT 'lte',
                passed INTEGER NOT NULL,
                notes TEXT DEFAULT '',
                recorded_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS certification_security_findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                organization_id INTEGER NOT NULL,
                assessment_type TEXT NOT NULL,
                title TEXT NOT NULL,
                severity TEXT NOT NULL,
                category TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                remediation_notes TEXT DEFAULT '',
                retested_by TEXT DEFAULT '',
                retested_at TEXT DEFAULT '',
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS certification_deployment_drills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                organization_id INTEGER NOT NULL,
                drill_type TEXT NOT NULL,
                environment TEXT NOT NULL,
                rpo_seconds INTEGER DEFAULT 0,
                rto_seconds INTEGER DEFAULT 0,
                passed INTEGER NOT NULL,
                evidence_ref TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                executed_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS certification_signoffs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                organization_id INTEGER NOT NULL,
                signoff_role TEXT NOT NULL,
                signer_name TEXT NOT NULL,
                signer_email TEXT NOT NULL,
                status TEXT NOT NULL,
                authorized_data_classes_json TEXT NOT NULL DEFAULT '[]',
                authorized_workflows_json TEXT NOT NULL DEFAULT '[]',
                notes TEXT DEFAULT '',
                signed_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(organization_id, signoff_role)
            )
            """
        )
        conn.commit()


# ---------------------------------------------------------------------------
# PR 36 — Performance & Scale Validation
# ---------------------------------------------------------------------------
@router.post("/benchmarks")
def record_benchmark(payload: dict[str, Any], request: Request):
    ensure_certification_tables()
    org_id = _org_id()
    metric_name = _clean(payload, "metric_name", 120, required=True)
    default_slo = DEFAULT_SLO_TARGETS.get(metric_name, {})
    try:
        target_value = float(payload.get("target_value", default_slo.get("target")))
        measured_value = float(payload["measured_value"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "Valid numeric target_value and measured_value are required.")

    comparator = str(payload.get("comparator") or default_slo.get("comparator") or "lte").strip().lower()
    if comparator not in {"lte", "gte"}:
        raise HTTPException(400, "comparator must be 'lte' or 'gte'.")
    unit = _clean(payload, "unit", 40) or default_slo.get("unit", "units")
    notes = _clean(payload, "notes", 500)
    passed = 1 if ((measured_value <= target_value) if comparator == "lte" else (measured_value >= target_value)) else 0
    now = stamp()
    actor = _actor(request)

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO certification_benchmarks
            (organization_id, metric_name, target_value, measured_value, unit, comparator, passed, notes, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (org_id, metric_name, target_value, measured_value, unit, comparator, passed, notes, actor, now),
        )
        row_id = cur.lastrowid
        conn.commit()
    return {
        "id": row_id,
        "organization_id": org_id,
        "metric_name": metric_name,
        "target_value": target_value,
        "measured_value": measured_value,
        "unit": unit,
        "comparator": comparator,
        "passed": bool(passed),
        "notes": notes,
        "recorded_by": actor,
        "created_at": now,
    }


@router.get("/benchmarks")
def list_benchmarks():
    ensure_certification_tables()
    rows = query(
        "SELECT * FROM certification_benchmarks WHERE organization_id=? ORDER BY id DESC",
        (_org_id(),),
    )
    return {"benchmarks": [dict(r, passed=bool(r["passed"])) for r in rows], "slo_targets": DEFAULT_SLO_TARGETS}


# ---------------------------------------------------------------------------
# PR 37 — Independent Security & Privacy Remediation
# ---------------------------------------------------------------------------
@router.post("/findings")
def create_finding(payload: dict[str, Any], request: Request):
    ensure_certification_tables()
    org_id = _org_id()
    assessment_type = _clean(payload, "assessment_type", 40, required=True).lower()
    if assessment_type not in VALID_ASSESSMENT_TYPES:
        raise HTTPException(400, f"assessment_type must be one of {sorted(VALID_ASSESSMENT_TYPES)}.")
    title = _clean(payload, "title", 200, required=True)
    severity = _clean(payload, "severity", 20, required=True).capitalize()
    if severity not in VALID_SEVERITIES:
        raise HTTPException(400, f"severity must be one of {sorted(VALID_SEVERITIES)}.")
    category = _clean(payload, "category", 80, required=True)
    remediation_notes = _clean(payload, "remediation_notes", 500)
    now = stamp()
    actor = _actor(request)

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO certification_security_findings
            (organization_id, assessment_type, title, severity, category, status, remediation_notes, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'Open', ?, ?, ?, ?)
            """,
            (org_id, assessment_type, title, severity, category, remediation_notes, actor, now, now),
        )
        row_id = cur.lastrowid
        conn.commit()
    return {
        "id": row_id,
        "organization_id": org_id,
        "assessment_type": assessment_type,
        "title": title,
        "severity": severity,
        "category": category,
        "status": "Open",
        "remediation_notes": remediation_notes,
        "created_by": actor,
        "created_at": now,
        "updated_at": now,
    }


@router.get("/findings")
def list_findings():
    ensure_certification_tables()
    rows = query(
        "SELECT * FROM certification_security_findings WHERE organization_id=? ORDER BY id DESC",
        (_org_id(),),
    )
    return {"findings": rows}


@router.patch("/findings/{finding_id}")
def update_finding(finding_id: int, payload: dict[str, Any], request: Request):
    ensure_certification_tables()
    org_id = _org_id()
    existing = one(
        "SELECT * FROM certification_security_findings WHERE id=? AND organization_id=?",
        (finding_id, org_id),
    )
    if not existing:
        raise HTTPException(404, "Finding not found.")

    status = _clean(payload, "status", 30, required=True).capitalize()
    if status not in VALID_FINDING_STATUSES:
        raise HTTPException(400, f"status must be one of {sorted(VALID_FINDING_STATUSES)}.")
    remediation_notes = _clean(payload, "remediation_notes", 500) or existing["remediation_notes"]
    now = stamp()
    actor = _actor(request)
    retested_by = actor if status == "Retested" else existing["retested_by"]
    retested_at = now if status == "Retested" else existing["retested_at"]

    with connect() as conn:
        conn.execute(
            """
            UPDATE certification_security_findings
            SET status=?, remediation_notes=?, retested_by=?, retested_at=?, updated_at=?
            WHERE id=? AND organization_id=?
            """,
            (status, remediation_notes, retested_by, retested_at, now, finding_id, org_id),
        )
        conn.commit()
    return one(
        "SELECT * FROM certification_security_findings WHERE id=? AND organization_id=?",
        (finding_id, org_id),
    )


# ---------------------------------------------------------------------------
# PR 38 — Production Deployment & Recovery Validation
# ---------------------------------------------------------------------------
@router.post("/drills")
def record_drill(payload: dict[str, Any], request: Request):
    ensure_certification_tables()
    org_id = _org_id()
    drill_type = _clean(payload, "drill_type", 60, required=True).lower()
    if drill_type not in VALID_DRILL_TYPES:
        raise HTTPException(400, f"drill_type must be one of {sorted(VALID_DRILL_TYPES)}.")
    environment = _clean(payload, "environment", 80, required=True)
    rpo_seconds = int(payload.get("rpo_seconds", 0) or 0)
    rto_seconds = int(payload.get("rto_seconds", 0) or 0)
    passed = 1 if bool(payload.get("passed", False)) else 0
    evidence_ref = _clean(payload, "evidence_ref", 240)
    notes = _clean(payload, "notes", 500)
    now = stamp()
    actor = _actor(request)

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO certification_deployment_drills
            (organization_id, drill_type, environment, rpo_seconds, rto_seconds, passed, evidence_ref, notes, executed_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (org_id, drill_type, environment, rpo_seconds, rto_seconds, passed, evidence_ref, notes, actor, now),
        )
        row_id = cur.lastrowid
        conn.commit()
    return {
        "id": row_id,
        "organization_id": org_id,
        "drill_type": drill_type,
        "environment": environment,
        "rpo_seconds": rpo_seconds,
        "rto_seconds": rto_seconds,
        "passed": bool(passed),
        "evidence_ref": evidence_ref,
        "notes": notes,
        "executed_by": actor,
        "created_at": now,
    }


@router.get("/drills")
def list_drills():
    ensure_certification_tables()
    rows = query(
        "SELECT * FROM certification_deployment_drills WHERE organization_id=? ORDER BY id DESC",
        (_org_id(),),
    )
    return {"drills": [dict(r, passed=bool(r["passed"])) for r in rows]}


@router.get("/deployment-check")
def deployment_check():
    """Evaluate live deployment configuration posture (PR 38)."""
    app_env = (os.getenv("APP_ENV") or "development").strip().lower()
    auth_disabled = (os.getenv("AUTH_DISABLED") or os.getenv("HARBORLIGHT_AUTH_DISABLED") or "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    db_url = (os.getenv("DATABASE_URL") or "").strip()
    using_postgres = db_url.startswith("postgres")
    tls_enforced = (os.getenv("FORCE_HTTPS") or "false").strip().lower() in {"1", "true", "yes"}
    checks = {
        "auth_enforced": not auth_disabled,
        "database_engine": "postgresql" if using_postgres else "sqlite",
        "postgres_configured": using_postgres,
        "tls_enforced": tls_enforced,
        "app_env": app_env,
        "least_privilege_ready": (not auth_disabled),
    }
    return {"checks": checks, "production_ready": checks["auth_enforced"] and checks["postgres_configured"] and checks["tls_enforced"]}


# ---------------------------------------------------------------------------
# PR 39 — Final Operational Acceptance & Sign-Off
# ---------------------------------------------------------------------------
@router.post("/signoffs")
def submit_signoff(payload: dict[str, Any], request: Request):
    ensure_certification_tables()
    org_id = _org_id()
    role = _clean(payload, "signoff_role", 60, required=True).lower()
    if role not in REQUIRED_SIGNOFF_ROLES:
        raise HTTPException(400, f"signoff_role must be one of {list(REQUIRED_SIGNOFF_ROLES)}.")
    signer_name = _clean(payload, "signer_name", 120, required=True)
    signer_email = _clean(payload, "signer_email", 160, required=True)
    status = _clean(payload, "status", 20, required=True).capitalize()
    if status not in VALID_SIGNOFF_STATUSES:
        raise HTTPException(400, f"status must be one of {sorted(VALID_SIGNOFF_STATUSES)}.")
    data_classes = payload.get("authorized_data_classes") or []
    workflows = payload.get("authorized_workflows") or []
    if not isinstance(data_classes, list) or not isinstance(workflows, list):
        raise HTTPException(400, "authorized_data_classes and authorized_workflows must be lists.")
    notes = _clean(payload, "notes", 500)
    now = stamp()

    with connect() as conn:
        existing = one(
            "SELECT id FROM certification_signoffs WHERE organization_id=? AND signoff_role=?",
            (org_id, role),
        )
        if existing:
            conn.execute(
                """
                UPDATE certification_signoffs
                SET signer_name=?, signer_email=?, status=?, authorized_data_classes_json=?,
                    authorized_workflows_json=?, notes=?, signed_at=?, updated_at=?
                WHERE id=?
                """,
                (signer_name, signer_email, status, json.dumps(data_classes), json.dumps(workflows), notes, now, now, existing["id"]),
            )
        else:
            conn.execute(
                """
                INSERT INTO certification_signoffs
                (organization_id, signoff_role, signer_name, signer_email, status,
                 authorized_data_classes_json, authorized_workflows_json, notes, signed_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (org_id, role, signer_name, signer_email, status, json.dumps(data_classes), json.dumps(workflows), notes, now, now),
            )
        conn.commit()
    return {
        "organization_id": org_id,
        "signoff_role": role,
        "signer_name": signer_name,
        "signer_email": signer_email,
        "status": status,
        "authorized_data_classes": data_classes,
        "authorized_workflows": workflows,
        "notes": notes,
        "signed_at": now,
    }


@router.get("/signoffs")
def list_signoffs():
    ensure_certification_tables()
    rows = query(
        "SELECT * FROM certification_signoffs WHERE organization_id=? ORDER BY signoff_role ASC",
        (_org_id(),),
    )
    items = []
    for r in rows:
        item = dict(r)
        item["authorized_data_classes"] = json.loads(item.pop("authorized_data_classes_json", "[]") or "[]")
        item["authorized_workflows"] = json.loads(item.pop("authorized_workflows_json", "[]") or "[]")
        items.append(item)
    return {"signoffs": items, "required_roles": list(REQUIRED_SIGNOFF_ROLES)}


# ---------------------------------------------------------------------------
# Phase 7 Exit Gate — Aggregated Production Certification Status
# ---------------------------------------------------------------------------
@router.get("/status")
def certification_status():
    ensure_certification_tables()
    org_id = _org_id()
    blockers: list[str] = []

    # PR 36: Benchmarks
    benchmarks = query(
        "SELECT * FROM certification_benchmarks WHERE organization_id=? ORDER BY id DESC",
        (org_id,),
    )
    latest_by_metric: dict[str, dict[str, Any]] = {}
    for b in benchmarks:
        if b["metric_name"] not in latest_by_metric:
            latest_by_metric[b["metric_name"]] = b
    failed_benchmarks = [m for m, b in latest_by_metric.items() if not b["passed"]]
    benchmarks_ok = len(latest_by_metric) > 0 and len(failed_benchmarks) == 0
    if not latest_by_metric:
        blockers.append("No performance/scale benchmarks recorded (PR 36).")
    elif failed_benchmarks:
        blockers.append(f"Failed SLO benchmarks: {', '.join(sorted(failed_benchmarks))} (PR 36).")

    # PR 37: Security & privacy findings
    findings = query(
        "SELECT * FROM certification_security_findings WHERE organization_id=?",
        (org_id,),
    )
    open_crit_high = [
        f for f in findings if f["severity"] in {"Critical", "High"} and f["status"] not in {"Retested", "Accepted"}
    ]
    security_ok = len(open_crit_high) == 0
    if open_crit_high:
        blockers.append(f"{len(open_crit_high)} open Critical/High security or privacy finding(s) pending remediation & retest (PR 37).")

    # PR 38: Recovery & rollback drills
    drills = query(
        "SELECT * FROM certification_deployment_drills WHERE organization_id=? AND passed=1",
        (org_id,),
    )
    passed_drill_types = {d["drill_type"] for d in drills}
    required_drills = {"backup_restore", "rollback"}
    missing_drills = sorted(required_drills - passed_drill_types)
    drills_ok = len(missing_drills) == 0
    if missing_drills:
        blockers.append(f"Missing passing deployment drills: {', '.join(missing_drills)} (PR 38).")

    # PR 39: Operational sign-offs
    signoffs = query(
        "SELECT * FROM certification_signoffs WHERE organization_id=?",
        (org_id,),
    )
    approved_roles = {s["signoff_role"] for s in signoffs if s["status"] == "Approved"}
    missing_roles = [r for r in REQUIRED_SIGNOFF_ROLES if r not in approved_roles]
    signoffs_ok = len(missing_roles) == 0
    if missing_roles:
        blockers.append(f"Missing operational sign-offs: {', '.join(missing_roles)} (PR 39).")

    authorized_data_classes: set[str] = set()
    authorized_workflows: set[str] = set()
    for s in signoffs:
        if s["status"] == "Approved":
            authorized_data_classes.update(json.loads(s.get("authorized_data_classes_json") or "[]"))
            authorized_workflows.update(json.loads(s.get("authorized_workflows_json") or "[]"))

    certified = benchmarks_ok and security_ok and drills_ok and signoffs_ok
    return {
        "organization_id": org_id,
        "certified": certified,
        "blockers": blockers,
        "gates": {
            "performance_slo": {"passed": benchmarks_ok, "metrics_evaluated": len(latest_by_metric), "failed": failed_benchmarks},
            "security_privacy": {"passed": security_ok, "open_critical_high": len(open_crit_high), "total_findings": len(findings)},
            "deployment_recovery": {"passed": drills_ok, "passed_drills": sorted(passed_drill_types), "missing_drills": missing_drills},
            "operational_acceptance": {"passed": signoffs_ok, "approved_roles": sorted(approved_roles), "missing_roles": missing_roles},
        },
        "authorized_data_classes": sorted(authorized_data_classes),
        "authorized_workflows": sorted(authorized_workflows),
    }
