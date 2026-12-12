"""Harborlight Phase 3: Smart fulfillment bundling and warm-handoff referrals."""
import secrets
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(tags=["fulfillment"])


class WarmHandoffIn(BaseModel):
    request_id: int
    partner_name: str = Field(min_length=2, max_length=120)
    consent_confirmed: bool


def _get_db_helpers():
    import main as m
    return m.query, m.one, m.run, m.stamp


def _ensure_handoff_table():
    import main as m
    pk = "SERIAL PRIMARY KEY" if m.DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    m.run(
        f"""CREATE TABLE IF NOT EXISTS warm_handoffs (
            id {pk},
            token TEXT UNIQUE NOT NULL,
            request_id INTEGER NOT NULL,
            partner_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending',
            created_at TEXT NOT NULL,
            confirmed_at TEXT NOT NULL DEFAULT ''
        )"""
    )


@router.get("/api/fulfillment/suggest/{request_id}")
def suggest_fulfillment_bundle(request_id: int):
    """Suggest an inventory bundle for a request, prioritizing perishable items."""
    query, one, _, _ = _get_db_helpers()
    req = one("SELECT id, ref, need, household FROM requests WHERE id=?", (request_id,))
    if not req:
        raise HTTPException(404, "Assistance request not found.")

    items = query(
        "SELECT id, name, category, quantity, unit FROM inventory WHERE quantity > 0 ORDER BY id"
    )
    need_lower = str(req.get("need", "")).lower()

    # Prioritize perishable items and category matches
    scored = []
    for item in items:
        name_lower = str(item["name"]).lower()
        cat_lower = str(item["category"]).lower()
        score = 0
        if "perishable" in name_lower or "fresh" in name_lower:
            score += 2
        if need_lower and (need_lower in cat_lower or need_lower in name_lower):
            score += 3
        scored.append((score, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    bundle = [
        {
            "item_id": item["id"],
            "name": item["name"],
            "category": item["category"],
            "suggested_qty": min(item["quantity"], max(1, int(req.get("household") or 1))),
            "unit": item["unit"],
            "perishable_priority": "perishable" in str(item["name"]).lower() or "fresh" in str(item["name"]).lower(),
        }
        for _, item in scored[:5]
    ]
    return {"request_id": request_id, "ref": req["ref"], "suggested_bundle": bundle}


@router.post("/api/referrals/warm-handoff")
def create_warm_handoff(payload: WarmHandoffIn):
    """Create a consent-scoped, one-time warm-handoff referral token."""
    if not payload.consent_confirmed:
        raise HTTPException(400, "Explicit beneficiary consent is required for a warm handoff.")
    _ensure_handoff_table()
    _, one, run, stamp = _get_db_helpers()
    if not one("SELECT id FROM requests WHERE id=?", (payload.request_id,)):
        raise HTTPException(404, "Assistance request not found.")

    token = "HL-HANDOFF-" + secrets.token_hex(4).upper()
    now = stamp()
    run(
        """INSERT INTO warm_handoffs(token,request_id,partner_name,status,created_at)
           VALUES(?,?,?,?,?)""",
        (token, payload.request_id, payload.partner_name, "Pending", now),
    )
    return {"ok": True, "token": token, "partner_name": payload.partner_name, "status": "Pending"}


@router.post("/api/referrals/warm-handoff/{token}/confirm")
def confirm_warm_handoff(token: str):
    """Allow a partner provider to 1-click confirm fulfillment of a warm handoff."""
    _ensure_handoff_table()
    _, one, run, stamp = _get_db_helpers()
    row = one("SELECT id, status FROM warm_handoffs WHERE token=?", (token,))
    if not row:
        raise HTTPException(404, "Warm handoff token not found.")
    if row["status"] == "Confirmed":
        raise HTTPException(409, "Warm handoff already confirmed.")
    now = stamp()
    run("UPDATE warm_handoffs SET status='Confirmed', confirmed_at=? WHERE id=?", (now, row["id"]))
    return {"ok": True, "token": token, "status": "Confirmed", "confirmed_at": now}
