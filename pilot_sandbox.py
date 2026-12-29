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

    today_date = datetime.now().date()
    soon_2d = (today_date + timedelta(days=2)).isoformat()
    soon_4d = (today_date + timedelta(days=4)).isoformat()
    soon_5d = (today_date + timedelta(days=5)).isoformat()
    soon_10d = (today_date + timedelta(days=10)).isoformat()
    soon_45d = (today_date + timedelta(days=45)).isoformat()
    expired_2d = (today_date - timedelta(days=2)).isoformat()

    # 1. Full, realistic mid-day pantry inventory (80 bags built this morning, 24 given mid-day -> 56 on hand)
    sample_items = [
        ("Standard Household Bag", "Prepared Bags", 56, "bags", 15, "Distribution Area"),
        ("Fresh Produce Box (Perishable)", "Food", 34, "boxes", 10, "Cold Storage"),
        ("Shelf-Stable Milk", "Food", 64, "cartons", 16, "Pantry Shelf A"),
        ("Canned Soup & Beans", "Food", 118, "cans", 30, "Pantry Shelf B"),
        ("Pasta & Tomato Sauce", "Food", 54, "boxes", 18, "Pantry Shelf B"),
        ("Peanut Butter Jars", "Food", 38, "jars", 15, "Pantry Shelf C"),
        ("Rolled Oats & Cereal", "Food", 46, "boxes", 15, "Pantry Shelf C"),
        ("Long-Grain Rice (2 lb)", "Food", 62, "bags", 20, "Pantry Shelf A"),
        ("Canned Tuna & Chicken", "Food", 72, "cans", 24, "Pantry Shelf B"),
        ("Whole Wheat Bread Loaves", "Food", 26, "loaves", 10, "Bakery Rack"),
        ("Fresh Eggs (Dozen)", "Food", 28, "cartons", 10, "Cold Storage"),
        ("Infant Formula", "Baby", 5, "cans", 8, "Baby & Care Shelf"),
        ("Diapers (Size 3-4)", "Baby", 4, "packs", 8, "Baby & Care Shelf"),
        ("Hygiene Kit", "Hygiene", 29, "kits", 10, "Care Shelf"),
    ]
    for name, cat, qty, unit, reorder, loc in sample_items:
        if not one("SELECT id FROM inventory WHERE name=? AND org_id=?", (name, org_id)):
            run(
                """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (name, cat, qty, unit, reorder, loc, now, org_id),
            )
            seeded["inventory"] += 1

    # 2. 20 diverse 100% fictional households — 8 already checked in mid-day (1 bag/person), 12 ready for live demo
    # Format: (suffix, name, phone, email, hh_size, zip_code, city, need, urgency, notes, status, checked_in_today, proxy_rep)
    pilot_households = [
        ("101", "Maria Garcia (Pilot)", "555-0101", "", 4, "92315", "Big Bear Lake", "Standard Household Bag", "Urgent", "Needs fresh produce and infant formula.", "Ready", False, ""),
        ("102", "Robert & Helen Miller (Pilot)", "555-0102", "", 2, "92315", "Big Bear Lake", "Standard Household Bag", "Standard", "Senior couple, prefers low-sodium items.", "Ready", False, ""),
        ("103", "David Nguyen (Pilot)", "555-0103", "", 5, "92314", "Big Bear City", "Standard Household Bag", "Standard", "Family of 5 with three school-age children.", "Fulfilled", True, ""),
        ("104", "Dorothy Jenkins (Pilot)", "555-0104", "", 1, "92315", "Big Bear Lake", "Home Delivery Bag", "Urgent", "Homebound senior — volunteer delivery.", "Ready", False, ""),
        ("105", "Carlos & Sofia Morales (Pilot)", "555-0105", "", 4, "92314", "Big Bear City", "Standard Household Bag", "Standard", "Bilingual Spanish/English household.", "Fulfilled", True, ""),
        ("106", "Amina Hassan (Pilot)", "555-0106", "", 3, "92386", "Sugarloaf", "Standard Household Bag", "Standard", "Halal-friendly, no pork products.", "Fulfilled", True, ""),
        ("107", "James & Evelyn Brooks (Pilot)", "555-0107", "", 2, "92333", "Fawnskin", "Standard Household Bag", "Standard", "Retired couple, diabetic-friendly items.", "Fulfilled", True, ""),
        ("108", "Tanya & Malik Washington (Pilot)", "555-0108", "", 4, "92315", "Big Bear Lake", "Standard Household Bag", "Standard", "Two elementary kids, loves fresh fruit.", "Fulfilled", True, ""),
        ("109", "Mei-Ling Zhou (Pilot)", "555-0109", "", 2, "92314", "Big Bear City", "Standard Household Bag", "Standard", "Neighbor pickup authorized for sister.", "Fulfilled", True, "Grace Zhou"),
        ("110", "Samuel Okafor (Pilot)", "555-0110", "", 3, "92315", "Big Bear Lake", "Standard Household Bag", "Standard", "Seasonal hospitality worker, family of 3.", "Fulfilled", True, ""),
        ("111", "Patricia Alvarez (Pilot)", "555-0111", "", 1, "92386", "Sugarloaf", "Standard Household Bag", "Standard", "Senior living independently.", "Fulfilled", True, ""),
        ("112", "Daniel & Hannah Kowalski (Pilot)", "555-0112", "", 6, "92314", "Big Bear City", "Standard Household Bag", "Urgent", "Large family of 6 — needs extra pantry staples.", "Ready", False, ""),
        ("113", "Rosa Delgado (Pilot)", "555-0113", "", 3, "92315", "Big Bear Lake", "Standard Household Bag", "Standard", "Single mother with two toddlers; needs diapers.", "Ready", False, ""),
        ("114", "Kenneth & Gloria Foster (Pilot)", "555-0114", "", 2, "92333", "Fawnskin", "Home Delivery Bag", "Standard", "Home delivery requested due to winter roads.", "Ready", False, ""),
        ("115", "Priya & Raj Patel (Pilot)", "555-0115", "", 4, "92315", "Big Bear Lake", "Standard Household Bag", "Standard", "Vegetarian household — extra beans & produce.", "Ready", False, ""),
        ("116", "Arthur Begay (Pilot)", "555-0116", "", 1, "92386", "Sugarloaf", "Standard Household Bag", "Standard", "Veteran, visits every Thursday.", "New", False, ""),
        ("117", "Nadia Petrov (Pilot)", "555-0117", "", 3, "92314", "Big Bear City", "Standard Household Bag", "Standard", "Family of 3, prefers oats and milk.", "Ready", False, ""),
        ("118", "Luis & Carmen Reyes (Pilot)", "555-0118", "", 5, "92314", "Big Bear City", "Standard Household Bag", "Standard", "Multigenerational household of 5.", "Ready", False, ""),
        ("119", "Beverly & Walter Grant (Pilot)", "555-0119", "", 2, "92315", "Big Bear Lake", "Home Delivery Bag", "Standard", "Senior neighbors — porch drop-off preferred.", "Ready", False, ""),
        ("120", "Jordan & Taylor Kim (Pilot)", "555-0120", "", 3, "92386", "Sugarloaf", "Standard Household Bag", "New", "New mountain residents, first pantry visit.", "New", False, ""),
    ]

    req_id_by_name = {}
    for suf, name, phone, email, hh, zcode, city, need, urg, note, status, _ci, _rep in pilot_households:
        ref = f"HL-PILOT-{org_id}-{suf}"
        full_notes = f"County: San Bernardino · ZIP: {zcode} ({city}) | {note}"
        row = one("SELECT id FROM requests WHERE (ref=? OR (name=? AND org_id=?))", (ref, name, org_id))
        if not row:
            run(
                """INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,status,created_at,updated_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ref, name, phone, email, hh, need, urg, full_notes, status, now, now, org_id),
            )
            seeded["requests"] += 1
            row = one("SELECT id FROM requests WHERE ref=? AND org_id=?", (ref, org_id))
        if row:
            req_id_by_name[name] = row["id"]

    # 3. 9 diverse fictional volunteers across every role
    sample_people = [
        ("Elena Ramirez (Pilot Volunteer)", "Intake Volunteer", "elena.pilot@example.org", "555-0191", "Tue/Thu mornings", "Active", "Intake, Bilingual"),
        ("Marcus Chen (Pilot Driver)", "Delivery Driver", "marcus.pilot@example.org", "555-0192", "Wed/Fri afternoons", "Active", "Delivery Driver"),
        ("Carol Henderson (Pilot Volunteer)", "Warehouse Volunteer", "carol.pilot@example.org", "555-0193", "Mon/Wed/Fri", "Active", "Bag Station, Inventory"),
        ("Tom Alvarez (Pilot Treasurer)", "Treasurer", "tom.pilot@example.org", "555-0194", "Thursdays", "Active", "Budget, Receipts"),
        ("Denise Carter (Pilot Volunteer)", "Intake Volunteer", "denise.pilot@example.org", "555-0195", "Thu mornings", "Active", "Intake, Senior Support"),
        ("Mateo Silva (Pilot Volunteer)", "Bag Station Lead", "mateo.pilot@example.org", "555-0196", "Wed/Thu mornings", "Active", "Bag Station, Bilingual"),
        ("Ruthie Osei (Pilot Driver)", "Delivery Driver", "ruthie.pilot@example.org", "555-0197", "Thu afternoons", "Active", "Delivery Driver, Senior Support"),
        ("Greg Lindholm (Pilot Volunteer)", "Warehouse Volunteer", "greg.pilot@example.org", "555-0198", "Tue/Thu", "Active", "Inventory, Receiving"),
        ("Priya Nair (Pilot Volunteer)", "Intake Volunteer", "priya.pilot@example.org", "555-0199", "Thu mid-day", "Active", "Intake, Greeter"),
    ]
    vol_id_by_name = {}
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
        if row:
            vol_id_by_name[name] = row["id"]
            if first_vol_id is None:
                first_vol_id = row["id"]

    # 4. Today's mid-day shifts + real volunteer assignments (Checked in / Completed / Assigned)
    sample_shifts = [
        ("Bag Packing Station", today_str, "08:00", "09:30", "Pantry Warehouse", "Completed", 3, "Bag Station"),
        ("Morning Food Distribution", today_str, "09:00", "12:00", "St. Joseph's Pantry", "Scheduled", 4, "Intake"),
        ("Mid-Day Restock & Receiving", today_str, "11:30", "13:30", "Pantry Warehouse", "Scheduled", 2, "Inventory"),
        ("Afternoon Home Deliveries", today_str, "13:00", "16:00", "Big Bear Valley", "Scheduled", 3, "Delivery Driver"),
    ]
    shift_id_by_title = {}
    for title, sdate, stime, etime, loc, status, cap, req_skills in sample_shifts:
        srow = one("SELECT id FROM shifts WHERE title=? AND shift_date=? AND org_id=?", (title, sdate, org_id))
        if not srow:
            run(
                """INSERT INTO shifts(person_id,title,shift_date,start_time,end_time,location,status,capacity,required_skills,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (first_vol_id, title, sdate, stime, etime, loc, status, cap, req_skills, org_id),
            )
            seeded["shifts"] += 1
            srow = one("SELECT id FROM shifts WHERE title=? AND shift_date=? AND org_id=?", (title, sdate, org_id))
        if srow:
            shift_id_by_title[title] = srow["id"]

    shift_roster_seed = [
        ("Bag Packing Station", "Carol Henderson (Pilot Volunteer)", "Completed", f"{today_str}T08:00:00Z", f"{today_str}T09:30:00Z"),
        ("Bag Packing Station", "Mateo Silva (Pilot Volunteer)", "Completed", f"{today_str}T08:05:00Z", f"{today_str}T09:30:00Z"),
        ("Morning Food Distribution", "Elena Ramirez (Pilot Volunteer)", "Checked in", f"{today_str}T08:55:00Z", None),
        ("Morning Food Distribution", "Denise Carter (Pilot Volunteer)", "Checked in", f"{today_str}T09:00:00Z", None),
        ("Morning Food Distribution", "Priya Nair (Pilot Volunteer)", "Checked in", f"{today_str}T09:05:00Z", None),
        ("Mid-Day Restock & Receiving", "Greg Lindholm (Pilot Volunteer)", "Checked in", f"{today_str}T11:25:00Z", None),
        ("Afternoon Home Deliveries", "Marcus Chen (Pilot Driver)", "Assigned", None, None),
        ("Afternoon Home Deliveries", "Ruthie Osei (Pilot Driver)", "Assigned", None, None),
    ]
    for stitle, vname, astat, cin, cout in shift_roster_seed:
        sid = shift_id_by_title.get(stitle)
        vid = vol_id_by_name.get(vname)
        if sid and vid and not one("SELECT id FROM volunteer_shift_assignments WHERE shift_id=? AND person_id=? AND org_id=?", (sid, vid, org_id)):
            run(
                """INSERT INTO volunteer_shift_assignments(shift_id,person_id,status,check_in_at,check_out_at,notes,created_by,created_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (sid, vid, astat, cin, cout, "Pilot mid-day shift roster", "pilot_seed", now, org_id),
            )

    # 5. 7 Realistic fictional donors + today's incoming donations
    sample_donors = [
        ("Big Bear Community Market (Pilot)", "Business", "giving@bbmarket.example.org", "555-0150", "Weekly produce & dairy", 420.0, today_str, "Fictional pilot donor"),
        ("Mountain Valley Parish (Pilot)", "Organization", "outreach@mvparish.example.org", "555-0151", "Monthly pantry grant", 750.0, today_str, "Fictional pilot partner"),
        ("Stater Bros Big Bear (Pilot)", "Business", "store@staterbros.example.org", "555-0152", "Bakery & dry goods", 290.0, today_str, "Fictional pilot donor"),
        ("Pine Crest Orchards (Pilot)", "Business", "harvest@pinecrest.example.org", "555-0153", "Fresh apples & seasonal produce", 185.0, today_str, "Fictional local farm donor"),
        ("Alpine Bakery Co-op (Pilot)", "Business", "hello@alpinebakery.example.org", "555-0154", "Fresh bread & rolls", 140.0, today_str, "Fictional bakery donor"),
        ("Summit Rotary Club (Pilot)", "Organization", "service@summitrotary.example.org", "555-0155", "Emergency family food fund", 500.0, today_str, "Fictional civic sponsor"),
        ("Bear Valley Lions Foundation (Pilot)", "Organization", "grants@bvlions.example.org", "555-0156", "Holiday box sponsorship", 350.0, today_str, "Fictional community foundation"),
    ]
    donor_id_by_name = {}
    for name, dtype, email, phone, contrib, amt, last_gift, notes in sample_donors:
        drow = one("SELECT id FROM donors WHERE name=? AND org_id=?", (name, org_id))
        if not drow:
            run(
                """INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,notes,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (name, dtype, email, phone, contrib, amt, last_gift, notes, org_id),
            )
            seeded["donors"] += 1
            drow = one("SELECT id FROM donors WHERE name=? AND org_id=?", (name, org_id))
        if drow:
            donor_id_by_name[name] = drow["id"]

    sample_donations = [
        ("Big Bear Community Market (Pilot)", f"PILOT-DON-{org_id}-01", "In-kind", 240.0, "In-kind drop-off", "Fresh milk, spinach, and produce crates"),
        ("Pine Crest Orchards (Pilot)", f"PILOT-DON-{org_id}-02", "In-kind", 185.0, "In-kind drop-off", "18 crates of apples and winter squash"),
        ("Alpine Bakery Co-op (Pilot)", f"PILOT-DON-{org_id}-03", "In-kind", 140.0, "In-kind drop-off", "26 loaves of whole wheat bread"),
        ("Mountain Valley Parish (Pilot)", f"PILOT-DON-{org_id}-04", "Monetary", 750.0, "Check", "Monthly operating food purchase support"),
        ("Summit Rotary Club (Pilot)", f"PILOT-DON-{org_id}-05", "Monetary", 500.0, "Check", "Infant formula & emergency family groceries"),
    ]
    for dname, rref, dtype, amt, pmethod, desc in sample_donations:
        did = donor_id_by_name.get(dname)
        if did and not one("SELECT id FROM donations WHERE receipt_ref=? AND org_id=?", (rref, org_id)):
            run(
                """INSERT INTO donations(donor_id,receipt_ref,donation_type,amount,currency,payment_method,received_at,restricted_purpose,in_kind_description,acknowledgement_status,notes,created_by,created_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (did, rref, dtype, amt, "USD", pmethod, now, "", desc, "Acknowledged", "Fictional mid-day pilot donation", "pilot_seed", now, org_id),
            )

    # Seed ALL St. Joseph's canonical tables so every screen, tile, and badge is populated for a mid-day walkthrough
    try:
        import st_josephs_ops as sj
        sj.ensure_st_josephs_tables()

        # 1. All 20 Households in sj_households + 8 mid-day completed visits (1 bag per person!)
        hh_id_by_name = {}
        first_hh_id = None
        for _suf, pname, cinfo, _em, hsize, zcode, _city, _need, _urg, note, _st, checked_in_today, proxy_rep in pilot_households:
            row = one("SELECT id FROM sj_households WHERE primary_contact=? AND org_id=?", (pname, org_id))
            if not row:
                run(
                    """INSERT INTO sj_households(org_id,primary_contact,county,zip_code,contact_info,household_size,intake_date,eligibility_status,notes,created_by,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, pname, "San Bernardino", zcode, cinfo, hsize, today_str, "approved", note, "pilot_seed", now, now),
                )
                seeded["st_josephs"] += 1
                row = one("SELECT id FROM sj_households WHERE primary_contact=? AND org_id=?", (pname, org_id))
            if row:
                hh_id_by_name[pname] = row["id"]
                if first_hh_id is None:
                    first_hh_id = row["id"]
                if checked_in_today:
                    existing_visit = one(
                        "SELECT id FROM sj_visits WHERE org_id=? AND household_id=? AND visit_date=? AND recorded_by='pilot_seed'",
                        (org_id, row["id"], today_str),
                    )
                    if not existing_visit:
                        smethod = "neighbor_pickup" if proxy_rep else "in_person"
                        run(
                            """INSERT INTO sj_visits(org_id,household_id,request_id,visit_date,individuals_served,package_type,package_quantity,service_method,representative_name,status,recorded_by,created_at)
                               VALUES(?,?,?,?,?,?,?,?,?,'completed',?,?)""",
                            (org_id, row["id"], req_id_by_name.get(pname), today_str, hsize, "Standard Household Bag", hsize, smethod, proxy_rep, "pilot_seed", now),
                        )
                        seeded["st_josephs"] += 1

        # 2. Inventory Lots (realistic shelves + expiring soon + 1 expired sample for Food Safety demo)
        sj_lots_seed = [
            ("donated", "Big Bear Community Market (Pilot)", "Fresh Milk Gallons", "Dairy", 18, 12, "gallons", "Cold Storage", "", soon_2d, "accepted"),
            ("donated", "Alpine Bakery Co-op (Pilot)", "Whole Wheat Bread Loaves", "Bakery", 26, 20, "loaves", "Bakery Rack", soon_4d, soon_4d, "accepted"),
            ("donated", "Big Bear Community Market (Pilot)", "Bagged Baby Spinach", "Produce", 16, 10, "bags", "Cold Storage", "", soon_2d, "accepted"),
            ("donated", "Pine Crest Orchards (Pilot)", "Honeycrisp Apples (5 lb bags)", "Produce", 30, 24, "bags", "Cold Storage", "", soon_10d, "accepted"),
            ("purchased", "Local Wholesale Grocer (Pilot)", "Fresh Eggs (Dozen)", "Dairy", 28, 22, "cartons", "Cold Storage", "", soon_10d, "accepted"),
            ("donated", "Stater Bros Big Bear (Pilot)", "Canned Black & Pinto Beans", "Pantry", 120, 96, "cans", "Pantry Shelf B", soon_45d, "", "accepted"),
            ("donated", "Stater Bros Big Bear (Pilot)", "Peanut Butter Jars (16 oz)", "Pantry", 44, 38, "jars", "Pantry Shelf C", soon_45d, "", "accepted"),
            ("purchased", "Feeding America Inland Empire (Pilot)", "Long-Grain Rice (2 lb)", "Pantry", 70, 62, "bags", "Pantry Shelf A", soon_45d, "", "accepted"),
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
            ("Diapers (Size 3-4)", 18, "high"),
            ("Peanut Butter Jars", 45, "high"),
            ("Canned Tuna & Chicken", 60, "medium"),
            ("Rolled Oats & Cereal", 40, "medium"),
            ("Low-Sodium Soup Cans", 50, "medium"),
        ]
        for iname, tqty, prio in sj_needs_seed:
            if not one("SELECT id FROM sj_pantry_needs WHERE item_name=? AND org_id=?", (iname, org_id)):
                run(
                    """INSERT INTO sj_pantry_needs(org_id,item_name,target_quantity,priority,updated_by,updated_at)
                       VALUES(?,?,?,?,?,?)""",
                    (org_id, iname, tqty, prio, "pilot_seed", now),
                )
                seeded["st_josephs"] += 1

        # 4. Prepared General Bags Batch (80 built this morning, 24 distributed mid-day, 56 remaining!)
        if not one("SELECT id FROM sj_package_batches WHERE prepared_by='pilot_seed' AND org_id=?", (org_id,)):
            run(
                """INSERT INTO sj_package_batches(org_id,package_type,prepared_qty,distributed_qty,remaining_qty,prepared_date,prepared_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (org_id, "Standard Household Bag", 80, 24, 56, today_str, "pilot_seed", now),
            )
            seeded["st_josephs"] += 1

        # 5. Holiday Campaigns (Easter, Thanksgiving, Christmas)
        sj_holidays_seed = [
            ("easter", "Easter Family Food Boxes (Pilot)", "2027-03-28", "Easter Family Box", 85, 52, 0, "planned"),
            ("thanksgiving", "Thanksgiving Turkey & Fixings (Pilot)", "2027-11-22", "Thanksgiving Box", 130, 0, 0, "planned"),
            ("christmas", "Christmas Holiday Packages (Pilot)", "2027-12-20", "Christmas Food Box", 160, 0, 0, "planned"),
        ]
        for ttype, hname, edate, ptype, planned, prep, dist, hstat in sj_holidays_seed:
            if not one("SELECT id FROM sj_holiday_events WHERE name=? AND org_id=?", (hname, org_id)):
                run(
                    """INSERT INTO sj_holiday_events(org_id,template_type,name,event_date,package_type,planned_packages,prepared_packages,distributed_packages,status,created_by,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, ttype, hname, edate, ptype, planned, prep, dist, hstat, "pilot_seed", now),
                )
                seeded["st_josephs"] += 1

        # 6. Volunteer Home Deliveries (mid-day mix: 2 delivered, 2 out for delivery, 1 assigned, 1 waiting)
        sj_del_seed = [
            (hh_id_by_name.get("Dorothy Jenkins (Pilot)") or first_hh_id or 1, "412 Pine Knot Ave, Big Bear Lake, CA 92315", "Leave on front porch, ring bell twice", "marcus.pilot@example.org", "Standard Household Bag", 1, "delivered"),
            (hh_id_by_name.get("Patricia Alvarez (Pilot)") or first_hh_id or 1, "114 Maple Ln, Sugarloaf, CA 92386", "Blue mailbox at driveway", "ruthie.pilot@example.org", "Standard Household Bag", 1, "delivered"),
            (hh_id_by_name.get("Robert & Helen Miller (Pilot)") or first_hh_id or 1, "885 Summit Blvd, Big Bear Lake, CA 92315", "Call 555-0102 upon arrival", "marcus.pilot@example.org", "Standard Household Bag", 2, "out_for_delivery"),
            (hh_id_by_name.get("Kenneth & Gloria Foster (Pilot)") or first_hh_id or 1, "304 North Shore Dr, Fawnskin, CA 92333", "Side ramp entrance, please knock softly", "ruthie.pilot@example.org", "Standard Household Bag", 2, "out_for_delivery"),
            (hh_id_by_name.get("Beverly & Walter Grant (Pilot)") or first_hh_id or 1, "628 Thrush Dr, Big Bear Lake, CA 92315", "Porch drop-off after 1:30 PM", "marcus.pilot@example.org", "Standard Household Bag", 2, "assigned"),
            (hh_id_by_name.get("Maria Garcia (Pilot)") or first_hh_id or 1, "219 Moonridge Rd, Big Bear Lake, CA 92315", "Family of 4 — needs extra produce box", "", "Standard Household Bag", 4, "waiting_for_assignment"),
        ]
        for hhid, addr, instr, vol, ptype, pqty, dstat in sj_del_seed:
            if not one("SELECT id FROM sj_deliveries WHERE delivery_address=? AND org_id=?", (addr, org_id)):
                run(
                    """INSERT INTO sj_deliveries(org_id,household_id,delivery_address,delivery_instructions,assigned_volunteer,package_type,package_quantity,status,created_by,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, hhid, addr, instr, vol, ptype, pqty, dstat, "pilot_seed", now, now),
                )
                seeded["st_josephs"] += 1

        # 7. Expenses, Receipts & Monthly Budget ($2,500 budget, 3 confirmed + 2 pending receipt confirmation)
        sj_exp_seed = [
            (today_str, "Stater Bros Big Bear (Pilot)", 168.40, "Food Purchase", "Fresh milk, eggs, and baby formula restock", "General Pantry Fund", "", "pending_receipt"),
            (today_str, "Big Bear Hardware (Pilot)", 42.75, "Supplies", "Heavy-duty grocery bags, thermal gloves, and labels", "General Pantry Fund", "", "pending_receipt"),
            (today_str, "Feeding America Inland Empire (Pilot)", 345.00, "Food Purchase", "Weekly bulk canned goods & rice pallet", "Parish Grant", "REC-2026-1104", "confirmed"),
            (today_str, "Pine Crest Orchards (Pilot)", 128.50, "Food Purchase", "Local mountain apples & root vegetables", "General Pantry Fund", "REC-2026-1105", "confirmed"),
            (today_str, "Mountain Valley Fuel Co-op (Pilot)", 54.20, "Delivery Fuel", "Volunteer home delivery van fuel reimbursement", "Delivery Fund", "REC-2026-1106", "confirmed"),
        ]
        for pdate, vend, amt, cat, purp, fund, rref, rstat in sj_exp_seed:
            if not one("SELECT id FROM sj_expenses WHERE vendor=? AND amount=? AND org_id=?", (vend, amt, org_id)):
                run(
                    """INSERT INTO sj_expenses(org_id,purchase_date,vendor,amount,category,purpose,funding_source,receipt_ref,review_status,recorded_by,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, pdate, vend, amt, cat, purp, fund, rref, rstat, "pilot_seed", now),
                )
                seeded["st_josephs"] += 1

        try:
            with m.connect() as bc:
                sj._ensure_budget_table(bc)
                if not bc.execute("SELECT org_id FROM sj_budgets WHERE org_id=?", (org_id,)).fetchone():
                    bc.execute(
                        "INSERT INTO sj_budgets(org_id,monthly_budget,updated_by,updated_at) VALUES(?,?,?,?)",
                        (org_id, 2500.0, "pilot_seed", now),
                    )
        except Exception:
            pass

        # 8. Organization Contacts Directory (8 diverse community partners)
        sj_contacts_seed = [
            ("Big Bear Community Market (Pilot)", "Jordan Lee", "Store Manager", "giving@bbmarket.example.org", "555-0150", "Big Bear Lake, CA 92315", "donor"),
            ("Feeding America Inland Empire (Pilot)", "Patricia Gomez", "Agency Relations", "partners@feedingie.example.org", "555-0160", "Riverside, CA", "partner"),
            ("St. Joseph's Parish Office (Pilot)", "Father Michael", "Pastor", "office@stjosephsbb.example.org", "555-0170", "Big Bear Lake, CA 92315", "church"),
            ("Stater Bros Big Bear (Pilot)", "Samira Patel", "Grocery Lead", "store@staterbros.example.org", "555-0152", "Big Bear Blvd, CA 92315", "supplier"),
            ("Big Bear Senior Center (Pilot)", "Linda Brooks", "Coordinator", "seniors@bbseniors.example.org", "555-0180", "Big Bear Lake, CA 92315", "agency"),
            ("Pine Crest Orchards (Pilot)", "Hector Salazar", "Farm Manager", "harvest@pinecrest.example.org", "555-0153", "Big Bear City, CA 92314", "donor"),
            ("Alpine Bakery Co-op (Pilot)", "Claire Beaumont", "Head Baker", "hello@alpinebakery.example.org", "555-0154", "Big Bear Lake, CA 92315", "donor"),
            ("Bear Valley Family Resource Center (Pilot)", "Dr. Kevin Park", "Case Manager", "referrals@bvfrc.example.org", "555-0184", "Big Bear City, CA 92314", "agency"),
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
            "Peanut Butter Jars",
            "Rolled Oats & Cereal",
            "Long-Grain Rice (2 lb)",
            "Canned Tuna & Chicken",
            "Whole Wheat Bread Loaves",
            "Fresh Eggs (Dozen)",
            "Infant Formula",
            "Diapers (Size 3-4)",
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
        pilot_shifts = (
            "Morning Food Distribution",
            "Afternoon Home Deliveries",
            "Bag Packing Station",
            "Mid-Day Restock & Receiving",
        )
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
        ("DELETE FROM sj_visits WHERE org_id=? AND recorded_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_households WHERE org_id=? AND (created_by='pilot_seed' OR primary_contact LIKE 'Fictional Household%' OR primary_contact LIKE '%(Pilot)%')", (org_id,)),
        ("DELETE FROM sj_inventory_lots WHERE org_id=? AND recorded_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_pantry_needs WHERE org_id=? AND updated_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_package_batches WHERE org_id=? AND prepared_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_holiday_events WHERE org_id=? AND created_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_deliveries WHERE org_id=? AND created_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_expenses WHERE org_id=? AND recorded_by='pilot_seed'", (org_id,)),
        ("DELETE FROM sj_budgets WHERE org_id=? AND updated_by='pilot_seed'", (org_id,)),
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
