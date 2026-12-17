"""PR 1.32 (PR D5): Demo environment and resettable fictional dataset.

Provides a safe, repeatable, offline-capable demonstration environment for the
Big Bear pantry director with:
- 100% fabricated fictional households, requests, stock, donations, volunteers,
  community partners, and distributions.
- Role-specific demo accounts with documented non-production credential handling.
- Guarded one-command / API reset that refuses to run in non-demo or production
  environments and never touches non-demo organization data.
- Guided 5-step walkthrough (household journey, donation-to-inventory journey,
  distribution, low-stock exception, and deterministic director report).
- Prominent demo labeling and visible known limitations.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

router = APIRouter(prefix="/api/demo", tags=["demo-environment"])
ui_router = APIRouter(tags=["demo-environment-ui"])

DEMO_ORG_SLUG = "big-bear-demo-pantry"
DEMO_ORG_NAME = "[DEMO] Big Bear Valley Community Pantry"
DEMO_EMAIL_DOMAIN = "demo.harborlight.invalid"
DEMO_BANNER_TEXT = (
    "DEMO ENVIRONMENT — FICTIONAL DATA ONLY. "
    "All households, contacts, donations, and reports shown here are fabricated "
    "for the Big Bear pantry demonstration and are isolated from production data."
)

KNOWN_LIMITATIONS: list[dict[str, str]] = [
    {
        "id": "no-external-ai-required",
        "title": "Deterministic summaries without external AI credentials",
        "detail": (
            "The demo completes end-to-end without external AI API keys. "
            "When no AI credentials are configured, narrative summaries use "
            "deterministic templates rather than live LLM generation."
        ),
    },
    {
        "id": "simulated-outbound-comms",
        "title": "Outbound email and SMS are simulated in demo mode",
        "detail": (
            "Demo contact addresses use @demo.harborlight.invalid and 555-01xx "
            "numbers. No real emails or text messages are transmitted."
        ),
    },
    {
        "id": "demo-credentials-policy",
        "title": "Demo accounts are non-production only",
        "detail": (
            "Role-specific demo credentials are documented for walkthroughs "
            "and must never be enabled or reused in a production deployment."
        ),
    },
    {
        "id": "demo-reset-scope",
        "title": "Reset is restricted to the demo environment and demo tenant",
        "detail": (
            "Resetting the demo dataset is blocked whenever ENVIRONMENT=production "
            "or HARBORLIGHT_DEMO_MODE is disabled, and only modifies records "
            "belonging to the isolated Big Bear demo organization."
        ),
    },
]

DEMO_ACCOUNTS: list[dict[str, str]] = [
    {
        "email": f"director@{DEMO_EMAIL_DOMAIN}",
        "role": "admin",
        "display_role": "Big Bear Pantry Director",
        "scope": "Full oversight, director reports, low-stock exceptions, and demo reset.",
    },
    {
        "email": f"staff@{DEMO_EMAIL_DOMAIN}",
        "role": "staff",
        "display_role": "Intake & Inventory Staff",
        "scope": "Household intake, donation receiving, inventory lots, and distribution fulfillment.",
    },
    {
        "email": f"volunteer@{DEMO_EMAIL_DOMAIN}",
        "role": "volunteer",
        "display_role": "Pantry Floor Volunteer",
        "scope": "Shift check-in, packing lists, and distribution support (restricted PII).",
    },
    {
        "email": f"caseworker@{DEMO_EMAIL_DOMAIN}",
        "role": "caseworker",
        "display_role": "Household Case Coordinator",
        "scope": "Household assessments, follow-ups, and community partner referrals.",
    },
]


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def get_environment_name() -> str:
    return (
        os.getenv("ENVIRONMENT")
        or os.getenv("APP_ENV")
        or ("demo" if _env_flag("HARBORLIGHT_DEMO_MODE") else "development")
    ).strip().lower()


def is_production_environment() -> bool:
    env = get_environment_name()
    return env in {"production", "prod"}


def is_demo_mode_enabled() -> bool:
    """Return True only when demo mode is explicitly enabled and not in production."""
    if is_production_environment():
        return False
    return _env_flag("HARBORLIGHT_DEMO_MODE") or get_environment_name() == "demo"


def assert_demo_environment() -> None:
    """Block demo mutations in production or non-demo environments."""
    if is_production_environment():
        raise HTTPException(
            status_code=403,
            detail="Demo reset is permanently blocked in production environments.",
        )
    if not is_demo_mode_enabled():
        raise HTTPException(
            status_code=403,
            detail=(
                "Demo mode is disabled. Set HARBORLIGHT_DEMO_MODE=true "
                "(or ENVIRONMENT=demo) in a non-production environment to reset demo data."
            ),
        )


def get_demo_password() -> str:
    """Return documented non-production demo password (overridable via env)."""
    return os.getenv("HARBORLIGHT_DEMO_PASSWORD", "DemoPantry!2026")


def _get_or_create_demo_org() -> int:
    import main as m

    row = m.one("SELECT id FROM organizations WHERE slug=?", (DEMO_ORG_SLUG,))
    if row:
        return int(row["id"])
    now = m.stamp()
    m.run(
        "INSERT INTO organizations(name, slug, created_at) VALUES(?,?,?)",
        (DEMO_ORG_NAME, DEMO_ORG_SLUG, now),
    )
    created = m.one("SELECT id FROM organizations WHERE slug=?", (DEMO_ORG_SLUG,))
    return int(created["id"])


def _clear_demo_org_data(org_id: int) -> None:
    """Delete only records scoped to the demo organization."""
    import main as m

    # Delete child tables first to satisfy foreign key constraints.
    m.run("DELETE FROM logistics_deliveries WHERE org_id=?", (org_id,))
    m.run("DELETE FROM partner_transfers WHERE org_id=?", (org_id,))
    m.run("DELETE FROM partner_organizations WHERE org_id=?", (org_id,))
    m.run("DELETE FROM volunteer_shift_assignments WHERE org_id=?", (org_id,))
    m.run("DELETE FROM shifts WHERE org_id=?", (org_id,))
    m.run("DELETE FROM people WHERE org_id=?", (org_id,))
    m.run("DELETE FROM donations WHERE org_id=?", (org_id,))
    m.run("DELETE FROM donors WHERE org_id=?", (org_id,))
    m.run("DELETE FROM movements WHERE org_id=?", (org_id,))
    m.run("DELETE FROM inventory WHERE org_id=?", (org_id,))
    m.run("DELETE FROM requests WHERE org_id=?", (org_id,))
    demo_users = m.query(
        "SELECT id FROM users WHERE org_id=? AND email LIKE ?",
        (org_id, f"%@{DEMO_EMAIL_DOMAIN}"),
    )
    for u in demo_users:
        uid = u["id"]
        for dep_tbl in (
            "organization_memberships",
            "memberships",
            "user_memberships",
            "password_reset_tokens",
            "sessions",
            "mfa_challenges",
            "mfa_recovery_codes",
        ):
            try:
                m.run(f"DELETE FROM {dep_tbl} WHERE user_id=?", (uid,))
            except Exception:
                pass
    m.run(
        "DELETE FROM users WHERE org_id=? AND email LIKE ?",
        (org_id, f"%@{DEMO_EMAIL_DOMAIN}"),
    )


def validate_fictional_dataset(org_id: int) -> dict[str, Any]:
    """Verify all demo records use fabricated contact details and demo markers."""
    import main as m

    issues: list[str] = []
    phone_re = re.compile(r"^555-01\d{2}$")

    for req in m.query("SELECT ref, name, phone, email FROM requests WHERE org_id=?", (org_id,)):
        if not str(req["ref"]).startswith("DEMO-"):
            issues.append(f"Request {req['ref']} missing DEMO- prefix")
        if req["phone"] and not phone_re.match(str(req["phone"])):
            issues.append(f"Request {req['ref']} uses non-fictional phone {req['phone']}")
        if req["email"] and not str(req["email"]).endswith(f"@{DEMO_EMAIL_DOMAIN}"):
            issues.append(f"Request {req['ref']} uses non-demo email {req['email']}")

    for person in m.query("SELECT name, phone, email FROM people WHERE org_id=?", (org_id,)):
        if "[DEMO]" not in str(person["name"]):
            issues.append(f"Volunteer {person['name']} missing [DEMO] label")
        if person["phone"] and not phone_re.match(str(person["phone"])):
            issues.append(f"Volunteer {person['name']} uses non-fictional phone {person['phone']}")
        if person["email"] and not str(person["email"]).endswith(f"@{DEMO_EMAIL_DOMAIN}"):
            issues.append(f"Volunteer {person['name']} uses non-demo email {person['email']}")

    for donor in m.query("SELECT name, phone, email FROM donors WHERE org_id=?", (org_id,)):
        if "[DEMO]" not in str(donor["name"]):
            issues.append(f"Donor {donor['name']} missing [DEMO] label")
        if donor["email"] and not str(donor["email"]).endswith(f"@{DEMO_EMAIL_DOMAIN}"):
            issues.append(f"Donor {donor['name']} uses non-demo email {donor['email']}")

    return {
        "valid": len(issues) == 0,
        "issues": issues,
        "real_records_used": False,
    }


def reset_demo_dataset() -> dict[str, Any]:
    """Deterministically reset and re-seed the Big Bear fictional demo dataset."""
    assert_demo_environment()
    import main as m

    org_id = _get_or_create_demo_org()
    _clear_demo_org_data(org_id)
    now = m.stamp()
    pw_hash = m.password_hash(get_demo_password())

    # 1. Role-specific demo accounts
    for acct in DEMO_ACCOUNTS:
        m.run(
            """INSERT INTO users(email, password_hash, role, active, org_id)
               VALUES(?,?,?,?,?)""",
            (acct["email"], pw_hash, acct["role"], 1, org_id),
        )

    # 2. Fictional households & requests
    demo_requests = [
        (
            "DEMO-HH-101",
            "[DEMO] Pinecone Ridge Household",
            "555-0101",
            f"pinecone.household@{DEMO_EMAIL_DOMAIN}",
            4,
            "Food",
            "Urgent",
            "[DEMO] Completed household journey: intake verified, produce & milk box delivered.",
            "Fulfilled",
            f"caseworker@{DEMO_EMAIL_DOMAIN}",
        ),
        (
            "DEMO-HH-102",
            "[DEMO] Cedar Creek Family",
            "555-0102",
            f"cedar.family@{DEMO_EMAIL_DOMAIN}",
            3,
            "Baby & Food",
            "Urgent",
            "[DEMO] Needs Stage 1 Infant Formula — triggers low-stock exception review.",
            "In review",
            f"staff@{DEMO_EMAIL_DOMAIN}",
        ),
        (
            "DEMO-HH-103",
            "[DEMO] Moonridge Senior Household",
            "555-0103",
            f"moonridge.senior@{DEMO_EMAIL_DOMAIN}",
            1,
            "Food & Hygiene",
            "Standard",
            "[DEMO] Scheduled for Saturday Big Bear pantry pickup.",
            "Scheduled",
            f"staff@{DEMO_EMAIL_DOMAIN}",
        ),
    ]
    request_ids: dict[str, int] = {}
    for ref, name, phone, email, hh, need, urg, notes, status, assigned in demo_requests:
        m.run(
            """INSERT INTO requests(ref, name, phone, email, household, need, urgency,
                                    notes, status, assigned_to, created_at, updated_at, org_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ref, name, phone, email, hh, need, urg, notes, status, assigned, now, now, org_id),
        )
        row = m.one("SELECT id FROM requests WHERE ref=? AND org_id=?", (ref, org_id))
        request_ids[ref] = int(row["id"])

    # 3. Fictional inventory stock (including intentional low-stock exception)
    demo_inventory = [
        ("[DEMO] Fresh Mountain Produce Box", "Food", 24, "boxes", 8, "Cold Storage"),
        ("[DEMO] Shelf-Stable Milk", "Food", 36, "cartons", 12, "Dry Pantry"),
        ("[DEMO] Infant Formula (Stage 1)", "Baby", 2, "cans", 10, "Pantry"),
        ("[DEMO] Winter Hygiene & Warmth Kit", "Hygiene", 18, "kits", 6, "Pantry"),
    ]
    item_ids: dict[str, int] = {}
    for name, cat, qty, unit, reorder, loc in demo_inventory:
        m.run(
            """INSERT INTO inventory(name, category, quantity, unit, reorder_at, location, updated_at, org_id)
               VALUES(?,?,?,?,?,?,?,?)""",
            (name, cat, qty, unit, reorder, loc, now, org_id),
        )
        row = m.one("SELECT id FROM inventory WHERE name=? AND org_id=?", (name, org_id))
        item_ids[name] = int(row["id"])

    # 4. Fictional donors & donations (donation-to-inventory journey)
    demo_donors = [
        (
            "[DEMO] Alpine Valley Fictional Grocer",
            "Business",
            f"grocer@{DEMO_EMAIL_DOMAIN}",
            "555-0121",
            "Weekly produce surplus",
            0.0,
            now[:10],
            "[DEMO] Fictional local grocery partner.",
        ),
        (
            "[DEMO] Summit Lake Demo Foundation",
            "Foundation",
            f"foundation@{DEMO_EMAIL_DOMAIN}",
            "555-0122",
            "Winter pantry operating grant",
            1500.0,
            now[:10],
            "[DEMO] Fictional community foundation.",
        ),
    ]
    donor_ids: dict[str, int] = {}
    for name, dtype, email, phone, contrib, amt, last_gift, notes in demo_donors:
        m.run(
            """INSERT INTO donors(name, donor_type, email, phone, contribution, amount, last_gift, notes, org_id)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (name, dtype, email, phone, contrib, amt, last_gift, notes, org_id),
        )
        row = m.one("SELECT id FROM donors WHERE name=? AND org_id=?", (name, org_id))
        donor_ids[name] = int(row["id"])

    m.run(
        """INSERT INTO donations(donor_id, receipt_ref, donation_type, amount, currency,
                                 payment_method, received_at, restricted_purpose,
                                 in_kind_description, acknowledgement_status, notes,
                                 created_by, created_at, org_id)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            donor_ids["[DEMO] Alpine Valley Fictional Grocer"],
            "DEMO-DON-201",
            "In-kind",
            480.0,
            "USD",
            "In-kind delivery",
            now,
            "Fresh produce distribution",
            "24 x [DEMO] Fresh Mountain Produce Box received into Cold Storage",
            "Acknowledged",
            "[DEMO] Donation-to-inventory walkthrough lot.",
            f"staff@{DEMO_EMAIL_DOMAIN}",
            now,
            org_id,
        ),
    )
    m.run(
        """INSERT INTO donations(donor_id, receipt_ref, donation_type, amount, currency,
                                 payment_method, received_at, restricted_purpose,
                                 in_kind_description, acknowledgement_status, notes,
                                 created_by, created_at, org_id)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            donor_ids["[DEMO] Summit Lake Demo Foundation"],
            "DEMO-DON-202",
            "Monetary",
            1500.0,
            "USD",
            "ACH",
            now,
            "Emergency infant formula & winter food",
            "",
            "Acknowledged",
            "[DEMO] Fictional grant supporting Big Bear pantry.",
            f"director@{DEMO_EMAIL_DOMAIN}",
            now,
            org_id,
        ),
    )

    # Inventory movements tying donation receipt & household distribution
    produce_id = item_ids["[DEMO] Fresh Mountain Produce Box"]
    m.run(
        """INSERT INTO movements(item_id, delta, reason, note, created_at, org_id)
           VALUES(?,?,?,?,?,?)""",
        (
            produce_id,
            25,
            "Donation received",
            "[DEMO] Linked to receipt DEMO-DON-201 from Alpine Valley Fictional Grocer",
            now,
            org_id,
        ),
    )
    m.run(
        """INSERT INTO movements(item_id, delta, reason, note, created_at, org_id)
           VALUES(?,?,?,?,?,?)""",
        (
            produce_id,
            -1,
            "Distribution fulfilled",
            "[DEMO] Allocated to DEMO-HH-101 (Pinecone Ridge Household)",
            now,
            org_id,
        ),
    )

    # 5. Fictional volunteers & shifts
    demo_volunteers = [
        (
            "[DEMO] Jordan Pine",
            "Volunteer",
            f"jordan.pine@{DEMO_EMAIL_DOMAIN}",
            "555-0141",
            "Sat mornings",
            "Active",
            "Intake, Cold Storage",
        ),
        (
            "[DEMO] Taylor Summit",
            "Volunteer",
            f"taylor.summit@{DEMO_EMAIL_DOMAIN}",
            "555-0142",
            "Wed & Sat",
            "Active",
            "Delivery Driver, Packing",
        ),
    ]
    vol_ids: list[int] = []
    for name, role, email, phone, avail, status, skills in demo_volunteers:
        m.run(
            """INSERT INTO people(name, role, email, phone, availability, status, skills, org_id)
               VALUES(?,?,?,?,?,?,?,?)""",
            (name, role, email, phone, avail, status, skills, org_id),
        )
        row = m.one("SELECT id FROM people WHERE email=? AND org_id=?", (email, org_id))
        vol_ids.append(int(row["id"]))

    m.run(
        """INSERT INTO shifts(person_id, title, shift_date, start_time, end_time,
                              location, status, capacity, required_skills, org_id)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            vol_ids[0],
            "[DEMO] Saturday Big Bear Distribution",
            now[:10],
            "09:00",
            "12:00",
            "Big Bear Demo Pantry (Main Hall)",
            "Scheduled",
            4,
            "Intake, Packing",
            org_id,
        ),
    )
    shift_row = m.one(
        "SELECT id FROM shifts WHERE title=? AND org_id=?",
        ("[DEMO] Saturday Big Bear Distribution", org_id),
    )
    shift_id = int(shift_row["id"])
    for vid in vol_ids:
        m.run(
            """INSERT INTO volunteer_shift_assignments(shift_id, person_id, status, notes,
                                                       created_by, created_at, org_id)
               VALUES(?,?,?,?,?,?,?)""",
            (shift_id, vid, "Confirmed", "[DEMO] Confirmed for walkthrough shift.", f"director@{DEMO_EMAIL_DOMAIN}", now, org_id),
        )

    # 6. Fictional community partners
    demo_partners = [
        (
            "[DEMO] Bear Valley Health & Housing Hub",
            "demo-bear-valley-hub",
            "Active",
            1,
            1,
            f"hub@{DEMO_EMAIL_DOMAIN}",
            "Big Bear Lake (DEMO)",
        ),
        (
            "[DEMO] Mountain Seniors Mutual Aid",
            "demo-mountain-seniors",
            "Active",
            1,
            0,
            f"seniors@{DEMO_EMAIL_DOMAIN}",
            "Big Bear City (DEMO)",
        ),
    ]
    for pname, pslug, pstatus, share_inv, share_req, pemail, area in demo_partners:
        m.run(
            """INSERT INTO partner_organizations(name, partner_org_slug, relationship_status,
                                                 share_inventory_offers, share_requests,
                                                 contact_email, service_area, created_at, updated_at, org_id)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (pname, pslug, pstatus, share_inv, share_req, pemail, area, now, now, org_id),
        )

    # 7. Fictional distribution delivery record
    manifest = json.dumps(
        [
            {"item": "[DEMO] Fresh Mountain Produce Box", "quantity": 1, "unit": "boxes"},
            {"item": "[DEMO] Shelf-Stable Milk", "quantity": 2, "unit": "cartons"},
        ]
    )
    m.run(
        """INSERT INTO logistics_deliveries(transfer_id, request_id, operation_type, assigned_to,
                                            scheduled_date, time_window, address, manifest_json,
                                            status, proof_of_delivery, created_by, created_at, updated_at, org_id)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            None,
            request_ids["DEMO-HH-101"],
            "Delivery",
            "[DEMO] Taylor Summit",
            now[:10],
            "10:00-11:00",
            "100 Demo Pine Way, Big Bear Lake, CA 92315 (DEMO)",
            manifest,
            "Delivered",
            "[DEMO] Contactless porch drop confirmed by Taylor Summit.",
            f"staff@{DEMO_EMAIL_DOMAIN}",
            now,
            now,
            org_id,
        ),
    )

    verification = validate_fictional_dataset(org_id)
    return {
        "ok": True,
        "demo_mode": True,
        "environment": get_environment_name(),
        "demo_org": {"id": org_id, "slug": DEMO_ORG_SLUG, "name": DEMO_ORG_NAME},
        "demo_banner": DEMO_BANNER_TEXT,
        "ai_credentials_required": False,
        "seeded_counts": {
            "accounts": len(DEMO_ACCOUNTS),
            "households_and_requests": len(demo_requests),
            "inventory_items": len(demo_inventory),
            "donors": len(demo_donors),
            "donations": 2,
            "volunteers": len(demo_volunteers),
            "shifts": 1,
            "partners": len(demo_partners),
            "distributions": 1,
        },
        "fictional_data_verification": verification,
        "reset_at": now,
    }


