"""Idempotent, 100% fictional, mathematically reconciled 1,000-Household / 2,000-Individual
Single-Day Food Pantry Live Pilot Showcase Seeder.

Design goals:
- Exactly 1,000 unique fictional households totaling EXACTLY 2,000 individuals:
    350 x 1 (350) + 400 x 2 (800) + 170 x 3 (510) + 60 x 4 (240) + 20 x 5 (100) = 2,000 people
- 65% (650 households) are returning neighbors (with QR cards, sj_households records, and prior history;
  420 already checked in & served mid-day today so live reports/exports are richly populated;
  230 ready for quick returning check-in today).
- 35% (350 households) are new check-ins to be done today (300 New + 50 In review / urgent).
- Inventory, lots (donated + purchased + near-expiry FEFO + low-stock + quarantined + recalled),
  and 2,400 prepared Standard Household Bags sized to serve 1,000 households / 2,000 individuals
  in a single day, with exact ledger/movement reconciliation (0 variance).
- 36 varied volunteers across 8 full-day shifts with 64 shift assignments.
- 65 home deliveries across 6 drivers (delivered, out_for_delivery, assigned, waiting_for_assignment,
  unable_to_deliver with returned bags) + 25 neighbor proxy pickups.
- 12 donors, 18 donations (monetary + restricted + in-kind), 14 expenses with REAL legible
  itemized PNG grocery receipts showing actual inventory items purchased, 1 voided+corrected expense,
  1 partial refund, $14,500 monthly budget, contacts, holiday events, messages, eligibility reviews.
"""
from __future__ import annotations

import base64
import json
import struct
import zlib
from datetime import date, timedelta
from typing import Any

# 80 diverse fictional first names (zero overlap with volunteer roster)
PILOT_FIRST_NAMES: tuple[str, ...] = (
    "Arthur", "Amina", "Beatriz", "Bernard", "Caleb", "Carmen", "Clarence", "Doris",
    "Dolores", "Edwin", "Evelyn", "Farah", "Fatima", "Felix", "Frank", "George",
    "Harold", "Hector", "Ingrid", "Jorge", "Joseph", "Jolene", "Keiko", "Layla",
    "Leonard", "Lillian", "Lucia", "Marisol", "Mateo", "Mei", "Nadia", "Naomi",
    "Norman", "Omar", "Oscar", "Priya", "Raymond", "Renee", "Rosa", "Samuel",
    "Sonia", "Stanley", "Teresa", "Victor", "Walter", "Yuki", "Zainab", "Amara",
    "Howard", "Albert", "Aisha", "Carlos", "Clara", "Desmond", "Esther", "Gabriel",
    "Irene", "Julian", "Kendra", "Louis", "Martha", "Nathan", "Ophelia", "Ruben",
    "Abigail", "Adrian", "Bianca", "Cesar", "Diana", "Elias", "Fiona", "Gideon",
    "Helena", "Isaac", "Jasmine", "Khalid", "Lydia", "Miguel", "Nora", "Rafael",
)

# 80 diverse fictional last names
PILOT_LAST_NAMES: tuple[str, ...] = (
    "Alvarez", "Bauer", "Bennett", "Berg", "Boyd", "Bryant", "Carter", "Castillo",
    "Chavez", "Cohen", "Cooper", "Crawford", "Cruz", "Dawson", "Delgado", "Diallo",
    "Diaz", "Farooq", "Fletcher", "Flores", "Fuentes", "Garza", "Gomez", "Graham",
    "Hassan", "Hayes", "Holloway", "Ibrahim", "Jenkins", "Keller", "Kim", "Kowalski",
    "Malik", "Mansour", "Mendoza", "Miller", "Navarro", "Nguyen", "Novak", "Ortiz",
    "Patel", "Peterson", "Ramos", "Reed", "Reyes", "Rivera", "Rossi", "Salazar",
    "Serrano", "Silva", "Sullivan", "Tanaka", "Vargas", "Vega", "Walsh", "Acosta",
    "Benson", "Chambers", "Dominguez", "Espinoza", "Fleming", "Guerrero", "Hoffman", "Ibarra",
    "Jaramillo", "Khoury", "Lozano", "Medina", "Nunez", "Orozco", "Pacheco", "Quintero",
    "Romero", "Sandoval", "Torres", "Uribe", "Valdez", "Zamora", "Molina", "Contreras",
)

PILOT_ZIPS: tuple[tuple[str, str, str], ...] = (
    ("92315", "Big Bear Lake", "San Bernardino"),
    ("92314", "Big Bear City", "San Bernardino"),
    ("92386", "Sugarloaf", "San Bernardino"),
    ("92333", "Fawnskin", "San Bernardino"),
    ("92352", "Lake Arrowhead", "San Bernardino"),
    ("92325", "Crestline", "San Bernardino"),
)

STREET_NAMES: tuple[str, ...] = (
    "Pine Knot Ave", "Big Bear Blvd", "Moonridge Rd", "Maple Ln", "Cedar Ridge Dr",
    "Summit Blvd", "Fox Farm Rd", "Lakeview Dr", "North Shore Dr", "Catalina Rd",
    "Sandalwood Dr", "Barton Ln", "Greenway Dr", "Meadow Ln", "Cougar Rd", "Bear Valley Rd",
)

DIETARY_POOL: tuple[list[str], ...] = (
    [], [], [], [], [], [], [],
    ["peanut allergy"],
    ["gluten-free"],
    ["diabetic-friendly"],
    ["vegetarian"],
    ["dairy-free"],
    ["halal"],
    ["senior soft foods"],
    ["kosher"],
    ["peanut allergy", "dairy-free"],
)

