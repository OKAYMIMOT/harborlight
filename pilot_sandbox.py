"""Harborlight Pilot-in-a-Box sandbox, timing metrics, and pilot feedback routes."""
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/pilot", tags=["pilot"])


class PilotFeedbackIn(BaseModel):
    reviewer_role: str = Field(default="Director", min_length=2, max_length=60)
    workflow_tested: str = Field(min_length=2, max_length=120)
    ease_score: int = Field(ge=1, le=5)
    time_saved_minutes: int = Field(default=0, ge=0, le=600)
    notes: str = Field(default="", max_length=1000)


def _get_db_helpers():
    import main as m
    return m.query, m.one, m.run, m.stamp, m.AUTH_DISABLED


def _ensure_feedback_table():
    import main as m
    pk = "SERIAL PRIMARY KEY" if m.DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    m.run(
        f"""CREATE TABLE IF NOT EXISTS pilot_feedback (
            id {pk},
            reviewer_role TEXT NOT NULL,
            workflow_tested TEXT NOT NULL,
            ease_score INTEGER NOT NULL,
            time_saved_minutes INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )"""
    )


@router.post("/seed")
def seed_pilot_sandbox(request: Request):
    """Seed realistic fictional data for a 10-minute Pilot-in-a-Box walkthrough."""
    import main as m
    query, one, run, stamp, auth_disabled = _get_db_helpers()
    user = getattr(request.state, "user", None)
    if not auth_disabled and not user:
        raise HTTPException(401, "Sign in before seeding pilot sandbox data.")

    org_id = user["org_id"] if user else m.DEFAULT_ORG_ID
    now = stamp()
    seeded = {"inventory": 0, "requests": 0}

    sample_items = [
        ("Fresh Produce Box (Perishable)", "Food", 18, "boxes", 5, "Cold Storage"),
        ("Shelf-Stable Milk", "Food", 42, "cartons", 12, "Pantry"),
        ("Infant Formula", "Baby", 6, "cans", 8, "Pantry"),
        ("Hygiene Kit", "Hygiene", 25, "kits", 10, "Pantry"),
    ]
    for name, cat, qty, unit, reorder, loc in sample_items:
        if not one("SELECT id FROM inventory WHERE name=? AND org_id=?", (name, org_id)):
            run(
                """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (name, cat, qty, unit, reorder, loc, now, org_id),
            )
            seeded["inventory"] += 1

    sample_requests = [
        (f"HL-PILOT-{org_id}-101", "Fictional Household A", "555-0101", "", 4, "Food", "Urgent", "Needs produce and infant formula.", "New"),
        (f"HL-PILOT-{org_id}-102", "Fictional Household B", "555-0102", "", 2, "Hygiene", "Standard", "Monthly hygiene kit pickup.", "In review"),
    ]
    for ref, name, phone, email, hh, need, urg, notes, status in sample_requests:
        if not one("SELECT id FROM requests WHERE (ref=? OR (name=? AND org_id=?))", (ref, name, org_id)):
            run(
                """INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,status,created_at,updated_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ref, name, phone, email, hh, need, urg, notes, status, now, now, org_id),
            )
            seeded["requests"] += 1

    already_seeded = seeded["inventory"] == 0 and seeded["requests"] == 0
    return {"ok": True, "mode": "fictional_pilot_sandbox", "seeded": seeded, "already_seeded": already_seeded}


@router.get("/metrics")
def get_pilot_metrics(request: Request):
    """Return intake-to-fulfillment timing and operational pilot metrics."""
    query, one, _, _, auth_disabled = _get_db_helpers()
    user = getattr(request.state, "user", None)
    if not auth_disabled and not user:
        raise HTTPException(401, "Sign in before viewing pilot metrics.")
    total_row = one("SELECT COUNT(*) AS cnt FROM requests") or {"cnt": 0}
    fulfilled_rows = query(
        "SELECT created_at, updated_at FROM requests WHERE status IN ('Fulfilled','Completed')"
    )
    durations_hours = []
    for r in fulfilled_rows:
        try:
            c_dt = datetime.fromisoformat(str(r["created_at"]).replace("Z", "+00:00"))
            u_dt = datetime.fromisoformat(str(r["updated_at"]).replace("Z", "+00:00"))
            durations_hours.append(max(0.0, (u_dt - c_dt).total_seconds() / 3600.0))
        except Exception:
            continue

    avg_hours = round(sum(durations_hours) / len(durations_hours), 2) if durations_hours else None
    total = total_row["cnt"]
    fulfilled_count = len(fulfilled_rows)
    fulfillment_rate = round((fulfilled_count / total) * 100, 1) if total else 0.0

    return {
        "total_requests": total,
        "fulfilled_requests": fulfilled_count,
        "fulfillment_rate_pct": fulfillment_rate,
        "avg_intake_to_fulfillment_hours": avg_hours,
    }


@router.post("/feedback")
def submit_pilot_feedback(payload: PilotFeedbackIn, request: Request):
    """Record structured pilot feedback from nonprofit staff or directors."""
    _, _, _, _, auth_disabled = _get_db_helpers()
    user = getattr(request.state, "user", None)
    if not auth_disabled and not user:
        raise HTTPException(401, "Sign in before submitting pilot feedback.")
    _ensure_feedback_table()
    _, _, run, stamp, _ = _get_db_helpers()
    now = stamp()
    run(
        """INSERT INTO pilot_feedback(reviewer_role,workflow_tested,ease_score,time_saved_minutes,notes,created_at)
           VALUES(?,?,?,?,?,?)""",
        (payload.reviewer_role, payload.workflow_tested, payload.ease_score, payload.time_saved_minutes, payload.notes, now),
    )
    return {"ok": True, "recorded_at": now}


@router.get("/feedback")
def list_pilot_feedback():
    """List recorded pilot feedback entries."""
    _ensure_feedback_table()
    query, _, _, _, _ = _get_db_helpers()
    return query("SELECT * FROM pilot_feedback ORDER BY id DESC LIMIT 50")