def build_director_report(org_id: int) -> dict[str, Any]:
    """Build a deterministic, offline-capable director report for the demo pantry."""
    import main as m

    total_requests = (m.one("SELECT COUNT(*) AS c FROM requests WHERE org_id=?", (org_id,)) or {"c": 0})["c"]
    fulfilled_requests = (
        m.one("SELECT COUNT(*) AS c FROM requests WHERE org_id=? AND status='Fulfilled'", (org_id,)) or {"c": 0}
    )["c"]
    low_stock_items = m.query(
        "SELECT name, quantity, unit, reorder_at, location FROM inventory WHERE org_id=? AND quantity <= reorder_at ORDER BY name",
        (org_id,),
    )
    donation_totals = m.one(
        "SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0) AS total_amount FROM donations WHERE org_id=?",
        (org_id,),
    ) or {"cnt": 0, "total_amount": 0}
    active_volunteers = (
        m.one("SELECT COUNT(*) AS c FROM people WHERE org_id=? AND status='Active'", (org_id,)) or {"c": 0}
    )["c"]
    active_partners = (
        m.one(
            "SELECT COUNT(*) AS c FROM partner_organizations WHERE org_id=? AND relationship_status='Active'",
            (org_id,),
        )
        or {"c": 0}
    )["c"]
    deliveries_completed = (
        m.one(
            "SELECT COUNT(*) AS c FROM logistics_deliveries WHERE org_id=? AND status='Delivered'",
            (org_id,),
        )
        or {"c": 0}
    )["c"]

    return {
        "demo_org": DEMO_ORG_NAME,
        "demo_banner": DEMO_BANNER_TEXT,
        "ai_credentials_required": False,
        "generation_mode": "deterministic_offline",
        "metrics": {
            "total_household_requests": int(total_requests),
            "fulfilled_households": int(fulfilled_requests),
            "completed_distributions": int(deliveries_completed),
            "donations_count": int(donation_totals["cnt"]),
            "donations_total_usd": float(donation_totals["total_amount"]),
            "active_volunteers": int(active_volunteers),
            "active_community_partners": int(active_partners),
            "low_stock_exceptions_count": len(low_stock_items),
        },
        "low_stock_exceptions": [dict(r) for r in low_stock_items],
        "known_limitations": KNOWN_LIMITATIONS,
    }


