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

    today_date = datetime.utcnow().date()
    soon_2d = (today_date + timedelta(days=2)).isoformat()
    soon_5d = (today_date + timedelta(days=5)).isoformat()
    soon_10d = (today_date + timedelta(days=10)).isoformat()
    expired_2d = (today_date - timedelta(days=2)).isoformat()

    sample_items = [
        ("Standard Household Bag", "Prepared Bags", 24, "bags", 10, "Distribution Area"),
        ("Fresh Produce Box (Perishable)", "Food", 18, "boxes", 5, "Cold Storage"),
        ("Shelf-Stable Milk", "Food", 42, "cartons", 12, "Pantry"),
        ("Canned Soup & Beans", "Food", 65, "cans", 20, "Pantry"),
        ("Pasta & Tomato Sauce", "Food", 30, "boxes", 15, "Pantry"),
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
        (f"HL-PILOT-{org_id}-101", "Maria Garcia (Pilot)", "555-0101", "", 4, "Standard Household Bag", "Urgent", "County: San Bernardino · ZIP: 92315 | Needs produce and infant formula.", "New"),
        (f"HL-PILOT-{org_id}-102", "Robert & Helen Miller (Pilot)", "555-0102", "", 2, "Standard Household Bag", "Standard", "County: San Bernardino · ZIP: 92315 | Senior couple, prefers low-sodium items.", "Ready"),
        (f"HL-PILOT-{org_id}-103", "David Nguyen (Pilot)", "555-0103", "", 5, "Standard Household Bag", "Standard", "County: San Bernardino · ZIP: 92314 | Picking up for family of 5.", "Fulfilled"),
        (f"HL-PILOT-{org_id}-104", "Dorothy Jenkins (Pilot)", "555-0104", "", 1, "Home Delivery Bag", "Urgent", "County: San Bernardino · ZIP: 92315 | Homebound senior — volunteer delivery.", "Ready"),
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
        ("Elena Ramirez (Pilot Volunteer)", "Intake Volunteer", "elena.pilot@example.org", "555-0191", "Tue/Thu mornings", "Active", "Intake, Bilingual"),
        ("Marcus Chen (Pilot Driver)", "Delivery Driver", "marcus.pilot@example.org", "555-0192", "Wed/Fri afternoons", "Active", "Delivery Driver"),
        ("Carol Henderson (Pilot Volunteer)", "Warehouse Volunteer", "carol.pilot@example.org", "555-0193", "Mon/Wed/Fri", "Active", "Bag Station, Inventory"),
        ("Tom Alvarez (Pilot Treasurer)", "Treasurer", "tom.pilot@example.org", "555-0194", "Thursdays", "Active", "Budget, Receipts"),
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
        if first_vol_id is None and row:
            first_vol_id = row["id"]

    sample_shifts = [
        ("Morning Food Distribution", today_str, "09:00", "12:00", "St. Joseph's Pantry", "Scheduled", 4, "Intake"),
        ("Afternoon Home Deliveries", today_str, "13:00", "16:00", "Big Bear Valley", "Scheduled", 2, "Delivery Driver"),
        ("Bag Packing Station", today_str, "08:00", "09:30", "Pantry Warehouse", "Scheduled", 3, "Bag Station"),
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
        ("Stater Bros Big Bear (Pilot)", "Business", "store@staterbros.example.org", "555-0152", "Bakery & dry goods", 180.0, today_str, "Fictional pilot donor"),
    ]
    for name, dtype, email, phone, contrib, amt, last_gift, notes in sample_donors:
        if not one("SELECT id FROM donors WHERE name=? AND org_id=?", (name, org_id)):
            run(
                """INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,notes,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (name, dtype, email, phone, contrib, amt, last_gift, notes, org_id),
            )
            seeded["donors"] += 1

    # Seed ALL St. Joseph's canonical tables so every screen, tile, and badge is populated
    try:
        import st_josephs_ops as sj
        sj.ensure_st_josephs_tables()

        # 1. Households
        sj_households_seed = [
            ("Maria Garcia (Pilot)", "San Bernardino", "92315", "555-0101", 4, "approved", "Needs produce and infant formula"),
            ("Robert & Helen Miller (Pilot)", "San Bernardino", "92315", "555-0102", 2, "approved", "Senior couple, prefers low-sodium"),
            ("Dorothy Jenkins (Pilot)", "San Bernardino", "92315", "555-0104", 1, "approved", "Homebound senior delivery"),
        ]
        first_hh_id = None
        for pname, county, zcode, cinfo, hsize, elig, note in sj_households_seed:
            row = one("SELECT id FROM sj_households WHERE primary_contact=? AND org_id=?", (pname, org_id))
            if not row:
                run(
                    """INSERT INTO sj_households(org_id,primary_contact,county,zip_code,contact_info,household_size,intake_date,eligibility_status,notes,created_by,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, pname, county, zcode, cinfo, hsize, today_str, elig, note, "pilot_seed", now, now),
                )
                seeded["st_josephs"] += 1
                row = one("SELECT id FROM sj_households WHERE primary_contact=? AND org_id=?", (pname, org_id))
            if first_hh_id is None and row:
                first_hh_id = row["id"]

        # 2. Inventory Lots (including expiring soon & 1 expired item so Expiring Soon works right away)
        sj_lots_seed = [
            ("donated", "Big Bear Community Market (Pilot)", "Fresh Milk Gallons", "Dairy", 12, 12, "gallons", "Cold Storage", "", soon_2d, "accepted"),
            ("donated", "Stater Bros Big Bear (Pilot)", "Whole Wheat Bread Loaves", "Bakery", 18, 18, "loaves", "Main Pantry", soon_5d, soon_5d, "accepted"),
            ("donated", "Big Bear Community Market (Pilot)", "Bagged Baby Spinach", "Produce", 10, 10, "bags", "Cold Storage", "", soon_2d, "accepted"),
            ("purchased", "Local Wholesale Grocer (Pilot)", "Fresh Eggs (Dozen)", "Dairy", 20, 20, "cartons", "Cold Storage", "", soon_10d, "accepted"),
            ("donated", "Community Food Drive (Pilot)", "Yogurt Cups (Expired Sample)", "Dairy", 6, 6, "cups", "Cold Storage", "", expired_2d, "accepted"),
        ]
        for stype, dv, iname, cat, qty, avail, unit, loc, bby, uby, insp in sj_lots_seed:
            if not one("SELECT id FROM sj_inventory_lots WHERE item_name=? AND donor_or_vendor=? AND org_id=?", (iname, dv, org_id)):
                run(
                    """INSERT INTO sj_inventory_lots(org_id,source_type,donor_or_vendor,item_name,category,quantity,available_quantity,unit,lot_number,storage_location,best_by_date,sell_by_date,use_by_date,received_date,inspection_status,recorded_by,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, stype, dv, iname, cat, qty, avail, unit, "PILOT-LOT", loc, bby, "", uby, today_str, insp, "pilot_seed", now),
                )
                seeded["st_josephs"] += 1

        # 3. Pantry Needs List (Donor-safe)
        sj_needs_seed = [
            ("Infant Formula", 20, "high"),
            ("Peanut Butter Jars", 40, "high"),
            ("Canned Tuna & Chicken", 60, "medium"),
            ("Oatmeal Boxes", 35, "medium"),
        ]
        for iname, tqty, prio in sj_needs_seed:
            if not one("SELECT id FROM sj_pantry_needs WHERE item_name=? AND org_id=?", (iname, org_id)):
                run(
                    """INSERT INTO sj_pantry_needs(org_id,item_name,target_quantity,priority,updated_by,updated_at)
                       VALUES(?,?,?,?,?,?)""",
                    (org_id, iname, tqty, prio, "pilot_seed", now),
                )
                seeded["st_josephs"] += 1

        # 4. Prepared General Bags Batch
        if not one("SELECT id FROM sj_package_batches WHERE prepared_by='pilot_seed' AND org_id=?", (org_id,)):
            run(
                """INSERT INTO sj_package_batches(org_id,package_type,prepared_qty,distributed_qty,remaining_qty,prepared_date,prepared_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (org_id, "Standard Household Bag", 30, 6, 24, today_str, "pilot_seed", now),
            )
            seeded["st_josephs"] += 1

        # 5. Holiday Campaigns (Easter, Thanksgiving, Christmas)
        sj_holidays_seed = [
            ("easter", "Easter Family Food Boxes (Pilot)", "2027-03-28", "Easter Family Box", 80, 45, 0, "planned"),
            ("thanksgiving", "Thanksgiving Turkey & Fixings (Pilot)", "2027-11-22", "Thanksgiving Box", 120, 0, 0, "planned"),
            ("christmas", "Christmas Holiday Packages (Pilot)", "2027-12-20", "Christmas Food Box", 150, 0, 0, "planned"),
        ]
        for ttype, hname, edate, ptype, planned, prep, dist, hstat in sj_holidays_seed:
            if not one("SELECT id FROM sj_holiday_events WHERE name=? AND org_id=?", (hname, org_id)):
                run(
                    """INSERT INTO sj_holiday_events(org_id,template_type,name,event_date,package_type,planned_packages,prepared_packages,distributed_packages,status,created_by,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, ttype, hname, edate, ptype, planned, prep, dist, hstat, "pilot_seed", now),
                )
                seeded["st_josephs"] += 1

        # 6. Volunteer Home Deliveries
        sj_del_seed = [
            (first_hh_id or 1, "412 Pine Knot Ave, Big Bear Lake, CA 92315", "Leave on front porch, ring bell twice", "marcus.pilot@example.org", "Standard Household Bag", 1, "assigned"),
            (first_hh_id or 1, "885 Summit Blvd, Big Bear Lake, CA 92315", "Call 555-0102 upon arrival", "marcus.pilot@example.org", "Standard Household Bag", 1, "out_for_delivery"),
            (first_hh_id or 1, "219 Moonridge Rd, Big Bear Lake, CA 92315", "Senior neighbor — needs help carrying inside", "", "Standard Household Bag", 2, "waiting_for_assignment"),
        ]
        for hhid, addr, instr, vol, ptype, pqty, dstat in sj_del_seed:
            if not one("SELECT id FROM sj_deliveries WHERE delivery_address=? AND org_id=?", (addr, org_id)):
                run(
                    """INSERT INTO sj_deliveries(org_id,household_id,delivery_address,delivery_instructions,assigned_volunteer,package_type,package_quantity,status,created_by,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, hhid, addr, instr, vol, ptype, pqty, dstat, "pilot_seed", now, now),
                )
                seeded["st_josephs"] += 1

        # 7. Expenses & Receipts (2 pending receipts to confirm so Home shows "2 receipts to confirm")
        sj_exp_seed = [
            (today_str, "Stater Bros Big Bear (Pilot)", 142.80, "Food Purchase", "Fresh milk, eggs, and produce", "General Pantry Fund", "", "pending_receipt"),
            (today_str, "Big Bear Hardware (Pilot)", 38.50, "Supplies", "Heavy-duty grocery bags and labels", "General Pantry Fund", "", "pending_receipt"),
            (today_str, "Feeding America Inland Empire (Pilot)", 215.00, "Food Purchase", "Monthly bulk canned goods order", "Parish Grant", "REC-2026-1104", "confirmed"),
        ]
        for pdate, vend, amt, cat, purp, fund, rref, rstat in sj_exp_seed:
            if not one("SELECT id FROM sj_expenses WHERE vendor=? AND amount=? AND org_id=?", (vend, amt, org_id)):
                run(
                    """INSERT INTO sj_expenses(org_id,purchase_date,vendor,amount,category,purpose,funding_source,receipt_ref,review_status,recorded_by,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, pdate, vend, amt, cat, purp, fund, rref, rstat, "pilot_seed", now),
                )
                seeded["st_josephs"] += 1

        # 8. Organization Contacts Directory
        sj_contacts_seed = [
            ("Big Bear Community Market (Pilot)", "Jordan Lee", "Store Manager", "giving@bbmarket.example.org", "555-0150", "Big Bear Lake, CA 92315", "donor"),
            ("Feeding America Inland Empire (Pilot)", "Patricia Gomez", "Agency Relations", "partners@feedingie.example.org", "555-0160", "Riverside, CA", "partner"),
            ("St. Joseph's Parish Office (Pilot)", "Father Michael", "Pastor", "office@stjosephsbb.example.org", "555-0170", "Big Bear Lake, CA 92315", "church"),
            ("Stater Bros Big Bear (Pilot)", "Samira Patel", "Grocery Lead", "store@staterbros.example.org", "555-0152", "Big Bear Blvd, CA 92315", "supplier"),
            ("Big Bear Senior Center (Pilot)", "Linda Brooks", "Coordinator", "seniors@bbseniors.example.org", "555-0180", "Big Bear Lake, CA 92315", "agency"),
        ]
        for orgn, cname, crole, cemail, cphone, caddr, ccat in sj_contacts_seed:
            if not one("SELECT id FROM sj_contacts WHERE organization_name=? AND org_id=?", (orgn, org_id)):
                run(
                    """INSERT INTO sj_contacts(org_id,organization_name,contact_name,role,email,phone,address,website,category,preferred_contact,notes,active,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, orgn, cname, crole, cemail, cphone, caddr, "", ccat, "phone", "Fictional pilot contact", 1, now),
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
            "SELECT id FROM requests WHERE org_id=? AND (ref LIKE ? OR name LIKE ? OR name LIKE ?)",
            (org_id, f"HL-PILOT-{org_id}-%", "Fictional Household%", "%(Pilot)%"),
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
            "Standard Household Bag",
            "Fresh Produce Box (Perishable)",
            "Shelf-Stable Milk",
            "Canned Soup & Beans",
            "Pasta & Tomato Sauce",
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
        pilot_shifts = ("Morning Food Distribution", "Afternoon Home Deliveries", "Bag Packing Station")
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

        m.append_audit_event(
            c,
            (user or {}).get("uid") or (user or {}).get("id"),
            "PILOT_DATA_CLEARED",
            f"Deleted fictional pilot records: {deleted}",
            stamp(),
            org_id,
        )

    # 6. Delete pilot St. Joseph's records in isolated transactions so a missing table on Postgres never aborts the main transaction
    for sql, params in [
        ("DELETE FROM sj_households WHERE org_id=? AND (created_by='pilot_seed' OR primary_contact LIKE 'Fictional Household%' OR primary_contact LIKE '%(Pilot)%')", (org_id,)),
        ("DELETE FROM sj_inventory_lots WHERE org_id=? AND recorded_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_pantry_needs WHERE org_id=? AND updated_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_package_batches WHERE org_id=? AND prepared_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_holiday_events WHERE org_id=? AND created_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_deliveries WHERE org_id=? AND created_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_expenses WHERE org_id=? AND recorded_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_contacts WHERE org_id=? AND organization_name LIKE '%(Pilot)%'", (org_id,)),
    ]:
        try:
            with m.connect() as sc:
                cur = sc.execute(sql, params)
                deleted["st_josephs"] += max(0, int(getattr(cur, "rowcount", 0) or 0))
        except Exception:
            pass
    try:
        import st_josephs_ops as sj
        for k in list(sj._SJ_MEM.keys()):
            sj._SJ_MEM[k] = [r for r in sj._SJ_MEM[k] if r.get("org_id") != org_id]
    except Exception:
        pass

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
