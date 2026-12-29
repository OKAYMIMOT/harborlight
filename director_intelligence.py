"""Harborlight Director-First Intelligence, Search, NL Operations, Attention Queue,
Inventory Intelligence, Knowledge Center, and Deterministic Reporting (PR-03..PR-11).

Reuses Harborlight's core database connection, org scoping, authentication, CSRF,
validation, and SHA-256 tamper-evident audit logging from main.py.
"""
from __future__ import annotations

import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter(tags=["director-intelligence"])


def _m():
    import main as m

    return m


def _org_id() -> int:
    m = _m()
    oid = m._current_org_id.get() or m.DEFAULT_ORG_ID
    if oid is None:
        raise HTTPException(500, "Organization context is unavailable.")
    return int(oid)


def _actor_label(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user and user.get("email"):
        return str(user["email"])
    return "staff"


def _require_admin(request: Request) -> dict[str, Any] | None:
    m = _m()
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and (not user or user.get("role") != "admin"):
        raise HTTPException(403, "Administrator access required.")
    return user


# =============================================================================
# PR-03: Global Search (org-scoped, role-enforced, partial matching)
# =============================================================================


@router.get("/api/search")
def global_search(
    request: Request,
    q: str = Query("", max_length=200),
    limit: int = Query(20, ge=1, le=50),
):
    m = _m()
    role = m._request_pantry_role(request) if hasattr(m, "_request_pantry_role") else "director"
    if role == "delivery_volunteer":
        raise HTTPException(403, "Delivery drivers only have access to their assigned delivery stops.")
    is_admin = m._is_admin_user(request) if hasattr(m, "_is_admin_user") else False
    can_read_households = role in {"director", "director_admin", "intake_staff", "distribution_volunteer"}
    can_read_donors = role in {"director", "director_admin", "finance_staff", "partner_auditor"}
    org_id = _org_id()
    term = (q or "").strip()
    if len(term) < 2:
        return {
            "query": term,
            "total": 0,
            "results": [],
            "message": "Enter at least 2 characters to search pantry records.",
        }
    like = f"%{term.lower()}%"
    per_group = max(3, min(10, limit // 2))
    results: list[dict[str, Any]] = []

    # 1. Households & Assistance Requests (never search private notes for non-admins)
    if can_read_households:
        if is_admin:
            reqs = m.query(
                """SELECT id, ref, name, household, need, urgency, status, created_at
                   FROM requests
                   WHERE org_id = ? AND COALESCE(status,'') != 'Archived'
                     AND (lower(name) LIKE ? OR lower(ref) LIKE ? OR lower(need) LIKE ?
                          OR lower(status) LIKE ? OR lower(notes) LIKE ?)
                   ORDER BY id DESC LIMIT ?""",
                (org_id, like, like, like, like, like, per_group),
            )
        else:
            reqs = m.query(
                """SELECT id, ref, name, household, need, urgency, status, created_at
                   FROM requests
                   WHERE org_id = ? AND COALESCE(status,'') != 'Archived'
                     AND (lower(name) LIKE ? OR lower(ref) LIKE ? OR lower(need) LIKE ?
                          OR lower(status) LIKE ?)
                   ORDER BY id DESC LIMIT ?""",
                (org_id, like, like, like, like, per_group),
            )
    else:
        reqs = []
    for r in reqs:
        results.append(
            {
                "type": "household",
                "type_label": "Household / Request",
                "id": r["id"],
                "title": r["name"],
                "subtitle": f"{r['ref']} · Household of {r['household']} · {r['need']} ({r['status']})",
                "status": r["status"],
                "nav_view": "households",
                "action": "open_workflow",
                "record_id": r["id"],
            }
        )

    # 2. Inventory
    inv = m.query(
        """SELECT i.id, i.name, i.category, i.quantity, i.unit, i.reorder_at, i.location,
                  COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a
                            WHERE a.item_id = i.id AND a.status = 'Reserved'), 0) AS reserved_quantity
           FROM inventory i
           WHERE i.org_id = ?
             AND (lower(i.name) LIKE ? OR lower(i.category) LIKE ? OR lower(i.location) LIKE ?)
           ORDER BY i.name LIMIT ?""",
        (org_id, like, like, like, per_group),
    )
    for item in inv:
        avail = max(0, int(item["quantity"]) - int(item["reserved_quantity"]))
        results.append(
            {
                "type": "inventory",
                "type_label": "Inventory",
                "id": item["id"],
                "title": item["name"],
                "subtitle": f"{avail} {item['unit']} available ({item['quantity']} on hand) · {item['category']} · {item['location']}",
                "status": "Low stock" if avail <= int(item["reorder_at"] or 0) else "In stock",
                "nav_view": "inventory",
                "action": "navigate",
                "record_id": item["id"],
            }
        )

    # 3. Donors (restricted to finance/director/auditor roles)
    donors = m.query(
        """SELECT id, name, donor_type, contribution, last_gift
           FROM donors
           WHERE org_id = ?
             AND (lower(name) LIKE ? OR lower(donor_type) LIKE ? OR lower(contribution) LIKE ?)
           ORDER BY name LIMIT ?""",
        (org_id, like, like, like, per_group),
    ) if can_read_donors else []
    for d in donors:
        results.append(
            {
                "type": "donor",
                "type_label": "Donor",
                "id": d["id"],
                "title": d["name"],
                "subtitle": f"{d['donor_type']} · Last gift: {d['last_gift'] or '—'}",
                "status": d["donor_type"],
                "nav_view": "inventory",
                "action": "navigate",
                "record_id": d["id"],
            }
        )

    # 4. Donations (restricted to finance/director/auditor roles)
    donations = m.query(
        """SELECT dn.id, dn.receipt_ref, dn.donation_type, dn.amount, dn.currency,
                  dn.received_at, dn.in_kind_description, dn.acknowledgement_status,
                  d.name AS donor_name
           FROM donations dn
           JOIN donors d ON d.id = dn.donor_id
           WHERE dn.org_id = ?
             AND (lower(dn.receipt_ref) LIKE ? OR lower(dn.in_kind_description) LIKE ?
                  OR lower(dn.notes) LIKE ? OR lower(d.name) LIKE ?)
           ORDER BY dn.id DESC LIMIT ?""",
        (org_id, like, like, like, like, per_group),
    ) if can_read_donors else []
    for g in donations:
        detail = g["in_kind_description"] or f"{g['amount']} {g['currency']}"
        results.append(
            {
                "type": "donation",
                "type_label": "Donation",
                "id": g["id"],
                "title": f"{g['receipt_ref']} — {g['donor_name']}",
                "subtitle": f"{g['donation_type']} · {detail} · {g['received_at']}",
                "status": g["acknowledgement_status"],
                "nav_view": "inventory",
                "action": "navigate",
                "record_id": g["id"],
            }
        )

    # 5. Volunteers / Staff
    people = m.query(
        """SELECT id, name, role, availability, status
           FROM people
           WHERE org_id = ?
             AND (lower(name) LIKE ? OR lower(role) LIKE ? OR lower(availability) LIKE ? OR lower(skills) LIKE ?)
           ORDER BY name LIMIT ?""",
        (org_id, like, like, like, like, per_group),
    )
    for p in people:
        results.append(
            {
                "type": "volunteer",
                "type_label": "Volunteer / Staff",
                "id": p["id"],
                "title": p["name"],
                "subtitle": f"{p['role']} · {p['availability'] or 'Availability not listed'}",
                "status": p["status"],
                "nav_view": "volunteers",
                "action": "navigate",
                "record_id": p["id"],
            }
        )

    # 6. Shifts
    shifts = m.query(
        """SELECT id, title, shift_date, start_time, end_time, location, status
           FROM shifts
           WHERE org_id = ?
             AND (lower(title) LIKE ? OR lower(location) LIKE ? OR lower(shift_date) LIKE ?)
           ORDER BY shift_date DESC LIMIT ?""",
        (org_id, like, like, like, per_group),
    )
    for s in shifts:
        results.append(
            {
                "type": "shift",
                "type_label": "Volunteer Shift",
                "id": s["id"],
                "title": s["title"],
                "subtitle": f"{s['shift_date']} · {s['start_time']}–{s['end_time']} · {s['location']}",
                "status": s["status"],
                "nav_view": "volunteers",
                "action": "navigate",
                "record_id": s["id"],
            }
        )

    return {
        "query": term,
        "total": len(results[:limit]),
        "results": results[:limit],
        "generated_at": m.stamp(),
    }


# =============================================================================
# PR-06: Natural-Language Operations (Draft Preview + Explicit Human Confirm)
# =============================================================================

_FORBIDDEN_NL_RE = re.compile(
    r"\b(deny\s+assistance|reject\s+eligibility|determine\s+eligibility|auto[- ]?approve|merge\s+household|delete\s+household|drop\s+table)\b",
    re.IGNORECASE,
)


_FALLBACK_DRAFTS: dict[str, dict[str, Any]] = {}


def _try_gemini_nl_parse(text: str, org_id: int) -> tuple[str, dict[str, Any], list[str], str] | None:
    """Use Gemini structured JSON tool-calling when configured, validated strictly against live DB IDs."""
    m = _m()
    enabled, _, _ = m._gemini_config()
    if not enabled:
        return None
    try:
        inv_items = m.query("SELECT id, name, quantity, unit FROM inventory WHERE org_id = ? LIMIT 40", (org_id,))
        volunteers = m.query("SELECT id, name FROM people WHERE org_id = ? AND status = 'Active' LIMIT 30", (org_id,))
        shifts = m.query("SELECT id, title, shift_date, start_time, end_time FROM shifts WHERE org_id = ? AND status = 'Scheduled' LIMIT 20", (org_id,))
        prompt = (
            "You are Harborlight's structured command parser for a food pantry. "
            "Convert the user's plain-English instruction into ONE JSON object (no markdown, no explanation) with keys: "
            "action_type, summary, fields. "
            "Allowed action_type values: inventory_receipt, inventory_adjustment, household_distribution, donation_record, "
            "household_request, assign_shift, create_shift, record_expense, prepare_bags.\n"
            f"Known inventory items: {json.dumps([{'id': i['id'], 'name': i['name'], 'qty': i['quantity'], 'unit': i['unit']} for i in inv_items], default=str)}\n"
            f"Known volunteers: {json.dumps([{'id': v['id'], 'name': v['name']} for v in volunteers], default=str)}\n"
            f"Known shifts: {json.dumps([{'id': s['id'], 'title': s['title'], 'date': s['shift_date']} for s in shifts], default=str)}\n"
            "Rules: Use exact IDs from the lists above when matching existing items/volunteers/shifts. "
            "Never invent beneficiary eligibility decisions. Return ONLY valid JSON.\n"
            f"User instruction: {text}"
        )
        raw, _ = m._call_gemini(prompt)
        if not raw:
            return None
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
        parsed = json.loads(cleaned)
        atype = str(parsed.get("action_type") or "").strip()
        fields = parsed.get("fields")
        summary = str(parsed.get("summary") or "").strip()
        allowed = {
            "inventory_receipt", "inventory_adjustment", "household_distribution",
            "donation_record", "household_request", "assign_shift", "create_shift",
            "record_expense", "prepare_bags",
        }
        if atype not in allowed or not isinstance(fields, dict) or not summary:
            return None
        # Validate referenced IDs exist in DB before trusting Gemini output
        if fields.get("item_id") is not None and not any(int(i["id"]) == int(fields["item_id"]) for i in inv_items):
            return None
        if fields.get("person_id") is not None and not any(int(v["id"]) == int(fields["person_id"]) for v in volunteers):
            return None
        if fields.get("shift_id") is not None and not any(int(s["id"]) == int(fields["shift_id"]) for s in shifts):
            return None
        return atype, fields, [], summary
    except Exception:
        return None


def _parse_nl_instruction(instruction: str, org_id: int) -> tuple[str, dict[str, Any], list[str], str]:
    m = _m()
    text = instruction.strip()
    low = text.lower()
    warnings: list[str] = []

    if _FORBIDDEN_NL_RE.search(text):
        raise HTTPException(
            400,
            "Harborlight AI cannot determine eligibility, deny assistance, or merge/delete beneficiary records. Staff must review and complete those actions manually.",
        )

    # 1. Donation record detection
    if any(w in low for w in ("donat", "gift from", "contributed", "monetary gift")):
        money_match = re.search(r"\$\s*([0-9]+(?:\.[0-9]{1,2})?)", text)
        qty_match = re.search(r"\b(\d{1,5})\s+([a-zA-Z]+(?:\s+of\s+[a-zA-Z0-9\s-]{2,40})?)", text)
        donor_match = re.search(
            r"(?:from|by)\s+([A-Z][A-Za-z0-9\s&'.-]{1,60}?)(?:\s+(?:for|of|with|on|today|,|\.)|$)",
            text,
        )
        if not donor_match:
            donor_match = re.search(
                r"^([A-Z][A-Za-z0-9\s&'.-]{1,50}?)\s+donated\b",
                text,
            )
        donor_name = donor_match.group(1).strip() if donor_match else "Community Donor"
        if not donor_match:
            warnings.append("Donor name was not clearly detected; please verify before confirming.")

        existing_donors = m.query("SELECT id, name FROM donors WHERE org_id = ?", (org_id,))
        matched_donor = next(
            (d for d in existing_donors if d["name"].lower() in low or donor_name.lower() in d["name"].lower()),
            None,
        )
        if matched_donor:
            donor_name = matched_donor["name"]

        if money_match:
            amount = float(money_match.group(1))
            fields = {
                "donor_id": matched_donor["id"] if matched_donor else None,
                "donor_name": donor_name,
                "donation_type": "Monetary",
                "amount": amount,
                "currency": "USD",
                "payment_method": "Other",
                "received_at": date.today().isoformat(),
                "in_kind_description": "",
                "item_id": None,
                "quantity": 0,
                "notes": text[:400],
            }
            summary = f"Record ${amount:,.2f} monetary donation from {donor_name}."
            return "donation_record", fields, warnings, summary

        qty = int(qty_match.group(1)) if qty_match else 1
        item_phrase = qty_match.group(2).strip() if qty_match else "food items"
        inv_items = m.query("SELECT id, name, unit FROM inventory WHERE org_id = ?", (org_id,))
        matched_item = next(
            (
                it
                for it in inv_items
                if any(tok in item_phrase.lower() or tok in low for tok in re.findall(r"[a-z]{3,}", it["name"].lower()))
            ),
            inv_items[0] if inv_items else None,
        )
        if not matched_item:
            warnings.append("No matching inventory item found; donation will be logged without an inventory receipt.")
        fields = {
            "donor_id": matched_donor["id"] if matched_donor else None,
            "donor_name": donor_name,
            "donation_type": "In-kind",
            "amount": float(qty),
            "currency": "USD",
            "payment_method": "In-kind",
            "received_at": date.today().isoformat(),
            "in_kind_description": f"{qty} {item_phrase}"[:200],
            "item_id": matched_item["id"] if matched_item else None,
            "item_name": matched_item["name"] if matched_item else "",
            "quantity": qty,
            "notes": text[:400],
        }
        summary = f"Record in-kind donation of {qty} {item_phrase} from {donor_name}" + (
            f" and add +{qty} to '{matched_item['name']}' inventory." if matched_item else "."
        )
        return "donation_record", fields, warnings, summary

    # 1b. Remove / deduct / set inventory stock adjustment
    if any(w in low for w in ("remove ", "subtract ", "deduct ", "take out ", "take ", "reduce ", "adjust ", "set ")) and any(
        w in low for w in ("stock", "inventory", "can", "cans", "box", "boxes", "bag", "bags", "carton", "kit", "kits", "milk", "formula", "produce", "hygiene", "soup", "beans", "rice", "item", "unit", "to ")
    ):
        qty_match = re.search(r"\b(\d{1,5})\b", text)
        qty = int(qty_match.group(1)) if qty_match else 1
        inv_items = m.query("SELECT id, name, quantity, unit FROM inventory WHERE org_id = ?", (org_id,))
        matched_item = None
        best_score = 0
        for it in inv_items:
            tokens = [t for t in re.findall(r"[a-z]{3,}", it["name"].lower())]
            score = sum(1 for t in tokens if t in low)
            if score > best_score:
                best_score = score
                matched_item = it
        if matched_item:
            cur_qty = int(matched_item["quantity"] or 0)
            if re.search(r"\bset\b.*\bto\s+\d+", low):
                delta = qty - cur_qty
                reason = "Count correction"
                summary = f"Set '{matched_item['name']}' stock from {cur_qty} to {qty} {matched_item['unit']} ({'+' if delta >= 0 else ''}{delta})."
            else:
                delta = -abs(qty)
                reason = "Stock adjustment"
                summary = f"Remove {abs(qty)} {matched_item['unit']} from '{matched_item['name']}' (new total: {max(0, cur_qty - abs(qty))})."
            fields = {
                "item_id": matched_item["id"],
                "item_name": matched_item["name"],
                "unit": matched_item["unit"],
                "delta": delta,
                "reason": reason,
                "note": text[:400],
            }
            return "inventory_adjustment", fields, warnings, summary

    # 1c. Give food / distribute to existing household
    if any(w in low for w in ("give ", "gave ", "distribute ", "picked up ")):
        qty_match = re.search(r"\b(\d{1,4})\b", text)
        qty = int(qty_match.group(1)) if qty_match else 1
        reqs = m.query("SELECT id, name, household FROM requests WHERE org_id = ? ORDER BY id DESC LIMIT 100", (org_id,))
        matched_req = next((r for r in reqs if r["name"] and r["name"].lower() in low), None)
        inv_items = m.query("SELECT id, name, quantity, unit FROM inventory WHERE org_id = ?", (org_id,))
        matched_item = None
        best_score = 0
        for it in inv_items:
            tokens = [t for t in re.findall(r"[a-z]{3,}", it["name"].lower())]
            score = sum(1 for t in tokens if t in low)
            if score > best_score:
                best_score = score
                matched_item = it
        if matched_req and matched_item:
            fields = {
                "request_id": matched_req["id"],
                "household_name": matched_req["name"],
                "household_size": int(matched_req["household"] or 1),
                "item_id": matched_item["id"],
                "item_name": matched_item["name"],
                "quantity": qty,
                "note": text[:400],
            }
            summary = f"Give {qty} {matched_item['unit']} of '{matched_item['name']}' to {matched_req['name']} and update inventory."
            return "household_distribution", fields, warnings, summary

    # 1d. Delete existing household
    if re.search(r"\bdelete\b", low):
        reqs = m.query("SELECT id, name FROM requests WHERE org_id = ? ORDER BY id DESC LIMIT 100", (org_id,))
        matched_req = next((r for r in reqs if r["name"] and r["name"].lower() in low), None)
        if matched_req:
            fields = {"request_id": matched_req["id"], "household_name": matched_req["name"]}
            summary = f"Delete household record '{matched_req['name']}' permanently from Harborlight."
            return "delete_household", fields, warnings, summary

    # 1e. Assign volunteer to shift OR schedule a new shift
    if any(w in low for w in ("assign ", "schedule ")):
        people_rows = m.query("SELECT id, name, role FROM people WHERE org_id = ? AND status = 'Active'", (org_id,))
        shift_rows = m.query("SELECT id, title, shift_date, start_time, end_time FROM shifts WHERE org_id = ? AND status = 'Scheduled' ORDER BY shift_date ASC LIMIT 30", (org_id,))
        matched_person = next((p for p in people_rows if p["name"] and (p["name"].lower() in low or p["name"].split()[0].lower() in re.findall(r"[a-z]+", low))), None)
        matched_shift = next((s for s in shift_rows if s["title"] and any(tok in low for tok in re.findall(r"[a-z]{4,}", s["title"].lower()))), None)
        if matched_person and matched_shift and "assign" in low:
            fields = {
                "person_id": matched_person["id"],
                "person_name": matched_person["name"],
                "shift_id": matched_shift["id"],
                "shift_title": matched_shift["title"],
                "shift_date": matched_shift["shift_date"],
            }
            summary = f"Assign {matched_person['name']} to shift '{matched_shift['title']}' ({matched_shift['shift_date']} {matched_shift['start_time']}–{matched_shift['end_time']})."
            return "assign_shift", fields, warnings, summary
        if "shift" in low or "schedule" in low:
            date_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
            if date_match:
                shift_date = date_match.group(1)
            elif "tomorrow" in low:
                shift_date = (date.today() + timedelta(days=1)).isoformat()
            else:
                shift_date = date.today().isoformat()
            times = re.findall(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\b", low)
            start_t = times[0].strip() if len(times) >= 1 and (":" in times[0] or "am" in times[0] or "pm" in times[0]) else "09:00"
            end_t = times[1].strip() if len(times) >= 2 and (":" in times[1] or "am" in times[1] or "pm" in times[1]) else "12:00"
            cleaned_title = re.sub(r"^(?:please\s+)?(?:schedule|add|create)\s+(?:a\s+)?(?:volunteer\s+)?shift\s*", "", text, flags=re.IGNORECASE)
            cleaned_title = re.split(r"\b(?:on|for|tomorrow|today|from|at)\b", cleaned_title, maxsplit=1, flags=re.IGNORECASE)[0].strip(" ,.-")
            title = (cleaned_title or "Pantry Volunteer Shift")[:100]
            fields = {
                "title": title,
                "shift_date": shift_date,
                "start_time": start_t,
                "end_time": end_t,
                "location": "St. Joseph's Pantry",
                "capacity": 2,
                "person_id": matched_person["id"] if matched_person else None,
                "person_name": matched_person["name"] if matched_person else "",
            }
            summary = f"Schedule shift '{title}' on {shift_date} ({start_t}–{end_t})" + (f" and assign {matched_person['name']}." if matched_person else ".")
            return "create_shift", fields, warnings, summary

    # 1f. Record pantry expense (e.g., "Spent $85.50 at Stater Bros for produce")
    if any(w in low for w in ("spent ", "expense ", "bought ", "purchased ")) and re.search(r"\$?\d+(?:\.\d{1,2})?", text):
        amt_match = re.search(r"\$\s*([0-9]+(?:\.[0-9]{1,2})?)", text) or re.search(r"\b([0-9]+(?:\.[0-9]{1,2})?)\b", text)
        amount = float(amt_match.group(1)) if amt_match else 0.0
        vendor_match = re.search(r"\b(?:at|from)\s+([A-Za-z0-9 &'.-]{2,50}?)(?:\s+(?:for|on|today)\b|$)", text, flags=re.IGNORECASE)
        vendor = vendor_match.group(1).strip() if vendor_match else "Local Grocery Vendor"
        category = "Food Purchase" if any(k in low for k in ("food", "produce", "milk", "grocery", "groceries", "soup", "beans", "bread", "meat")) else "Pantry Supplies"
        fields = {
            "vendor": vendor,
            "amount": amount,
            "category": category,
            "purpose": text[:300],
            "purchase_date": date.today().isoformat(),
        }
        summary = f"Record ${amount:,.2f} {category.lower()} expense at {vendor}."
        return "record_expense", fields, warnings, summary

    # 1g. Prepare General Household Bags batch (e.g., "Prepared 25 standard household bags")
    if any(w in low for w in ("prepared ", "packed ", "assembled ")) and "bag" in low:
        qty_match = re.search(r"\b(\d{1,4})\b", text)
        qty = int(qty_match.group(1)) if qty_match else 1
        fields = {
            "package_type": "Standard Household Bag",
            "quantity_prepared": qty,
            "prepared_by": "Pantry Team",
            "notes": text[:300],
        }
        summary = f"Record {qty} prepared Standard Household Bag(s) in the bag inventory."
        return "prepare_bags", fields, warnings, summary

    # Try Gemini Structured Tool-Calling for complex/natural phrasing when configured
    gem_parsed = _try_gemini_nl_parse(text, org_id)
    if gem_parsed is not None:
        return gem_parsed

    # 2. Inventory receipt detection
    if any(w in low for w in ("received", "restock", "stock", "add inventory", "delivered", "cans", "bags", "boxes", "jars", "lbs", "pounds")):
        qty_match = re.search(r"\b(\d{1,5})\b", text)
        qty = int(qty_match.group(1)) if qty_match else 0
        if qty <= 0:
            qty = 1
            warnings.append("Quantity was not clearly specified; defaulted to 1. Please verify before confirming.")
        inv_items = m.query("SELECT id, name, unit, category FROM inventory WHERE org_id = ?", (org_id,))
        matched_item = None
        best_score = 0
        for it in inv_items:
            tokens = [t for t in re.findall(r"[a-z]{3,}", it["name"].lower())]
            score = sum(1 for t in tokens if t in low)
            if score > best_score:
                best_score = score
                matched_item = it
        if not matched_item:
            # Extract a clean new item name
            cleaned = re.sub(r"^(?:received|restocked|restock|add|added|got|delivered)\s+\d+\s*", "", text, flags=re.IGNORECASE).strip(" .,")
            item_name = (cleaned or "Pantry Food Item")[:80]
            warnings.append(f"No existing inventory item matched; confirming will create a new item '{item_name}'.")
            fields = {
                "item_id": None,
                "item_name": item_name,
                "category": "Food pantry",
                "unit": "items",
                "delta": qty,
                "reason": "Inventory receipt",
                "note": text[:400],
            }
            summary = f"Create new inventory item '{item_name}' with opening stock of {qty} items."
            return "inventory_receipt", fields, warnings, summary

        fields = {
            "item_id": matched_item["id"],
            "item_name": matched_item["name"],
            "unit": matched_item["unit"],
            "delta": qty,
            "reason": "Inventory receipt",
            "note": text[:400],
        }
        summary = f"Add +{qty} {matched_item['unit']} to existing inventory item '{matched_item['name']}'."
        return "inventory_receipt", fields, warnings, summary

    # 3. Household assistance request draft
    hh_match = re.search(r"(?:family|household)\s+of\s+(\d{1,2})|(\d{1,2})\s+(?:people|persons|members)", low)
    hh_size = int(next(g for g in hh_match.groups() if g)) if hh_match else 1
    if not hh_match:
        warnings.append("Household size was not specified; defaulted to 1.")
    phone_match = re.search(r"(\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}|\d{3}-\d{4})", text)
    email_match = re.search(r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", text)
    name_match = re.search(
        r"(?:household|family|for|add|intake|request\s+for)\s+([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,2})",
        text,
        flags=re.IGNORECASE,
    )
    raw_name = name_match.group(1).strip() if name_match else ""
    if raw_name.lower() in ("family", "household", "of", "new", "a", "the"):
        raw_name = ""
    name = raw_name.title() if raw_name else "New Household"
    if not name_match:
        warnings.append("Household name could not be extracted confidently; please enter the name before confirming.")
    urgency = "Urgent" if any(u in low for u in ("urgent", "emergency", "today", "tonight", "no food")) else "Standard"
    need = "Food pantry box"
    if "hygiene" in low or "diaper" in low:
        need = "Hygiene supplies"
    elif "formula" in low or "baby" in low:
        need = "Infant formula & food"
    elif "produce" in low:
        need = "Fresh produce & food box"
    fields = {
        "name": name,
        "household": max(1, min(50, hh_size)),
        "need": need,
        "urgency": urgency,
        "phone": phone_match.group(1) if phone_match else "",
        "email": email_match.group(1) if email_match else "",
        "notes": text[:1000],
    }
    summary = f"Create assistance request draft for {name} (household of {fields['household']}, {need}, {urgency} priority)."
    return "household_request", fields, warnings, summary


@router.post("/api/assistant/nl-draft")
def create_nl_draft(payload: dict, request: Request):
    from ai_operations import detect_and_sanitize_injection

    m = _m()
    if hasattr(m, "_require_pantry_roles"):
        m._require_pantry_roles(
            request,
            {"director", "director_admin", "intake_staff", "distribution_volunteer", "inventory_staff"},
            "Your role cannot create assistant action drafts.",
        )
    org_id = _org_id()
    instruction = str(payload.get("instruction", "")).strip()
    source = str(payload.get("source", "text")).strip().lower()
    if source not in ("text", "voice"):
        source = "text"
    if not instruction or len(instruction) > 1000:
        raise HTTPException(400, "Enter an instruction between 1 and 1,000 characters.")

    inj = detect_and_sanitize_injection(instruction)
    if inj.detected:
        raise HTTPException(
            400,
            "Instruction contained disallowed prompt-injection patterns and was blocked. Please describe the pantry record in plain language.",
        )

    action_type, fields, warnings, summary = _parse_nl_instruction(inj.sanitized_text, org_id)
    fields["_op"] = action_type
    db_action_type = (
        action_type
        if action_type in ("inventory_receipt", "donation_record", "household_request")
        else ("household_request" if action_type in ("household_distribution", "delete_household") else "inventory_receipt")
    )
    token = "nld_" + secrets.token_urlsafe(12)
    now = m.stamp()
    actor = _actor_label(request)
    draft_record = {
        "id": 0,
        "draft_token": token,
        "action_type": db_action_type,
        "raw_instruction": inj.sanitized_text,
        "parsed_json": json.dumps(fields, default=str),
        "status": "Pending",
        "idempotency_key": "",
        "result_json": "",
        "created_by": actor,
        "confirmed_by": "",
        "created_at": now,
        "confirmed_at": None,
        "org_id": org_id,
    }
    _FALLBACK_DRAFTS[token] = draft_record
    try:
        m.run(
            """INSERT INTO nl_action_drafts(draft_token, action_type, raw_instruction, parsed_json, status, created_by, created_at, org_id)
               VALUES(?,?,?,?,?,?,?,?)""",
            (token, db_action_type, inj.sanitized_text, draft_record["parsed_json"], "Pending", actor, now, org_id),
        )
    except Exception:
        pass
    return {
        "draft_token": token,
        "action_type": action_type,
        "source": source,
        "summary": summary,
        "fields": fields,
        "warnings": warnings,
        "status": "Pending",
        "requires_confirmation": True,
        "direct_write_allowed": False,
        "created_at": now,
    }


@router.post("/api/assistant/nl-confirm")
def confirm_nl_draft(payload: dict, request: Request):
    m = _m()
    if hasattr(m, "_require_pantry_roles"):
        m._require_pantry_roles(
            request,
            {"director", "director_admin", "intake_staff", "distribution_volunteer", "inventory_staff"},
            "Your role cannot confirm assistant actions.",
        )
    org_id = _org_id()
    draft_token = str(payload.get("draft_token", "")).strip()
    confirmed = payload.get("confirmed") is True
    overrides = payload.get("overrides") if isinstance(payload.get("overrides"), dict) else {}
    idem_key = (
        str(payload.get("idempotency_key") or request.headers.get("Idempotency-Key") or "").strip()[:120]
    )

    if not confirmed:
        raise HTTPException(
            400,
            "Explicit human confirmation (confirmed=true) is required before any database change.",
        )
    if not draft_token:
        raise HTTPException(400, "draft_token is required.")

    try:
        draft = m.one(
            "SELECT * FROM nl_action_drafts WHERE draft_token = ? AND org_id = ?",
            (draft_token, org_id),
        )
    except Exception:
        draft = None
    if not draft:
        fb = _FALLBACK_DRAFTS.get(draft_token)
        if fb and int(fb.get("org_id") or 0) == int(org_id):
            draft = fb
    if not draft:
        raise HTTPException(404, "Draft not found.")
    if draft["status"] == "Cancelled":
        raise HTTPException(409, "This draft was cancelled and cannot be confirmed.")
    if draft["status"] == "Confirmed":
        return {
            "ok": True,
            "idempotent_replay": True,
            "draft_token": draft_token,
            "action_type": draft["action_type"],
            "result": json.loads(draft["result_json"] or "{}"),
            "confirmed_at": draft["confirmed_at"],
        }
    if idem_key:
        try:
            existing_idem = m.one(
                "SELECT * FROM nl_action_drafts WHERE org_id = ? AND idempotency_key = ? AND status = 'Confirmed'",
                (org_id, idem_key),
            )
        except Exception:
            existing_idem = None
        if existing_idem:
            return {
                "ok": True,
                "idempotent_replay": True,
                "draft_token": existing_idem["draft_token"],
                "action_type": existing_idem["action_type"],
                "result": json.loads(existing_idem["result_json"] or "{}"),
                "confirmed_at": existing_idem["confirmed_at"],
            }

    fields = json.loads(draft["parsed_json"] or "{}")
    fields.update({k: v for k, v in overrides.items() if v is not None})
    action_type = str(fields.get("_op") or draft["action_type"])
    actor = _actor_label(request)
    user = getattr(request.state, "user", None)
    now = m.stamp()
    result: dict[str, Any] = {}

    if action_type == "inventory_receipt":
        delta = int(fields.get("delta") or 0)
        if delta <= 0 or delta > 100000:
            raise HTTPException(400, "Inventory receipt quantity must be between 1 and 100,000.")
        item_id = fields.get("item_id")
        if item_id:
            mv = m.Movement(
                delta=delta,
                reason=str(fields.get("reason") or "Inventory receipt")[:120],
                note=str(fields.get("note") or "")[:500],
            )
            updated_item = m.movement(int(item_id), mv)
            result = {"inventory_item": updated_item, "delta": delta}
        else:
            item_model = m.Item(
                name=str(fields.get("item_name") or "Pantry Item").strip()[:120],
                category=str(fields.get("category") or "Food pantry").strip()[:80],
                quantity=delta,
                unit=str(fields.get("unit") or "items").strip()[:40],
                reorder_at=int(fields.get("reorder_at") or 10),
                location=str(fields.get("location") or "Pantry").strip()[:80],
            )
            created_item = m.add_item(item_model)
            result = {"inventory_item": created_item, "delta": delta}

    elif action_type == "inventory_adjustment":
        delta = int(fields.get("delta") or 0)
        item_id = fields.get("item_id")
        if not item_id or delta == 0:
            raise HTTPException(400, "Choose an existing inventory item and a non-zero quantity change.")
        mv = m.Movement(
            delta=delta,
            reason=str(fields.get("reason") or "Stock adjustment")[:120],
            note=str(fields.get("note") or "")[:500],
        )
        updated_item = m.movement(int(item_id), mv)
        result = {"inventory_item": updated_item, "delta": delta}

    elif action_type == "household_distribution":
        rid = int(fields.get("request_id") or 0)
        dist_res = m.quick_distribute_to_household(
            rid,
            {
                "item_id": int(fields.get("item_id") or 0),
                "quantity": int(fields.get("quantity") or 1),
                "household_size": int(fields.get("household_size") or 1),
                "note": str(fields.get("note") or "")[:400],
            },
            request,
        )
        result = dist_res

    elif action_type == "delete_household":
        rid = int(fields.get("request_id") or 0)
        result = m.delete_request(rid, request)

    elif action_type == "assign_shift":
        sid = int(fields.get("shift_id") or 0)
        pid = int(fields.get("person_id") or 0)
        if not sid or not pid:
            raise HTTPException(400, "Both an active volunteer and a scheduled shift are required.")
        existing = m.one(
            "SELECT id FROM volunteer_shift_assignments WHERE shift_id=? AND person_id=? AND org_id=? AND status!='Cancelled'",
            (sid, pid, org_id),
        )
        if not existing:
            m.run(
                """INSERT INTO volunteer_shift_assignments(shift_id,person_id,status,notes,created_by,created_at,org_id)
                   VALUES(?,?,'Assigned','Assigned via Harborlight chat',?,?,?)""",
                (sid, pid, actor, now, org_id),
            )
        result = {"shift_id": sid, "person_id": pid, "person_name": fields.get("person_name", ""), "shift_title": fields.get("shift_title", "")}

    elif action_type == "create_shift":
        title = str(fields.get("title") or "Pantry Volunteer Shift").strip()[:100]
        sdate = str(fields.get("shift_date") or date.today().isoformat())
        stime = str(fields.get("start_time") or "09:00")
        etime = str(fields.get("end_time") or "12:00")
        loc = str(fields.get("location") or "St. Joseph's Pantry")
        cap = int(fields.get("capacity") or 2)
        pid = fields.get("person_id")
        with m.connect() as c:
            row = c.execute(
                """INSERT INTO shifts(person_id,title,shift_date,start_time,end_time,location,status,capacity,required_skills,org_id)
                   VALUES(?,?,?,?,?,?,'Scheduled',?,'',?) RETURNING id""",
                (pid, title, sdate, stime, etime, loc, cap, org_id),
            ).fetchone()
            new_sid = row["id"]
            if pid:
                c.execute(
                    """INSERT INTO volunteer_shift_assignments(shift_id,person_id,status,notes,created_by,created_at,org_id)
                       VALUES(?,?,'Assigned','Assigned via Harborlight chat',?,?,?)""",
                    (new_sid, int(pid), actor, now, org_id),
                )
        result = {"shift_id": new_sid, "title": title, "shift_date": sdate, "start_time": stime, "end_time": etime}

    elif action_type == "record_expense":
        import st_josephs_ops as sj
        sj.ensure_st_josephs_tables()
        vendor = str(fields.get("vendor") or "Local Vendor").strip()[:120]
        amount = float(fields.get("amount") or 0)
        if amount <= 0:
            raise HTTPException(400, "Expense amount must be greater than zero.")
        category = str(fields.get("category") or "Food Purchase").strip()[:80]
        purpose = str(fields.get("purpose") or "")[:300]
        pdate = str(fields.get("purchase_date") or date.today().isoformat())
        with m.connect() as c:
            cur = c.execute(
                """INSERT INTO sj_expenses(org_id,purchase_date,vendor,amount,category,purpose,funding_source,receipt_ref,inventory_lot_id,recorded_by,created_at)
                   VALUES(?,?,?,?,?,?,'','','',?,?)""",
                (org_id, pdate, vendor, amount, category, purpose, actor, now),
            )
            exp_id = cur.lastrowid
        result = {"expense_id": exp_id, "vendor": vendor, "amount": amount, "category": category}

    elif action_type == "prepare_bags":
        import st_josephs_ops as sj
        sj.ensure_st_josephs_tables()
        qty = max(1, int(fields.get("quantity_prepared") or 1))
        ptype = str(fields.get("package_type") or "Standard Household Bag").strip()[:80]
        with m.connect() as c:
            cur = c.execute(
                """INSERT INTO sj_package_batches(org_id,package_type,prepared_qty,distributed_qty,remaining_qty,prepared_date,prepared_by,holiday_event_id,created_at)
                   VALUES(?,?,?,0,?,?,?,NULL,?)""",
                (org_id, ptype, qty, qty, date.today().isoformat(), actor, now),
            )
            batch_id = cur.lastrowid
        result = {"batch_id": batch_id, "package_type": ptype, "quantity_prepared": qty}

    elif action_type == "donation_record":
        donor_id = fields.get("donor_id")
        donor_name = str(fields.get("donor_name") or "Community Donor").strip()[:120]
        if not donor_id:
            donor_model = m.Donor(
                name=donor_name,
                donor_type="Food donor" if fields.get("donation_type") == "In-kind" else "Individual",
                contribution=str(fields.get("in_kind_description") or "Donation")[:120],
                amount=0,
                last_gift=str(fields.get("received_at") or date.today().isoformat()),
            )
            created_donor = m.add_donor(donor_model)
            donor_id = created_donor["id"]
        donation_type = str(fields.get("donation_type") or "In-kind")
        if donation_type not in ("Monetary", "In-kind"):
            donation_type = "In-kind"
        donation_model = m.DonationCreate(
            donation_type=donation_type,
            amount=float(fields.get("amount") or 0),
            currency=str(fields.get("currency") or "USD")[:10],
            payment_method=str(fields.get("payment_method") or ("In-kind" if donation_type == "In-kind" else "Other"))[:60],
            received_at=str(fields.get("received_at") or date.today().isoformat()),
            in_kind_description=str(fields.get("in_kind_description") or "")[:300],
            notes=str(fields.get("notes") or "")[:500],
        )
        created_donation = m.record_donation(int(donor_id), donation_model, request)
        inv_result = None
        if donation_type == "In-kind" and fields.get("item_id") and int(fields.get("quantity") or 0) > 0:
            mv = m.Movement(
                delta=int(fields["quantity"]),
                reason="Donation received",
                note=f"Donor: {donor_name} · {fields.get('in_kind_description', '')}"[:500],
            )
            inv_result = m.movement(int(fields["item_id"]), mv)
        result = {"donation": created_donation, "inventory_item": inv_result}

    elif action_type == "household_request":
        req_model = m.Intake(
            name=str(fields.get("name") or "").strip()[:120],
            phone=str(fields.get("phone") or "").strip()[:40],
            email=str(fields.get("email") or "").strip()[:120],
            household=max(1, min(50, int(fields.get("household") or 1))),
            need=str(fields.get("need") or "Food pantry box").strip()[:120],
            urgency="Urgent" if str(fields.get("urgency") or "Standard") == "Urgent" else "Standard",
            notes=str(fields.get("notes") or "").strip()[:2000],
        )
        if len(req_model.name) < 2:
            raise HTTPException(400, "Household name must be at least 2 characters.")
        created_req = m.add_request(req_model, request)
        result = {"request": created_req}
    else:
        raise HTTPException(400, "Unsupported draft action type.")

    if draft_token in _FALLBACK_DRAFTS:
        _FALLBACK_DRAFTS[draft_token]["status"] = "Confirmed"
        _FALLBACK_DRAFTS[draft_token]["idempotency_key"] = idem_key
        _FALLBACK_DRAFTS[draft_token]["result_json"] = json.dumps(result, default=str)
        _FALLBACK_DRAFTS[draft_token]["confirmed_by"] = actor
        _FALLBACK_DRAFTS[draft_token]["confirmed_at"] = now

    try:
        with m.connect() as c:
            if draft.get("id"):
                c.execute(
                    """UPDATE nl_action_drafts
                       SET status = 'Confirmed', idempotency_key = ?, result_json = ?, confirmed_by = ?, confirmed_at = ?
                       WHERE id = ? AND org_id = ?""",
                    (idem_key, json.dumps(result, default=str), actor, now, draft["id"], org_id),
                )
            m.append_audit_event(
                c,
                user.get("uid") if user else None,
                "NL_ACTION_CONFIRMED",
                f"action_type={action_type}; draft_token={draft_token}",
                now,
                org_id,
            )
    except Exception:
        pass
    return {
        "ok": True,
        "idempotent_replay": False,
        "draft_token": draft_token,
        "action_type": action_type,
        "result": result,
        "confirmed_at": now,
    }


@router.post("/api/assistant/nl-cancel")
def cancel_nl_draft(payload: dict):
    m = _m()
    org_id = _org_id()
    draft_token = str(payload.get("draft_token", "")).strip()
    if not draft_token:
        raise HTTPException(400, "draft_token is required.")
    try:
        draft = m.one("SELECT id, status FROM nl_action_drafts WHERE draft_token = ? AND org_id = ?", (draft_token, org_id))
    except Exception:
        draft = None
    if not draft:
        fb = _FALLBACK_DRAFTS.get(draft_token)
        if fb and int(fb.get("org_id") or 0) == int(org_id):
            draft = fb
    if not draft:
        raise HTTPException(404, "Draft not found.")
    if draft["status"] == "Confirmed":
        raise HTTPException(409, "Confirmed drafts cannot be cancelled.")
    if draft_token in _FALLBACK_DRAFTS:
        _FALLBACK_DRAFTS[draft_token]["status"] = "Cancelled"
    try:
        if draft.get("id"):
            m.run("UPDATE nl_action_drafts SET status = 'Cancelled' WHERE id = ? AND org_id = ?", (draft["id"], org_id))
    except Exception:
        pass
    return {"ok": True, "draft_token": draft_token, "status": "Cancelled"}


# =============================================================================
# PR-07: Proactive Attention Queue (deterministic rules + safe dismiss/snooze)
# =============================================================================


@router.get("/api/attention-queue")
def get_attention_queue(request: Request, include_dismissed: bool = False):
    m = _m()
    if hasattr(m, "_require_pantry_roles"):
        m._require_pantry_roles(
            request,
            {"director", "director_admin", "intake_staff", "distribution_volunteer", "inventory_staff", "volunteer_coordinator", "finance_staff"},
            "Your role does not have access to the pantry attention queue.",
        )
    org_id = _org_id()
    now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
    now_iso = now_dt.isoformat(timespec="seconds") + "Z"
    overdue_cutoff = (now_dt - timedelta(days=3)).isoformat(timespec="seconds") + "Z"
    today_str = date.today().isoformat()

    items: list[dict[str, Any]] = []

    # 1. Overdue or Urgent open requests
    open_reqs = m.query(
        """SELECT id, ref, name, phone, email, household, need, urgency, status, notes, created_at
           FROM requests
           WHERE org_id = ? AND status NOT IN ('Fulfilled', 'Cancelled')
           ORDER BY created_at ASC""",
        (org_id,),
    )
    for r in open_reqs:
        is_overdue = bool(r["created_at"] and str(r["created_at"]) < overdue_cutoff)
        if r["urgency"] == "Urgent" or is_overdue:
            reason_txt = (
                f"Urgent request open since {str(r['created_at'])[:10]}."
                if r["urgency"] == "Urgent"
                else f"Open for more than 3 days (created {str(r['created_at'])[:10]})."
            )
            items.append(
                {
                    "item_key": f"request-overdue-{r['id']}",
                    "category": "overdue_request",
                    "severity": "high" if r["urgency"] == "Urgent" else "medium",
                    "title": f"{'Urgent' if r['urgency'] == 'Urgent' else 'Overdue'} request: {r['name']}",
                    "explanation": f"{reason_txt} Household of {r['household']} · {r['need']} ({r['status']}).",
                    "record_type": "request",
                    "record_id": r["id"],
                    "nav_view": "households",
                    "action": "open_workflow",
                }
            )
        # 2. Incomplete household records
        if not (r["phone"] or "").strip() and not (r["email"] or "").strip():
            items.append(
                {
                    "item_key": f"request-incomplete-{r['id']}",
                    "category": "incomplete_record",
                    "severity": "low",
                    "title": f"Incomplete contact info: {r['name']}",
                    "explanation": f"Request {r['ref']} has no phone number or email on file for follow-up.",
                    "record_type": "request",
                    "record_id": r["id"],
                    "nav_view": "households",
                    "action": "open_workflow",
                }
            )

    # 3. Potential duplicate households (never auto-merged)
    all_reqs = m.query(
        "SELECT id, ref, name, status FROM requests WHERE org_id = ? AND status != 'Cancelled' ORDER BY id DESC",
        (org_id,),
    )
    by_name: dict[str, list[dict[str, Any]]] = {}
    for r in all_reqs:
        key = str(r["name"] or "").strip().lower()
        if key and key != "redacted individual":
            by_name.setdefault(key, []).append(r)
    for norm_name, group in by_name.items():
        if len(group) > 1:
            sample = group[0]
            slug = re.sub(r"[^a-z0-9]+", "-", norm_name).strip("-")[:40]
            items.append(
                {
                    "item_key": f"duplicate-household-{slug}",
                    "category": "potential_duplicate",
                    "severity": "medium",
                    "title": f"Potential duplicate household: {sample['name']}",
                    "explanation": f"{len(group)} records share this name ({', '.join(x['ref'] for x in group[:3])}). Review manually — Harborlight never automatically merges beneficiary records.",
                    "record_type": "request",
                    "record_id": sample["id"],
                    "nav_view": "households",
                    "action": "open_workflow",
                }
            )

    # 4. Low inventory
    inv_rows = m.query(
        """SELECT i.id, i.name, i.unit, i.quantity, i.reorder_at,
                  COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a
                            WHERE a.item_id = i.id AND a.status = 'Reserved'), 0) AS reserved_quantity
           FROM inventory i WHERE i.org_id = ? ORDER BY i.name""",
        (org_id,),
    )
    for it in inv_rows:
        avail = max(0, int(it["quantity"]) - int(it["reserved_quantity"]))
        if avail <= int(it["reorder_at"] or 0):
            items.append(
                {
                    "item_key": f"low-stock-{it['id']}",
                    "category": "low_stock",
                    "severity": "high" if avail == 0 else "medium",
                    "title": f"{'Out of stock' if avail == 0 else 'Low stock'}: {it['name']}",
                    "explanation": f"{avail} {it['unit']} available ({it['quantity']} on hand, {it['reserved_quantity']} reserved; threshold {it['reorder_at']}).",
                    "record_type": "inventory",
                    "record_id": it["id"],
                    "nav_view": "inventory",
                    "action": "navigate",
                }
            )

    # 5. Incomplete / unacknowledged donations
    pending_donations = m.query(
        """SELECT dn.id, dn.receipt_ref, dn.received_at, dn.donation_type, d.name AS donor_name
           FROM donations dn
           JOIN donors d ON d.id = dn.donor_id
           WHERE dn.org_id = ? AND dn.acknowledgement_status = 'Pending'
           ORDER BY dn.received_at ASC LIMIT 15""",
        (org_id,),
    )
    for dn in pending_donations:
        items.append(
            {
                "item_key": f"donation-ack-{dn['id']}",
                "category": "incomplete_donation",
                "severity": "low",
                "title": f"Pending donation acknowledgement: {dn['donor_name']}",
                "explanation": f"{dn['donation_type']} gift {dn['receipt_ref']} received {dn['received_at']} has not been marked acknowledged.",
                "record_type": "donation",
                "record_id": dn["id"],
                "nav_view": "inventory",
                "action": "navigate",
            }
        )

    # 6. Unassigned / understaffed volunteer shifts
    shifts = m.query(
        """SELECT s.id, s.title, s.shift_date, s.start_time, s.capacity,
                  (SELECT COUNT(*) FROM volunteer_shift_assignments a
                   WHERE a.shift_id = s.id AND a.status != 'Cancelled') AS assigned_count
           FROM shifts s
           WHERE s.org_id = ? AND s.status = 'Scheduled' AND s.shift_date >= ?
           ORDER BY s.shift_date ASC LIMIT 20""",
        (org_id, today_str),
    )
    for sh in shifts:
        assigned = int(sh["assigned_count"] or 0)
        cap = int(sh["capacity"] or 1)
        if assigned < cap:
            items.append(
                {
                    "item_key": f"shift-gap-{sh['id']}",
                    "category": "unassigned_shift",
                    "severity": "medium",
                    "title": f"Volunteer shift needs coverage: {sh['title']}",
                    "explanation": f"{sh['shift_date']} at {sh['start_time']} has {assigned} of {cap} volunteer slots filled.",
                    "record_type": "shift",
                    "record_id": sh["id"],
                    "nav_view": "volunteers",
                    "action": "navigate",
                }
            )

    # Attach dismissal/snooze history
    dismissal_rows = m.query(
        "SELECT * FROM attention_dismissals WHERE org_id = ? ORDER BY id DESC",
        (org_id,),
    )
    history_by_key: dict[str, list[dict[str, Any]]] = {}
    for row in dismissal_rows:
        history_by_key.setdefault(row["item_key"], []).append(row)

    visible: list[dict[str, Any]] = []
    dismissed_count = 0
    for item in items:
        hist = history_by_key.get(item["item_key"], [])
        latest = hist[0] if hist else None
        is_hidden = False
        snoozed_until = ""
        if latest:
            if latest["action"] == "dismissed":
                is_hidden = True
            elif latest["action"] == "snoozed" and latest["snooze_until"] and latest["snooze_until"] > now_iso:
                is_hidden = True
                snoozed_until = latest["snooze_until"]
        item["dismissed"] = is_hidden
        item["snoozed_until"] = snoozed_until
        item["history_count"] = len(hist)
        item["last_action"] = latest["action"] if latest else None
        if is_hidden:
            dismissed_count += 1
        if include_dismissed or not is_hidden:
            visible.append(item)

    return {
        "generated_at": now_iso,
        "active_count": sum(1 for x in items if not x["dismissed"]),
        "dismissed_count": dismissed_count,
        "items": visible,
        "auto_merge_enabled": False,
    }


@router.post("/api/attention-queue/{item_key}/dismiss")
def dismiss_attention_item(item_key: str, payload: dict, request: Request):
    m = _m()
    org_id = _org_id()
    safe_key = re.sub(r"[^a-zA-Z0-9._-]", "", item_key)[:100]
    if not safe_key:
        raise HTTPException(400, "Invalid attention item key.")
    action = str(payload.get("action", "dismissed")).strip().lower()
    if action not in ("dismissed", "snoozed"):
        raise HTTPException(400, "Action must be 'dismissed' or 'snoozed'.")
    reason = str(payload.get("reason", "")).strip()[:300]
    snooze_until = ""
    if action == "snoozed":
        hours = max(1, min(168, int(payload.get("snooze_hours") or 24)))
        snooze_until = (
            datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=hours)
        ).isoformat(timespec="seconds") + "Z"
    now = m.stamp()
    actor = _actor_label(request)
    m.run(
        """INSERT INTO attention_dismissals(item_key, action, reason, snooze_until, actor, created_at, org_id)
           VALUES(?,?,?,?,?,?,?)""",
        (safe_key, action, reason, snooze_until, actor, now, org_id),
    )
    return {"ok": True, "item_key": safe_key, "action": action, "snooze_until": snooze_until, "created_at": now}


@router.post("/api/attention-queue/{item_key}/restore")
def restore_attention_item(item_key: str, request: Request):
    m = _m()
    org_id = _org_id()
    safe_key = re.sub(r"[^a-zA-Z0-9._-]", "", item_key)[:100]
    if not safe_key:
        raise HTTPException(400, "Invalid attention item key.")
    now = m.stamp()
    actor = _actor_label(request)
    m.run(
        """INSERT INTO attention_dismissals(item_key, action, reason, snooze_until, actor, created_at, org_id)
           VALUES(?,?,?,?,?,?,?)""",
        (safe_key, "restored", "Restored by staff", "", actor, now, org_id),
    )
    return {"ok": True, "item_key": safe_key, "action": "restored", "created_at": now}


# =============================================================================
# PR-09: Inventory Intelligence (Thresholds, Availability, Consumption, Forecasts)
# =============================================================================


@router.patch("/api/inventory/{iid}")
def update_inventory_settings(iid: int, payload: dict):
    m = _m()
    org_id = _org_id()
    item = m.one("SELECT * FROM inventory WHERE id = ? AND org_id = ?", (iid, org_id))
    if not item:
        raise HTTPException(404, "Inventory item not found.")
    reorder_at = item["reorder_at"]
    if "reorder_at" in payload and payload["reorder_at"] is not None:
        reorder_at = int(payload["reorder_at"])
        if reorder_at < 0 or reorder_at > 100000:
            raise HTTPException(400, "Reorder threshold must be between 0 and 100,000.")
    location = str(payload.get("location", item["location"])).strip()[:80] or item["location"]
    category = str(payload.get("category", item["category"])).strip()[:80] or item["category"]
    unit = str(payload.get("unit", item["unit"])).strip()[:40] or item["unit"]
    m.run(
        "UPDATE inventory SET reorder_at = ?, location = ?, category = ?, unit = ?, updated_at = ? WHERE id = ? AND org_id = ?",
        (reorder_at, location, category, unit, m.stamp(), iid, org_id),
    )
    return m.one("SELECT * FROM inventory WHERE id = ? AND org_id = ?", (iid, org_id))


@router.get("/api/inventory/intelligence")
def inventory_intelligence():
    m = _m()
    org_id = _org_id()
    since_7d = (date.today() - timedelta(days=6)).isoformat()
    since_30d = (date.today() - timedelta(days=29)).isoformat()

    items = m.query(
        """SELECT i.id, i.name, i.category, i.quantity, i.unit, i.reorder_at, i.location, i.updated_at,
                  COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a
                            WHERE a.item_id = i.id AND a.status = 'Reserved'), 0) AS reserved_quantity
           FROM inventory i
           WHERE i.org_id = ?
           ORDER BY i.name""",
        (org_id,),
    )
    moves = m.query(
        """SELECT item_id, delta, created_at
           FROM movements
           WHERE org_id = ? AND substr(created_at, 1, 10) >= ?""",
        (org_id, since_30d),
    )
    by_item: dict[int, list[dict[str, Any]]] = {}
    for mv in moves:
        by_item.setdefault(int(mv["item_id"]), []).append(mv)

    enriched: list[dict[str, Any]] = []
    for it in items:
        on_hand = int(it["quantity"])
        reserved = int(it["reserved_quantity"])
        available = max(0, on_hand - reserved)
        threshold = int(it["reorder_at"] or 0)
        status = "Out of stock" if available <= 0 else ("Low stock" if available <= threshold else "In stock")

        item_moves = by_item.get(int(it["id"]), [])
        consumed_7d = sum(abs(int(x["delta"])) for x in item_moves if int(x["delta"]) < 0 and str(x["created_at"])[:10] >= since_7d)
        consumed_30d = sum(abs(int(x["delta"])) for x in item_moves if int(x["delta"]) < 0)
        received_30d = sum(int(x["delta"]) for x in item_moves if int(x["delta"]) > 0)
        outbound_events_30d = sum(1 for x in item_moves if int(x["delta"]) < 0)

        avg_daily = round(consumed_30d / 30.0, 2) if consumed_30d > 0 else 0.0
        if outbound_events_30d >= 3 and avg_daily > 0:
            days_supply = round(available / avg_daily, 1)
            weekly_need = round(avg_daily * 7.0, 1)
            forecast = {
                "available": True,
                "is_estimate": True,
                "estimated_days_of_supply": days_supply,
                "estimated_weekly_need": weekly_need,
                "label": "Estimate only — based on 30-day historical distribution usage. Staff must verify before ordering.",
            }
        else:
            forecast = {
                "available": False,
                "is_estimate": True,
                "estimated_days_of_supply": None,
                "estimated_weekly_need": None,
                "label": "Insufficient historical data for a demand estimate (requires at least 3 outbound distributions in the last 30 days).",
            }

        enriched.append(
            {
                "id": it["id"],
                "name": it["name"],
                "category": it["category"],
                "unit": it["unit"],
                "location": it["location"],
                "on_hand": on_hand,
                "reserved": reserved,
                "available": available,
                "reorder_at": threshold,
                "status": status,
                "consumed_7d": consumed_7d,
                "consumed_30d": consumed_30d,
                "received_30d": received_30d,
                "outbound_movements_30d": outbound_events_30d,
                "avg_daily_usage_30d": avg_daily,
                "forecast": forecast,
            }
        )

    return {
        "generated_at": m.stamp(),
        "period_30d_start": since_30d,
        "total_items": len(enriched),
        "low_stock_count": sum(1 for x in enriched if x["status"] in ("Low stock", "Out of stock")),
        "automatic_ordering_enabled": False,
        "items": enriched,
    }


# =============================================================================
# PR-10: Approved Knowledge Center (Admin-managed, Staff-searchable, Cited)
# =============================================================================

_PII_GUARD_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")


@router.get("/api/knowledge")
def list_knowledge_docs(
    request: Request,
    q: str = Query("", max_length=200),
    include_all: bool = False,
):
    m = _m()
    org_id = _org_id()
    user = getattr(request.state, "user", None)
    is_admin = m.AUTH_DISABLED or (user and user.get("role") == "admin")
    show_all = include_all and is_admin

    params: list[Any] = [org_id]
    sql = "SELECT id, slug, title, category, body, status, updated_by, created_at, updated_at FROM knowledge_documents WHERE org_id = ?"
    if not show_all:
        sql += " AND status = 'Published'"
    term = (q or "").strip().lower()
    if term:
        like = f"%{term}%"
        sql += " AND (lower(title) LIKE ? OR lower(category) LIKE ? OR lower(body) LIKE ?)"
        params.extend([like, like, like])
    sql += " ORDER BY updated_at DESC, id DESC"
    docs = m.query(sql, tuple(params))
    return {"documents": docs, "total": len(docs), "generated_at": m.stamp()}


@router.post("/api/knowledge")
def create_knowledge_doc(payload: dict, request: Request):
    _require_admin(request)
    m = _m()
    org_id = _org_id()
    title = str(payload.get("title", "")).strip()[:160]
    category = str(payload.get("category", "Operations")).strip()[:80] or "Operations"
    body = str(payload.get("body", "")).strip()[:10000]
    status = str(payload.get("status", "Published")).strip()
    if len(title) < 3 or len(body) < 10:
        raise HTTPException(400, "Provide a title (3+ chars) and approved procedure text (10+ chars).")
    if status not in ("Draft", "Published", "Archived"):
        raise HTTPException(400, "Status must be Draft, Published, or Archived.")
    if _PII_GUARD_RE.search(body):
        raise HTTPException(400, "Knowledge Center documents must not contain beneficiary SSNs or personal records.")
    slug_base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "procedure"
    slug = f"{slug_base}-{secrets.token_hex(3)}"
    now = m.stamp()
    actor = _actor_label(request)
    doc_id = m.run(
        """INSERT INTO knowledge_documents(slug, title, category, body, status, updated_by, created_at, updated_at, org_id)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (slug, title, category, body, status, actor, now, now, org_id),
    )
    return m.one("SELECT * FROM knowledge_documents WHERE id = ? AND org_id = ?", (doc_id, org_id))


@router.patch("/api/knowledge/{doc_id}")
def update_knowledge_doc(doc_id: int, payload: dict, request: Request):
    _require_admin(request)
    m = _m()
    org_id = _org_id()
    existing = m.one("SELECT * FROM knowledge_documents WHERE id = ? AND org_id = ?", (doc_id, org_id))
    if not existing:
        raise HTTPException(404, "Knowledge document not found.")
    title = str(payload.get("title", existing["title"])).strip()[:160]
    category = str(payload.get("category", existing["category"])).strip()[:80] or existing["category"]
    body = str(payload.get("body", existing["body"])).strip()[:10000]
    status = str(payload.get("status", existing["status"])).strip()
    if len(title) < 3 or len(body) < 10:
        raise HTTPException(400, "Title and body are required.")
    if status not in ("Draft", "Published", "Archived"):
        raise HTTPException(400, "Status must be Draft, Published, or Archived.")
    if _PII_GUARD_RE.search(body):
        raise HTTPException(400, "Knowledge Center documents must not contain beneficiary SSNs or personal records.")
    now = m.stamp()
    actor = _actor_label(request)
    m.run(
        """UPDATE knowledge_documents
           SET title = ?, category = ?, body = ?, status = ?, updated_by = ?, updated_at = ?
           WHERE id = ? AND org_id = ?""",
        (title, category, body, status, actor, now, doc_id, org_id),
    )
    return m.one("SELECT * FROM knowledge_documents WHERE id = ? AND org_id = ?", (doc_id, org_id))


@router.delete("/api/knowledge/{doc_id}")
def delete_knowledge_doc(doc_id: int, request: Request):
    _require_admin(request)
    m = _m()
    org_id = _org_id()
    existing = m.one("SELECT id FROM knowledge_documents WHERE id = ? AND org_id = ?", (doc_id, org_id))
    if not existing:
        raise HTTPException(404, "Knowledge document not found.")
    m.run("DELETE FROM knowledge_documents WHERE id = ? AND org_id = ?", (doc_id, org_id))
    return {"ok": True, "deleted_id": doc_id}


# =============================================================================
# PR-11: Deterministic Daily, Weekly, Monthly, Yearly & Custom Reporting
# =============================================================================


def _resolve_period(period: str, start_date: str, end_date: str) -> tuple[str, str, str]:
    from st_josephs_ops import _pantry_local_date

    today = date.fromisoformat(_pantry_local_date())
    p = (period or "week").strip().lower()
    if p == "today":
        iso = today.isoformat()
        return iso, iso, f"Today ({iso})"
    if p == "week":
        start = (today - timedelta(days=6)).isoformat()
        end = today.isoformat()
        return start, end, f"Last 7 Days ({start} to {end})"
    if p == "month":
        start = today.replace(day=1).isoformat()
        end = today.isoformat()
        return start, end, f"This Month ({start} to {end})"
    if p == "year":
        start = today.replace(month=1, day=1).isoformat()
        end = today.isoformat()
        return start, end, f"This Year ({start} to {end})"
    if p == "custom" and start_date and end_date:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_date) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", end_date):
            raise HTTPException(400, "Custom dates must use YYYY-MM-DD format.")
        if start_date > end_date:
            raise HTTPException(400, "Start date must be on or before end date.")
        return start_date, end_date, f"Custom Range ({start_date} to {end_date})"
    start = (today - timedelta(days=6)).isoformat()
    end = today.isoformat()
    return start, end, f"Last 7 Days ({start} to {end})"


@router.get("/api/reports/summary")
def reports_summary(
    request: Request,
    period: str = Query("week"),
    start_date: str = Query(""),
    end_date: str = Query(""),
):
    m = _m()
    if hasattr(m, "_require_pantry_roles"):
        m._require_pantry_roles(
            request,
            {"director", "director_admin", "finance_staff", "partner_auditor", "intake_staff"},
            "Your role does not have access to pantry reports.",
        )
    org_id = _org_id()
    p_start, p_end, p_label = _resolve_period(period, start_date, end_date)

    from st_josephs_ops import ensure_st_josephs_tables, service_report_totals, _utc_bounds_for_local_dates

    start_utc, end_utc = _utc_bounds_for_local_dates(p_start, p_end)
    start_iso = start_utc.strftime("%Y-%m-%dT%H:%M:%S") if start_utc else f"{p_start}T00:00:00"
    end_iso = end_utc.strftime("%Y-%m-%dT%H:%M:%S") if end_utc else f"{p_end}T23:59:59"

    reqs = m.query(
        """SELECT id, name, household, need, status, urgency, created_at, updated_at
           FROM requests
           WHERE org_id = ?
             AND (
               (substr(created_at, 1, 10) >= ? AND substr(created_at, 1, 10) <= ?)
               OR (substr(updated_at, 1, 10) >= ? AND substr(updated_at, 1, 10) <= ?)
               OR (created_at >= ? AND created_at <= ?)
               OR (updated_at >= ? AND updated_at <= ?)
             )""",
        (org_id, p_start, p_end, p_start, p_end, start_iso, end_iso, start_iso, end_iso),
    )
    fulfilled = [r for r in reqs if r["status"] == "Fulfilled"]

    ensure_st_josephs_tables()
    with m.connect() as c:
        service_sizes, total_visits, _, packages_distributed = service_report_totals(c, org_id, p_start, p_end)
    households_served = len(service_sizes)
    individuals_served = sum(service_sizes.values())
    total_distributions = total_visits

    all_open = m.query(
        "SELECT id, urgency FROM requests WHERE org_id = ? AND status NOT IN ('Fulfilled', 'Cancelled', 'Archived')",
        (org_id,),
    )
    open_requests = len(all_open)
    urgent_open = sum(1 for r in all_open if r["urgency"] == "Urgent")

    moves = m.query(
        """SELECT delta, reason FROM movements
           WHERE org_id = ? AND substr(created_at, 1, 10) >= ? AND substr(created_at, 1, 10) <= ?""",
        (org_id, p_start, p_end),
    )
    _non_dist = ("recall", "expir", "write-off", "writeoff", "damag", "quarantin", "spoil", "discard", "scrap", "packed bag ingredients")
    _non_recv = ("return", "void", "revers", "undeliver", "prepared bag", "built bag")
    food_received = 0
    food_distributed = 0
    for x in moves:
        delta = int(x["delta"] or 0)
        r_low = str(x.get("reason") or "").lower()
        if delta < 0 and not any(k in r_low for k in _non_dist):
            food_distributed += abs(delta)
        elif delta > 0 and any(k in r_low for k in ("return", "void", "revers", "undeliver")):
            food_distributed = max(0, food_distributed - delta)
        elif delta > 0 and not any(k in r_low for k in _non_recv):
            food_received += delta

    inv_rows = m.query(
        """SELECT i.quantity, i.reorder_at,
                  COALESCE((SELECT SUM(a.quantity) FROM fulfillment_allocations a
                            WHERE a.item_id = i.id AND a.status = 'Reserved'), 0) AS reserved_quantity
           FROM inventory i WHERE i.org_id = ?""",
        (org_id,),
    )
    low_stock_count = sum(
        1 for x in inv_rows if max(0, int(x["quantity"]) - int(x["reserved_quantity"])) <= int(x["reorder_at"] or 0)
    )

    donations = m.query(
        """SELECT d.id, d.receipt_ref, d.donation_type, d.amount, d.payment_method,
                  d.received_at, d.in_kind_description, d.acknowledgement_status, d.notes,
                  COALESCE(dn.name, 'Walk-In Donor') AS donor_name
           FROM donations d
           LEFT JOIN donors dn ON dn.id = d.donor_id
           WHERE d.org_id = ? AND d.received_at >= ? AND d.received_at <= ?
           ORDER BY d.id DESC""",
        (org_id, p_start, p_end),
    )
    donations_count = len(donations)
    monetary_total = round(sum(float(x["amount"] or 0) for x in donations if x["donation_type"] == "Monetary"), 2)
    in_kind_count = sum(1 for x in donations if x["donation_type"] == "In-kind")
    pending_ack_count = sum(1 for x in donations if x["acknowledgement_status"] == "Pending")

    shifts = m.query(
        """SELECT s.id, s.start_time, s.end_time,
                  (SELECT COUNT(*) FROM volunteer_shift_assignments a
                   WHERE a.shift_id = s.id AND a.status != 'Cancelled') AS assigned_count
           FROM shifts s
           WHERE s.org_id = ? AND s.shift_date >= ? AND s.shift_date <= ?""",
        (org_id, p_start, p_end),
    )
    shifts_count = len(shifts)
    volunteer_assignments = sum(int(x["assigned_count"] or 0) for x in shifts)
    est_volunteer_hours_f = 0.0
    used_fallback_hours = False
    for sh in shifts:
        cnt = int(sh["assigned_count"] or 0)
        if cnt <= 0:
            continue
        dur = None
        try:
            st_p = str(sh.get("start_time") or "").strip().split(":")
            en_p = str(sh.get("end_time") or "").strip().split(":")
            if len(st_p) >= 2 and len(en_p) >= 2:
                st_m = int(st_p[0]) * 60 + int(st_p[1])
                en_m = int(en_p[0]) * 60 + int(en_p[1])
                if en_m > st_m:
                    dur = round((en_m - st_m) / 60.0, 2)
        except Exception:
            dur = None
        if dur is None:
            dur = 3.0
            used_fallback_hours = True
        est_volunteer_hours_f += cnt * dur
    est_volunteer_hours = int(est_volunteer_hours_f) if est_volunteer_hours_f.is_integer() else round(est_volunteer_hours_f, 2)

    incomplete_notes: list[str] = []
    if volunteer_assignments > 0 and used_fallback_hours:
        incomplete_notes.append(
            "Some shifts lacked start/end times and were estimated at 3 hours per shift assignment."
        )
    if in_kind_count > 0:
        incomplete_notes.append(
            "In-kind donation counts reflect recorded receipts and are not independently appraised financial valuations."
        )
    if total_visits == 0 and food_received == 0 and donations_count == 0:
        incomplete_notes.append(
            f"No pantry transactions were recorded during {p_label}. Verify whether records were entered outside this date window."
        )

    daily_briefing = (
        f"During {p_label}, the pantry served {households_served} unique household(s) "
        f"({individuals_served} individual(s)) across {total_distributions} completed distribution(s). "
        f"{food_received} stock unit(s) were received and {food_distributed} unit(s) were distributed. "
        f"There are currently {open_requests} open request(s) ({urgent_open} urgent) and {low_stock_count} low-stock item(s)."
    )

    # Unified St. Joseph's operational roll-up (safe if tables are empty/unmigrated)
    sj_bags_prepared = 0
    sj_holiday_events = 0
    sj_deliveries_completed = 0
    sj_expenses_total = 0.0
    try:
        b_row = m.one("SELECT COALESCE(SUM(prepared_qty),0) AS tot FROM sj_package_batches WHERE org_id=? AND prepared_date>=? AND prepared_date<=?", (org_id, p_start, p_end))
        sj_bags_prepared = int((b_row or {}).get("tot") or 0)
    except Exception:
        pass
    try:
        h_row = m.one("SELECT COUNT(*) AS cnt FROM sj_holiday_events WHERE org_id=?", (org_id,))
        sj_holiday_events = int((h_row or {}).get("cnt") or 0)
    except Exception:
        pass
    try:
        d_row = m.one("SELECT COUNT(*) AS cnt FROM sj_deliveries WHERE org_id=? AND status='delivered'", (org_id,))
        sj_deliveries_completed = int((d_row or {}).get("cnt") or 0)
    except Exception:
        pass
    try:
        e_row = m.one("SELECT COALESCE(SUM(amount),0) AS tot FROM sj_expenses WHERE org_id=? AND purchase_date>=? AND purchase_date<=?", (org_id, p_start, p_end))
        sj_expenses_total = round(float((e_row or {}).get("tot") or 0), 2)
    except Exception:
        pass

    detail_households = [
        {
            "id": r["id"],
            "name": str(r["name"] or "Neighbor"),
            "household": int(r["household"] or 1),
            "need": str(r.get("need") or "General Household Bag"),
            "updated_at": str(r.get("updated_at") or r.get("created_at") or ""),
        }
        for r in fulfilled
    ]
    detail_donations = [
        {
            "id": d["id"],
            "donor_name": str(d.get("donor_name") or "Walk-In Donor"),
            "donation_type": str(d.get("donation_type") or "In-kind"),
            "amount": float(d.get("amount") or 0),
            "payment_method": str(d.get("payment_method") or ""),
            "in_kind_description": str(d.get("in_kind_description") or ""),
            "receipt_ref": str(d.get("receipt_ref") or ""),
            "received_at": str(d.get("received_at") or ""),
        }
        for d in donations
    ]

    return {
        "generated_at": m.stamp(),
        "period": period,
        "period_start": p_start,
        "period_end": p_end,
        "period_label": p_label,
        "deterministic": True,
        "details": {
            "households_served": detail_households,
            "donations": detail_donations,
        },
        "metrics": {
            "households_served": households_served,
            "individuals_served": individuals_served,
            "total_visits": total_visits,
            "total_distributions": total_distributions,
            "packages_distributed": packages_distributed,
            "open_requests": open_requests,
            "urgent_open_requests": urgent_open,
            "food_received": food_received,
            "food_distributed": food_distributed,
            "low_stock_count": low_stock_count,
            "donations_count": donations_count,
            "monetary_donations_total": monetary_total,
            "in_kind_donations_count": in_kind_count,
            "pending_acknowledgements": pending_ack_count,
            "shifts_count": shifts_count,
            "volunteer_assignments": volunteer_assignments,
            "estimated_volunteer_hours": est_volunteer_hours,
            "general_bags_prepared": sj_bags_prepared,
            "holiday_events_count": sj_holiday_events,
            "deliveries_completed": sj_deliveries_completed,
            "pantry_expenses_total": sj_expenses_total,
        },
        "daily_briefing": daily_briefing,
        "incomplete_data_notes": incomplete_notes,
    }


@router.get("/api/reports/board.pdf")
def download_board_report_pdf(
    request: Request,
    period: str = Query("week"),
    start_date: str = Query(""),
    end_date: str = Query(""),
):
    """Download a native server-generated PDF Board Pantry Report (no pop-up blocker dependency)."""
    from fastapi.responses import Response
    from pdf_reports import build_simple_pdf

    data = reports_summary(request=request, period=period, start_date=start_date, end_date=end_date)
    m = _m()
    org_id = _org_id()
    branding = m._org_branding(org_id) if hasattr(m, "_org_branding") else {"org_name": "Harborlight Pantry"}
    org_name = branding.get("org_name") or "Harborlight Pantry"
    met = data["metrics"]

    sections = [
        ("Executive Summary", [data["daily_briefing"]]),
        (
            "Key Pantry Impact Metrics (Zero-PII Deterministic Totals)",
            [
                f"Households Served (Unique): {met['households_served']}",
                f"Individuals Served (Snapshot Accurate): {met['individuals_served']}",
                f"Total Visits Recorded: {met['total_visits']}",
                f"Completed Distributions: {met['total_distributions']}",
                f"Food Received (Units): {met['food_received']}",
                f"Food Distributed (Units): {met['food_distributed']}",
                f"Low-Stock Items Requiring Attention: {met['low_stock_count']}",
            ],
        ),
        (
            "Donations, Volunteers & Operations",
            [
                f"Donations Recorded: {met['donations_count']} (${met['monetary_donations_total']:.2f} monetary, {met['in_kind_donations_count']} in-kind)",
                f"Volunteer Shifts: {met['shifts_count']} ({met['volunteer_assignments']} assignment(s), {met['estimated_volunteer_hours']} total volunteer hours)",
                f"Home Deliveries Completed: {met['deliveries_completed']}",
                f"Pantry Expenses in Period: ${met['pantry_expenses_total']:.2f}",
            ],
        ),
    ]
    if data.get("incomplete_data_notes"):
        sections.append(("Data Completeness Notes", list(data["incomplete_data_notes"])))

    pdf_bytes = build_simple_pdf(
        title=f"{org_name} - Pantry Impact Report",
        subtitle=f"Period: {data['period_label']}  |  Generated: {data['generated_at']}  |  Zero-PII Deterministic Report",
        sections=sections,
        footer=f"{org_name}  |  Harborlight Food Pantry Platform",
    )
    safe_period = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(period or "report"))
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="harborlight-pantry-report-{safe_period}.pdf"'},
    )