def build_guided_walkthrough(org_id: int) -> dict[str, Any]:
    """Return the 5-step guided Big Bear demo walkthrough backed by live demo records."""
    import main as m

    hh_journey = m.one("SELECT ref, name, household, need, urgency, status FROM requests WHERE ref='DEMO-HH-101' AND org_id=?", (org_id,))
    donation = m.one("SELECT receipt_ref, donation_type, amount, in_kind_description, acknowledgement_status FROM donations WHERE receipt_ref='DEMO-DON-201' AND org_id=?", (org_id,))
    produce_item = m.one("SELECT name, quantity, unit, location FROM inventory WHERE name='[DEMO] Fresh Mountain Produce Box' AND org_id=?", (org_id,))
    distribution = m.one("SELECT operation_type, assigned_to, address, status, proof_of_delivery, manifest_json FROM logistics_deliveries WHERE org_id=? ORDER BY id DESC LIMIT 1", (org_id,))
    low_stock = m.query("SELECT name, quantity, unit, reorder_at, location FROM inventory WHERE org_id=? AND quantity <= reorder_at ORDER BY name", (org_id,))
    report = build_director_report(org_id)

    steps = [
        {
            "step": 1,
            "id": "household-journey",
            "title": "Complete Household Journey",
            "description": "Walk through intake, assessment, and fulfillment for Pinecone Ridge Household.",
            "record": dict(hh_journey) if hh_journey else None,
        },
        {
            "step": 2,
            "id": "donation-to-inventory",
            "title": "Donation-to-Inventory Journey",
            "description": "Trace in-kind produce donation DEMO-DON-201 from Alpine Valley Fictional Grocer into Cold Storage.",
            "record": {
                "donation": dict(donation) if donation else None,
                "inventory_lot": dict(produce_item) if produce_item else None,
            },
        },
        {
            "step": 3,
            "id": "distribution",
            "title": "Distribution Fulfillment",
            "description": "Review the completed delivery manifest and proof of delivery for DEMO-HH-101.",
            "record": dict(distribution) if distribution else None,
        },
        {
            "step": 4,
            "id": "low-stock-exception",
            "title": "Low-Stock Exception",
            "description": "Inspect Infant Formula (Stage 1) below reorder threshold impacting DEMO-HH-102.",
            "record": [dict(r) for r in low_stock],
        },
        {
            "step": 5,
            "id": "director-report",
            "title": "Director Operational Report",
            "description": "Review offline-capable Big Bear pantry metrics without external AI credentials.",
            "record": report["metrics"],
        },
    ]

    return {
        "demo_mode": is_demo_mode_enabled(),
        "demo_banner": DEMO_BANNER_TEXT,
        "ai_credentials_required": False,
        "steps": steps,
        "known_limitations": KNOWN_LIMITATIONS,
    }


