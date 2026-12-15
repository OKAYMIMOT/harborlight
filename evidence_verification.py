"""Harborlight PR 1.11 — Evidence over optimism.

Enforces evidence-based verification discipline across the platform:
- A passing unit test does not prove an end-to-end workflow.
- A configured service does not prove successful delivery.
- A backup script does not prove recoverability.
- An export endpoint does not prove continuous immutable audit replication.
- A UI control does not prove its action works.
- Record exactly what was tested, where it ran, and what remains unverified.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from main import DEFAULT_ORG_ID, _current_org_id, connect, one, query, stamp

REPO_ROOT = Path(__file__).resolve().parent

router = APIRouter(prefix="/api/evidence", tags=["evidence-verification"])

EVIDENCE_LEVELS = (
    "unverified",
    "unit_tested",
    "configured",
    "integration_verified",
    "production_proven",
)

VALID_EVIDENCE_TYPES = frozenset(
    {
        "unit_test",
        "e2e_workflow",
        "service_config",
        "delivery_receipt",
        "backup_script",
        "restore_drill",
        "export_endpoint",
        "audit_replication",
        "ui_control",
        "ui_action",
    }
)

VALID_STATUSES = frozenset({"passed", "failed", "partial"})

# Canonical anti-optimism rules mapping (evidence_type, claimed_proof) -> rejection reason & required evidence
ANTI_OPTIMISM_RULES: List[Dict[str, str]] = [
    {
        "id": "rule_unit_not_e2e",
        "insufficient_evidence": "unit_test",
        "disallowed_claim": "e2e_workflow_proven",
        "required_evidence": "e2e_workflow",
        "principle": "A passing unit test does not prove an end-to-end workflow.",
    },
    {
        "id": "rule_config_not_delivery",
        "insufficient_evidence": "service_config",
        "disallowed_claim": "delivery_proven",
        "required_evidence": "delivery_receipt",
        "principle": "A configured service does not prove successful delivery.",
    },
    {
        "id": "rule_script_not_recoverability",
        "insufficient_evidence": "backup_script",
        "disallowed_claim": "recoverability_proven",
        "required_evidence": "restore_drill",
        "principle": "A backup script does not prove recoverability.",
    },
    {
        "id": "rule_export_not_replication",
        "insufficient_evidence": "export_endpoint",
        "disallowed_claim": "immutable_audit_replication_proven",
        "required_evidence": "audit_replication",
        "principle": "An export endpoint does not prove continuous immutable audit replication.",
    },
    {
        "id": "rule_ui_control_not_action",
        "insufficient_evidence": "ui_control",
        "disallowed_claim": "ui_action_proven",
        "required_evidence": "ui_action",
        "principle": "A UI control does not prove its action works.",
    },
]

_PROOF_REQUIRED_EVIDENCE: Dict[str, str] = {
    r["disallowed_claim"]: r["required_evidence"] for r in ANTI_OPTIMISM_RULES
}


def _org_id() -> int:
    return _current_org_id.get() or DEFAULT_ORG_ID


def _actor(request: Request) -> str:
    return (getattr(request.state, "user", None) or {}).get("email", "local-development")


def _clean(payload: Dict[str, Any], key: str, limit: int = 500, required: bool = False) -> str:
    val = str(payload.get(key, "") or "").strip()
    if required and not val:
        raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} is required.")
    if len(val) > limit:
        raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} must be {limit} characters or fewer.")
    return val


def ensure_evidence_tables() -> None:
    """Create the verification evidence ledger table if it does not exist."""
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS verification_evidence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                organization_id INTEGER NOT NULL,
                capability TEXT NOT NULL,
                evidence_type TEXT NOT NULL,
                evidence_level TEXT NOT NULL,
                status TEXT NOT NULL,
                environment TEXT NOT NULL,
                runner TEXT NOT NULL DEFAULT 'manual',
                what_was_tested TEXT NOT NULL,
                what_remains_unverified TEXT NOT NULL,
                artifact_ref TEXT DEFAULT '',
                recorded_by TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def evaluate_verification_claim(
    claimed_proof: str,
    provided_evidence_types: List[str],
) -> Dict[str, Any]:
    """Evaluate whether a verification claim is supported by real evidence or is optimistic."""
    normalized_claim = str(claimed_proof or "").strip()
    provided = {str(e).strip() for e in (provided_evidence_types or []) if str(e).strip()}

    violations: List[Dict[str, str]] = []
    required = _PROOF_REQUIRED_EVIDENCE.get(normalized_claim)

    for rule in ANTI_OPTIMISM_RULES:
        if rule["disallowed_claim"] == normalized_claim:
            if rule["required_evidence"] not in provided:
                violations.append(
                    {
                        "rule_id": rule["id"],
                        "principle": rule["principle"],
                        "required_evidence": rule["required_evidence"],
                        "provided_evidence": sorted(provided),
                    }
                )

    if required and required in provided:
        effective_level = "integration_verified"
        allowed = True
    elif violations:
        effective_level = "unit_tested" if "unit_test" in provided else ("configured" if "service_config" in provided else "unverified")
        allowed = False
    else:
        allowed = bool(provided)
        effective_level = "integration_verified" if provided else "unverified"

    return {
        "claimed_proof": normalized_claim,
        "allowed": allowed,
        "effective_level": effective_level,
        "required_evidence": required,
        "provided_evidence": sorted(provided),
        "violations": violations,
    }


def _collect_route_paths(app) -> List[str]:
    paths: List[str] = []

    def _walk(routes, prefix: str = "") -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path:
                paths.append(f"{prefix}{path}")
            if hasattr(route, "routes") and route.routes:
                _walk(route.routes, prefix=prefix)

    _walk(getattr(app, "routes", []))
    return sorted(set(paths))


def build_evidence_summary(app, org_id: int) -> Dict[str, Any]:
    """Build an honest live summary of what is verified, where it ran, and what remains unverified."""
    ensure_evidence_tables()
    records = query(
        """
        SELECT id, capability, evidence_type, evidence_level, status,
               environment, runner, what_was_tested, what_remains_unverified,
               artifact_ref, recorded_by, recorded_at
        FROM verification_evidence
        WHERE organization_id = ?
        ORDER BY id DESC
        """,
        (org_id,),
    )

    passed_types = {r["evidence_type"] for r in records if r["status"] == "passed"}
    route_paths = _collect_route_paths(app)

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
    backup_script_present = any(
        (REPO_ROOT / p).is_file()
        for p in ("scripts/backup.sh", "scripts/backup_db.sh", "scripts/backup.py", "infra/backup.sh")
    )
    export_endpoint_present = any(p.startswith("/api/audit") for p in route_paths)
    ui_routes_present = any(not p.startswith("/api/") and not p.startswith("/openapi") for p in route_paths)

    domains = [
        {
            "domain": "e2e_workflows",
            "principle": "A passing unit test does not prove an end-to-end workflow.",
            "proven": "e2e_workflow" in passed_types,
            "status": "verified" if "e2e_workflow" in passed_types else "unverified",
            "unverified_reason": "" if "e2e_workflow" in passed_types else "No passing end-to-end workflow evidence recorded.",
        },
        {
            "domain": "external_delivery",
            "principle": "A configured service does not prove successful delivery.",
            "configured": smtp_configured or sms_configured,
            "proven": "delivery_receipt" in passed_types,
            "status": "verified" if "delivery_receipt" in passed_types else ("configured_unverified" if (smtp_configured or sms_configured) else "unverified"),
            "unverified_reason": "" if "delivery_receipt" in passed_types else "No confirmed external delivery receipt recorded.",
        },
        {
            "domain": "backup_recoverability",
            "principle": "A backup script does not prove recoverability.",
            "script_present": backup_script_present,
            "proven": "restore_drill" in passed_types,
            "status": "verified" if "restore_drill" in passed_types else "unverified",
            "unverified_reason": "" if "restore_drill" in passed_types else "No passing restore drill evidence recorded.",
        },
        {
            "domain": "audit_replication",
            "principle": "An export endpoint does not prove continuous immutable audit replication.",
            "export_endpoint_present": export_endpoint_present,
            "proven": "audit_replication" in passed_types,
            "status": "verified" if "audit_replication" in passed_types else "unverified",
            "unverified_reason": "" if "audit_replication" in passed_types else "No continuous immutable off-host audit replication evidence recorded.",
        },
        {
            "domain": "ui_actions",
            "principle": "A UI control does not prove its action works.",
            "ui_routes_present": ui_routes_present,
            "proven": "ui_action" in passed_types,
            "status": "verified" if "ui_action" in passed_types else "unverified",
            "unverified_reason": "" if "ui_action" in passed_types else "No end-to-end UI action execution evidence recorded.",
        },
    ]

    unverified_gaps = [d["unverified_reason"] for d in domains if not d["proven"]]
    verified_domains = [d["domain"] for d in domains if d["proven"]]

    return {
        "total_records": len(records),
        "verified_domains": verified_domains,
        "unverified_count": len(unverified_gaps),
        "unverified_gaps": unverified_gaps,
        "domains": domains,
        "recent_evidence": records[:10],
    }


@router.get("/rules")
def get_evidence_rules():
    """Return the canonical Evidence over Optimism principles and evidence levels."""
    return {
        "evidence_levels": list(EVIDENCE_LEVELS),
        "valid_evidence_types": sorted(VALID_EVIDENCE_TYPES),
        "rules": ANTI_OPTIMISM_RULES,
    }


@router.post("/evaluate-claim")
def post_evaluate_claim(payload: Dict[str, Any]):
    """Validate whether a verification claim is backed by sufficient evidence."""
    claimed_proof = _clean(payload, "claimed_proof", limit=120, required=True)
    provided = payload.get("provided_evidence_types", [])
    if not isinstance(provided, list):
        raise HTTPException(400, "provided_evidence_types must be a list of strings.")
    return evaluate_verification_claim(claimed_proof, provided)


@router.post("/records")
def create_evidence_record(payload: Dict[str, Any], request: Request):
    """Record exactly what was tested, where it ran, and what remains unverified."""
    ensure_evidence_tables()
    capability = _clean(payload, "capability", limit=120, required=True)
    evidence_type = _clean(payload, "evidence_type", limit=60, required=True)
    if evidence_type not in VALID_EVIDENCE_TYPES:
        raise HTTPException(400, f"Invalid evidence_type. Must be one of: {sorted(VALID_EVIDENCE_TYPES)}")

    evidence_level = _clean(payload, "evidence_level", limit=40, required=True)
    if evidence_level not in EVIDENCE_LEVELS:
        raise HTTPException(400, f"Invalid evidence_level. Must be one of: {list(EVIDENCE_LEVELS)}")

    status = _clean(payload, "status", limit=20, required=True)
    if status not in VALID_STATUSES:
        raise HTTPException(400, f"Invalid status. Must be one of: {sorted(VALID_STATUSES)}")

    environment = _clean(payload, "environment", limit=80, required=True)
    runner = _clean(payload, "runner", limit=120, required=False) or "manual"
    what_was_tested = _clean(payload, "what_was_tested", limit=1000, required=True)
    what_remains_unverified = _clean(payload, "what_remains_unverified", limit=1000, required=False)
    if evidence_level != "production_proven" and not what_remains_unverified:
        raise HTTPException(
            400,
            "what_remains_unverified is required unless evidence_level is production_proven.",
        )
    if not what_remains_unverified:
        what_remains_unverified = "None — verified in target production environment."

    artifact_ref = _clean(payload, "artifact_ref", limit=240, required=False)
    org_id = _org_id()
    actor = _actor(request)
    now = stamp()

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO verification_evidence (
                organization_id, capability, evidence_type, evidence_level, status,
                environment, runner, what_was_tested, what_remains_unverified,
                artifact_ref, recorded_by, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                capability,
                evidence_type,
                evidence_level,
                status,
                environment,
                runner,
                what_was_tested,
                what_remains_unverified,
                artifact_ref,
                actor,
                now,
            ),
        )
        record_id = cur.lastrowid
        conn.commit()

    return one("SELECT * FROM verification_evidence WHERE id = ?", (record_id,))


@router.get("/records")
def list_evidence_records(
    capability: Optional[str] = Query(default=None),
    environment: Optional[str] = Query(default=None),
    evidence_type: Optional[str] = Query(default=None),
):
    """List recorded verification evidence with optional filters."""
    ensure_evidence_tables()
    sql = "SELECT * FROM verification_evidence WHERE organization_id = ?"
    params: List[Any] = [_org_id()]
    if capability:
        sql += " AND capability = ?"
        params.append(capability)
    if environment:
        sql += " AND environment = ?"
        params.append(environment)
    if evidence_type:
        sql += " AND evidence_type = ?"
        params.append(evidence_type)
    sql += " ORDER BY id DESC"
    return {"records": query(sql, tuple(params))}


@router.get("/summary")
def get_evidence_summary(request: Request):
    """Return the live Evidence over Optimism summary for the current organization."""
    return build_evidence_summary(request.app, _org_id())
