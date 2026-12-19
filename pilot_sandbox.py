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
    today_str = now[:10]
    seeded = {
        "inventory": 0,
        "requests": 0,
        "people": 0,
        "shifts": 0,
        "donors": 0,
        "st_josephs": 0,
    }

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

    sample_people = [
        ("Fictional Household A", "Client", "", "555-0101", "Weekdays", "Active", "Family of 4"),
        ("Fictional Household B", "Client", "", "555-0102", "Mornings", "Active", "Family of 2"),
        ("Elena Ramirez (Pilot Volunteer)", "Volunteer", "elena.pilot@example.org", "555-0191", "Tue/Thu", "Active", "Intake, Bilingual"),
        ("Marcus Chen (Pilot Driver)", "Volunteer", "marcus.pilot@example.org", "555-0192", "Wed/Fri", "Active", "Delivery Driver"),
    ]
    first_vol_id = None
    for name, role, email, phone, avail, status, skills in sample_people:
        row = one("SELECT id FROM people WHERE name=? AND org_id=?", (name, org_id))
        if not row:
            run(
                """INSERT INTO people(name,role,email,phone,availability,status,skills,org_id)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (name, role, email, phone, avail, status, skills, org_id),
            )
            seeded["people"] += 1
            row = one("SELECT id FROM people WHERE name=? AND org_id=?", (name, org_id))
        if role == "Volunteer" and first_vol_id is None and row:
            first_vol_id = row["id"]

    sample_shifts = [
        ("Morning Food Distribution", today_str, "09:00", "12:00", "St. Joseph's Pantry", "Scheduled", 3, "Intake"),
        ("Afternoon Home Deliveries", today_str, "13:00", "16:00", "Big Bear Valley", "Scheduled", 2, "Delivery Driver"),
    ]
    for title, sdate, stime, etime, loc, status, cap, req_skills in sample_shifts:
        if not one("SELECT id FROM shifts WHERE title=? AND shift_date=? AND org_id=?", (title, sdate, org_id)):
            run(
                """INSERT INTO shifts(person_id,title,shift_date,start_time,end_time,location,status,capacity,required_skills,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (first_vol_id, title, sdate, stime, etime, loc, status, cap, req_skills, org_id),
            )
            seeded["shifts"] += 1

    sample_donors = [
        ("Big Bear Community Market (Pilot)", "Business", "giving@bbmarket.example.org", "555-0150", "Weekly produce & dairy", 250.0, today_str, "Fictional pilot donor"),
        ("Mountain Valley Parish (Pilot)", "Organization", "outreach@mvparish.example.org", "555-0151", "Monthly pantry grant", 500.0, today_str, "Fictional pilot partner"),
    ]
    for name, dtype, email, phone, contrib, amt, last_gift, notes in sample_donors:
        if not one("SELECT id FROM donors WHERE name=? AND org_id=?", (name, org_id)):
            run(
                """INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,notes,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (name, dtype, email, phone, contrib, amt, last_gift, notes, org_id),
            )
            seeded["donors"] += 1

    # Seed St. Joseph's canonical tables (PR-02, PR-12, PR-17) so all director panels show example data
    try:
        import st_josephs_ops as sj
        sj.ensure_tables()
        if not one("SELECT id FROM sj_households WHERE primary_contact=? AND org_id=?", ("Fictional Household A", org_id)):
            run(
                """INSERT INTO sj_households(org_id,primary_contact,county,zip_code,phone,email,household_size,intake_date,eligibility_status,notes,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (org_id, "Fictional Household A", "San Bernardino", "92315", "555-0101", "", 4, today_str, "approved", "Pilot example household", now, now),
            )
            seeded["st_josephs"] += 1
        if not one("SELECT id FROM sj_pantry_needs WHERE item_name=? AND org_id=?", ("Infant Formula", org_id)):
            run(
                """INSERT INTO sj_pantry_needs(org_id,item_name,target_quantity,priority,updated_by,updated_at)
                   VALUES(?,?,?,?,?,?)""",
                (org_id, "Infant Formula", 20, "high", "pilot_seed", now),
            )
            seeded["st_josephs"] += 1
        if not one("SELECT id FROM sj_contacts WHERE organization_name=? AND org_id=?", ("Big Bear Community Market (Pilot)", org_id)):
            run(
                """INSERT INTO sj_contacts(org_id,organization_name,contact_name,contact_position,email,phone,address,website,category,notes,preferred_contact_method,active,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (org_id, "Big Bear Community Market (Pilot)", "Jordan Lee", "Store Manager", "giving@bbmarket.example.org", "555-0150", "Big Bear Lake, CA 92315", "", "donor", "Weekly produce partner", "email", 1, now, now),
            )
            seeded["st_josephs"] += 1
    except Exception:
        pass

    already_seeded = all(v == 0 for v in seeded.values())
    return {"ok": True, "mode": "fictional_pilot_sandbox", "seeded": seeded, "already_seeded": already_seeded}


@router.post("/clear")
def clear_pilot_sandbox(request: Request):
    """Remove all fictional pilot example data without touching real pantry records."""
    import main as m
    _, _, _, stamp, auth_disabled = _get_db_helpers()
    user = getattr(request.state, "user", None)
    if not auth_disabled and (not user or user.get("role") not in ("admin", "staff")):
        raise HTTPException(403, "Staff or administrator access required to delete pilot data.")

    org_id = user["org_id"] if user else m.DEFAULT_ORG_ID
    deleted = {"inventory": 0, "requests": 0, "people": 0, "shifts": 0, "donors": 0, "st_josephs": 0}

    with m.connect() as c:
        # 1. Delete pilot requests and dependent rows
        req_rows = c.execute(
            "SELECT id FROM requests WHERE org_id=? AND (ref LIKE ? OR name LIKE ?)",
            (org_id, f"HL-PILOT-{org_id}-%", "Fictional Household%"),
        ).fetchall()
        for rr in req_rows:
            rid = rr["id"]
            ref_rows = c.execute("SELECT id FROM referrals WHERE request_id=?", (rid,)).fetchall()
            for rf in ref_rows:
                c.execute("DELETE FROM provider_followup_tasks WHERE referral_id=?", (rf["id"],))
                c.execute("DELETE FROM provider_communication_logs WHERE referral_id=?", (rf["id"],))
            c.execute("DELETE FROM referrals WHERE request_id=?", (rid,))
            c.execute("DELETE FROM fulfillment_allocations WHERE request_id=?", (rid,))
            c.execute("DELETE FROM fulfillment_events WHERE request_id=?", (rid,))
            c.execute("DELETE FROM request_assessments WHERE request_id=?", (rid,))
            c.execute("UPDATE logistics_deliveries SET request_id=NULL WHERE request_id=?", (rid,))
            c.execute("DELETE FROM requests WHERE id=?", (rid,))
            deleted["requests"] += 1

        # 2. Delete pilot inventory items (and their movements/allocations)
        pilot_items = (
            "Fresh Produce Box (Perishable)",
            "Shelf-Stable Milk",
            "Infant Formula",
            "Hygiene Kit",
        )
        for name in pilot_items:
            inv_row = c.execute("SELECT id FROM inventory WHERE name=? AND org_id=?", (name, org_id)).fetchone()
            if inv_row:
                iid = inv_row["id"]
                c.execute("DELETE FROM fulfillment_allocations WHERE item_id=?", (iid,))
                c.execute("DELETE FROM movements WHERE item_id=?", (iid,))
                c.execute("DELETE FROM inventory WHERE id=?", (iid,))
                deleted["inventory"] += 1

        # 3. Delete pilot shifts and assignments
        pilot_shifts = ("Morning Food Distribution", "Afternoon Home Deliveries")
        for title in pilot_shifts:
            s_rows = c.execute("SELECT id FROM shifts WHERE title=? AND org_id=?", (title, org_id)).fetchall()
            for sr in s_rows:
                c.execute("DELETE FROM volunteer_shift_assignments WHERE shift_id=?", (sr["id"],))
                c.execute("DELETE FROM shifts WHERE id=?", (sr["id"],))
                deleted["shifts"] += 1

        # 4. Delete pilot people
        p_rows = c.execute(
            "SELECT id FROM people WHERE org_id=? AND (name LIKE 'Fictional Household%' OR name LIKE '%(Pilot%')",
            (org_id,),
        ).fetchall()
        for pr in p_rows:
            c.execute("DELETE FROM volunteer_shift_assignments WHERE person_id=?", (pr["id"],))
            c.execute("UPDATE shifts SET person_id=NULL WHERE person_id=?", (pr["id"],))
            c.execute("DELETE FROM people WHERE id=?", (pr["id"],))
            deleted["people"] += 1

        # 5. Delete pilot donors
        d_rows = c.execute(
            "SELECT id FROM donors WHERE org_id=? AND name LIKE '%(Pilot)%'",
            (org_id,),
        ).fetchall()
        for dr in d_rows:
            c.execute("DELETE FROM donations WHERE donor_id=?", (dr["id"],))
            c.execute("DELETE FROM donors WHERE id=?", (dr["id"],))
            deleted["donors"] += 1

        # 6. Delete pilot St. Joseph's records
        for sql, params in [
            ("DELETE FROM sj_households WHERE org_id=? AND primary_contact LIKE 'Fictional Household%'", (org_id,)),
            ("DELETE FROM sj_pantry_needs WHERE org_id=? AND updated_by='pilot_seed'", (org_id,)),
            ("DELETE FROM sj_contacts WHERE org_id=? AND organization_name LIKE '%(Pilot)%'", (org_id,)),
        ]:
            try:
                cur = c.execute(sql, params)
                deleted["st_josephs"] += max(0, cur.rowcount or 0)
            except Exception:
                pass

        m.append_audit_event(
            c,
            (user or {}).get("uid") or (user or {}).get("id"),
            "PILOT_DATA_CLEARED",
            f"Deleted fictional pilot records: {deleted}",
            stamp(),
            org_id,
        )

    total = sum(deleted.values())
    return {"ok": True, "deleted": deleted, "total_deleted": total}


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