@router.get("/status")
def get_demo_status():
    """Return demo environment status, role accounts, credential policy, and limitations."""
    import main as m

    org = m.one("SELECT id, name, slug FROM organizations WHERE slug=?", (DEMO_ORG_SLUG,))
    counts = {}
    if org:
        oid = int(org["id"])
        counts = {
            "requests": (m.one("SELECT COUNT(*) AS c FROM requests WHERE org_id=?", (oid,)) or {"c": 0})["c"],
            "inventory": (m.one("SELECT COUNT(*) AS c FROM inventory WHERE org_id=?", (oid,)) or {"c": 0})["c"],
            "donations": (m.one("SELECT COUNT(*) AS c FROM donations WHERE org_id=?", (oid,)) or {"c": 0})["c"],
            "volunteers": (m.one("SELECT COUNT(*) AS c FROM people WHERE org_id=?", (oid,)) or {"c": 0})["c"],
            "partners": (m.one("SELECT COUNT(*) AS c FROM partner_organizations WHERE org_id=?", (oid,)) or {"c": 0})["c"],
            "distributions": (m.one("SELECT COUNT(*) AS c FROM logistics_deliveries WHERE org_id=?", (oid,)) or {"c": 0})["c"],
        }

    return {
        "demo_mode": is_demo_mode_enabled(),
        "environment": get_environment_name(),
        "production_guard_active": is_production_environment(),
        "demo_banner": DEMO_BANNER_TEXT,
        "demo_org": dict(org) if org else {"slug": DEMO_ORG_SLUG, "name": DEMO_ORG_NAME, "seeded": False},
        "dataset_counts": counts,
        "ai_credentials_required": False,
        "role_accounts": DEMO_ACCOUNTS,
        "credentials_policy": {
            "password_env_var": "HARBORLIGHT_DEMO_PASSWORD",
            "default_non_production_password": "DemoPantry!2026" if is_demo_mode_enabled() else "(hidden outside demo mode)",
            "production_rule": "Never enable HARBORLIGHT_DEMO_MODE or reuse demo credentials in production.",
        },
        "reset_command": "python scripts/reset_demo_environment.py",
        "known_limitations": KNOWN_LIMITATIONS,
    }


