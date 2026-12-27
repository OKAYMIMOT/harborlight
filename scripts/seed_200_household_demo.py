"""Populate a running Harborlight Preview Live Demo with 200 fictional households
(General Household Bags only) + 2 roles (Admin & Volunteer) + full inventory,
donors, budget, receipts, shifts, and home deliveries.
"""
from __future__ import annotations

import base64
import struct
import sys
import zlib
from datetime import date, timedelta

import httpx

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"

FIRST_NAMES = [
    "Joe", "Jolene", "Joseph", "Rosa", "David", "Amina", "Carlos", "Evelyn",
    "Samuel", "Nadia", "Robert", "Mei", "Fatima", "Thomas", "Lucia", "Daniel",
    "Grace", "Hector", "Miriam", "Kenneth", "Priya", "Arthur", "Sofia", "Walter",
    "Layla", "George", "Carmen", "Eugene", "Hannah", "Victor", "Yuki", "Frank",
    "Aisha", "Raymond", "Beatriz", "Harold", "Zainab", "Albert", "Teresa", "Clarence",
    "Renee", "Oscar", "Naomi", "Leonard", "Ingrid", "Felix", "Marisol", "Bernard",
    "Doris", "Mateo", "Farah", "Stanley", "Dolores", "Caleb", "Sonia", "Howard",
    "Amara", "Edwin", "Patricia", "Omar", "Lillian", "Jorge", "Keiko", "Norman",
]
LAST_NAMES = [
    "Dirt", "Carter", "Rivera", "Alvarez", "Holloway", "Hassan", "Mendoza", "Okafor",
    "Kowalski", "Bennett", "Chen", "Mansour", "Whitaker", "Delgado", "Kim", "Sullivan",
    "Vargas", "Goldstein", "Fletcher", "Nair", "Gomez", "Bauer", "Crawford", "Reyes",
    "Morales", "Sato", "Jenkins", "Diallo", "Castillo", "Peterson", "Ibrahim", "Cruz",
    "Novak", "Ortiz", "Patel", "Graham", "Serrano", "Miller", "Diaz", "Nguyen",
    "Keller", "Ramos", "Berg", "Navarro", "Flores", "Hayes", "Chavez", "Rossi",
    "Malik", "Cooper", "Vega", "Dawson", "Silva", "Reed", "Mensah", "Garza",
    "Walsh", "Farooq", "Bryant", "Salazar", "Tanaka", "Boyd", "Fuentes", "Cohen",
]
MIDDLE = ["A.", "B.", "C.", "D."]
ZIPS = ["92315", "92314", "92386", "92333"]
SIZES = [3, 2, 4, 4, 3, 5, 2, 1, 4, 3, 2, 6, 3, 4, 2, 5]


def _receipt_png() -> str:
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


