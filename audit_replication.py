"""Harborlight PR #4: Off-host immutable audit log export (NDJSON)."""
import json
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api/admin/audit", tags=["audit"])


@router.get("/export-ndjson")
def export_audit_ndjson(request: Request):
    """Export audit events as NDJSON for off-host append-only replication (e.g., S3 Object Lock)."""
    import main as m
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and (not user or user.get("role") != "admin"):
        raise HTTPException(403, "Administrator access required.")

    rows = m.query("SELECT * FROM audit_events ORDER BY id ASC")

    def _gen():
        for row in rows:
            yield json.dumps(dict(row), default=str) + "\n"

    return StreamingResponse(
        _gen(),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": "attachment; filename=harborlight-audit-events.ndjson",
            "Cache-Control": "no-store",
        },
    )