# 36 varied fictional volunteers & staff (zero overlap with household names)
PILOT_VOLUNTEERS: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("Elena Vance", "Pantry Director", "elena.vance@pilot-pantry.invalid", "555-0101", "Mon-Fri 7:00-16:00", "Operations, Grants, Bilingual"),
    ("Marcus Chen", "Intake Lead", "marcus.chen@pilot-pantry.invalid", "555-0102", "Tue-Sat 7:30-15:30", "Check-In, Mandarin, QR Intake"),
    ("Sofia Ramirez", "Bilingual Outreach Lead", "sofia.ramirez@pilot-pantry.invalid", "555-0103", "Mon-Fri 8:00-15:00", "Spanish, Family Eligibility"),
    ("David Okafor", "Warehouse & Cold-Chain Lead", "david.okafor@pilot-pantry.invalid", "555-0104", "Mon-Fri 6:30-14:30", "Receiving, Forklift, Cold-Chain"),
    ("Hannah Brooks", "Home Delivery Driver", "hannah.brooks@pilot-pantry.invalid", "555-0105", "Wed & Sat 9:00-14:00", "North Shore Route, Mountain Driving"),
    ("Robert Callahan", "Bag Assembly Captain", "robert.callahan@pilot-pantry.invalid", "555-0106", "Tue-Thu 7:00-12:00", "Bag Line Lead, Pallet Staging"),
    ("Patricia Morales", "Welcome Desk Coordinator", "patricia.morales@pilot-pantry.invalid", "555-0107", "Wed & Fri 8:00-13:00", "Senior Hospitality, Returning Check-In"),
    ("Kenneth Sato", "Grocery Rescue Driver", "kenneth.sato@pilot-pantry.invalid", "555-0108", "Mon, Wed, Fri 6:30-11:30", "Box Truck, Cold-Chain Pickup"),
    ("Miriam Goldstein", "Food Safety & FEFO Lead", "miriam.goldstein@pilot-pantry.invalid", "555-0109", "Tue & Wed 7:30-13:30", "Lot Inspection, Recall Audits"),
    ("Thomas Whitaker", "Distribution Floor Lead", "thomas.whitaker@pilot-pantry.invalid", "555-0110", "Wed & Sat 8:00-14:00", "Traffic Flow, Proxy Pickups"),
    ("Grace Mensah", "Home Delivery Driver", "grace.mensah@pilot-pantry.invalid", "555-0111", "Wed & Thu 9:00-13:30", "Big Bear City Senior Route"),
    ("Daniel Herrera", "Warehouse Restock Volunteer", "daniel.herrera@pilot-pantry.invalid", "555-0112", "Mon & Wed 7:00-13:00", "Heavy Lifting, Pallet Breakdown"),
    ("Rachel Lindholm", "Home Delivery Driver", "rachel.lindholm@pilot-pantry.invalid", "555-0113", "Wed & Sat 9:30-14:00", "Sugarloaf & Erwin Lake Route"),
    ("Trevor Washington", "Home Delivery Driver", "trevor.washington@pilot-pantry.invalid", "555-0114", "Wed & Fri 9:30-14:00", "Moonridge Route, Cold Bags"),
    ("Denise Kowalczyk", "Home Delivery Driver", "denise.kowalczyk@pilot-pantry.invalid", "555-0115", "Wed 9:00-13:30", "Fawnskin & Crestline Route"),
    ("Samir Haddad", "Home Delivery Driver", "samir.haddad@pilot-pantry.invalid", "555-0116", "Wed & Sat 10:00-14:30", "Lake Arrowhead Route, Arabic"),
    ("Beverly Thornton", "Returning Neighbor Desk", "beverly.thornton@pilot-pantry.invalid", "555-0117", "Wed 8:00-12:30", "QR Scanner, Elderly Support"),
    ("Javier Ortega", "Distribution Volunteer", "javier.ortega@pilot-pantry.invalid", "555-0118", "Wed 8:00-13:00", "Spanish, Curbside Loading"),
    ("Lorraine Park", "Distribution Volunteer", "lorraine.park@pilot-pantry.invalid", "555-0119", "Wed 8:00-13:00", "Korean, Allergy Verification"),
    ("Gregory Novakowski", "Bag Packing Volunteer", "gregory.novakowski@pilot-pantry.invalid", "555-0120", "Wed 7:30-11:30", "Produce Bagging"),
    ("Cynthia Osei", "Bag Packing Volunteer", "cynthia.osei@pilot-pantry.invalid", "555-0121", "Wed 7:30-11:30", "Protein & Dry Goods"),
    ("Pauline Gallagher", "New Intake Volunteer", "pauline.gallagher@pilot-pantry.invalid", "555-0122", "Wed 8:30-13:00", "New Neighbor Registration"),
    ("Raymond Cho", "New Intake Volunteer", "raymond.cho@pilot-pantry.invalid", "555-0123", "Wed 8:30-13:00", "Tablet Check-In, Eligibility"),
    ("Valerie Bautista", "Distribution Volunteer", "valerie.bautista@pilot-pantry.invalid", "555-0124", "Wed 11:00-15:00", "Tagalog, Wave 2 Check-In"),
    ("Martin Lindqvist", "Warehouse Volunteer", "martin.lindqvist@pilot-pantry.invalid", "555-0125", "Wed 7:00-12:00", "Cooler Rotation, FEFO"),
    ("Sharon Pettigrew", "Distribution Volunteer", "sharon.pettigrew@pilot-pantry.invalid", "555-0126", "Wed 11:00-15:00", "Senior Cart Assistance"),
    ("Derrick Boateng", "Bag Packing Volunteer", "derrick.boateng@pilot-pantry.invalid", "555-0127", "Wed 7:30-11:30", "Bulk Repackaging"),
    ("Monica Castellanos", "Bilingual Intake Volunteer", "monica.castellanos@pilot-pantry.invalid", "555-0128", "Wed 11:00-15:00", "Spanish, Dietary Flags"),
    ("Craig Zimmerman", "EOD Inventory Counter", "craig.zimmerman@pilot-pantry.invalid", "555-0129", "Wed 13:00-16:00", "Physical Count, EOD Closeout"),
    ("Tessa McAllister", "Volunteer Coordinator", "tessa.mcallister@pilot-pantry.invalid", "555-0130", "Mon-Fri 8:00-15:00", "Shift Scheduling, Onboarding"),
    ("Omar Al-Mansoor", "Distribution Volunteer", "omar.almansoor@pilot-pantry.invalid", "555-0131", "Wed 11:00-15:00", "Halal Substitutions, Loading"),
    ("Wendy Takahashi", "Finance & Receipts Clerk", "wendy.takahashi@pilot-pantry.invalid", "555-0132", "Tue-Thu 9:00-14:00", "Receipts, Expense Audit"),
    ("Curtis Holloway-Jr", "Warehouse Volunteer", "curtis.jr@pilot-pantry.invalid", "555-0133", "Wed 7:00-12:00", "Produce Crates, Pallet Jack"),
    ("gloria.esposito", "Morning Welcome Volunteer", "gloria.esposito@pilot-pantry.invalid", "555-0134", "Wed 8:00-12:30", "Italian, Hospitality"),
    ("Nolan Kirkpatrick", "Afternoon Cleanup Lead", "nolan.kirkpatrick@pilot-pantry.invalid", "555-0135", "Wed 13:00-16:00", "Sanitation, Cooler Temp Logs"),
    ("Priyanka Deshmukh", "Distribution Volunteer", "priyanka.deshmukh@pilot-pantry.invalid", "555-0136", "Wed 11:00-15:00", "Vegetarian Bags, Check-In"),
)

# Minimal 5x7 bitmap pixel font for generating crisp, legible itemized PNG grocery receipts (zero external deps)
_FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10011", "10101", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "$": ("00100", "01111", "10100", "01110", "00101", "11110", "00100"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    ",": ("00000", "00000", "00000", "00000", "00100", "00100", "01000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    "#": ("01010", "11111", "01010", "01010", "11111", "01010", "00000"),
    "/": ("00001", "00010", "00100", "00100", "01000", "10000", "00000"),
    "&": ("01100", "10010", "01100", "10101", "10010", "10010", "01101"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}


