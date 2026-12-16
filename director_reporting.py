"""Harborlight PR 1.11 — 3.11 Reporting and director dashboard.

Provides:
- Documented metric definitions (formula, denominator, date field, unit) with
  strict separation between requests, households, visits, distributions, and people.
- Consistent date-range filtering and timezone handling (IANA or fixed UTC offset).
- Director operational dashboard covering:
  * New and unresolved requests, status breakdown, and aging buckets
  * Households served, people served, visits, distribution volume & categories
  * Partial fulfillment and unmet demand
  * Inventory on hand, reserved, low-stock, expired/near-expiry, and quarantined
  * Donation volume and receiving status
  * Volunteer shifts, attendance, and hours
  * Referral volume and confirmed service outcomes
  * Data-quality and workflow exceptions
- Role-gated, data-minimized CSV and JSON exports (Admin / Director only, no PII).
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, StreamingResponse

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

router = APIRouter(prefix="/api/director-reporting", tags=["director-reporting"])
ui_router = APIRouter(tags=["director-reporting-ui"])

DASHBOARD_ROLES = frozenset({"admin", "director", "coordinator", "Admin", "Director", "Coordinator"})
EXPORT_ROLES = frozenset({"admin", "director", "Admin", "Director"})

OPEN_REQUEST_STATUSES = frozenset(
    {"New", "Triage", "In Review", "Assessment", "Approved", "In Progress", "Scheduled", "Partially Fulfilled", "Waitlisted"}
)
SERVED_REQUEST_STATUSES = frozenset({"Fulfilled", "Completed", "Partially Fulfilled"})
PARTIAL_REQUEST_STATUSES = frozenset({"Partially Fulfilled"})
UNMET_REQUEST_STATUSES = frozenset({"Unmet", "Waitlisted", "Declined", "Unable to Fulfill"})

METRIC_DEFINITIONS: List[Dict[str, str]] = [
    {
        "key": "requests.total_in_period",
        "label": "Total Requests",
        "entity": "requests",
        "definition": "Count of distinct intake/service request records created within the selected period.",
        "formula": "COUNT(requests.id) WHERE created_at IN [start_utc, end_utc]",
        "denominator": "None (absolute count)",
        "unit": "requests",
    },
    {
        "key": "requests.new_count",
        "label": "New Requests",
        "entity": "requests",
        "definition": "Count of requests in 'New' status created within the selected period.",
        "formula": "COUNT(requests.id) WHERE status = 'New' AND created_at IN [start_utc, end_utc]",
        "denominator": "requests.total_in_period",
        "unit": "requests",
    },
    {
        "key": "requests.unresolved_count",
        "label": "Unresolved (Open) Requests",
        "entity": "requests",
        "definition": "Count of requests currently in an open/unresolved status (created on or before end_utc).",
        "formula": "COUNT(requests.id) WHERE status IN OPEN_REQUEST_STATUSES",
        "denominator": "requests.total_in_period",
        "unit": "requests",
    },
    {
        "key": "service_delivery.households_served",
        "label": "Households Served",
        "entity": "households",
        "definition": "Distinct households that received at least one fulfilled/completed request or completed distribution in the period. Never conflated with request or visit counts.",
        "formula": "COUNT(DISTINCT household_key) across served requests and completed distributions in period",
        "denominator": "None (distinct households)",
        "unit": "households",
    },
    {
        "key": "service_delivery.people_served",
        "label": "People Served",
        "entity": "people",
        "definition": "Sum of household member counts across distinct households served in the period (each household counted once).",
        "formula": "SUM(household_size) over DISTINCT served households in period",
        "denominator": "service_delivery.households_served",
        "unit": "people",
    },
    {
        "key": "service_delivery.visits_count",
        "label": "Distribution Visits",
        "entity": "visits",
        "definition": "Count of individual service visits / completed distribution appointments or fulfillment events in the period (a household may have multiple visits).",
        "formula": "COUNT(completed distribution appointments or served request fulfillment visits) in period",
        "denominator": "None (visit events)",
        "unit": "visits",
    },
    {
        "key": "service_delivery.distributions_completed",
        "label": "Distributions Completed",
        "entity": "distributions",
        "definition": "Count of completed distribution fulfillments (packages/allocations delivered) in the period.",
        "formula": "COUNT(distribution_completions) + COUNT(fulfilled requests without completion rows) in period",
        "denominator": "None (distribution events)",
        "unit": "distributions",
    },
    {
        "key": "service_delivery.partial_fulfillment_rate_pct",
        "label": "Partial Fulfillment Rate",
        "entity": "requests",
        "definition": "Percentage of served requests that were only partially fulfilled.",
        "formula": "(partial_fulfillment_count / served_requests_count) * 100",
        "denominator": "served_requests_count",
        "unit": "percent",
    },
    {
        "key": "service_delivery.unmet_demand_count",
        "label": "Unmet Demand",
        "entity": "requests",
        "definition": "Count of requests in period marked Unmet, Waitlisted, Declined, Unable to Fulfill, or Partially Fulfilled.",
        "formula": "COUNT(requests.id) WHERE status IN (UNMET_REQUEST_STATUSES UNION PARTIAL_REQUEST_STATUSES)",
        "denominator": "requests.total_in_period",
        "unit": "requests",
    },
    {
        "key": "inventory.on_hand_units",
        "label": "Inventory On Hand",
        "entity": "inventory",
        "definition": "Total available units currently on hand across all active inventory items.",
        "formula": "SUM(inventory.quantity)",
        "denominator": "None (point-in-time snapshot)",
        "unit": "units",
    },
    {
        "key": "inventory.reserved_units",
        "label": "Inventory Reserved",
        "entity": "inventory",
        "definition": "Total units currently reserved in active fulfillment allocations.",
        "formula": "SUM(fulfillment_allocations.quantity) WHERE status = 'Reserved'",
        "denominator": "inventory.on_hand_units",
        "unit": "units",
    },
    {
        "key": "inventory.low_stock_count",
        "label": "Low Stock Items",
        "entity": "inventory",
        "definition": "Count of inventory items where quantity <= reorder_at.",
        "formula": "COUNT(inventory.id) WHERE quantity <= reorder_at",
        "denominator": "inventory.total_skus",
        "unit": "items",
    },
    {
        "key": "inventory.expired_or_near_expiry_lots",
        "label": "Expired / Near-Expiry Lots",
        "entity": "inventory",
        "definition": "Count of tracked food lots already expired or expiring within 7 days.",
        "formula": "COUNT(lots) WHERE expiration_date <= reference_date + 7 days",
        "denominator": "inventory.tracked_lots_count",
        "unit": "lots",
    },
    {
        "key": "inventory.quarantined_lots",
        "label": "Quarantined / Recalled Lots",
        "entity": "inventory",
        "definition": "Count of tracked food lots currently in Quarantined or Recalled status.",
        "formula": "COUNT(lots) WHERE status IN ('Quarantined', 'Recalled', 'Hold')",
        "denominator": "inventory.tracked_lots_count",
        "unit": "lots",
    },
    {
        "key": "donations.total_count",
        "label": "Donation Volume",
        "entity": "donations",
        "definition": "Count of monetary and in-kind donations received within the selected period.",
        "formula": "COUNT(donations.id) WHERE received_at IN [start_utc, end_utc]",
        "denominator": "None (donation records)",
        "unit": "donations",
    },
    {
        "key": "requests.avg_open_age_hours",
        "label": "Average Open Request Age",
        "entity": "requests",
        "definition": "Mean elapsed hours since creation for all currently unresolved/open requests as of the period end.",
        "formula": "AVG((ref_now - created_at) in hours) WHERE status IN OPEN_REQUEST_STATUSES",
        "denominator": "requests.unresolved_count",
        "unit": "hours",
    },
    {
        "key": "volunteers.hours_logged",
        "label": "Volunteer Hours Logged",
        "entity": "volunteers",
        "definition": "Total volunteer hours worked in the period from completed shift check-in/check-out records.",
        "formula": "SUM((check_out_at - check_in_at) in hours) for assignments in period",
        "denominator": "volunteers.shifts_count",
        "unit": "hours",
    },
    {
        "key": "volunteers.coverage_rate_pct",
        "label": "Volunteer Shift Coverage Rate",
        "entity": "volunteers",
        "definition": "Percentage of planned volunteer shift capacity filled by active or completed shift assignments in the period.",
        "formula": "(filled_slots / total_capacity) * 100 across shifts in period (capped at 100.0%)",
        "denominator": "volunteers.total_capacity",
        "unit": "percent",
    },
    {
        "key": "referrals.confirmed_service_count",
        "label": "Confirmed Referral Services",
        "entity": "referrals",
        "definition": "Count of referrals with confirmed service delivery (strictly distinguished from sent referrals).",
        "formula": "COUNT(referrals) WHERE status IN ('Completed', 'Service Confirmed')",
        "denominator": "referrals.total_count",
        "unit": "referrals",
    },
]


def _m():
    import main as m

    return m


def _now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _to_iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_tz(tz_name: Optional[str]) -> Tuple[timezone, str]:
    raw = (tz_name or "UTC").strip()
    if not raw or raw.upper() in ("UTC", "Z"):
        return timezone.utc, "UTC"
    # Support fixed offsets like -08:00, +05:30
    if len(raw) in (5, 6) and raw[0] in ("+", "-"):
        try:
            sign = 1 if raw[0] == "+" else -1
            parts = raw[1:].split(":") if ":" in raw else [raw[1:3], raw[3:5]]
            hours, mins = int(parts[0]), int(parts[1])
            if 0 <= hours <= 14 and 0 <= mins < 60:
                return timezone(timedelta(hours=sign * hours, minutes=sign * mins)), raw
        except ValueError:
            pass
    if ZoneInfo is not None:
        try:
            return ZoneInfo(raw), raw  # type: ignore[return-value]
        except Exception:
            pass
    raise HTTPException(status_code=400, detail=f"Unsupported timezone '{raw}'. Use UTC, IANA name, or +/-HH:MM.")


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            dt = datetime.fromisoformat(raw + "T00:00:00+00:00")
        else:
            dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _resolve_period(
    start_date: Optional[str],
    end_date: Optional[str],
    tz_name: Optional[str],
) -> Dict[str, Any]:
    tz_obj, tz_label = _parse_tz(tz_name)
    now_utc = _now_utc()
    now_local = now_utc.astimezone(tz_obj)

    if end_date:
        raw_end = end_date.strip()
        if len(raw_end) == 10 and raw_end[4] == "-" and raw_end[7] == "-":
            try:
                end_local = datetime.fromisoformat(raw_end + "T23:59:59").replace(tzinfo=tz_obj)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid end_date '{end_date}'.") from exc
        else:
            parsed = _parse_iso_dt(raw_end)
            if not parsed:
                raise HTTPException(status_code=400, detail=f"Invalid end_date '{end_date}'.")
            end_local = parsed.astimezone(tz_obj)
    else:
        end_local = now_local.replace(hour=23, minute=59, second=59, microsecond=0)

    if start_date:
        raw_start = start_date.strip()
        if len(raw_start) == 10 and raw_start[4] == "-" and raw_start[7] == "-":
            try:
                start_local = datetime.fromisoformat(raw_start + "T00:00:00").replace(tzinfo=tz_obj)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid start_date '{start_date}'.") from exc
        else:
            parsed = _parse_iso_dt(raw_start)
            if not parsed:
                raise HTTPException(status_code=400, detail=f"Invalid start_date '{start_date}'.")
            start_local = parsed.astimezone(tz_obj)
    else:
        start_local = (end_local - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)

    start_utc = start_local.astimezone(timezone.utc)
    end_utc = end_local.astimezone(timezone.utc)
    if start_utc > end_utc:
        raise HTTPException(status_code=400, detail="start_date must be on or before end_date.")

    return {
        "timezone": tz_label,
        "start_date": start_local.strftime("%Y-%m-%d"),
        "end_date": end_local.strftime("%Y-%m-%d"),
        "start_utc": _to_iso_z(start_utc),
        "end_utc": _to_iso_z(end_utc),
        "_start_dt": start_utc,
        "_end_dt": end_utc,
    }


def _in_period(ts: Optional[str], start_dt: datetime, end_dt: datetime) -> bool:
    dt = _parse_iso_dt(ts)
    if dt is None:
        return False
    return start_dt <= dt <= end_dt


def _org_id(request: Request) -> int:
    m = _m()
    org = m._current_org_id.get()
    if org is not None:
        return int(org)
    return int(m.DEFAULT_ORG_ID)


def _require_role(request: Request, *, allowed_roles: frozenset[str], action_label: str) -> Optional[Dict[str, Any]]:
    m = _m()
    if getattr(m, "AUTH_DISABLED", False):
        return getattr(request.state, "user", None)
    u = getattr(request.state, "user", None)
    if not isinstance(u, dict):
        raise HTTPException(status_code=401, detail="Authentication required.")
    role = str(u.get("role") or "")
    if role not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized to {action_label}.",
        )
    return u


def _safe_query(sql: str, params: Tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
    m = _m()
    try:
        return list(m.query(sql, params))
    except Exception:
        return []


def _household_key(req_row: Dict[str, Any]) -> str:
    """Normalized household identifier without exposing PII in outputs."""
    name = str(req_row.get("name") or "").strip().lower()
    phone = str(req_row.get("phone") or "").strip()
    email = str(req_row.get("email") or "").strip().lower()
    if email:
        return f"email:{email}"
    if phone:
        return f"phone:{phone}"
    if name:
        return f"name:{name}"
    return f"req:{req_row.get('id')}"


def _age_bucket(hours: float) -> str:
    if hours <= 24:
        return "0-24h"
    if hours <= 72:
        return "1-3d"
    if hours <= 168:
        return "4-7d"
    if hours <= 336:
        return "8-14d"
    return "15+d"


def compute_director_dashboard(
    org_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    tz_name: Optional[str] = "UTC",
) -> Dict[str, Any]:
    """Compute the full, reconciled director operational dashboard for an organization."""
    period = _resolve_period(start_date, end_date, tz_name)
    start_dt: datetime = period["_start_dt"]
    end_dt: datetime = period["_end_dt"]
    ref_now = min(_now_utc(), end_dt) if end_date else _now_utc()

    # 1. Requests & Demand
    all_requests = _safe_query(
        "SELECT id, ref, name, phone, email, household, need, urgency, status, created_at, updated_at, follow_up "
        "FROM requests WHERE org_id = ?",
        (org_id,),
    )
    period_requests = [r for r in all_requests if _in_period(r.get("created_at"), start_dt, end_dt)]

    status_breakdown: Dict[str, int] = {}
    for r in period_requests:
        st = str(r.get("status") or "Unknown")
        status_breakdown[st] = status_breakdown.get(st, 0) + 1

    new_requests_count = sum(1 for r in period_requests if r.get("status") == "New")
    open_requests = [
        r
        for r in all_requests
        if str(r.get("status") or "") in OPEN_REQUEST_STATUSES
        and (_parse_iso_dt(r.get("created_at")) or start_dt) <= end_dt
    ]

    aging_buckets = {"0-24h": 0, "1-3d": 0, "4-7d": 0, "8-14d": 0, "15+d": 0}
    open_ages_hours: List[float] = []
    urgent_aged_over_24h = 0
    for r in open_requests:
        created = _parse_iso_dt(r.get("created_at"))
        age_h = max(0.0, (ref_now - created).total_seconds() / 3600.0) if created else 0.0
        open_ages_hours.append(age_h)
        aging_buckets[_age_bucket(age_h)] += 1
        if str(r.get("urgency") or "").lower() in ("urgent", "emergency", "high") and age_h > 24.0:
            urgent_aged_over_24h += 1

    avg_open_age_hours = round(sum(open_ages_hours) / len(open_ages_hours), 1) if open_ages_hours else 0.0
    max_open_age_hours = round(max(open_ages_hours), 1) if open_ages_hours else 0.0

    # Distinct entities in period requests
    period_households: Dict[str, int] = {}
    for r in period_requests:
        hk = _household_key(r)
        hh_size = max(1, int(r.get("household") or 1))
        period_households[hk] = max(period_households.get(hk, 0), hh_size)

    # 2. Households Served, Visits, Distributions, Partial Fulfillment & Unmet Demand
    served_requests = [
        r
        for r in all_requests
        if str(r.get("status") or "") in SERVED_REQUEST_STATUSES
        and _in_period(r.get("updated_at") or r.get("created_at"), start_dt, end_dt)
    ]
    partial_requests = [r for r in served_requests if str(r.get("status") or "") in PARTIAL_REQUEST_STATUSES]
    unmet_requests = [
        r
        for r in period_requests
        if str(r.get("status") or "") in UNMET_REQUEST_STATUSES or str(r.get("status") or "") in PARTIAL_REQUEST_STATUSES
    ]

    served_households: Dict[str, int] = {}
    for r in served_requests:
        hk = _household_key(r)
        hh_size = max(1, int(r.get("household") or 1))
        served_households[hk] = max(served_households.get(hk, 0), hh_size)

    # Include PR 1.6 distribution_completions if present
    dist_completions = _safe_query(
        "SELECT id, appointment_id, household_ref, completed_at, total_units "
        "FROM distribution_completions WHERE org_id = ?",
        (org_id,),
    )
    period_dist_completions = [d for d in dist_completions if _in_period(d.get("completed_at"), start_dt, end_dt)]
    for d in period_dist_completions:
        href = str(d.get("household_ref") or f"dist:{d.get('id')}").strip().lower()
        if href not in served_households:
            served_households[href] = 1

    # Fulfilled allocations in period for volume & category breakdown
    allocations = _safe_query(
        "SELECT fa.id, fa.request_id, fa.item_id, fa.quantity, fa.status, fa.fulfilled_at, i.category "
        "FROM fulfillment_allocations fa "
        "LEFT JOIN inventory i ON i.id = fa.item_id "
        "WHERE fa.org_id = ?",
        (org_id,),
    )
    period_fulfilled_allocs = [
        a for a in allocations if a.get("status") == "Fulfilled" and _in_period(a.get("fulfilled_at"), start_dt, end_dt)
    ]
    category_volume: Dict[str, int] = {}
    for a in period_fulfilled_allocs:
        cat = str(a.get("category") or "Uncategorized")
        category_volume[cat] = category_volume.get(cat, 0) + int(a.get("quantity") or 0)

    total_units_distributed = sum(int(a.get("quantity") or 0) for a in period_fulfilled_allocs) + sum(
        int(d.get("total_units") or 0) for d in period_dist_completions
    )
    visits_count = len(period_dist_completions) + len(served_requests)
    distributions_completed = len(period_dist_completions) + len(served_requests)
    partial_rate_pct = round((len(partial_requests) / len(served_requests)) * 100.0, 1) if served_requests else 0.0

    # 3. Inventory Risk (point-in-time snapshot)
    inv_items = _safe_query(
        "SELECT id, name, category, quantity, unit, reorder_at, location FROM inventory WHERE org_id = ?",
        (org_id,),
    )
    on_hand_units = sum(int(i.get("quantity") or 0) for i in inv_items)
    low_stock_items = [i for i in inv_items if int(i.get("quantity") or 0) <= int(i.get("reorder_at") or 0)]
    zero_stock_items = [i for i in inv_items if int(i.get("quantity") or 0) <= 0]
    reserved_units = sum(int(a.get("quantity") or 0) for a in allocations if a.get("status") == "Reserved")

    # Food safety lots (optional table from PR 1.4)
    safety_lots = _safe_query(
        "SELECT id, status, expiration_date, quantity_on_hand FROM food_safety_lots WHERE org_id = ?",
        (org_id,),
    )
    expired_lots = 0
    near_expiry_lots = 0
    quarantined_lots = 0
    near_horizon = ref_now + timedelta(days=7)
    for lot in safety_lots:
        st = str(lot.get("status") or "")
        if st in ("Quarantined", "Recalled", "Hold"):
            quarantined_lots += 1
        exp_dt = _parse_iso_dt(lot.get("expiration_date"))
        if exp_dt is not None:
            if exp_dt < ref_now:
                expired_lots += 1
            elif exp_dt <= near_horizon:
                near_expiry_lots += 1

    # 4. Donations
    donations = _safe_query(
        "SELECT id, donation_type, amount, received_at, acknowledgement_status FROM donations WHERE org_id = ?",
        (org_id,),
    )
    period_donations = [d for d in donations if _in_period(d.get("received_at"), start_dt, end_dt)]
    monetary_total = round(
        sum(float(d.get("amount") or 0.0) for d in period_donations if d.get("donation_type") == "Monetary"), 2
    )
    in_kind_count = sum(1 for d in period_donations if d.get("donation_type") == "In-kind")
    monetary_count = sum(1 for d in period_donations if d.get("donation_type") == "Monetary")
    ack_breakdown: Dict[str, int] = {}
    for d in period_donations:
        st = str(d.get("acknowledgement_status") or "Unknown")
        ack_breakdown[st] = ack_breakdown.get(st, 0) + 1

    # Optional PR 1.5 donation_receipts receiving status
    receipts = _safe_query(
        "SELECT id, status, received_at FROM donation_receipts WHERE org_id = ?",
        (org_id,),
    )
    period_receipts = [r for r in receipts if _in_period(r.get("received_at"), start_dt, end_dt)]
    receiving_status_breakdown: Dict[str, int] = {}
    for r in period_receipts:
        st = str(r.get("status") or "Unknown")
        receiving_status_breakdown[st] = receiving_status_breakdown.get(st, 0) + 1

    # 5. Volunteer Operations
    shifts = _safe_query(
        "SELECT id, shift_date, status, capacity FROM shifts WHERE org_id = ?",
        (org_id,),
    )
    period_shifts = [s for s in shifts if _in_period(s.get("shift_date"), start_dt, end_dt)]
    assignments = _safe_query(
        "SELECT id, shift_id, status, check_in_at, check_out_at, created_at "
        "FROM volunteer_shift_assignments WHERE org_id = ?",
        (org_id,),
    )
    period_shift_ids = {s["id"] for s in period_shifts}
    period_assignments = [
        a
        for a in assignments
        if a.get("shift_id") in period_shift_ids or _in_period(a.get("created_at"), start_dt, end_dt)
    ]
    attendance_breakdown: Dict[str, int] = {}
    volunteer_hours = 0.0
    filled_slots = 0
    for a in period_assignments:
        st = str(a.get("status") or "Unknown")
        attendance_breakdown[st] = attendance_breakdown.get(st, 0) + 1
        if st not in ("Cancelled", "Canceled", "No-Show", "No Show", "Declined"):
            filled_slots += 1
        cin = _parse_iso_dt(a.get("check_in_at"))
        cout = _parse_iso_dt(a.get("check_out_at"))
        if cin and cout and cout > cin:
            volunteer_hours += (cout - cin).total_seconds() / 3600.0

    total_shift_capacity = sum(max(0, int(s.get("capacity") or 0)) for s in period_shifts)
    coverage_rate_pct = (
        round(min(100.0, (filled_slots / total_shift_capacity) * 100.0), 1)
        if total_shift_capacity > 0
        else 0.0
    )

    # 6. Referrals & Outcomes
    core_referrals = _safe_query(
        "SELECT id, status, created_at, updated_at, completed_at FROM referrals WHERE org_id = ?",
        (org_id,),
    )
    partner_referrals = _safe_query(
        "SELECT id, status, created_at, updated_at, service_confirmed_at FROM partner_referrals WHERE org_id = ?",
        (org_id,),
    )
    period_core_refs = [r for r in core_referrals if _in_period(r.get("created_at"), start_dt, end_dt)]
    period_partner_refs = [r for r in partner_referrals if _in_period(r.get("created_at"), start_dt, end_dt)]

    referral_outcomes: Dict[str, int] = {}
    sent_referrals = 0
    confirmed_services = 0
    for r in period_core_refs + period_partner_refs:
        st = str(r.get("status") or "Unknown")
        referral_outcomes[st] = referral_outcomes.get(st, 0) + 1
        if st in ("Sent", "Acknowledged", "Accepted"):
            sent_referrals += 1
        if st in ("Completed", "Service Confirmed"):
            confirmed_services += 1

    # 7. Data-Quality & Workflow Exceptions
    failed_comms = _safe_query(
        "SELECT id, attempted_at FROM message_delivery_attempts WHERE org_id = ? AND status = 'Failed'",
        (org_id,),
    )
    period_failed_comms = [c for c in failed_comms if _in_period(c.get("attempted_at"), start_dt, end_dt)]
    missing_contact_requests = sum(
        1 for r in period_requests if not str(r.get("phone") or "").strip() and not str(r.get("email") or "").strip()
    )
    exceptions = {
        "urgent_requests_aged_over_24h": urgent_aged_over_24h,
        "low_stock_items": len(low_stock_items),
        "zero_stock_items": len(zero_stock_items),
        "expired_or_near_expiry_lots": expired_lots + near_expiry_lots,
        "quarantined_lots": quarantined_lots,
        "failed_communications": len(period_failed_comms),
        "requests_missing_contact_info": missing_contact_requests,
        "total_exceptions": (
            urgent_aged_over_24h
            + len(low_stock_items)
            + expired_lots
            + near_expiry_lots
            + quarantined_lots
            + len(period_failed_comms)
            + missing_contact_requests
        ),
    }

    return {
        "generated_at": _to_iso_z(_now_utc()),
        "org_id": org_id,
        "period": {
            "timezone": period["timezone"],
            "start_date": period["start_date"],
            "end_date": period["end_date"],
            "start_utc": period["start_utc"],
            "end_utc": period["end_utc"],
        },
        "entity_counts": {
            "requests": len(period_requests),
            "households_requesting": len(period_households),
            "people_requesting": sum(period_households.values()),
            "households_served": len(served_households),
            "people_served": sum(served_households.values()),
            "visits": visits_count,
            "distributions": distributions_completed,
        },
        "requests": {
            "total_in_period": len(period_requests),
            "new_count": new_requests_count,
            "unresolved_count": len(open_requests),
            "status_breakdown": status_breakdown,
            "aging_buckets": aging_buckets,
            "avg_open_age_hours": avg_open_age_hours,
            "max_open_age_hours": max_open_age_hours,
        },
        "service_delivery": {
            "households_served": len(served_households),
            "people_served": sum(served_households.values()),
            "visits_count": visits_count,
            "distributions_completed": distributions_completed,
            "total_units_distributed": total_units_distributed,
            "resource_categories": category_volume,
            "served_requests_count": len(served_requests),
            "partial_fulfillment_count": len(partial_requests),
            "partial_fulfillment_rate_pct": partial_rate_pct,
            "unmet_demand_count": len(unmet_requests),
        },
        "inventory": {
            "total_skus": len(inv_items),
            "on_hand_units": on_hand_units,
            "reserved_units": reserved_units,
            "low_stock_count": len(low_stock_items),
            "zero_stock_count": len(zero_stock_items),
            "tracked_lots_count": len(safety_lots),
            "expired_lots": expired_lots,
            "near_expiry_lots": near_expiry_lots,
            "quarantined_lots": quarantined_lots,
        },
        "donations": {
            "total_count": len(period_donations),
            "monetary_count": monetary_count,
            "in_kind_count": in_kind_count,
            "monetary_total_usd": monetary_total,
            "acknowledgement_status_breakdown": ack_breakdown,
            "receiving_status_breakdown": receiving_status_breakdown,
        },
        "volunteers": {
            "shifts_count": len(period_shifts),
            "assignments_count": len(period_assignments),
            "total_capacity": total_shift_capacity,
            "filled_slots": filled_slots,
            "coverage_rate_pct": coverage_rate_pct,
            "attendance_breakdown": attendance_breakdown,
            "hours_logged": round(volunteer_hours, 2),
        },
        "referrals": {
            "total_count": len(period_core_refs) + len(period_partner_refs),
            "sent_unconfirmed_count": sent_referrals,
            "confirmed_service_count": confirmed_services,
            "outcome_breakdown": referral_outcomes,
        },
        "exceptions": exceptions,
    }


def _audit_export(request: Request, org_id: int, fmt: str, period: Dict[str, Any]) -> None:
    m = _m()
    u = getattr(request.state, "user", None)
    uid = u.get("id") if isinstance(u, dict) else None
    detail = f"director_report_export format={fmt} start={period['start_date']} end={period['end_date']} tz={period['timezone']}"
    try:
        m.audit(uid, "director_report_export", detail, org_id=org_id)
    except Exception:
        pass


@router.get("/metric-definitions")
def get_metric_definitions(request: Request):
    """Return documented definitions, formulas, and denominators for all director metrics."""
    _require_role(request, allowed_roles=DASHBOARD_ROLES, action_label="view metric definitions")
    return {
        "count": len(METRIC_DEFINITIONS),
        "definitions": METRIC_DEFINITIONS,
    }


@router.get("/dashboard")
def get_director_dashboard(
    request: Request,
    start_date: Optional[str] = Query(default=None, description="Start date (YYYY-MM-DD or ISO datetime)"),
    end_date: Optional[str] = Query(default=None, description="End date (YYYY-MM-DD or ISO datetime)"),
    tz: str = Query(default="UTC", description="Timezone (UTC, IANA name, or +/-HH:MM)"),
):
    """Return the period-filtered director operational dashboard."""
    _require_role(request, allowed_roles=DASHBOARD_ROLES, action_label="view director dashboard")
    org_id = _org_id(request)
    return compute_director_dashboard(org_id=org_id, start_date=start_date, end_date=end_date, tz_name=tz)


@router.get("/export.json")
def export_director_report_json(
    request: Request,
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    tz: str = Query(default="UTC"),
):
    """Export data-minimized director operational report as JSON (Admin/Director only)."""
    _require_role(request, allowed_roles=EXPORT_ROLES, action_label="export director reports")
    org_id = _org_id(request)
    report = compute_director_dashboard(org_id=org_id, start_date=start_date, end_date=end_date, tz_name=tz)
    _audit_export(request, org_id, "json", report["period"])
    return {
        "export_policy": "data_minimized_aggregate_only",
        "pii_included": False,
        "report": report,
    }


@router.get("/export.csv")
def export_director_report_csv(
    request: Request,
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    tz: str = Query(default="UTC"),
):
    """Export data-minimized director operational report as CSV (Admin/Director only)."""
    _require_role(request, allowed_roles=EXPORT_ROLES, action_label="export director reports")
    org_id = _org_id(request)
    report = compute_director_dashboard(org_id=org_id, start_date=start_date, end_date=end_date, tz_name=tz)
    _audit_export(request, org_id, "csv", report["period"])

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["section", "metric", "value", "period_start", "period_end", "timezone"])

    p = report["period"]
    for section in (
        "entity_counts",
        "requests",
        "service_delivery",
        "inventory",
        "donations",
        "volunteers",
        "referrals",
        "exceptions",
    ):
        for k, v in report[section].items():
            val = json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else v
            writer.writerow([section, k, val, p["start_date"], p["end_date"], p["timezone"]])

    filename = f"harborlight-director-report-{p['start_date']}-to-{p['end_date']}.csv"
    return StreamingResponse(
        iter([out.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/reconcile")
def reconcile_director_dashboard(
    request: Request,
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    tz: str = Query(default="UTC"),
):
    """Reconcile director dashboard totals against underlying source records."""
    _require_role(request, allowed_roles=DASHBOARD_ROLES, action_label="reconcile director dashboard")
    org_id = _org_id(request)
    report = compute_director_dashboard(org_id=org_id, start_date=start_date, end_date=end_date, tz_name=tz)
    period = _resolve_period(start_date, end_date, tz)
    start_dt, end_dt = period["_start_dt"], period["_end_dt"]

    src_requests = [
        r
        for r in _safe_query("SELECT id, status, created_at FROM requests WHERE org_id = ?", (org_id,))
        if _in_period(r.get("created_at"), start_dt, end_dt)
    ]
    src_inv = _safe_query("SELECT id, quantity FROM inventory WHERE org_id = ?", (org_id,))
    src_donations = [
        d
        for d in _safe_query("SELECT id, received_at FROM donations WHERE org_id = ?", (org_id,))
        if _in_period(d.get("received_at"), start_dt, end_dt)
    ]
    src_shifts = [
        s
        for s in _safe_query("SELECT id, shift_date, capacity FROM shifts WHERE org_id = ?", (org_id,))
        if _in_period(s.get("shift_date"), start_dt, end_dt)
    ]

    checks = [
        {
            "metric": "requests.total_in_period",
            "dashboard_value": report["requests"]["total_in_period"],
            "source_value": len(src_requests),
            "matches": report["requests"]["total_in_period"] == len(src_requests),
        },
        {
            "metric": "inventory.on_hand_units",
            "dashboard_value": report["inventory"]["on_hand_units"],
            "source_value": sum(int(i.get("quantity") or 0) for i in src_inv),
            "matches": report["inventory"]["on_hand_units"] == sum(int(i.get("quantity") or 0) for i in src_inv),
        },
        {
            "metric": "donations.total_count",
            "dashboard_value": report["donations"]["total_count"],
            "source_value": len(src_donations),
            "matches": report["donations"]["total_count"] == len(src_donations),
        },
        {
            "metric": "volunteers.shifts_count",
            "dashboard_value": report["volunteers"]["shifts_count"],
            "source_value": len(src_shifts),
            "matches": report["volunteers"]["shifts_count"] == len(src_shifts),
        },
    ]
    return {
        "reconciled": all(c["matches"] for c in checks),
        "period": report["period"],
        "checks": checks,
    }


@ui_router.get("/director-dashboard", response_class=HTMLResponse)
def director_dashboard_ui():
    """Accessible Director Dashboard & Operational Reports workspace (PR 1.26 / PR C2)."""
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight — Director Dashboard & Operational Reports</title>
  <style>
    :root {
      --bg: #F8FAFC; --surface: #FFFFFF; --ink: #0F172A; --muted: #475569;
      --border: #E2E8F0; --primary: #0F4C81; --green-bg: #DCFCE7; --green-ink: #166534;
      --amber-bg: #FEF3C7; --amber-ink: #92400E; --red-bg: #FEE2E2; --red-ink: #991B1B;
    }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--ink); line-height: 1.5; }
    .skip-link { position: absolute; left: -9999px; top: 0; background: var(--primary); color: #fff; padding: 8px 12px; z-index: 100; }
    .skip-link:focus { left: 8px; top: 8px; }
    header { background: var(--primary); color: #fff; padding: 16px 24px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
    header h1 { margin: 0; font-size: 1.25rem; }
    header nav a { color: #E2E8F0; text-decoration: none; margin-left: 16px; font-size: 0.9rem; }
    header nav a:hover, header nav a:focus { color: #fff; text-decoration: underline; }
    main { max-width: 1200px; margin: 24px auto; padding: 0 20px 40px; }
    .toolbar { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; display: flex; flex-wrap: wrap; gap: 12px; align-items: end; margin-bottom: 20px; }
    .field { display: flex; flex-direction: column; gap: 4px; font-size: 0.85rem; color: var(--muted); }
    .field input, .field select { padding: 8px 10px; border: 1px solid var(--border); border-radius: 6px; font-size: 0.9rem; color: var(--ink); background: #fff; }
    .btn { padding: 8px 14px; border-radius: 6px; border: 1px solid var(--primary); background: var(--primary); color: #fff; font-size: 0.9rem; cursor: pointer; text-decoration: none; display: inline-block; }
    .btn.secondary { background: #fff; color: var(--primary); }
    .status-bar { font-size: 0.9rem; color: var(--muted); margin-bottom: 16px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 20px; }
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; }
    .card h2, .card h3 { margin: 0 0 8px; font-size: 0.95rem; color: var(--muted); font-weight: 600; }
    .kpi { font-size: 1.6rem; font-weight: 700; font-variant-numeric: tabular-nums; }
    .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }
    .pill.ok { background: var(--green-bg); color: var(--green-ink); }
    .pill.warn { background: var(--amber-bg); color: var(--amber-ink); }
    .pill.alert { background: var(--red-bg); color: var(--red-ink); }
    section { margin-bottom: 24px; }
    table { width: 100%; border-collapse: collapse; background: var(--surface); border: 1px solid var(--border); border-radius: 8px; overflow: hidden; font-size: 0.9rem; }
    th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); font-variant-numeric: tabular-nums; }
    th { background: #F1F5F9; color: var(--muted); font-weight: 600; }
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header>
    <div>
      <h1>Director Dashboard &amp; Operational Reports</h1>
      <div style="font-size:0.85rem;opacity:0.9;">Documented metrics, entity separation, timezone-aware reporting &amp; role-gated exports</div>
    </div>
    <nav aria-label="Primary navigation">
      <a href="/">Operations Home</a>
      <a href="/food-inventory">Inventory</a>
      <a href="/food-safety">Food Safety</a>
    </nav>
  </header>

  <main id="main-content">
    <form class="toolbar" id="filter-form" aria-label="Report period filters">
      <div class="field">
        <label for="start-date">Start Date</label>
        <input id="start-date" name="start_date" type="date" />
      </div>
      <div class="field">
        <label for="end-date">End Date</label>
        <input id="end-date" name="end_date" type="date" />
      </div>
      <div class="field">
        <label for="tz-select">Timezone</label>
        <select id="tz-select" name="tz">
          <option value="UTC">UTC</option>
          <option value="America/Los_Angeles">America/Los_Angeles</option>
          <option value="America/Denver">America/Denver</option>
          <option value="America/Chicago">America/Chicago</option>
          <option value="America/New_York">America/New_York</option>
          <option value="-08:00">-08:00 (PST)</option>
          <option value="-07:00">-07:00 (PDT)</option>
        </select>
      </div>
      <button class="btn" type="submit">Apply Filters</button>
      <a class="btn secondary" id="export-csv-link" href="/api/director-reporting/export.csv">Export CSV</a>
      <a class="btn secondary" id="export-json-link" href="/api/director-reporting/export.json">Export JSON</a>
    </form>

    <div id="status-live" class="status-bar" role="status" aria-live="polite">Loading director operational report...</div>

    <section aria-labelledby="entity-heading">
      <h2 id="entity-heading" style="font-size:1.05rem;margin:0 0 10px;">Entity Separation Summary (Requests vs Households vs People vs Visits vs Distributions)</h2>
      <div class="grid" id="entity-cards"></div>
    </section>

    <section aria-labelledby="ops-heading">
      <h2 id="ops-heading" style="font-size:1.05rem;margin:0 0 10px;">Operational Pillars</h2>
      <div class="grid" id="ops-cards"></div>
    </section>

    <section aria-labelledby="defs-heading">
      <h2 id="defs-heading" style="font-size:1.05rem;margin:0 0 10px;">Documented Metric Definitions</h2>
      <table>
        <thead>
          <tr><th>Metric</th><th>Entity</th><th>Formula</th><th>Denominator</th><th>Unit</th></tr>
        </thead>
        <tbody id="defs-body">
          <tr><td colspan="5">Loading metric definitions...</td></tr>
        </tbody>
      </table>
    </section>
  </main>

  <script>
    function buildParams() {
      const p = new URLSearchParams();
      const s = document.getElementById('start-date').value;
      const e = document.getElementById('end-date').value;
      const tz = document.getElementById('tz-select').value;
      if (s) p.set('start_date', s);
      if (e) p.set('end_date', e);
      if (tz) p.set('tz', tz);
      return p.toString();
    }
    async function loadDashboard() {
      const qs = buildParams();
      document.getElementById('export-csv-link').href = '/api/director-reporting/export.csv' + (qs ? '?' + qs : '');
      document.getElementById('export-json-link').href = '/api/director-reporting/export.json' + (qs ? '?' + qs : '');
      const status = document.getElementById('status-live');
      try {
        const [dashRes, defRes] = await Promise.all([
          fetch('/api/director-reporting/dashboard' + (qs ? '?' + qs : '')),
          fetch('/api/director-reporting/metric-definitions')
        ]);
        if (!dashRes.ok) {
          status.textContent = 'Unable to load dashboard (' + dashRes.status + '). Authorized role required.';
          return;
        }
        const d = await dashRes.json();
        status.textContent = 'Period: ' + d.period.start_date + ' to ' + d.period.end_date + ' (' + d.period.timezone + ')';
        const ec = d.entity_counts;
        document.getElementById('entity-cards').innerHTML = [
          ['Requests', ec.requests],
          ['Households Requesting', ec.households_requesting],
          ['Households Served', ec.households_served],
          ['People Served', ec.people_served],
          ['Visits', ec.visits],
          ['Distributions', ec.distributions]
        ].map(([k, v]) => '<div class="card"><h3>' + k + '</h3><div class="kpi">' + v + '</div></div>').join('');

        document.getElementById('ops-cards').innerHTML = [
          ['Open Requests', d.requests.unresolved_count, 'Avg age: ' + d.requests.avg_open_age_hours + 'h'],
          ['Partial Fulfillment', d.service_delivery.partial_fulfillment_rate_pct + '%', 'Unmet demand: ' + d.service_delivery.unmet_demand_count],
          ['Inventory On Hand', d.inventory.on_hand_units, 'Low stock: ' + d.inventory.low_stock_count + ' | Quarantined: ' + d.inventory.quarantined_lots],
          ['Donations', d.donations.total_count, 'Monetary: $' + d.donations.monetary_total_usd],
          ['Volunteer Coverage', d.volunteers.coverage_rate_pct + '%', 'Hours: ' + d.volunteers.hours_logged + 'h'],
          ['Referrals Confirmed', d.referrals.confirmed_service_count, 'Sent unconfirmed: ' + d.referrals.sent_unconfirmed_count]
        ].map(([k, v, sub]) => '<div class="card"><h3>' + k + '</h3><div class="kpi">' + v + '</div><div style="font-size:0.8rem;color:#475569;margin-top:4px;">' + sub + '</div></div>').join('');

        if (defRes.ok) {
          const defs = await defRes.json();
          document.getElementById('defs-body').innerHTML = defs.definitions.map(x =>
            '<tr><td><strong>' + x.label + '</strong><br/><small>' + x.key + '</small></td><td>' + x.entity + '</td><td><code>' + x.formula + '</code></td><td>' + x.denominator + '</td><td>' + x.unit + '</td></tr>'
          ).join('');
        }
      } catch (err) {
        status.textContent = 'Error loading dashboard: ' + err;
      }
    }
    document.getElementById('filter-form').addEventListener('submit', function(ev) { ev.preventDefault(); loadDashboard(); });
    loadDashboard();
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)
