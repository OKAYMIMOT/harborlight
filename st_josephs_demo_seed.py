"""Idempotent, 100% fictional, zero-duplicate St. Joseph's Food Pantry (Big Bear)
walkthrough demo replica seeder.

Used automatically by `/api/auth/demo-login` and by `scripts/seed_200_household_demo.py`
so that every live website demo preview and local simulation shares the exact same
realistic, polished, duplicate-free St. Joseph's Food Pantry dataset.
"""
from __future__ import annotations

import base64
import struct
import zlib
from datetime import date, timedelta
from typing import Any

# 64 dignified fictional first & last names (zero overlap with volunteer roster)
FIRST_NAMES: tuple[str, ...] = (
    "Arthur", "Amina", "Beatriz", "Bernard", "Caleb", "Carmen", "Clarence", "Doris",
    "Dolores", "Edwin", "Evelyn", "Farah", "Fatima", "Felix", "Frank", "George",
    "Harold", "Hector", "Ingrid", "Jorge", "Joseph", "Jolene", "Keiko", "Layla",
    "Leonard", "Lillian", "Lucia", "Marisol", "Mateo", "Mei", "Nadia", "Naomi",
    "Norman", "Omar", "Oscar", "Priya", "Raymond", "Renee", "Rosa", "Samuel",
    "Sonia", "Stanley", "Teresa", "Victor", "Walter", "Yuki", "Zainab", "Amara",
    "Howard", "Albert", "Aisha", "Carlos", "Clara", "Desmond", "Esther", "Gabriel",
    "Irene", "Julian", "Kendra", "Louis", "Martha", "Nathan", "Ophelia", "Ruben",
)

LAST_NAMES: tuple[str, ...] = (
    "Alvarez", "Bauer", "Bennett", "Berg", "Boyd", "Bryant", "Carter", "Castillo",
    "Chavez", "Cohen", "Cooper", "Crawford", "Cruz", "Dawson", "Delgado", "Diallo",
    "Diaz", "Farooq", "Fletcher", "Flores", "Fuentes", "Garza", "Gomez", "Graham",
    "Hassan", "Hayes", "Holloway", "Ibrahim", "Jenkins", "Keller", "Kim", "Kowalski",
    "Malik", "Mansour", "Mendoza", "Miller", "Navarro", "Nguyen", "Novak", "Ortiz",
    "Patel", "Peterson", "Ramos", "Reed", "Reyes", "Rivera", "Rossi", "Salazar",
    "Serrano", "Silva", "Sullivan", "Tanaka", "Vargas", "Vega", "Walsh", "Acosta",
    "Benson", "Chambers", "Dominguez", "Espinoza", "Fleming", "Guerrero", "Hoffman", "Ibarra",
)

BIG_BEAR_ZIPS: tuple[str, ...] = ("92315", "92314", "92386", "92333")
HOUSEHOLD_SIZES: tuple[int, ...] = (3, 2, 4, 4, 3, 5, 2, 1, 4, 3, 2, 6, 3, 4, 2, 5)

# 12 realistic fictional volunteers & staff (zero overlap with household names)
VOLUNTEER_ROSTER: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("Elena Vance", "Pantry Director", "elena.vance@stjosephs-demo.invalid", "555-0101", "Mon-Fri 8:00-16:00", "Operations, Grants, Bilingual"),
    ("Marcus Chen", "Intake Coordinator", "marcus.chen@stjosephs-demo.invalid", "555-0102", "Tue-Sat 8:30-15:30", "Neighbor Check-In, Mandarin"),
    ("Sofia Ramirez", "Bilingual Outreach Lead", "sofia.ramirez@stjosephs-demo.invalid", "555-0103", "Mon-Thu 9:00-16:00", "Spanish, Family Intake"),
    ("David Okafor", "Warehouse & Cold-Chain Lead", "david.okafor@stjosephs-demo.invalid", "555-0104", "Mon-Fri 7:30-14:30", "Inventory, Food Safety, Receiving"),
    ("Hannah Brooks", "Home Delivery Driver", "hannah.brooks@stjosephs-demo.invalid", "555-0105", "Wed & Sat mornings", "Mountain Delivery, Grocery Rescue"),
    ("Robert Callahan", "Bag Packing Captain", "robert.callahan@stjosephs-demo.invalid", "555-0106", "Tue & Thu 8:00-12:00", "Bag Station, Team Lead"),
    ("Patricia Morales", "Morning Welcome Desk", "patricia.morales@stjosephs-demo.invalid", "555-0107", "Wed & Fri 8:30-12:30", "Senior Hospitality, Check-In"),
    ("Kenneth Sato", "Grocery Rescue Driver", "kenneth.sato@stjosephs-demo.invalid", "555-0108", "Mon, Wed, Fri 7:00-11:00", "Box Truck, Cold-Chain"),
    ("Miriam Goldstein", "Food Safety & Lots Lead", "miriam.goldstein@stjosephs-demo.invalid", "555-0109", "Tue & Fri 9:00-13:00", "Expiration Rotation, FEFO"),
    ("Thomas Whitaker", "Distribution Floor Lead", "thomas.whitaker@stjosephs-demo.invalid", "555-0110", "Wed & Sat 9:00-13:30", "Loading, Proxy Pickups"),
    ("Grace Mensah", "Senior Delivery Volunteer", "grace.mensah@stjosephs-demo.invalid", "555-0111", "Thu & Sat 9:30-13:00", "Homebound Stops, Big Bear City"),
    ("Daniel Herrera", "Pantry Restock Volunteer", "daniel.herrera@stjosephs-demo.invalid", "555-0112", "Mon & Thu 12:30-16:00", "Pallet Receiving, Bag Prep"),
)


