"""Realistic nonprofit operations simulation for Harborlight.

Populates a running Harborlight instance via its real HTTP API so that
every workflow timeline, inventory reservation, shift roster, donor ledger,
referral, communication draft, and SHA-256 audit chain entry is authentic.

Usage:
    python scripts/simulate_nonprofit.py
    python scripts/simulate_nonprofit.py --live --interval 10
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar


class HarborlightClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.cookies = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies)
        )
        self.csrf_token = ""

    def request(self, method: str, path: str, payload: dict | None = None) -> dict | list | None:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if method.upper() in {"POST", "PUT", "PATCH", "DELETE"} and self.csrf_token:
            headers["X-CSRF-Token"] = self.csrf_token
        req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        try:
            with self.opener.open(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"{method} {path} -> HTTP {exc.code}: {body}") from exc

    def demo_login(self) -> dict:
        res = self.request("POST", "/api/auth/demo-login", {})
        assert isinstance(res, dict)
        self.csrf_token = res.get("csrf_token", "")
        return res


def today_str(offset_days: int = 0) -> str:
    return (dt.date.today() + dt.timedelta(days=offset_days)).isoformat()


def run_simulation(client: HarborlightClient) -> None:
    print("1. Signing into Harborlight workspace (demo admin)...")
    me = client.demo_login()
    print(f"   Authenticated as {me.get('email')} ({me.get('role')})")

    # 1. Staff & Volunteers
    print("2. Adding pantry staff and active volunteers...")
    people_specs = [
        {
            "name": "Elena Vance",
            "role": "Pantry Director",
            "email": "elena.vance@harborlight-demo.org",
            "phone": "555-0141",
            "availability": "Mon-Fri 8:00-17:00",
            "skills": "Operations, donor relations, case escalation",
        },
        {
            "name": "Marcus Chen",
            "role": "Intake Coordinator",
            "email": "marcus.chen@harborlight-demo.org",
            "phone": "555-0142",
            "availability": "Tue-Sat 9:00-16:00",
            "skills": "Case triage, benefits navigation, Mandarin",
        },
        {
            "name": "Sofia Ramirez",
            "role": "Bilingual Outreach Lead",
            "email": "sofia.ramirez@harborlight-demo.org",
            "phone": "555-0143",
            "availability": "Mon-Thu 10:00-18:00",
            "skills": "Spanish, family intake, community referrals",
        },
        {
            "name": "David Okafor",
            "role": "Warehouse & Cold-Chain Lead",
            "email": "david.okafor@harborlight-demo.org",
            "phone": "555-0144",
            "availability": "Mon-Fri 7:30-15:30",
            "skills": "Inventory control, food safety, forklift",
        },
        {
            "name": "Hannah Brooks",
            "role": "Volunteer Driver",
            "email": "hannah.brooks@harborlight-demo.org",
            "phone": "555-0145",
            "availability": "Wed & Sat mornings",
            "skills": "Homebound delivery, grocery rescue",
        },
    ]
    existing_people = {p["name"]: p for p in client.request("GET", "/api/people")}
    people: dict[str, dict] = dict(existing_people)
    for spec in people_specs:
        if spec["name"] not in people:
            created = client.request("POST", "/api/people", spec)
            people[spec["name"]] = created
            print(f"   + Team member: {spec['name']} ({spec['role']})")

    # 2. Pantry Inventory
    print("3. Stocking pantry inventory and recording recent movements...")
    inventory_specs = [
        {
            "name": "Family Pantry Food Box (3-Day)",
            "category": "Food",
            "quantity": 42,
            "unit": "boxes",
            "reorder_at": 15,
            "location": "Dry Storage A1",
        },
        {
            "name": "Fresh Local Produce Share",
            "category": "Produce",
            "quantity": 18,
            "unit": "crates",
            "reorder_at": 10,
            "location": "Walk-In Cooler B2",
        },
        {
            "name": "Infant Formula & Diaper Pack",
            "category": "Infant Care",
            "quantity": 6,
            "unit": "packs",
            "reorder_at": 10,
            "location": "Family Care Shelf C1",
        },
        {
            "name": "Winter Coat & Thermal Blanket Kit",
            "category": "Clothing",
            "quantity": 9,
            "unit": "kits",
            "reorder_at": 12,
            "location": "Seasonal Rack D3",
        },
        {
            "name": "Household Hygiene & Personal Care Kit",
            "category": "Hygiene",
            "quantity": 28,
            "unit": "kits",
            "reorder_at": 10,
            "location": "Dry Storage A4",
        },
        {
            "name": "Long-Grain Rice & Dried Beans (10lb)",
            "category": "Staples",
            "quantity": 54,
            "unit": "bags",
            "reorder_at": 20,
            "location": "Bulk Pallet A2",
        },
    ]
    existing_inv = {i["name"]: i for i in client.request("GET", "/api/inventory")}
    inventory: dict[str, dict] = dict(existing_inv)
    for spec in inventory_specs:
        if spec["name"] not in inventory:
            created = client.request("POST", "/api/inventory", spec)
            inventory[spec["name"]] = created
            print(f"   + Inventory: {spec['name']} ({spec['quantity']} {spec['unit']})")

    # Record a realistic grocery rescue receipt
    produce = inventory["Fresh Local Produce Share"]
    client.request(
        "POST",
        f"/api/inventory/{produce['id']}/movement",
        {
            "delta": 8,
            "reason": "Pacific Fresh Grocers morning rescue",
            "note": "Leafy greens, apples, carrots, and squash inspected at 41F.",
        },
    )

    # 3. External Service Providers
    print("4. Registering community partner providers...")
    provider_specs = [
        {
            "name": "Cascade Energy Assistance (LIHEAP)",
            "contact_name": "Jordan Blake",
            "contact_email": "referrals@cascade-energy-demo.org",
            "phone": "555-0210",
            "website": "https://cascade-energy-demo.org",
            "services": "Utility bill assistance, winter shutoff protection",
            "service_areas": "Metro County & Harbor District",
            "eligibility": "Household income <= 200% FPL; recent utility notice",
            "referral_instructions": "Send referral summary via secure partner portal or phone.",
        },
        {
            "name": "County WIC & SNAP Navigation Center",
            "contact_name": "Alicia Gomez",
            "contact_email": "wic-nav@county-demo.org",
            "phone": "555-0215",
            "website": "https://county-wic-demo.org",
            "services": "WIC enrollment, SNAP recertification, infant nutrition",
            "service_areas": "Countywide",
            "eligibility": "Families with children under 5 or income-qualified households",
            "referral_instructions": "Warm handoff by phone Tue-Fri 9am-4pm.",
        },
        {
            "name": "SafeHarbor Housing Stability Clinic",
            "contact_name": "Trevor Mills",
            "contact_email": "intake@safeharbor-demo.org",
            "phone": "555-0222",
            "website": "https://safeharbor-demo.org",
            "services": "Eviction prevention, emergency rental mediation",
            "service_areas": "Harbor & Eastside zip codes",
            "eligibility": "Tenants facing arrears or 14-day notice",
            "referral_instructions": "Email non-sensitive case ref to schedule clinic slot.",
        },
    ]
    existing_providers = {p["name"]: p for p in client.request("GET", "/api/providers")}
    providers: dict[str, dict] = dict(existing_providers)
    for spec in provider_specs:
        if spec["name"] not in providers:
            created = client.request("POST", "/api/providers", spec)
            providers[spec["name"]] = created
            print(f"   + Provider: {spec['name']}")

    # 4. Assistance Requests across full lifecycle
    print("5. Creating realistic assistance intake cases and advancing workflows...")
    existing_reqs = {r["name"]: r for r in client.request("GET", "/api/requests")}

    # Case A: Fulfilled end-to-end
    if "Maya & Jordan Alvarez" not in existing_reqs:
        req_a = client.request(
            "POST",
            "/api/requests",
            {
                "name": "Maya & Jordan Alvarez",
                "need": "Food",
                "household": 4,
                "urgency": "Urgent",
                "phone": "555-0301",
                "email": "alvarez.family@example.org",
                "notes": "Two school-age children; temporary gap between paychecks. Requested shelf-stable food box and fresh produce.",
            },
        )
        rid = req_a["id"]
        client.request("POST", f"/api/requests/{rid}/assign", {"person_id": people["Marcus Chen"]["id"]})
        client.request("PATCH", f"/api/requests/{rid}", {"status": "In review"})
        client.request(
            "POST",
            f"/api/requests/{rid}/assessment",
            {
                "result": "Approved",
                "notes": "Verified household of 4 in Harbor District. Cleared for 2 pantry boxes + 1 fresh produce share.",
            },
        )
        client.request("PATCH", f"/api/requests/{rid}", {"status": "Ready"})
        client.request(
            "POST",
            f"/api/requests/{rid}/allocations",
            {"item_id": inventory["Family Pantry Food Box (3-Day)"]["id"], "quantity": 2},
        )
        client.request(
            "POST",
            f"/api/requests/{rid}/allocations",
            {"item_id": inventory["Fresh Local Produce Share"]["id"], "quantity": 1},
        )
        client.request(
            "POST",
            f"/api/requests/{rid}/fulfill",
            {
                "note": "Picked up at front pantry window at 10:40 AM. Provided 2 family food boxes and 1 fresh produce share.",
                "service_only": False,
            },
        )
        print(f"   + Fulfilled case: {req_a['ref']} (Maya & Jordan Alvarez)")

    # Case B: Ready for afternoon pickup with reserved inventory
    if "Robert Kim" not in existing_reqs:
        req_b = client.request(
            "POST",
            "/api/requests",
            {
                "name": "Robert Kim",
                "need": "Clothing & Food",
                "household": 2,
                "urgency": "Urgent",
                "phone": "555-0302",
                "email": "r.kim@example.org",
                "notes": "Senior household needing warm winter coat kit and weekly pantry box for afternoon pickup.",
            },
        )
        rid = req_b["id"]
        client.request("POST", f"/api/requests/{rid}/assign", {"person_id": people["Sofia Ramirez"]["id"]})
        client.request("PATCH", f"/api/requests/{rid}", {"status": "In review"})
        client.request(
            "POST",
            f"/api/requests/{rid}/assessment",
            {
                "result": "Approved",
                "notes": "Confirmed pickup window today 3:00-4:30 PM. Reserved coat kit and pantry box.",
            },
        )
        client.request("PATCH", f"/api/requests/{rid}", {"status": "Ready"})
        client.request(
            "POST",
            f"/api/requests/{rid}/allocations",
            {"item_id": inventory["Winter Coat & Thermal Blanket Kit"]["id"], "quantity": 1},
        )
        client.request(
            "POST",
            f"/api/requests/{rid}/allocations",
            {"item_id": inventory["Family Pantry Food Box (3-Day)"]["id"], "quantity": 1},
        )
        print(f"   + Ready case: {req_b['ref']} (Robert Kim — items reserved)")

    # Case C: In review + External Referral to Cascade Energy Assistance
    if "Priya Patel" not in existing_reqs:
        req_c = client.request(
            "POST",
            "/api/requests",
            {
                "name": "Priya Patel",
                "need": "Utilities & Food",
                "household": 3,
                "urgency": "Urgent",
                "phone": "555-0303",
                "email": "priya.patel@example.org",
                "notes": "Received winter electric shutoff notice; also needs pantry staples for family of 3.",
            },
        )
        rid = req_c["id"]
        client.request("POST", f"/api/requests/{rid}/assign", {"person_id": people["Marcus Chen"]["id"]})
        client.request("PATCH", f"/api/requests/{rid}", {"status": "In review"})
        ref = client.request(
            "POST",
            f"/api/requests/{rid}/referrals",
            {
                "provider_id": providers["Cascade Energy Assistance (LIHEAP)"]["id"],
                "follow_up_at": today_str(2),
                "notes": "Coordinating emergency LIHEAP winter protection intake.",
            },
        )
        client.request(
            "PATCH",
            f"/api/referrals/{ref['id']}",
            {"status": "Sent", "referral_method": "Phone"},
        )
        client.request(
            "POST",
            f"/api/referrals/{ref['id']}/follow-ups",
            {
                "follow_up_at": today_str(2),
                "channel": "Phone",
                "notes": "Confirm LIHEAP application appointment with Cascade Energy.",
            },
        )
        print(f"   + In review + Referral: {req_c['ref']} (Priya Patel -> Cascade Energy)")

    # Case D & E: New intakes awaiting triage
    new_intakes = [
        {
            "name": "Devon Carter",
            "need": "Infant Care & Food",
            "household": 5,
            "urgency": "Urgent",
            "phone": "555-0304",
            "email": "d.carter@example.org",
            "notes": "Newborn at home; urgently needs infant formula, size 2 diapers, and family groceries.",
        },
        {
            "name": "Lucia Morales",
            "need": "Food",
            "household": 2,
            "urgency": "Standard",
            "phone": "555-0305",
            "email": "lucia.morales@example.org",
            "notes": "Spanish-speaking household requesting weekly produce share and rice/beans.",
        },
    ]
    for spec in new_intakes:
        if spec["name"] not in existing_reqs:
            created = client.request("POST", "/api/requests", spec)
            print(f"   + New intake: {created['ref']} ({spec['name']})")

    # 5. Volunteer Shifts & Roster
    print("6. Scheduling volunteer shifts and checking in today's team...")
    existing_shifts = {s["title"]: s for s in client.request("GET", "/api/shifts")}
    shift_specs = [
        {
            "title": "Morning Pantry Distribution",
            "shift_date": today_str(0),
            "start_time": "09:00",
            "end_time": "12:30",
            "location": "Main Harborlight Pantry",
            "capacity": 5,
            "required_skills": "Intake, bagging, bilingual welcome",
        },
        {
            "title": "Cold-Chain Receiving & Sorting",
            "shift_date": today_str(1),
            "start_time": "08:00",
            "end_time": "11:00",
            "location": "Warehouse Loading Bay",
            "capacity": 4,
            "required_skills": "Food safety, lifting",
        },
        {
            "title": "Saturday Mobile Pantry Route",
            "shift_date": today_str(4),
            "start_time": "10:00",
            "end_time": "14:00",
            "location": "Eastside Community Center",
            "capacity": 6,
            "required_skills": "Driving, client support",
        },
    ]
    shifts: dict[str, dict] = dict(existing_shifts)
    for spec in shift_specs:
        if spec["title"] not in shifts:
            created = client.request("POST", "/api/shifts", spec)
            shifts[spec["title"]] = created
            print(f"   + Shift: {spec['title']} ({spec['shift_date']})")

    morning = shifts["Morning Pantry Distribution"]
    existing_assignments = client.request("GET", f"/api/shifts/{morning['id']}/assignments")
    assigned_ids = {a["person_id"] for a in existing_assignments}
    for pname, target_status in [
        ("Marcus Chen", "Checked in"),
        ("Sofia Ramirez", "Checked in"),
        ("David Okafor", "Confirmed"),
    ]:
        pid = people[pname]["id"]
        if pid not in assigned_ids:
            asgn = client.request(
                "POST", f"/api/shifts/{morning['id']}/assignments", {"person_id": pid}
            )
            client.request("PATCH", f"/api/shift-assignments/{asgn['id']}", {"status": "Confirmed"})
            if target_status == "Checked in":
                client.request(
                    "PATCH", f"/api/shift-assignments/{asgn['id']}", {"status": "Checked in"}
                )

    # 6. Donors & Donation Ledger
    print("7. Recording community donors and gift ledger...")
    existing_donors = {d["name"]: d for d in client.request("GET", "/api/donors")}
    donor_specs = [
        {
            "name": "Harborview Community Foundation",
            "donor_type": "Foundation",
            "email": "grants@harborview-demo.org",
            "phone": "555-0401",
            "contribution": "Annual Winter Relief & Nutrition Grant",
            "amount": 15000,
            "last_gift": today_str(-5),
        },
        {
            "name": "Pacific Fresh Grocers",
            "donor_type": "Corporate",
            "email": "community@pacificfresh-demo.org",
            "phone": "555-0402",
            "contribution": "Twice-weekly fresh produce and dairy rescue",
            "amount": 4800,
            "last_gift": today_str(-1),
        },
        {
            "name": "Dr. Samuel & Grace Lee",
            "donor_type": "Individual",
            "email": "s.lee@example.org",
            "phone": "555-0403",
            "contribution": "Monthly sustaining household donors",
            "amount": 1250,
            "last_gift": today_str(-2),
        },
    ]
    for spec in donor_specs:
        if spec["name"] not in existing_donors:
            donor = client.request("POST", "/api/donors", spec)
            existing_donors[spec["name"]] = donor
            print(f"   + Donor: {spec['name']}")
            if spec["name"] == "Harborview Community Foundation":
                gift = client.request(
                    "POST",
                    f"/api/donors/{donor['id']}/donations",
                    {
                        "donation_type": "Monetary",
                        "amount": 15000,
                        "currency": "USD",
                        "payment_method": "Bank transfer",
                        "received_at": today_str(-5),
                        "restricted_purpose": "Winter Relief Food & Coats",
                        "notes": "Q4 grant disbursement",
                    },
                )
                client.request(
                    "PATCH",
                    f"/api/donations/{gift['id']}/acknowledgement",
                    {
                        "status": "Acknowledged",
                        "note": "Signed grant acknowledgement letter emailed by Elena Vance.",
                    },
                )
            elif spec["name"] == "Dr. Samuel & Grace Lee":
                client.request(
                    "POST",
                    f"/api/donors/{donor['id']}/donations",
                    {
                        "donation_type": "Monetary",
                        "amount": 1250,
                        "currency": "USD",
                        "payment_method": "Online",
                        "received_at": today_str(-2),
                        "notes": "Year-end matching campaign gift (pending thank-you note).",
                    },
                )

    # 7. Communications & Consent
    print("8. Creating communication drafts and recording verified opt-in consent...")
    existing_msgs = {m["subject"] for m in client.request("GET", "/api/messages")}
    if "Saturday Mobile Pantry — Volunteer Briefing" not in existing_msgs:
        msg1 = client.request(
            "POST",
            "/api/messages/drafts",
            {
                "kind": "Volunteer update",
                "recipient": "hannah.brooks@harborlight-demo.org",
                "subject": "Saturday Mobile Pantry — Volunteer Briefing",
                "body": "Hi Hannah, thank you for driving the Eastside Mobile Pantry route this Saturday at 10:00 AM. Loading begins at 9:30 AM at the main bay.",
            },
        )
        client.request("POST", f"/api/messages/{msg1['id']}/approve", {})
        print("   + Approved volunteer briefing message")

    if "Thank you for supporting Harborlight Pantry" not in existing_msgs:
        client.request(
            "POST",
            "/api/messages/drafts",
            {
                "kind": "Donor thank-you",
                "recipient": "s.lee@example.org",
                "subject": "Thank you for supporting Harborlight Pantry",
                "body": "Dear Dr. Samuel and Grace Lee, thank you for your generous $1,250 year-end gift. Your support keeps our shelves stocked with fresh produce and infant essentials.",
            },
        )
        print("   + Drafted donor thank-you message (awaiting approval)")

    client.request(
        "POST",
        "/api/admin/communications/consent",
        {
            "recipient": "hannah.brooks@harborlight-demo.org",
            "status": "opted_in",
            "consent_source": "Volunteer onboarding form signed 2026-11-12",
            "verified": True,
        },
    )

    print("\nSimulation complete! Refresh http://127.0.0.1:8000 to explore the live nonprofit workspace.")


def run_live_loop(client: HarborlightClient, interval: int) -> None:
    print(f"\nEntering live operations mode (new activity every {interval}s; Ctrl+C to stop)...")
    sample_names = [
        ("Carlos Mendoza", "Food", 3, "Standard", "Weekly produce & pantry staples."),
        ("Amina Hassan", "Infant Care & Food", 4, "Urgent", "Needs diapers and family food box."),
        ("Evelyn Foster", "Food", 1, "Standard", "Senior homebound pantry delivery request."),
        ("Noah Jenkins", "Clothing & Food", 2, "Urgent", "Warm blankets and shelf-stable meals."),
    ]
    idx = 0
    while True:
        time.sleep(interval)
        name, need, hh, urgency, notes = sample_names[idx % len(sample_names)]
        tag = dt.datetime.now().strftime("%H:%M")
        created = client.request(
            "POST",
            "/api/requests",
            {
                "name": f"{name} ({tag})",
                "need": need,
                "household": hh,
                "urgency": urgency,
                "phone": f"555-09{random.randint(10, 99)}",
                "email": f"neighbor{idx}@example.org",
                "notes": notes,
            },
        )
        print(f"   [LIVE {tag}] New intake recorded: {created['ref']} — {name} ({urgency})")
        idx += 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Simulate a live nonprofit using Harborlight.")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Base URL of Harborlight")
    parser.add_argument("--live", action="store_true", help="Keep generating live intakes periodically")
    parser.add_argument("--interval", type=int, default=12, help="Seconds between live events")
    args = parser.parse_args()

    client = HarborlightClient(args.url)
    run_simulation(client)
    if args.live:
        run_live_loop(client, args.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