@router.post("/reset")
def post_demo_reset():
    """Reset and deterministically recreate the fictional Big Bear demo dataset."""
    return reset_demo_dataset()


@router.get("/walkthrough")
def get_demo_walkthrough():
    """Return the 5-step guided Big Bear pantry walkthrough."""
    import main as m

    org = m.one("SELECT id FROM organizations WHERE slug=?", (DEMO_ORG_SLUG,))
    if not org:
        raise HTTPException(
            status_code=404,
            detail="Demo dataset is not seeded yet. Run POST /api/demo/reset or scripts/reset_demo_environment.py in demo mode.",
        )
    return build_guided_walkthrough(int(org["id"]))


@router.get("/director-report")
def get_demo_director_report():
    """Return the deterministic director report for the Big Bear demo pantry."""
    import main as m

    org = m.one("SELECT id FROM organizations WHERE slug=?", (DEMO_ORG_SLUG,))
    if not org:
        raise HTTPException(
            status_code=404,
            detail="Demo dataset is not seeded yet. Run POST /api/demo/reset in demo mode.",
        )
    return build_director_report(int(org["id"]))


@ui_router.get("/demo", response_class=HTMLResponse)
def demo_environment_ui(request: Request):
    """Dedicated Demo Environment & Guided Walkthrough UI for the Big Bear director."""
    demo_enabled = is_demo_mode_enabled()
    env_name = get_environment_name()
    status_badge = "ACTIVE (DEMO MODE)" if demo_enabled else f"READ-ONLY ({env_name.upper()})"

    accounts_rows = "".join(
        f"<tr><td><code>{a['email']}</code></td><td><strong>{a['display_role']}</strong></td><td>{a['scope']}</td></tr>"
        for a in DEMO_ACCOUNTS
    )
    limitations_items = "".join(
        f"<li><strong>{lim['title']}:</strong> {lim['detail']}</li>"
        for lim in KNOWN_LIMITATIONS
    )

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight — Big Bear Demo Environment</title>
  <style>
    :root {{
      --bg: #f4f7fb;
      --surface: #ffffff;
      --text: #0f172a;
      --muted: #475569;
      --accent: #0284c7;
      --warn-bg: #fef3c7;
      --warn-border: #d97706;
      --warn-text: #78350f;
      --border: #cbd5e1;
    }}
    body {{ font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); margin: 0; line-height: 1.5; }}
    .demo-banner {{ background: var(--warn-bg); border-bottom: 2px solid var(--warn-border); color: var(--warn-text); padding: 12px 24px; font-weight: 600; text-align: center; }}
    main {{ max-width: 1040px; margin: 24px auto; padding: 0 20px 48px; }}
    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 20px; margin-bottom: 20px; }}
    h1, h2 {{ margin-top: 0; }}
    .badge {{ display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 0.85rem; font-weight: 600; background: #e0f2fe; color: #0369a1; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
    th, td {{ text-align: left; padding: 10px; border-bottom: 1px solid var(--border); }}
    button {{ background: var(--accent); color: #fff; border: 0; padding: 10px 16px; border-radius: 8px; font-weight: 600; cursor: pointer; }}
    button:disabled {{ opacity: 0.5; cursor: not-allowed; }}
    pre {{ background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 8px; overflow-x: auto; }}
  </style>
</head>
<body>
  <div class="demo-banner" role="status" aria-live="polite">{DEMO_BANNER_TEXT}</div>
  <main>
    <div class="card">
      <span class="badge">{status_badge}</span>
      <h1>Big Bear Pantry — Guided Demo Environment</h1>
      <p>Safe, repeatable demonstration with 100% fictional data. Works completely offline without external AI credentials.</p>
      <p><strong>One-command CLI reset:</strong> <code>python scripts/reset_demo_environment.py</code></p>
      <button id="resetBtn" onclick="resetDemo()" {"" if demo_enabled else "disabled"}>Reset Fictional Demo Dataset</button>
      <div id="resetResult" aria-live="polite" style="margin-top:12px;"></div>
    </div>

    <div class="card">
      <h2>Guided 5-Step Demo Path</h2>
      <ol>
        <li><strong>Complete Household Journey:</strong> <code>DEMO-HH-101</code> ([DEMO] Pinecone Ridge Household) — intake through fulfillment.</li>
        <li><strong>Donation-to-Inventory Journey:</strong> <code>DEMO-DON-201</code> ([DEMO] Alpine Valley Fictional Grocer) — produce boxes logged into Cold Storage.</li>
        <li><strong>Distribution Fulfillment:</strong> Completed delivery manifest and proof of delivery for <code>DEMO-HH-101</code>.</li>
        <li><strong>Low-Stock Exception:</strong> <code>[DEMO] Infant Formula (Stage 1)</code> at 2 cans (reorder threshold: 10) impacting <code>DEMO-HH-102</code>.</li>
        <li><strong>Director Report:</strong> Deterministic operational summary (<code>GET /api/demo/director-report</code>) requiring zero external AI keys.</li>
      </ol>
    </div>

    <div class="card">
      <h2>Role-Specific Demo Accounts</h2>
      <p>All demo accounts use <code>@{DEMO_EMAIL_DOMAIN}</code> and are isolated to <code>{DEMO_ORG_SLUG}</code>. Password is controlled by <code>HARBORLIGHT_DEMO_PASSWORD</code> (non-production only).</p>
      <table>
        <thead><tr><th>Email</th><th>Role</th><th>Walkthrough Scope</th></tr></thead>
        <tbody>{accounts_rows}</tbody>
      </table>
    </div>

    <div class="card" aria-label="Known Limitations">
      <h2>Visible Known Limitations</h2>
      <p>These limitations are intentionally surfaced and never hidden by scripted success:</p>
      <ul>{limitations_items}</ul>
    </div>
  </main>
  <script>
    async function resetDemo() {{
      const el = document.getElementById('resetResult');
      el.textContent = 'Resetting demo dataset...';
      const resp = await fetch('/api/demo/reset', {{ method: 'POST' }});
      const data = await resp.json();
      el.innerHTML = '<pre>' + JSON.stringify(data, null, 2) + '</pre>';
    }}
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)