def _receipt_png() -> str:
    """Return a tiny valid base64 PNG receipt placeholder (offline-safe)."""
    w, h = 120, 60
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw.extend((40, 45, 50) if (10 <= x <= 110 and y in (12, 24, 36, 48)) else (248, 246, 238))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def build_200_fictional_households() -> list[dict[str, Any]]:
    """Deterministically generate 200 unique fictional Big Bear Valley households."""
    volunteer_names = {v[0].lower() for v in VOLUNTEER_ROSTER}
    rows: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    n_first = len(FIRST_NAMES)
    n_last = len(LAST_NAMES)
    # Stride pairs (idx % 64, (idx + (idx // 64) * 11) % 64) guarantee 200 distinct full names
    for idx in range(200):
        fn = FIRST_NAMES[idx % n_first]
        cycle = idx // n_first
        ln = LAST_NAMES[(idx + cycle * 11) % n_last]
        full_name = f"{fn} {ln}"
        # Safety fallback if any collision ever occurred
        bump = 1
        while full_name.lower() in seen_names or full_name.lower() in volunteer_names:
            ln = LAST_NAMES[(idx + cycle * 11 + bump) % n_last]
            full_name = f"{fn} {ln}"
            bump += 1
        seen_names.add(full_name.lower())

        sz = HOUSEHOLD_SIZES[idx % len(HOUSEHOLD_SIZES)]
        zc = BIG_BEAR_ZIPS[idx % len(BIG_BEAR_ZIPS)]
        if idx < 24:
            status = "Fulfilled"
            urgency = "Standard"
            assigned = "Marcus Chen" if idx % 2 == 0 else "Patricia Morales"
        elif idx < 32:
            status = "In review"
            urgency = "Urgent"
            assigned = "Sofia Ramirez"
        else:
            status = "New"
            urgency = "Urgent" if idx % 22 == 0 else "Standard"
            assigned = "Unassigned"

        rows.append(
            {
                "ref": f"SJ-DEMO-{idx + 1:03d}",
                "name": full_name,
                "phone": f"555-{4001 + idx:04d}",
                "email": f"neighbor{idx + 1:03d}@fictional.demo",
                "household": sz,
                "need": "General Household Bag",
                "urgency": urgency,
                "status": status,
                "assigned_to": assigned,
                "zip_code": zc,
                "notes": f"ZIP {zc} · Big Bear Valley · General Household Bag",
            }
        )
    return rows


