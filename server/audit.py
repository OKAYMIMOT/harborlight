"""Per-organization SHA-256 tamper-evident audit hash chain helpers."""
from __future__ import annotations

import hashlib
import hmac
import json


def _m():
    import main as m
    return m


def _audit_digest(user_id, action, detail, created_at, org_id, previous_hash) -> str:
    record = {
        "user_id": user_id,
        "action": action,
        "detail": detail,
        "created_at": created_at,
        "org_id": org_id,
        "previous_hash": previous_hash or "",
    }
    encoded = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _audit_lock(c, org_id) -> None:
    m = _m()
    if m.DATABASE_URL:
        c.execute("SELECT pg_advisory_xact_lock(7310042, ?)", (int(org_id),))
    else:
        if not c.in_transaction:
            c.execute("BEGIN IMMEDIATE")


def append_audit_event(c, user_id, action, detail, created_at, org_id) -> None:
    _audit_lock(c, org_id)
    previous = c.execute(
        "SELECT entry_hash FROM audit_log WHERE org_id=? ORDER BY id DESC LIMIT 1",
        (org_id,),
    ).fetchone()
    previous_hash = previous["entry_hash"] if previous else ""
    digest = _audit_digest(user_id, action, detail, created_at, org_id, previous_hash)
    c.execute(
        "INSERT INTO audit_log(user_id,action,detail,created_at,org_id,previous_hash,entry_hash) VALUES(?,?,?,?,?,?,?)",
        (user_id, action, detail, created_at, org_id, previous_hash, digest),
    )


def verify_audit_chain(org_id) -> dict:
    m = _m()
    rows = m.query(
        "SELECT id,user_id,action,detail,created_at,org_id,previous_hash,entry_hash FROM audit_log WHERE org_id=? ORDER BY id",
        (org_id,),
    )
    previous_hash = ""
    for index, row in enumerate(rows):
        expected = _audit_digest(
            row["user_id"],
            row["action"],
            row["detail"],
            row["created_at"],
            row["org_id"],
            previous_hash,
        )
        if row["previous_hash"] != previous_hash or not hmac.compare_digest(row["entry_hash"] or "", expected):
            return {"valid": False, "checked": index, "failed_entry_id": row["id"]}
        previous_hash = row["entry_hash"]
    return {"valid": True, "checked": len(rows), "failed_entry_id": None}