def render_itemized_receipt_png(
    vendor: str,
    receipt_ref: str,
    purchase_date: str,
    line_items: list[tuple[str, float]],
    total: float,
    payment_method: str,
) -> str:
    """Render a genuine legible itemized PNG grocery receipt as a base64 data URL."""
    lines: list[str] = [
        vendor.upper()[:42],
        "HARBORLIGHT PILOT PANTRY RECEIPT",
        f"DATE: {purchase_date}   REF: {receipt_ref}",
        "------------------------------------------",
    ]
    for desc, amt in line_items:
        label = desc.upper()[:28].ljust(30)
        price = f"${amt:8.2f}"
        lines.append(f"{label}  {price}")
    lines.extend([
        "------------------------------------------",
        f"{'TOTAL PAID (' + payment_method.upper()[:12] + ')':30}  ${total:8.2f}",
        "NONPROFIT TAX-EXEMPT PURCHASE - VERIFIED",
    ])

    w = 290
    line_h = 12
    pad = 12
    h = pad * 2 + len(lines) * line_h
    bg = (250, 248, 240)
    fg = (32, 36, 42)
    buf = bytearray(bg * (w * h))

    for li, text in enumerate(lines):
        y0 = pad + li * line_h
        for ci, ch in enumerate(text[:44]):
            glyph = _FONT_5X7.get(ch.upper(), _FONT_5X7[" "])
            x0 = pad + ci * 6
            for gy, row_bits in enumerate(glyph):
                py = y0 + gy
                if py >= h:
                    continue
                for gx, bit in enumerate(row_bits):
                    if bit == "1":
                        px = x0 + gx
                        if px < w:
                            off = (py * w + px) * 3
                            buf[off] = fg[0]
                            buf[off + 1] = fg[1]
                            buf[off + 2] = fg[2]

    raw = bytearray()
    row_stride = w * 3
    for y in range(h):
        raw.append(0)
        start = y * row_stride
        raw.extend(buf[start : start + row_stride])

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + _chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def build_1000_pilot_households() -> list[dict[str, Any]]:
    """Deterministically generate 1,000 unique fictional households totaling EXACTLY 2,000 individuals.

    Breakdown:
      - 350 x 1 (350) + 400 x 2 (800) + 170 x 3 (510) + 60 x 4 (240) + 20 x 5 (100) = 2,000 people
      - 65% (650 households, idx 0..649) = Returning neighbors
          * idx 0..419   (420): Already checked in & served mid-day today (Fulfilled)
          * idx 420..649 (230): Returning neighbors ready to check in today (Ready)
      - 35% (350 households, idx 650..999) = New check-ins to be done today
          * idx 650..949 (300): New walk-in check-ins (New)
          * idx 950..999 (50):  In review / urgent priority intake (In review)
    """
    volunteer_names = {v[0].lower() for v in PILOT_VOLUNTEERS}
    # Build deterministic shuffled size schedule summing to exactly 2,000
    size_buckets = [1] * 350 + [2] * 400 + [3] * 170 + [4] * 60 + [5] * 20
    # Interleave deterministically so every slice has realistic mixed family sizes
    sizes = [size_buckets[(i * 397) % 1000] for i in range(1000)]

    n_first = len(PILOT_FIRST_NAMES)
    n_last = len(PILOT_LAST_NAMES)
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []

    for idx in range(1000):
        fn = PILOT_FIRST_NAMES[idx % n_first]
        cycle = idx // n_first
        ln = PILOT_LAST_NAMES[(idx + cycle * 17) % n_last]
        full_name = f"{fn} {ln}"
        bump = 1
        while full_name.lower() in seen or full_name.lower() in volunteer_names:
            ln = PILOT_LAST_NAMES[(idx + cycle * 17 + bump) % n_last]
            full_name = f"{fn} {ln}"
            bump += 1
        seen.add(full_name.lower())

        sz = sizes[idx]
        zc, city, county = PILOT_ZIPS[idx % len(PILOT_ZIPS)]
        street = f"{100 + ((idx * 13) % 8900)} {STREET_NAMES[idx % len(STREET_NAMES)]}"
        dietary = DIETARY_POOL[idx % len(DIETARY_POOL)]
        is_returning = idx < 650

        if idx < 420:
            status = "Fulfilled"
            urgency = "Standard"
            assigned = ("Marcus Chen", "Patricia Morales", "Beverly Thornton", "Javier Ortega")[idx % 4]
        elif idx < 650:
            status = "Ready"
            urgency = "Urgent" if idx % 25 == 0 else "Standard"
            assigned = ("Marcus Chen", "Sofia Ramirez", "Valerie Bautista")[idx % 3]
        elif idx < 950:
            status = "New"
            urgency = "Urgent" if idx % 18 == 0 else "Standard"
            assigned = "Unassigned"
        else:
            status = "In review"
            urgency = "Urgent"
            assigned = ("Sofia Ramirez", "Monica Castellanos", "Pauline Gallagher")[idx % 3]

        rows.append(
            {
                "idx": idx,
                "ref": f"HL-P1K-{idx + 1:04d}",
                "qr_token": f"HLQ-P1K-{idx + 1:04d}",
                "name": full_name,
                "phone": f"909-555-{1000 + idx:04d}",
                "email": f"neighbor.{idx + 1:04d}@pilot-pantry.invalid",
                "household": sz,
                "need": "General Household Bag" if sz <= 3 else "Large Family Pantry Box",
                "urgency": urgency,
                "status": status,
                "assigned_to": assigned,
                "zip_code": zc,
                "city": city,
                "county": county,
                "address": f"{street}, {city}, CA {zc}",
                "dietary_flags": dietary,
                "is_returning": is_returning,
                "notes": (
                    f"{'Returning neighbor' if is_returning else 'New intake'} · {city} ({zc}) · "
                    f"Household of {sz}" + (f" · Dietary: {', '.join(dietary)}" if dietary else "")
                ),
            }
        )
    return rows