def seed_st_josephs_demo_replica(org_id: int, actor_email: str = "demo@harborlight.local") -> dict[str, Any]:
    """Idempotently seed the complete St. Joseph's Food Pantry walkthrough replica
    for `org_id` with zero duplicates across all tables.
    """
    import main as m
    from st_josephs_ops import ensure_st_josephs_tables, _ensure_budget_table, _pantry_local_date

    if not m.DATABASE_URL:
        try:
            ensure_st_josephs_tables()
        except Exception:
            pass
    now = m.stamp()
    today_d = date.fromisoformat(_pantry_local_date())
    today = today_d.isoformat()
    tomorrow = (today_d + timedelta(days=1)).isoformat()
    exp_good = (today_d + timedelta(days=180)).isoformat()
    exp_mid = (today_d + timedelta(days=120)).isoformat()
    exp_urgent = (today_d + timedelta(days=2)).isoformat()
    exp_past = (today_d - timedelta(days=4)).isoformat()

    org_token = m._current_org_id.set(org_id)
    try:
        # 0. Ensure St. Joseph's Demo Pantry branding if org still has generic default name
        try:
            org_row = m.one("SELECT name FROM organizations WHERE id=?", (org_id,))
            if org_row and str(org_row["name"] or "").strip() in ("", "Harborlight Workspace", "Harborlight Demo"):
                m.run(
                    "UPDATE organizations SET name=? WHERE id=?",
                    ("St. Joseph's Food Pantry (Demo)", org_id),
                )
            with m.connect() as c:
                b_row = c.execute("SELECT org_id FROM org_branding WHERE org_id=?", (org_id,)).fetchone()
                if not b_row:
                    c.execute(
                        """INSERT INTO org_branding(org_id, city_region, tagline, primary_color, accent_color, updated_at)
                           VALUES(?,?,?,?,?,?)""",
                        (org_id, "Big Bear Valley, CA", "Fictional walkthrough replica · St. Joseph's Food Pantry", "#164236", "#164236", now),
                    )
        except Exception:
            pass

        # 1. Volunteers & Staff (12 unique fictional team members)
        existing_people = {
            str(r["name"]).strip().lower(): int(r["id"])
            for r in m.query("SELECT id, name FROM people WHERE org_id=?", (org_id,))
        }
        for nm, role, em, ph, avail, skills in VOLUNTEER_ROSTER:
            if nm.lower() not in existing_people:
                m.run(
                    """INSERT INTO people(name, role, email, phone, availability, skills, status, org_id)
                       VALUES(?,?,?,?,?,?,'Active',?)""",
                    (nm, role, em, ph, avail, skills, org_id),
                )
                row = m.one("SELECT id FROM people WHERE org_id=? AND lower(name)=lower(?)", (org_id, nm))
                if row:
                    existing_people[nm.lower()] = int(row["id"])

        # 2. Shifts & Assignments (5 realistic shifts)
        shift_specs = [
            ("Morning Neighbor Check-In & Intake", today, "08:30", "12:00", "St. Joseph's Main Hall", 5, "Friendly greeting, bilingual helpful", ["Marcus Chen", "Patricia Morales", "Sofia Ramirez"]),
            ("Weekly General Bag Packing Station", today, "08:00", "11:30", "Bag Packing Area", 4, "Standing & bag assembly", ["Robert Callahan", "Daniel Herrera"]),
            ("Cold-Chain Receiving & Produce Sort", today, "12:30", "15:30", "Receiving Bay", 3, "Food safety & lifting 25 lb", ["David Okafor", "Miriam Goldstein", "Kenneth Sato"]),
            ("Mountain Home Delivery Route", today, "10:00", "13:00", "Moonridge / Sugarloaf / Fawnskin", 3, "Valid driver's license", ["Hannah Brooks", "Grace Mensah"]),
            ("Tomorrow Morning Distribution Prep", tomorrow, "08:30", "12:00", "St. Joseph's Main Hall", 6, "General pantry support", ["Elena Vance", "Thomas Whitaker"]),
        ]
        for title, sdate, st_t, en_t, loc, cap, req_sk, assignees in shift_specs:
            s_row = m.one("SELECT id FROM shifts WHERE org_id=? AND title=?", (org_id, title))
            if not s_row:
                m.run(
                    """INSERT INTO shifts(title, shift_date, start_time, end_time, location, capacity, required_skills, status, org_id)
                       VALUES(?,?,?,?,?,?,?,'Scheduled',?)""",
                    (title, sdate, st_t, en_t, loc, cap, req_sk, org_id),
                )
                s_row = m.one("SELECT id FROM shifts WHERE org_id=? AND title=?", (org_id, title))
            if s_row:
                sid = int(s_row["id"])
                for vol_name in assignees:
                    pid = existing_people.get(vol_name.lower())
                    if pid and not m.one(
                        "SELECT id FROM volunteer_shift_assignments WHERE shift_id=? AND person_id=? AND org_id=?",
                        (sid, pid, org_id),
                    ):
                        m.run(
                            """INSERT INTO volunteer_shift_assignments(shift_id, person_id, status, notes, created_by, created_at, org_id)
                               VALUES(?,?,'Confirmed','Scheduled for pantry day',?,?,?)""",
                            (sid, pid, actor_email, now, org_id),
                        )

        # 3. Core Inventory (pinned General Household Bags + realistic staples, zero duplicates)
        existing_inv = {
            str(r["name"]).strip().lower()
            for r in m.query("SELECT name FROM inventory WHERE org_id=?", (org_id,))
        }
        inv_specs = [
            ("Standard Household Bag", "Prepared Bags", 450, "bags", 40, "Pantry"),
            ("Canned Black Beans", "Canned Goods", 400, "cans", 80, "Dry Pantry"),
            ("Long-Grain White Rice", "Grains", 300, "bags", 60, "Dry Pantry"),
            ("Peanut Butter Jars", "Protein", 180, "jars", 45, "Dry Pantry"),
            ("Canned Chicken & Tuna", "Protein", 240, "cans", 60, "Dry Pantry"),
            ("Pasta & Marinara Sauce", "Dry Goods", 210, "sets", 50, "Dry Pantry"),
            ("Oatmeal & Cereal Boxes", "Breakfast", 145, "boxes", 40, "Dry Pantry"),
            ("Fresh Produce Pack", "Produce", 80, "bags", 25, "Walk-In Cooler"),
            ("Shelf-Stable Milk Cartons", "Dairy", 18, "cartons", 30, "Dry Pantry"),
        ]
        for nm, cat, qty, unit, reord, loc in inv_specs:
            if nm.lower() not in existing_inv:
                m.run(
                    """INSERT INTO inventory(name, category, quantity, unit, reorder_at, location, updated_at, org_id)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (nm, cat, qty, unit, reord, loc, now, org_id),
                )
                existing_inv.add(nm.lower())

        # 4. Core Donors table (matching key financial & grocery donors, zero duplicates)
        try:
            existing_donors = {
                str(r["name"]).strip().lower()
                for r in m.query("SELECT name FROM donors WHERE org_id=?", (org_id,))
            }
            donor_specs = [
                ("Oakridge Community Church", "Church", "outreach@oakridge-demo.invalid", "555-0201", "Weekly canned food drives & holiday boxes", 6500.0, today),
                ("Mountain Valley Grocers", "Business", "rescue@mountainvalley-demo.invalid", "555-0202", "Weekly surplus fresh produce & bakery rescue", 9200.0, today),
                ("Big Bear Rotary Club", "Civic", "service@bbrotary-demo.invalid", "555-0203", "Quarterly protein & winter pantry grant", 4800.0, today),
                ("Summit Valley Community Fund", "Foundation", "grants@summitfund-demo.invalid", "555-0209", "Annual mountain food security operating grant", 18000.0, today),
            ]
            for nm, dtype, em, ph, contrib, amt, lg in donor_specs:
                if nm.lower() not in existing_donors:
                    m.run(
                        """INSERT INTO donors(name, donor_type, email, phone, contribution, amount, last_gift, org_id)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (nm, dtype, em, ph, contrib, amt, lg, org_id),
                    )
            # Populate matching donation history records for each donor (tied to actual inventory items, zero duplicates)
            donor_id_map = {
                str(r["name"]).strip().lower(): int(r["id"])
                for r in m.query("SELECT id, name FROM donors WHERE org_id=?", (org_id,))
            }
            existing_don_refs = {
                str(r["receipt_ref"]).strip().lower()
                for r in m.query("SELECT receipt_ref FROM donations WHERE org_id=?", (org_id,))
            }
            donation_history_specs = [
                ("Oakridge Community Church", f"DON-SJ-{org_id}-001", "In-kind", 0.0, "In-kind drop-off", "400 cans · Canned Black Beans", "Added to pantry inventory"),
                ("Oakridge Community Church", f"DON-SJ-{org_id}-002", "In-kind", 0.0, "In-kind drop-off", "210 sets · Pasta & Marinara Sauce", "Added to pantry inventory"),
                ("Mountain Valley Grocers", f"DON-SJ-{org_id}-003", "In-kind", 0.0, "Grocery rescue", "80 bags · Fresh Produce Pack", "Added to walk-in cooler inventory"),
                ("Mountain Valley Grocers", f"DON-SJ-{org_id}-004", "In-kind", 0.0, "Grocery rescue", "145 boxes · Oatmeal & Cereal Boxes", "Added to dry pantry inventory"),
                ("Big Bear Rotary Club", f"DON-SJ-{org_id}-005", "In-kind", 0.0, "Civic food drive", "180 jars · Peanut Butter Jars", "Added to dry pantry inventory"),
                ("Summit Valley Community Fund", f"DON-SJ-{org_id}-006", "Monetary", 18000.0, "Grant ACH", "Annual mountain food security operating grant", "Supports weekly General Household Bags"),
            ]
            for d_name, rec_ref, d_type, amt, method, desc, notes in donation_history_specs:
                did = donor_id_map.get(d_name.lower())
                if did and rec_ref.lower() not in existing_don_refs:
                    m.run(
                        """INSERT INTO donations
                           (donor_id, receipt_ref, donation_type, amount, currency, payment_method, received_at,
                            restricted_purpose, in_kind_description, acknowledgement_status, notes, created_by, created_at, org_id)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (did, rec_ref, d_type, amt, "USD", method, today, "Food Pantry Operations", desc, "Acknowledged", notes, actor_email, now, org_id),
                    )
                    existing_don_refs.add(rec_ref.lower())
        except Exception:
            pass

        # 5. 200 Unique Fictional Households (General Household Bag ONLY, zero duplicates)
        added_households = 0
        try:
            existing_reqs = m.query("SELECT ref, name FROM requests WHERE org_id=?", (org_id,))
            existing_refs = {str(r["ref"] or "").strip().lower() for r in existing_reqs}
            existing_names = {str(r["name"] or "").strip().lower() for r in existing_reqs}
            households = build_200_fictional_households()
            with m.connect() as c:
                for hh in households:
                    if hh["ref"].lower() in existing_refs or hh["name"].lower() in existing_names:
                        continue
                    c.execute(
                        """INSERT INTO requests(ref, name, phone, email, household, need, urgency, notes, status, assigned_to, created_at, updated_at, org_id)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            hh["ref"], hh["name"], hh["phone"], hh["email"], hh["household"],
                            hh["need"], hh["urgency"], hh["notes"], hh["status"], hh["assigned_to"],
                            now, now, org_id,
                        ),
                    )
                    existing_refs.add(hh["ref"].lower())
                    existing_names.add(hh["name"].lower())
                    added_households += 1
                # Mirror all 200 fictional households into sj_households for 100% parity with
                # /api/st-josephs/households/search and Voice-First Check-In in the live demo!
                existing_sj_hh = {
                    str(r["primary_contact"] or "").strip().lower()
                    for r in c.execute("SELECT primary_contact FROM sj_households WHERE org_id=?", (org_id,)).fetchall()
                }
                for hh in households:
                    if hh["name"].lower() not in existing_sj_hh:
                        c.execute(
                            """INSERT INTO sj_households
                               (org_id, primary_contact, county, zip_code, contact_info, household_size, intake_date, notes, created_by, created_at, updated_at)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                            (org_id, hh["name"], "San Bernardino", hh["zip_code"], hh["phone"], hh["household"], today, hh["notes"], actor_email, now, now),
                        )
                        existing_sj_hh.add(hh["name"].lower())
        except Exception:
            pass

        # 6. St. Joseph's Expiration & Food-Safety Lots (idempotent via idempotency_key)
        lot_specs = [
            ("demo-lot-beans", "donated", "Oakridge Community Church", "Canned Black Beans", "canned", 400, "cans", "LOT-BB-2026A", "Dry Pantry", exp_good, "accepted"),
            ("demo-lot-rice", "purchased", "Costco Wholesale", "Long-Grain White Rice", "grains", 300, "bags", "LOT-RC-2026B", "Dry Pantry", exp_good, "accepted"),
            ("demo-lot-pb", "donated", "Big Bear Rotary Club", "Peanut Butter Jars", "protein", 180, "jars", "LOT-PB-2026C", "Dry Pantry", exp_mid, "accepted"),
            ("demo-lot-tuna", "purchased", "Smart & Final", "Canned Chicken & Tuna", "protein", 240, "cans", "LOT-CT-2026D", "Dry Pantry", exp_good, "accepted"),
            ("demo-lot-pasta", "donated", "St. Joseph's Parishioners", "Pasta & Marinara Sauce", "dry_goods", 210, "sets", "LOT-PM-2026E", "Dry Pantry", exp_mid, "accepted"),
            ("demo-lot-produce", "donated", "Mountain Valley Grocers", "Fresh Produce Pack", "produce", 80, "bags", "LOT-FP-USE1", "Walk-In Cooler", exp_urgent, "accepted"),
            ("demo-lot-milk-low", "purchased", "Stater Bros. Market", "Shelf-Stable Milk Cartons", "dairy", 18, "cartons", "LOT-MK-LOW1", "Dry Pantry", exp_mid, "accepted"),
            ("demo-lot-milk-exp", "donated", "Mountain Valley Grocers", "Expired Milk Cartons (Blocked)", "dairy", 10, "cartons", "LOT-MK-EXP0", "Quarantine Hold", exp_past, "accepted"),
            ("demo-lot-soup-quar", "donated", "Oakridge Community Church", "Damaged Soup Cans (Quarantined)", "canned", 12, "cans", "LOT-SP-QRN0", "Quarantine Hold", exp_good, "quarantined"),
        ]
        try:
            with m.connect() as c:
                existing_lot_keys = {
                    str(r["idempotency_key"] or "")
                    for r in c.execute("SELECT idempotency_key FROM sj_inventory_lots WHERE org_id=?", (org_id,)).fetchall()
                }
                for ikey, src, vendor, nm, cat, qty, unit, lot_no, loc, use_by, insp in lot_specs:
                    if ikey not in existing_lot_keys:
                        c.execute(
                            """INSERT INTO sj_inventory_lots
                               (org_id, source_type, donor_or_vendor, item_name, category, quantity, available_quantity,
                                unit, lot_number, storage_location, best_by_date, sell_by_date, use_by_date,
                                received_date, inspection_status, idempotency_key, recorded_by, created_at)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (org_id, src, vendor, nm, cat, qty, qty, unit, lot_no, loc, use_by, "", use_by, today, insp, ikey, actor_email, now),
                        )
        except Exception:
            pass

        # 7. Bag Station Today's Batch (idempotent per day)
        try:
            with m.connect() as c:
                has_batch = c.execute(
                    "SELECT id FROM sj_package_batches WHERE org_id=? AND prepared_date=?",
                    (org_id, today),
                ).fetchone()
                if not has_batch:
                    c.execute(
                        """INSERT INTO sj_package_batches
                           (org_id, package_type, prepared_qty, distributed_qty, remaining_qty, prepared_date, prepared_by, created_at)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (org_id, "Standard Household Bag", 60, 24, 36, today, "Robert Callahan", now),
                    )
        except Exception:
            pass

        # 8. Monthly Operating Budget ($2,500)
        try:
            with m.connect() as c:
                if not m.DATABASE_URL:
                    _ensure_budget_table(c)
                b_row = c.execute("SELECT monthly_budget FROM sj_budgets WHERE org_id=?", (org_id,)).fetchone()
                if not b_row or float(b_row["monthly_budget"] or 0) == 0.0:
                    c.execute(
                        """INSERT INTO sj_budgets(org_id, monthly_budget, updated_by, updated_at)
                           VALUES(?,?,?,?)
                           ON CONFLICT(org_id) DO UPDATE SET monthly_budget=excluded.monthly_budget, updated_by=excluded.updated_by, updated_at=excluded.updated_at""",
                        (org_id, 2500.0, actor_email, now),
                    )
        except Exception:
            pass

        # 9. 4 Realistic Expenses ($1,085.00)
        try:
            with m.connect() as c:
                existing_exp = {
                    (str(r["vendor"]).lower(), str(r["receipt_ref"] or "").lower())
                    for r in c.execute("SELECT vendor, receipt_ref FROM sj_expenses WHERE org_id=?", (org_id,)).fetchall()
                }
                png = _receipt_png()
                expense_specs = [
                    ("Costco Wholesale", 642.85, "food_purchase", "Bulk rice, beans, canned chicken & tuna for General Bags", "Operating Fund", "COSTCO-88412", png, "confirmed"),
                    ("Stater Bros. Market", 218.40, "food_purchase", "Shelf-stable milk and pantry staples restock", "Operating Fund", "STATER-22190", png, "confirmed"),
                    ("Valley Produce Co-op", 134.50, "produce", "Fresh apples, carrots, potatoes, and leafy greens", "Produce Grant", "VPC-0911", png, "confirmed"),
                    ("Uline Packaging", 89.25, "supplies", "Heavy-duty kraft pantry bags (500 count)", "Operating Fund", "", "", "recorded"),
                ]
                for vendor, amt, cat, purpose, fund, ref, img, rev in expense_specs:
                    if (vendor.lower(), ref.lower()) not in existing_exp:
                        c.execute(
                            """INSERT INTO sj_expenses
                               (org_id, purchase_date, vendor, amount, category, purpose, funding_source, receipt_ref, review_status, recorded_by, created_at, receipt_image_data)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (org_id, today, vendor, amt, cat, purpose, fund, ref, rev, actor_email, now, img),
                        )
        except Exception:
            pass

        # 10. Donor-Safe Pantry Needs List (4 items)
        try:
            with m.connect() as c:
                needs_specs = [
                    ("Shelf-Stable Milk Cartons", 60, "high"),
                    ("Peanut Butter (16 oz Jars)", 100, "high"),
                    ("Canned Hearty Soups", 120, "medium"),
                    ("Fresh Apples & Oranges", 75, "medium"),
                ]
                for nm, target, prio in needs_specs:
                    if not c.execute("SELECT id FROM sj_pantry_needs WHERE org_id=? AND lower(item_name)=lower(?)", (org_id, nm)).fetchone():
                        c.execute(
                            """INSERT INTO sj_pantry_needs(org_id, item_name, target_quantity, priority, updated_by, updated_at)
                               VALUES(?,?,?,?,?,?)""",
                            (org_id, nm, target, prio, actor_email, now),
                        )
        except Exception:
            pass

        # 11. Holiday Campaigns (Easter, Thanksgiving, Christmas)
        try:
            with m.connect() as c:
                year = date.today().year
                holiday_specs = [
                    ("easter", f"Easter Family Food Drive {year}", f"{year}-04-05", "Holiday Meal Box", 180, 180, 174, "closed"),
                    ("thanksgiving", f"Thanksgiving Turkey & Fixings {year}", f"{year}-11-22", "Thanksgiving Box", 240, 240, 232, "closed"),
                    ("christmas", f"Christmas Mountain Pantry Drive {year}", f"{year}-12-20", "Christmas Family Box", 260, 220, 148, "active"),
                ]
                for tpl, nm, hdate, ptype, planned, prep, dist, st in holiday_specs:
                    if not c.execute("SELECT id FROM sj_holiday_events WHERE org_id=? AND lower(name)=lower(?)", (org_id, nm)).fetchone():
                        c.execute(
                            """INSERT INTO sj_holiday_events
                               (org_id, template_type, name, event_date, package_type, planned_packages, prepared_packages, distributed_packages, status, created_by, created_at)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                            (org_id, tpl, nm, hdate, ptype, planned, prep, dist, st, actor_email, now),
                        )
        except Exception:
            pass

        # 12. Organizations & Contacts Directory (8 unique Big Bear partners/donors/vendors)
        try:
            with m.connect() as c:
                contact_specs = [
                    ("Oakridge Community Church", "Pastor Linda Morales", "Outreach Director", "outreach@oakridge-demo.invalid", "555-0201", "41200 Big Bear Blvd, Big Bear Lake, CA", "church", "Weekly canned goods & parish food drives"),
                    ("Mountain Valley Grocers", "Derek Lindholm", "Store Manager", "rescue@mountainvalley-demo.invalid", "555-0202", "42150 Big Bear Blvd, Big Bear Lake, CA", "donor", "Mon/Wed/Fri morning produce & dairy rescue"),
                    ("Big Bear Rotary Club", "Diane Kowalczyk", "Community Service Chair", "service@bbrotary-demo.invalid", "555-0203", "PO Box 1984, Big Bear Lake, CA", "donor", "Quarterly peanut butter & winter warmth sponsorship"),
                    ("Feeding America Inland Empire", "Carlos Mendoza", "Agency Relations", "agencies@faie-demo.invalid", "555-0204", "2950 Jefferson St, Riverside, CA", "partner", "Monthly partner distribution reporting & bulk pallets"),
                    ("Big Bear Lake Senior Center", "Evelyn Takahashi", "Program Coordinator", "seniors@bbl-demo.invalid", "555-0205", "41220 Park Ave, Big Bear Lake, CA", "agency", "Senior homebound delivery referrals"),
                    ("Costco Wholesale — Redlands", "Kevin Patel", "Business Center", "orders@costco-demo.invalid", "555-0206", "1055 W Park Ave, Redlands, CA", "vendor", "Bulk rice, beans, and canned protein purchasing"),
                    ("Stater Bros. Market — Big Bear", "Brenda Navarro", "Front-End Manager", "store142@stater-demo.invalid", "555-0207", "42171 Big Bear Blvd, Big Bear Lake, CA", "vendor", "Local staples restock and holiday gift cards"),
                    ("Bear Valley Community Healthcare", "Dr. Samuel Osei", "Community Health Lead", "wellness@bvchd-demo.invalid", "555-0208", "41870 Garstin Dr, Big Bear Lake, CA", "agency", "Nutrition referrals for new parents & seniors"),
                ]
                for org_nm, cname, role, em, ph, addr, cat, notes in contact_specs:
                    if not c.execute("SELECT id FROM sj_contacts WHERE org_id=? AND lower(organization_name)=lower(?)", (org_id, org_nm)).fetchone():
                        c.execute(
                            """INSERT INTO sj_contacts
                               (org_id, organization_name, contact_name, role, email, phone, address, category, preferred_contact, notes, active, created_at)
                               VALUES(?,?,?,?,?,?,?,?,'email',?,1,?)""",
                            (org_id, org_nm, cname, role, em, ph, addr, cat, notes, now),
                        )
        except Exception:
            pass

        # 13. 4 Realistic Big Bear Home Deliveries (zero income info, driver-safe)
        try:
            with m.connect() as c:
                if c.execute("SELECT COUNT(*) AS cnt FROM sj_deliveries WHERE org_id=?", (org_id,)).fetchone()["cnt"] == 0:
                    delivery_stops = [
                        ("Lillian Peterson", "92315", 1, "42810 Moonridge Rd, Big Bear Lake, CA 92315", "Leave on covered front porch; knock gently.", "Hannah Brooks", "out_for_delivery"),
                        ("Clarence Holloway", "92386", 2, "612 Maple Ln, Sugarloaf, CA 92386", "Blue gate on left; driveway is steep in snow.", "Hannah Brooks", "waiting_for_assignment"),
                        ("Doris Kowalski", "92314", 1, "1140 Greenway Dr, Big Bear City, CA 92314", "Senior apartment #4B; call 555-4008 on arrival.", "Grace Mensah", "waiting_for_assignment"),
                        ("Walter Crawford", "92333", 2, "39105 North Shore Dr, Fawnskin, CA 92333", "Side porch by pine tree; delivered before noon.", "Grace Mensah", "delivered"),
                    ]
                    for cname, zc, hsz, addr, instr, driver, st in delivery_stops:
                        hh_row = c.execute(
                            "SELECT id FROM sj_households WHERE org_id=? AND lower(primary_contact)=lower(?)",
                            (org_id, cname),
                        ).fetchone()
                        if not hh_row:
                            c.execute(
                                """INSERT INTO sj_households
                                   (org_id, primary_contact, county, zip_code, contact_info, household_size, intake_date, notes, created_by, created_at, updated_at)
                                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                                (org_id, cname, "San Bernardino", zc, "555-0199", hsz, today, "Homebound delivery neighbor", actor_email, now, now),
                            )
                            hh_row = c.execute(
                                "SELECT id FROM sj_households WHERE org_id=? AND lower(primary_contact)=lower(?)",
                                (org_id, cname),
                            ).fetchone()
                        if hh_row:
                            c.execute(
                                """INSERT INTO sj_deliveries
                                   (org_id, household_id, delivery_address, delivery_instructions, assigned_volunteer,
                                    package_type, package_quantity, status, created_by, created_at, updated_at)
                                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                                (org_id, int(hh_row["id"]), addr, instr, driver, "Standard Household Bag", 1, st, actor_email, now, now),
                            )
        except Exception:
            pass

        total_reqs = len(m.query("SELECT id FROM requests WHERE org_id=?", (org_id,)))
        total_people = len(m.query("SELECT id FROM people WHERE org_id=?", (org_id,)))
        total_inv = len(m.query("SELECT id FROM inventory WHERE org_id=?", (org_id,)))
        return {
            "org_id": org_id,
            "added_households": added_households,
            "total_households": total_reqs,
            "total_volunteers": total_people,
            "total_inventory_items": total_inv,
        }
    finally:
        m._current_org_id.reset(org_token)