def main():
    today = date.today().isoformat()
    exp_good = (date.today() + timedelta(days=180)).isoformat()
    exp_urgent = (date.today() + timedelta(days=2)).isoformat()
    exp_past = (date.today() - timedelta(days=4)).isoformat()

    c = httpx.Client(base_url=BASE_URL, timeout=25.0)
    r = c.post("/api/auth/demo-login", json={})
    r.raise_for_status()
    csrf = c.get("/api/auth/me").json()["csrf_token"]
    h = {"X-CSRF-Token": csrf}

    # Ensure Volunteer test account exists (2-role model: Admin + Volunteer)
    c.post("/api/admin/users", headers=h, json={"email": "volunteer@harborlight.local", "password": "Volunteer-2026!", "role": "staff"})
    c.post("/api/st-josephs/roles", headers=h, json={"user_email": "volunteer@harborlight.local", "role": "intake_staff"})

    # Seed General Household Bags & pantry staples (donated + purchased + expired/quarantined for safety testing)
    inv_existing = {i["name"].lower(): i for i in c.get("/api/inventory").json()}
    if "standard household bag" not in inv_existing:
        c.post("/api/inventory", headers=h, json={"name": "Standard Household Bag", "category": "Prepared Bags", "quantity": 450, "unit": "bags", "reorder_at": 40, "location": "Pantry"})
    for nm, cat, src, vendor, qty, unit, exp, st in [
        ("Canned Black Beans", "canned", "donated", "Oakridge Community Church", 400, "cans", exp_good, "accepted"),
        ("Long-Grain White Rice", "grains", "purchased", "Costco Wholesale", 300, "bags", exp_good, "accepted"),
        ("Fresh Produce Pack", "produce", "donated", "Mountain Valley Grocers", 80, "bags", exp_urgent, "accepted"),
        ("Expired Milk Cartons (Blocked)", "dairy", "donated", "Mountain Valley Grocers", 10, "cartons", exp_past, "accepted"),
        ("Damaged Soup Cans (Quarantined)", "canned", "donated", "Oakridge Community Church", 12, "cans", exp_good, "quarantined"),
    ]:
        c.post("/api/st-josephs/inventory/receive", headers=h, json={"item_name": nm, "category": cat, "source_type": src, "donor_or_vendor": vendor, "quantity": qty, "unit": unit, "use_by_date": exp, "inspection_status": st})

    # Monthly operating budget + 4 receipts with photos
    c.put("/api/st-josephs/expenses/budget", headers=h, json={"monthly_budget": 2500.0})
    png = _receipt_png()
    if len(c.get("/api/st-josephs/expenses").json().get("expenses", [])) < 4:
        for vendor, amt, cat, purpose, img, ref in [
            ("Costco Wholesale", 642.85, "food_purchase", "Bulk rice, beans, canned staples for General Bags", png, "COSTCO-88412"),
            ("Stater Bros. Market", 218.40, "food_purchase", "Pantry staples restock", png, "STATER-22190"),
            ("Valley Produce Co-op", 134.50, "produce", "Fresh apples, carrots, potatoes", png, "VPC-0911"),
            ("Uline Packaging", 89.25, "supplies", "Kraft pantry bags (500 count)", "", ""),
        ]:
            c.post("/api/st-josephs/expenses", headers=h, json={"vendor": vendor, "amount": amt, "purchase_date": today, "category": cat, "purpose": purpose, "receipt_ref": ref, "receipt_image_data": img})

    # Populate up to 200 unique fictional households (General Household Bag ONLY)
    existing_reqs = c.get("/api/requests").json()
    existing_names = {str(x.get("name") or "").strip().lower() for x in existing_reqs}
    added = 0
    for idx in range(200):
        fn = FIRST_NAMES[idx % len(FIRST_NAMES)]
        ln = LAST_NAMES[(idx + (idx // len(FIRST_NAMES)) * 7) % len(LAST_NAMES)]
        cyc = idx // len(FIRST_NAMES)
        name = f"{fn} {ln}" if cyc == 0 else f"{fn} {MIDDLE[cyc]} {ln}"
        if name.lower() in existing_names:
            continue
        sz = SIZES[idx % len(SIZES)]
        zc = ZIPS[idx % len(ZIPS)]
        resp = c.post(
            "/api/requests",
            headers=h,
            json={
                "name": name,
                "need": "General Household Bag",
                "household": sz,
                "urgency": "Urgent" if idx % 18 == 0 else "Standard",
                "phone": f"555-{4000 + idx:04d}",
                "email": f"demo{idx + 1}@fictional.test",
                "notes": f"ZIP {zc} · General Household Bag",
            },
        )
        if resp.status_code in (200, 201):
            added += 1
            existing_names.add(name.lower())

    total_reqs = len(c.get("/api/requests").json())
    total_people = sum(int(x.get("household") or 1) for x in c.get("/api/requests").json())
    print(f"DEMO_SEED_COMPLETE: added={added}, total_households={total_reqs}, total_people={total_people}", flush=True)


if __name__ == "__main__":
    main()
