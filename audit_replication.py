"""Harborlight PR 1.2 (Phase 2): Off-host immutable audit log export (NDJSON) & checkpoints."""
from __future__ import annotations

import hashlib
import json
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api/admin/audit", tags=["audit"])


def _require_admin(request: Request, m):
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and (not user or user.get("role") != "admin"):
        raise HTTPException(403, "Administrator access required.")
    return user


@router.get("/export-ndjson")
def export_audit_ndjson(
    request: Request,
    since_id: int = Query(0, ge=0, description="Return audit events with id strictly greater than since_id."),
    limit: int = Query(1000, ge=1, le=5000, description="Maximum number of ordered audit events to export."),
):
    """Export ordered audit events as NDJSON with SHA-256 batch integrity headers for off-host replication."""
    import main as m

    user = _require_admin(request, m)
    org_id = user.get("organization_id") if user else None

    if org_id is not None:
        rows = m.query(
            "SELECT * FROM audit_log WHERE organization_id=? AND id>? ORDER BY id ASC LIMIT ?",
            (org_id, since_id, limit),
        )
    else:
        rows = m.query(
            "SELECT * FROM audit_log WHERE id>? ORDER BY id ASC LIMIT ?",
            (since_id, limit),
        )

    lines = [json.dumps(dict(row), default=str, sort_keys=True) + "\n" for row in rows]
    payload = "".join(lines).encode("utf-8")
    batch_sha256 = hashlib.sha256(payload).hexdigest()
    last_id = int(rows[-1]["id"]) if rows else since_id

    return StreamingResponse(
        iter([payload]),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": "attachment; filename=harborlight-audit-events.ndjson",
            "Cache-Control": "no-store",
            "X-Audit-Batch-SHA256": batch_sha256,
            "X-Audit-Last-Id": str(last_id),
            "X-Audit-Event-Count": str(len(rows)),
        },
    )


@router.get("/checkpoint")
def audit_replication_checkpoint(request: Request):
    """Return the latest ordered audit replication checkpoint for the active organization."""
    import main as m

    user = _require_admin(request, m)
    org_id = user.get("organization_id") if user else None

    if org_id is not None:
        row = m.one(
            "SELECT COALESCE(MAX(id), 0) AS last_id, COUNT(*) AS event_count FROM audit_log WHERE organization_id=?",
            (org_id,),
        )
    else:
        row = m.one("SELECT COALESCE(MAX(id), 0) AS last_id, COUNT(*) AS event_count FROM audit_log")

    return {
        "organization_id": org_id,
        "last_id": int(row["last_id"]) if row else 0,
        "event_count": int(row["event_count"]) if row else 0,
    }