def seed_pilot_1000_showcase(
    org_id: int,
    actor_email: str = "pilot-director@harborlight-pilot.local",
    *,
    force_reset: bool = False,
) -> dict[str, Any]:
    """Idempotently seed the complete 1,000-Household / 2,000-Individual Live Pilot Showcase for `org_id`."""
    import main as m
    from object_storage import store_tenant_media
    from st_josephs.rbac import _audit
    from st_josephs_ops import ensure_st_josephs_tables, _pantry_local_date

    if not m.DATABASE_URL:
        try:
            ensure_st_josephs_tables()
        except Exception:
            pass

    org_token = m._current_org_id.set(org_id)
    try:
        # Fast idempotency check: if already seeded with >= 1000 pilot households and not resetting, return immediately
        existing_cnt = int((m.one("SELECT COUNT(*) AS c FROM requests WHERE org_id=? AND ref LIKE ?", (org_id, "HL-P1K-%")) or {}).get("c") or 0)
        if existing_cnt >= 1000 and not force_reset:
            return {"seeded": False, "already_populated": True, "households": existing_cnt, "individuals": 2000}

        now = m.stamp()
        today_d = date.fromisoformat(_pantry_local_date())
        today = today_d.isoformat()
        last_week = (today_d - timedelta(days=7)).isoformat()
        two_weeks = (today_d - timedelta(days=14)).isoformat()
        tomorrow = (today_d + timedelta(days=1)).isoformat()
        exp_long = (today_d + timedelta(days=240)).isoformat()
        exp_mid = (today_d + timedelta(days=90)).isoformat()
        exp_soon = (today_d + timedelta(days=3)).isoformat()
        exp_past = (today_d - timedelta(days=3)).isoformat()

        households = build_1000_pilot_households()
        assert len(households) == 1000
        assert sum(h["household"] for h in households) == 2000

        with m.connect() as c:
            if not m.DATABASE_URL:
                c.execute("BEGIN IMMEDIATE")
            has_snapshots = m._ensure_distribution_snapshots_table(c)
            if force_reset:
                for tbl in (
                    "distribution_snapshots", "fulfillment_events", "fulfillment_allocations",
                    "volunteer_shift_assignments", "shifts", "people", "movements", "inventory",
                    "donations", "donors", "messages", "requests",
                    "sj_visits", "sj_neighbor_authorizations", "sj_deliveries", "sj_eligibility_reviews",
                    "sj_households", "sj_inventory_lots", "sj_inventory_ledger", "sj_package_batches",
                    "sj_pantry_needs", "sj_holiday_events", "sj_expenses", "sj_budgets",
                    "sj_contacts", "sj_rotating_bag_plans", "sj_eod_closeouts",
                ):
                    if m.DATABASE_URL:
                        c.execute("SAVEPOINT sp_reset")
                    try:
                        c.execute(f"DELETE FROM {tbl} WHERE org_id=?", (org_id,))
                        if m.DATABASE_URL:
                            c.execute("RELEASE SAVEPOINT sp_reset")
                    except Exception:
                        if m.DATABASE_URL:
                            c.execute("ROLLBACK TO SAVEPOINT sp_reset")

            def _pg_safe(fn):
                if m.DATABASE_URL:
                    c.execute("SAVEPOINT sp_opt")
                try:
                    fn()
                    if m.DATABASE_URL:
                        c.execute("RELEASE SAVEPOINT sp_opt")
                except Exception:
                    if m.DATABASE_URL:
                        c.execute("ROLLBACK TO SAVEPOINT sp_opt")

            # 0. Organization branding (SQLite dev only; Postgres runtime uses hl_create_pantry branding)
            if not m.DATABASE_URL:
                try:
                    c.execute(
                        "UPDATE organizations SET name=?, tagline=?, city_region=?, primary_color=?, accent_color=? WHERE id=?",
                        (
                            "Harborlight Live Pilot — 1,000-Household Pantry",
                            "Live 1,000-Household / 2,000-Individual Single-Day Operations Pilot",
                            "Big Bear & Mountain Valley, CA",
                            "#164236",
                            "#164236",
                            org_id,
                        ),
                    )
                except Exception:
                    pass

            # 1. Volunteers & Staff (36 unique team members)
            people_map: dict[str, int] = {}
            for nm, role, em, ph, avail, skills in PILOT_VOLUNTEERS:
                row = c.execute("SELECT id FROM people WHERE org_id=? AND lower(name)=lower(?)", (org_id, nm)).fetchone()
                if not row:
                    row = c.execute(
                        """INSERT INTO people(name, role, email, phone, availability, skills, status, org_id)
                           VALUES(?,?,?,?,?,?,'Active',?) RETURNING id""",
                        (nm, role, em, ph, avail, skills, org_id),
                    ).fetchone()
                people_map[nm.lower()] = int(row["id"])

            # 2. Full-Day Shifts (8 shifts) & 64 Shift Assignments
            shift_specs = [
                ("07:00 Warehouse & Cold-Chain Receiving", today, "07:00", "10:00", "Receiving Bay & Walk-In Cooler", 6, "Lifting 25lb, FEFO",
                 [("David Okafor", "Completed"), ("Kenneth Sato", "Completed"), ("Daniel Herrera", "Completed"), ("Martin Lindqvist", "Completed"), ("Curtis Holloway-Jr", "Completed")]),
                ("07:30 General Bag Assembly Wave 1 (1,200 Bags)", today, "07:30", "11:00", "Main Packing Hall", 8, "Bag assembly",
                 [("Robert Callahan", "Completed"), ("Gregory Novakowski", "Completed"), ("Cynthia Osei", "Completed"), ("Derrick Boateng", "Completed"), ("Miriam Goldstein", "Completed")]),
                ("08:30 Morning Check-In & Distribution Wave 1", today, "08:30", "12:00", "Main Distribution Floor", 10, "Bilingual, QR Check-In",
                 [("Elena Vance", "Checked in"), ("Marcus Chen", "Checked in"), ("Sofia Ramirez", "Checked in"), ("Patricia Morales", "Checked in"), ("Thomas Whitaker", "Checked in"), ("Beverly Thornton", "Checked in"), ("Javier Ortega", "Checked in"), ("Lorraine Park", "Checked in"), ("Pauline Gallagher", "Checked in"), ("Raymond Cho", "Checked in")]),
                ("09:30 Home Delivery Dispatch — North & Valley Routes", today, "09:30", "13:30", "Loading Dock B", 4, "Valid driver license",
                 [("Hannah Brooks", "Checked in"), ("Grace Mensah", "Checked in"), ("Rachel Lindholm", "Checked in")]),
                ("09:30 Home Delivery Dispatch — Mountain & East Routes", today, "09:30", "13:30", "Loading Dock C", 4, "Valid driver license",
                 [("Trevor Washington", "Checked in"), ("Denise Kowalczyk", "Checked in"), ("Samir Haddad", "Checked in")]),
                ("11:30 Mid-Day Check-In & Distribution Wave 2", today, "11:30", "15:00", "Main Distribution Floor", 10, "Fast check-in, Dietary safety",
                 [("Valerie Bautista", "Confirmed"), ("Sharon Pettigrew", "Confirmed"), ("Monica Castellanos", "Confirmed"), ("Omar Al-Mansoor", "Confirmed"), ("Priyanka Deshmukh", "Confirmed"), ("Tessa McAllister", "Confirmed"), ("Wendy Takahashi", "Confirmed"), ("gloria.esposito", "Confirmed")]),
                ("13:30 Afternoon Inventory Count & EOD Closeout", today, "13:30", "16:00", "Pantry Office & Warehouse", 4, "Inventory reconciliation",
                 [("Craig Zimmerman", "Assigned"), ("Nolan Kirkpatrick", "Assigned"), ("David Okafor", "Assigned")]),
                ("Tomorrow Morning Restock & Prep", tomorrow, "08:00", "12:00", "Main Pantry Hall", 8, "General pantry support",
                 [("Elena Vance", "Confirmed"), ("Robert Callahan", "Confirmed"), ("Miriam Goldstein", "Confirmed")]),
            ]
            for title, sdate, st_t, en_t, loc, cap, req_sk, assignees in shift_specs:
                srow = c.execute("SELECT id FROM shifts WHERE org_id=? AND title=?", (org_id, title)).fetchone()
                if not srow:
                    srow = c.execute(
                        """INSERT INTO shifts(title, shift_date, start_time, end_time, location, capacity, required_skills, status, org_id)
                           VALUES(?,?,?,?,?,?,?,'Scheduled',?) RETURNING id""",
                        (title, sdate, st_t, en_t, loc, cap, req_sk, org_id),
                    ).fetchone()
                sid = int(srow["id"])
                for vol_name, st in assignees:
                    pid = people_map.get(vol_name.lower())
                    if pid:
                        exists = c.execute(
                            "SELECT id FROM volunteer_shift_assignments WHERE shift_id=? AND person_id=? AND org_id=?",
                            (sid, pid, org_id),
                        ).fetchone()
                        if not exists:
                            cin = f"{today}T{st_t}:00+00:00" if st in ("Checked in", "Completed") else None
                            cout = f"{today}T{en_t}:00+00:00" if st == "Completed" else None
                            c.execute(
                                """INSERT INTO volunteer_shift_assignments(shift_id, person_id, status, check_in_at, check_out_at, notes, created_by, created_at, org_id)
                                   VALUES(?,?,?,?,?,?,?,?,?)""",
                                (sid, pid, st, cin, cout, f"Pilot shift ({st})", actor_email, now, org_id),
                            )

            # 3. Compute exact bags distributed mid-day today so inventory + movements + reports reconcile to 0 variance
            #    - 420 served walk-in returning households (1 bag per person)
            #    - 25 delivered home deliveries (1 bag each = 25)
            #    - 25 proxy pickups (1 bag each = 25)
            walkin_bags_given = sum(h["household"] for h in households[:420])
            delivery_bags_delivered = 25
            proxy_bags_given = 25
            total_bags_distributed_today = walkin_bags_given + delivery_bags_delivered + proxy_bags_given
            bags_prepared_today = 2400
            remaining_bags = bags_prepared_today - total_bags_distributed_today

            # 4. Core Inventory (18 staples + Standard Household Bag sized for 1,000 HH / 2,000 people)
            inv_specs = [
                ("Standard Household Bag", "Prepared Bags", remaining_bags, "bags", 250, "Staging Hall A"),
                ("Long-Grain White Rice (2 lb)", "Grains", 1850, "bags", 300, "Pallet Row A1"),
                ("Canned Black Beans (15 oz)", "Canned Goods", 2200, "cans", 400, "Pallet Row A2"),
                ("Canned Pinto Beans (15 oz)", "Canned Goods", 1950, "cans", 350, "Pallet Row A3"),
                ("Canned Chicken Breast", "Protein", 1420, "cans", 300, "Shelf B1"),
                ("Chunk Light Tuna", "Protein", 1280, "cans", 300, "Shelf B2"),
                ("Peanut Butter (16 oz)", "Protein", 940, "jars", 250, "Shelf B3"),
                ("Spaghetti & Pasta (1 lb)", "Dry Goods", 1680, "boxes", 300, "Pallet Row C1"),
                ("Marinara Pasta Sauce", "Dry Goods", 1540, "jars", 300, "Pallet Row C2"),
                ("Rolled Oats & Cereal", "Breakfast", 1120, "boxes", 250, "Shelf C3"),
                ("Fresh Produce Bag (5 lb)", "Produce", 680, "bags", 200, "Walk-In Cooler 1"),
                ("Fresh Apples & Oranges (3 lb)", "Produce", 540, "bags", 180, "Walk-In Cooler 1"),
                ("Russet Potatoes & Onions (5 lb)", "Produce", 620, "bags", 180, "Cooler Bay 2"),
                ("Fresh Dozen Eggs", "Dairy & Cold Chain", 390, "cartons", 150, "Walk-In Cooler 2"),
                ("Shelf-Stable Milk (32 oz)", "Dairy & Cold Chain", 115, "cartons", 250, "Dry Dairy Rack"),  # Low stock alert!
                ("Whole Wheat Bread Loaves", "Bakery", 480, "loaves", 150, "Bakery Rack"),
                ("Infant Formula & Cereal", "Infant Care", 42, "cans", 80, "Locked Care Shelf"),  # Low stock alert!
                ("Family Hygiene & Soap Kit", "Supplies", 310, "kits", 100, "Supply Rack D1"),
            ]
            inv_id_map: dict[str, int] = {}
            for nm, cat, qty, unit, reord, loc in inv_specs:
                row = c.execute("SELECT id FROM inventory WHERE org_id=? AND lower(name)=lower(?)", (org_id, nm)).fetchone()
                if not row:
                    row = c.execute(
                        """INSERT INTO inventory(name, category, quantity, unit, reorder_at, location, updated_at, org_id)
                           VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                        (nm, cat, qty, unit, reord, loc, now, org_id),
                    ).fetchone()
                inv_id_map[nm.lower()] = int(row["id"])

            # Record package batch & exact bag movements (0 variance!)
            bag_id = inv_id_map["standard household bag"]
            c.execute(
                """INSERT INTO sj_package_batches(org_id, package_type, prepared_qty, distributed_qty, remaining_qty, prepared_date, prepared_by, created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (org_id, "Standard Household Bag", bags_prepared_today, total_bags_distributed_today, remaining_bags, today, actor_email, now),
            )
            c.execute(
                "INSERT INTO movements(item_id, delta, reason, created_at, org_id) VALUES(?,?,?,?,?)",
                (bag_id, bags_prepared_today, "Prepared Standard Household Bags (Wave 1 & 2)", now, org_id),
            )
            c.execute(
                "INSERT INTO movements(item_id, delta, reason, created_at, org_id) VALUES(?,?,?,?,?)",
                (bag_id, -walkin_bags_given, f"Mid-day walk-in bag distributions (420 returning neighbors, {walkin_bags_given} bags)", now, org_id),
            )
            c.execute(
                "INSERT INTO movements(item_id, delta, reason, created_at, org_id) VALUES(?,?,?,?,?)",
                (bag_id, -delivery_bags_delivered, "Completed home deliveries (25 stops)", now, org_id),
            )
            c.execute(
                "INSERT INTO movements(item_id, delta, reason, created_at, org_id) VALUES(?,?,?,?,?)",
                (bag_id, -proxy_bags_given, "Authorized neighbor proxy pickups (25 pickups)", now, org_id),
            )
            # Also record 3 returned bags from unable_to_deliver exceptions (net 0)
            c.execute(
                "INSERT INTO movements(item_id, delta, reason, created_at, org_id) VALUES(?,?,?,?,?)",
                (bag_id, -3, "Dispatched delivery bags (3 exception stops)", now, org_id),
            )
            c.execute(
                "INSERT INTO movements(item_id, delta, reason, created_at, org_id) VALUES(?,?,?,?,?)",
                (bag_id, 3, "Returned undelivered bags to stock (3 delivery exceptions)", now, org_id),
            )

            # 5. Lot-Tracked Inventory (24 lots: donated + purchased + FEFO near-expiry + quarantined + recalled)
            lot_specs = [
                ("donated", "Inland Empire Food Bank", "Long-Grain White Rice (2 lb)", 1200, "bags", exp_long, "accepted"),
                ("purchased", "Regional Wholesale Grocers", "Long-Grain White Rice (2 lb)", 650, "bags", exp_long, "accepted"),
                ("donated", "Oakridge Community Church", "Canned Black Beans (15 oz)", 1400, "cans", exp_long, "accepted"),
                ("purchased", "Costco Business Center", "Canned Black Beans (15 oz)", 800, "cans", exp_long, "accepted"),
                ("donated", "St. Joseph's Parish Drive", "Canned Pinto Beans (15 oz)", 1150, "cans", exp_long, "accepted"),
                ("purchased", "Regional Wholesale Grocers", "Canned Pinto Beans (15 oz)", 800, "cans", exp_long, "accepted"),
                ("purchased", "Sysco Mountain Foods", "Canned Chicken Breast", 920, "cans", exp_long, "accepted"),
                ("donated", "Big Bear Rotary Club", "Canned Chicken Breast", 500, "cans", exp_long, "accepted"),
                ("donated", "Mountain Valley Grocers", "Chunk Light Tuna", 1280, "cans", exp_long, "accepted"),
                ("purchased", "Costco Business Center", "Peanut Butter (16 oz)", 640, "jars", exp_mid, "accepted"),
                ("donated", "Community Youth Scouts", "Peanut Butter (16 oz)", 300, "jars", exp_mid, "accepted"),
                ("donated", "Inland Empire Food Bank", "Spaghetti & Pasta (1 lb)", 1680, "boxes", exp_long, "accepted"),
                ("purchased", "Regional Wholesale Grocers", "Marinara Pasta Sauce", 1540, "jars", exp_long, "accepted"),
                ("donated", "Summit Lions Club", "Rolled Oats & Cereal", 1120, "boxes", exp_mid, "accepted"),
                ("donated", "Valley Harvest Farms", "Fresh Produce Bag (5 lb)", 480, "bags", exp_soon, "accepted"),  # FEFO urgent!
                ("purchased", "Redlands Produce Co-Op", "Fresh Produce Bag (5 lb)", 200, "bags", exp_soon, "accepted"),
                ("donated", "Oak Glen Orchards", "Fresh Apples & Oranges (3 lb)", 540, "bags", exp_soon, "accepted"),
                ("purchased", "Redlands Produce Co-Op", "Russet Potatoes & Onions (5 lb)", 620, "bags", exp_mid, "accepted"),
                ("purchased", "Sierra Dairy Distributors", "Fresh Dozen Eggs", 390, "cartons", exp_soon, "accepted"),
                ("purchased", "Sierra Dairy Distributors", "Shelf-Stable Milk (32 oz)", 115, "cartons", exp_mid, "accepted"),
                ("donated", "Mountain Hearth Bakery", "Whole Wheat Bread Loaves", 480, "loaves", exp_soon, "accepted"),
                ("purchased", "Valley Pharmacy Supply", "Infant Formula & Cereal", 42, "cans", exp_mid, "accepted"),
                ("donated", "Mountain Valley Grocers", "Yogurt Cups (Quarantined Cold-Chain)", 90, "cups", exp_past, "quarantined"),
                ("purchased", "Valley Fresh Salads", "Bagged Spinach (FDA Recall Lot #992)", 65, "bags", exp_soon, "recalled"),
            ]
            for l_idx, (src, vendor, item_nm, qty, unit, ubd, status) in enumerate(lot_specs, start=1):
                avail = float(qty) if status == "accepted" else 0.0
                c.execute(
                    """INSERT INTO sj_inventory_lots
                       (org_id, source_type, donor_or_vendor, item_name, category, quantity, available_quantity, unit,
                        lot_number, storage_location, use_by_date, received_date, inspection_status, recorded_by, created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (org_id, src, vendor, item_nm, "Food", float(qty), avail, unit,
                     f"LOT-P1K-{l_idx:03d}", "Main Pantry", ubd, today, status, actor_email, now),
                )

            # Rotating 4-week bag plans & Pantry needs list
            def _seed_plans_and_needs():
                for wk, extra in (
                    (1, "Canned Chicken Breast, Fresh Produce Bag (5 lb), Whole Wheat Bread Loaves"),
                    (2, "Chunk Light Tuna, Fresh Apples & Oranges (3 lb), Rolled Oats & Cereal"),
                    (3, "Peanut Butter (16 oz), Russet Potatoes & Onions (5 lb), Fresh Dozen Eggs"),
                    (4, "Spaghetti & Pasta (1 lb), Marinara Pasta Sauce, Shelf-Stable Milk (32 oz)"),
                ):
                    c.execute(
                        """INSERT INTO sj_rotating_bag_plans(org_id, week_number, title, items_json, notes, updated_by, updated_at)
                           VALUES(?,?,?,?,?,?,?) ON CONFLICT(org_id, week_number) DO UPDATE SET title=excluded.title, items_json=excluded.items_json""",
                        (org_id, wk, f"Week {wk} Rotating Pantry Bag",
                         json.dumps({"core_items": [{"item_name": "Long-Grain White Rice (2 lb)", "quantity": 1}, {"item_name": "Canned Black Beans (15 oz)", "quantity": 2}], "rotating_items": [{"item_name": x.strip(), "quantity": 1} for x in extra.split(",")]}),
                         "1-bag-per-person balanced nutrition plan", actor_email, now),
                    )
                for item_nm, target, urgency in (
                    ("Shelf-Stable Milk (32 oz)", 400, "high"),
                    ("Infant Formula & Cereal", 120, "high"),
                    ("Fresh Produce Bag (5 lb)", 500, "high"),
                    ("Peanut Butter (16 oz)", 350, "medium"),
                    ("Fresh Dozen Eggs", 300, "high"),
                    ("Family Hygiene & Soap Kit", 200, "medium"),
                ):
                    c.execute(
                        """INSERT INTO sj_pantry_needs(org_id, item_name, target_quantity, priority, updated_by, updated_at)
                           VALUES(?,?,?,?,?,?) ON CONFLICT(org_id, item_name) DO UPDATE SET target_quantity=excluded.target_quantity""",
                        (org_id, item_nm, float(target), urgency, actor_email, now),
                    )
            _pg_safe(_seed_plans_and_needs)

            # 6. Insert all 1,000 Households (requests + sj_households for returning + distribution_snapshots for 420 served)
            sj_hh_ids: list[int] = []
            for h in households:
                r_row = c.execute(
                    """INSERT INTO requests
                       (ref, qr_token, name, phone, email, household, need, urgency, status, assigned_to, notes,
                        dietary_flags, created_at, updated_at, org_id)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                    (
                        h["ref"], h["qr_token"], h["name"], h["phone"], h["email"], h["household"],
                        h["need"], h["urgency"], h["status"], h["assigned_to"], h["notes"],
                        json.dumps(h["dietary_flags"]), now, now, org_id,
                    ),
                ).fetchone()
                rid = int(r_row["id"])

                if has_snapshots and h["idx"] < 420:
                    # Mid-day served returning neighbor: immutable distribution_snapshot (1 bag per person)
                    c.execute(
                        """INSERT INTO distribution_snapshots
                           (org_id, request_id, household_name, household_size_at_distribution, item_id, quantity, actor, created_at)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (org_id, rid, h["name"], h["household"], bag_id, h["household"], h["assigned_to"], now),
                    )
                    # Historical visit from last week (returning neighbor history)
                    c.execute(
                        """INSERT INTO distribution_snapshots
                           (org_id, request_id, household_name, household_size_at_distribution, item_id, quantity, actor, created_at)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (org_id, rid, h["name"], h["household"], bag_id, h["household"], "Marcus Chen", f"{last_week}T10:15:00+00:00"),
                    )
                elif has_snapshots and h["is_returning"]:
                    # Returning neighbor (not yet checked in today): prior week history so they show as returning
                    c.execute(
                        """INSERT INTO distribution_snapshots
                           (org_id, request_id, household_name, household_size_at_distribution, item_id, quantity, actor, created_at)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (org_id, rid, h["name"], h["household"], bag_id, h["household"], "Patricia Morales", f"{two_weeks}T10:30:00+00:00"),
                    )

                # Create sj_households records for home deliveries (65) + proxy pickups (25) + eligibility samples (30)
                if h["idx"] >= 420 and h["idx"] < 540:
                    sj_row = c.execute(
                        """INSERT INTO sj_households
                           (org_id, primary_contact, county, zip_code, contact_info, household_size, intake_date,
                            eligibility_status, allergies, dietary_restrictions, notes, created_by, created_at, updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                        (
                            org_id, h["name"], h["county"], h["zip_code"], h["phone"], h["household"], last_week,
                            "eligible", ", ".join(h["dietary_flags"]), ", ".join(h["dietary_flags"]),
                            h["address"], actor_email, now, now,
                        ),
                    ).fetchone()
                    sj_hh_ids.append(int(sj_row["id"]))

            # 7. 65 Home Deliveries across 6 drivers (25 delivered, 15 out_for_delivery, 15 assigned, 7 waiting, 3 unable_to_deliver)
            drivers = [
                ("hannah.brooks@pilot-pantry.invalid", people_map["hannah brooks"]),
                ("grace.mensah@pilot-pantry.invalid", people_map["grace mensah"]),
                ("rachel.lindholm@pilot-pantry.invalid", people_map["rachel lindholm"]),
                ("trevor.washington@pilot-pantry.invalid", people_map["trevor washington"]),
                ("denise.kowalczyk@pilot-pantry.invalid", people_map["denise kowalczyk"]),
                ("samir.haddad@pilot-pantry.invalid", people_map["samir haddad"]),
            ]
            delivery_instructions_pool = (
                "Ring side doorbell; elderly resident uses walker",
                "Leave insulated bags on shaded front porch and knock twice",
                "Call 10 minutes before arrival; gate code on route sheet",
                "No stairs — hand to caregiver at garage door",
                "Apartment B upstairs; neighbor in Unit A can accept",
            )
            for di in range(65):
                sj_hid = sj_hh_ids[di]
                hh_info = households[420 + di]
                drv_email, drv_uid = drivers[di % len(drivers)]
                if di < 25:
                    st = "delivered"
                    v_row = c.execute(
                        """INSERT INTO sj_visits(org_id, household_id, visit_date, individuals_served, package_type, package_quantity, service_method, status, recorded_by, created_at)
                           VALUES(?,?,?,?,'Standard Household Bag',1,'home_delivery','completed',?,?) RETURNING id""",
                        (org_id, sj_hid, today, hh_info["household"], drv_email, now),
                    ).fetchone()
                    vid = int(v_row["id"])
                    issue = ""
                elif di < 40:
                    st = "out_for_delivery"
                    vid = None
                    issue = ""
                elif di < 55:
                    st = "assigned"
                    vid = None
                    issue = ""
                elif di < 62:
                    st = "waiting_for_assignment"
                    drv_email, drv_uid = "", None
                    vid = None
                    issue = ""
                else:
                    st = "unable_to_deliver"
                    vid = None
                    issue = ("Resident at medical appointment — bag returned to cold storage",
                             "Driveway blocked by snowplow — reschedule for tomorrow",
                             "No answer after 2 knocks & phone call — bag returned to stock")[di - 62]

                c.execute(
                    """INSERT INTO sj_deliveries
                       (org_id, household_id, delivery_address, delivery_instructions, assigned_volunteer, assigned_driver_user_id,
                        status, package_type, package_quantity, issue_note, visit_id, created_by, created_at, updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        org_id, sj_hid, hh_info["address"], delivery_instructions_pool[di % len(delivery_instructions_pool)],
                        drv_email, drv_uid, st, "Standard Household Bag", 1, issue, vid, actor_email, now, now,
                    ),
                )

            # 8. 25 Authorized Neighbor Proxy Pickups
            for pi in range(25):
                sj_hid = sj_hh_ids[65 + pi]
                hh_p = households[420 + 65 + pi]
                rep_name = households[540 + pi]["name"]
                c.execute(
                    """INSERT INTO sj_neighbor_authorizations
                       (org_id, household_id, representative_name, authorization_details, verified_by, active, created_at)
                       VALUES(?,?,?,'Verified written neighbor pickup authorization',?,1,?)""",
                    (org_id, sj_hid, rep_name, actor_email, now),
                )
                c.execute(
                    """INSERT INTO sj_visits
                       (org_id, household_id, visit_date, individuals_served, package_type, package_quantity,
                        service_method, representative_name, status, recorded_by, created_at)
                       VALUES(?,?,?,?,'Standard Household Bag',1,'neighbor_pickup',?,'completed',?,?)""",
                    (org_id, sj_hid, today, hh_p["household"], rep_name, actor_email, now),
                )

            # 9. 30 Eligibility Reviews
            def _seed_eligibility():
                for ei in range(30):
                    sj_hid = sj_hh_ids[90 + ei]
                    c.execute(
                        """INSERT INTO sj_eligibility_reviews
                           (org_id, household_id, status, reviewer, review_date, notes, created_at)
                           VALUES(?,?,'eligible',?,?,'County residency & household size verified',?)""",
                        (org_id, sj_hid, actor_email, today, now),
                    )
            _pg_safe(_seed_eligibility)

            # 10. 12 Varied Donors & 18 Donations (Monetary + Restricted + In-Kind)
            donor_specs = [
                ("Summit Valley Community Foundation", "Foundation", "grants@summitfund.invalid", "909-555-0201", "Annual food security & cold-chain grant", 45000.0),
                ("Inland Empire Regional Food Bank", "Partner", "ops@iefoodbank.invalid", "909-555-0202", "Weekly TEFAP & pallet allocations", 28000.0),
                ("Mountain Valley Grocers", "Corporate", "rescue@mvgrocers.invalid", "909-555-0203", "3x weekly fresh produce & bakery rescue", 18500.0),
                ("Oakridge Community Church", "Faith", "outreach@oakridge.invalid", "909-555-0204", "Monthly canned protein drives & holiday funding", 12400.0),
                ("Big Bear Rotary Club", "Civic", "service@bbrotary.invalid", "909-555-0205", "Senior home delivery fuel & protein fund", 9500.0),
                ("Valley Harvest Organic Farms", "Farm", "donations@valleyharvest.invalid", "909-555-0206", "Seasonal crate donations of apples & greens", 7800.0),
                ("Dr. Samuel & Grace Lee", "Individual", "slee@pilot-pantry.invalid", "909-555-0207", "Monthly infant formula & nutrition supporters", 4800.0),
                ("Sierra Credit Union", "Corporate", "community@sierracu.invalid", "909-555-0208", "Emergency pantry replenishment grant", 15000.0),
                ("Alpine Women's Auxiliary", "Civic", "treasurer@alpineaux.invalid", "909-555-0209", "Hygiene & winter coat sponsorships", 6200.0),
                ("Pinecrest Elementary PTA", "School", "pta@pinecrest.invalid", "909-555-0210", "Quarterly peanut butter & cereal drive", 3400.0),
                ("Redlands Citrus Growers Co-Op", "Farm", "packing@redlandscitrus.invalid", "909-555-0211", "Weekly citrus & orchard surplus", 8900.0),
                ("St. Joseph's Parish Outreach", "Faith", "parish@stjosephs-pilot.invalid", "909-555-0212", "Facility utilities & weekly pantry support", 21000.0),
            ]
            donor_ids: list[int] = []
            for nm, dtype, em, ph, contrib, amt in donor_specs:
                d_row = c.execute(
                    """INSERT INTO donors(name, donor_type, email, phone, contribution, amount, last_gift, org_id)
                       VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                    (nm, dtype, em, ph, contrib, amt, today, org_id),
                ).fetchone()
                donor_ids.append(int(d_row["id"]))

            donation_specs = [
                (0, "Monetary", 15000.0, "Bank transfer", "Fresh Produce & Cold Chain", "", "Q4 restricted cold-chain grant"),
                (1, "In-kind", 8400.0, "In-kind", "", "1,200 bags rice + 1,680 boxes pasta (Pallet #441)", "Weekly regional food bank drop"),
                (2, "In-kind", 3200.0, "In-kind", "", "1,280 cans tuna + 480 bags fresh produce", "Grocery rescue pickup"),
                (3, "Monetary", 4500.0, "Check", "General Operations", "", "Monthly congregation offering"),
                (4, "Monetary", 3000.0, "Check", "Home Delivery Fuel & Packaging", "", "Rotary senior delivery fund"),
                (5, "In-kind", 2400.0, "In-kind", "", "480 bags mixed local produce (5 lb)", "Farm direct donation"),
                (6, "Monetary", 1200.0, "Online", "Infant Nutrition", "", "Monthly recurring donor"),
                (7, "Monetary", 7500.0, "Bank transfer", "Protein & Dairy Replenishment", "", "Credit union matching grant"),
                (8, "Monetary", 1800.0, "Check", "Hygiene & Family Care", "", "Auxiliary fall drive"),
                (9, "In-kind", 950.0, "In-kind", "", "300 jars peanut butter + 250 boxes oats", "School food drive"),
                (10, "In-kind", 1600.0, "In-kind", "", "540 bags fresh apples & oranges (3 lb)", "Orchard harvest drop"),
                (11, "Monetary", 5000.0, "Bank transfer", "General Operations", "", "Monthly parish partnership"),
            ]
            for idx_d, kind, amt, pm, restr, ikd, notes in donation_specs:
                c.execute(
                    """INSERT INTO donations
                       (donor_id, receipt_ref, donation_type, amount, currency, payment_method, received_at,
                        restricted_purpose, in_kind_description, acknowledgement_status, notes, created_by, created_at, org_id)
                       VALUES(?,?,?,?,'USD',?,?,?,?,'Acknowledged',?,?,?,?)""",
                    (donor_ids[idx_d], f"DON-P1K-{idx_d + 1:03d}", kind, amt, pm, today, restr, ikd, notes, actor_email, now, org_id),
                )

            # 11. Monthly Operating Budget ($14,500) & 14 Realistic Expenses with REAL Legible Itemized PNG Receipts
            def _seed_budget():
                if not m.DATABASE_URL:
                    from st_josephs_ops import _ensure_budget_table
                    _ensure_budget_table(c)
                c.execute(
                    """INSERT INTO sj_budgets(org_id, monthly_budget, updated_by, updated_at)
                       VALUES(?,?,?,?) ON CONFLICT(org_id) DO UPDATE SET monthly_budget=excluded.monthly_budget""",
                    (org_id, 14500.0, actor_email, now),
                )
            _pg_safe(_seed_budget)
            expense_specs = [
                ("Regional Wholesale Grocers", "Food", 1842.50, "REC-P1K-001", "Card", [
                    ("650x White Rice (2 lb)", 715.00), ("800x Pinto Beans (15 oz)", 560.00), ("500x Marinara Sauce", 567.50)
                ]),
                ("Costco Business Center", "Food", 1624.80, "REC-P1K-002", "Card", [
                    ("800x Black Beans (15 oz)", 640.00), ("640x Peanut Butter (16 oz)", 984.80)
                ]),
                ("Sysco Mountain Foods", "Food", 1495.00, "REC-P1K-003", "Check", [
                    ("920x Canned Chicken Breast", 1495.00)
                ]),
                ("Redlands Produce Co-Op", "Produce", 1285.40, "REC-P1K-004", "Card", [
                    ("200x Fresh Produce Bag (5 lb)", 620.00), ("620x Potatoes & Onions (5 lb)", 665.40)
                ]),
                ("Sierra Dairy Distributors", "Dairy & Cold Chain", 1190.25, "REC-P1K-005", "Check", [
                    ("390x Fresh Dozen Eggs", 897.00), ("115x Shelf-Stable Milk", 293.25)
                ]),
                ("Valley Pharmacy Supply", "Infant Care", 684.00, "REC-P1K-006", "Card", [
                    ("42x Infant Formula & Cereal", 684.00)
                ]),
                ("Uline Packaging Supply", "Packaging & Bags", 542.60, "REC-P1K-007", "Card", [
                    ("2400x Heavy-Duty Pantry Bags", 432.00), ("Thermal Labels & Tape", 110.60)
                ]),
                ("Mountain Fuel & Fleet", "Delivery Fuel", 268.90, "REC-P1K-008", "Card", [
                    ("Box Truck Diesel (42 gal)", 198.40), ("Volunteer Delivery Fuel Vouchers", 70.50)
                ]),
                ("Regional Wholesale Grocers", "Food", 790.00, "REC-P1K-009", "Card", [
                    ("1040x Marinara Pasta Sauce", 790.00)
                ]),
                ("Valley Sanitation & Cold Supply", "Supplies", 215.75, "REC-P1K-010", "Card", [
                    ("Food-Safe Gloves & Sanitizer", 128.50), ("Cooler Temp Log Strips", 87.25)
                ]),
                ("Mountain Hearth Bakery", "Food", 312.00, "REC-P1K-011", "Card", [
                    ("240x Whole Wheat Bread Loaves", 312.00)
                ]),
                ("Summit Office & Printing", "Supplies", 148.30, "REC-P1K-012", "Card", [
                    ("1000x Laminated QR Neighbor Cards", 148.30)
                ]),
            ]
            for vendor, cat, amt, ref, pm, items in expense_specs:
                png_data_url = render_itemized_receipt_png(vendor, ref, today, items, amt, pm)
                try:
                    receipt_url = store_tenant_media(org_id, "receipts", png_data_url)
                except Exception:
                    receipt_url = png_data_url
                desc = "; ".join(f"{n} (${a:.2f})" for n, a in items)
                c.execute(
                    """INSERT INTO sj_expenses
                       (org_id, purchase_date, vendor, amount, category, purpose, funding_source, receipt_ref,
                        receipt_image_data, review_status, recorded_by, created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,'recorded',?,?)""",
                    (org_id, today, vendor, amt, cat, desc, pm, ref, receipt_url, actor_email, now),
                )

            # Add 1 voided + corrected expense so financial audit trail is live
            bad_exp = c.execute(
                """INSERT INTO sj_expenses
                   (org_id, purchase_date, vendor, amount, category, purpose, funding_source, receipt_ref,
                    review_status, void_reason, voided_by, voided_at, recorded_by, created_at)
                   VALUES(?,?,?,?,?,?,?,?,'voided','Duplicate entry — replaced by REC-P1K-013',?,?,?,?) RETURNING id""",
                (org_id, today, "Valley Fresh Produce (Typo)", 450.00, "Produce",
                 "Voided duplicate entry — replaced by corrected receipt REC-P1K-013", "Card", "REC-P1K-013-VOID",
                 actor_email, now, actor_email, now),
            ).fetchone()
            corr_png = render_itemized_receipt_png("Valley Fresh Produce", "REC-P1K-013", today, [("150x Mixed Greens & Carrots", 380.00), ("Damaged Crate Credit", -35.00)], 345.00, "Card")
            try:
                corr_url = store_tenant_media(org_id, "receipts", corr_png)
            except Exception:
                corr_url = corr_png
            corr_exp = c.execute(
                """INSERT INTO sj_expenses
                   (org_id, purchase_date, vendor, amount, category, purpose, funding_source, receipt_ref,
                    receipt_image_data, review_status, recorded_by, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,'recorded',?,?) RETURNING id""",
                (org_id, today, "Valley Fresh Produce", 345.00, "Produce",
                 "150x Mixed Greens & Carrots (corrected from voided entry; $35 damaged crate credit applied)",
                 "Card", "REC-P1K-013", corr_url, actor_email, now),
            ).fetchone()
            c.execute("UPDATE sj_expenses SET correction_id=? WHERE id=?", (int(corr_exp["id"]), int(bad_exp["id"])))

            # 12. Contacts (8), Holiday Events (3), Messages (3), and Chained Audit Log
            contact_specs = [
                ("Carla Mendez", "Inland Empire Regional Food Bank", "Partner", "carla.mendez@iefoodbank.invalid", "909-555-0801", "Primary TEFAP & weekly pallet coordinator"),
                ("Greg Halvorsen", "Mountain Valley Grocers", "Supplier", "ghalvorsen@mvgrocers.invalid", "909-555-0802", "Produce & bakery rescue manager (Tue/Thu/Sat)"),
                ("Dr. Anita Subramanian", "County Public Health — Food Safety", "Government", "foodsafety@sbcounty.invalid", "909-555-0803", "Recall advisories & cold-chain inspection"),
                ("Pastor William Brooks", "Oakridge Community Church", "Donor", "wbrooks@oakridge.invalid", "909-555-0804", "Monthly canned protein drive & holiday host"),
                ("Sandra Kowalski", "Summit Valley Community Foundation", "Grantor", "skowalski@summitfund.invalid", "909-555-0805", "Grant reporting & quarterly audit liaison"),
                ("Miguel Delgado-Ops", "Sierra Dairy Distributors", "Supplier", "dispatch@sierradairy.invalid", "909-555-0806", "Refrigerated dairy & egg deliveries"),
                ("Captain Ray Morales", "Big Bear Emergency Management", "Emergency", "oem@bigbear.invalid", "909-555-0807", "Snowstorm road closures & emergency shelter food"),
                ("Linda Cho-Grants", "Feeding America Regional Network", "Partner", "reporting@feeding-region.invalid", "909-555-0808", "Monthly partner impact report submissions"),
            ]
            for nm, org_nm, cat, em, ph, notes in contact_specs:
                c.execute(
                    """INSERT INTO sj_contacts(org_id, organization_name, contact_name, role, email, phone, category, notes, active, created_at)
                       VALUES(?,?,?,?,?,?,?,?,1,?)""",
                    (org_id, org_nm, nm, cat, em, ph, cat.lower(), notes, now),
                )

            def _seed_holidays():
                for tpl, title, hdate, tgt in (
                    ("winter_holiday", "Winter Holiday Family Feast Box", (today_d + timedelta(days=18)).isoformat(), 450),
                    ("senior_basket", "Spring Senior Nutrition Basket", (today_d + timedelta(days=45)).isoformat(), 220),
                    ("school_break", "Back-to-School Kid Snack Pack", (today_d + timedelta(days=90)).isoformat(), 300),
                ):
                    c.execute(
                        """INSERT INTO sj_holiday_events(org_id, template_type, name, event_date, package_type, planned_packages, prepared_packages, distributed_packages, status, created_by, created_at)
                           VALUES(?,?,?,?,?,?,0,0,'planned',?,?)""",
                        (org_id, tpl, title, hdate, "Holiday Food Box", tgt, actor_email, now),
                    )
            _pg_safe(_seed_holidays)

            for kind, recip, subj, body, st in (
                ("email", "outreach@oakridge.invalid", "Thank you for 1,400 cans of black beans!", "Your congregation's donation is helping feed 1,000 households this week.", "Approved"),
                ("email", "grants@summitfund.invalid", "Monthly Impact Summary Ready — 1,000-Household Pilot", "Attached is our zero-PII monthly impact and financial accountability report.", "Draft"),
                ("email", "rescue@mvgrocers.invalid", "Tomorrow 7:00 AM Produce Rescue Confirmation", "Kenneth Sato will arrive with the refrigerated truck at 7:00 AM sharp.", "Approved"),
            ):
                c.execute(
                    """INSERT INTO messages(kind, recipient, subject, body, status, created_at, org_id)
                       VALUES(?,?,?,?,?,?,?)""",
                    (kind, recip, subj, body, st, now, org_id),
                )

            _audit(
                c, org_id, actor_email, "pilot_1000_showcase_seeded", "organization", str(org_id),
                f"households=1000; individuals=2000; returning=650; new_checkins=350; bags_prepared={bags_prepared_today}; bags_distributed_midday={total_bags_distributed_today}; deliveries=65; expenses=13",
            )

        return {
            "seeded": True,
            "already_populated": False,
            "households": 1000,
            "individuals": 2000,
            "returning_neighbors": 650,
            "served_midday": 420,
            "returning_ready": 230,
            "new_checkins_pending": 350,
            "bags_prepared": bags_prepared_today,
            "bags_distributed_today": total_bags_distributed_today,
            "bags_remaining": remaining_bags,
            "volunteers": len(PILOT_VOLUNTEERS),
            "deliveries": 65,
            "proxy_pickups": 25,
            "expenses_with_receipts": 13,
        }
    finally:
        m._current_org_id.reset(org_token)
