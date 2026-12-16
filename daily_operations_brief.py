"""Harborlight PR 1.27 (PR C3) — Daily operations brief and exception queue.

Helps staff identify what needs attention today:
- Deterministic daily operations brief covering:
  1. Today's appointments / distributions
  2. Unresolved urgent requests
  3. Low stock
  4. Near-expiry / held stock
  5. Volunteer gaps
  6. Overdue follow-ups
  7. Failed communications
- Exception queue with owner, age, severity, next action, source link, and full audit log
- Optional grounded AI summary that never invents facts/counts or hides source links
- Brief remains 100% available without AI
- Role-based authorization ensuring all brief items link to authorized source records
"""
from __future__ import annotations

import html
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/operations-brief", tags=["daily-operations-brief"])
ui_router = APIRouter(tags=["daily-operations-brief-ui"])

ALLOWED_SEVERITIES = frozenset({"critical", "high", "medium", "low"})
ALLOWED_STATUSES = frozenset({"open", "assigned", "resolved", "dismissed"})
ALLOWED_CATEGORIES = frozenset(
    {
        "appointments_distributions",
        "urgent_requests",
        "low_stock",
        "near_expiry_held_stock",
        "volunteer_gaps",
        "overdue_followups",
        "failed_communications",
        "general",
    }
)

# Roles allowed to mutate (create/assign/resolve/reopen/sync) exceptions.
STAFF_MUTATION_ROLES = frozenset(
    {"admin", "director", "program_director", "coordinator", "case_manager", "caseworker", "staff", "manager"}
)

# Category-level role authorization so every brief item links only to authorized source records.
CATEGORY_ALLOWED_ROLES: Dict[str, frozenset[str]] = {
    "appointments_distributions": frozenset(
        {"admin", "director", "program_director", "coordinator", "case_manager", "caseworker", "staff", "manager", "volunteer"}
    ),
    "urgent_requests": frozenset(
        {"admin", "director", "program_director", "coordinator", "case_manager", "caseworker", "staff", "manager"}
    ),
    "low_stock": frozenset(
        {"admin", "director", "program_director", "coordinator", "case_manager", "staff", "manager", "volunteer"}
    ),
    "near_expiry_held_stock": frozenset(
        {"admin", "director", "program_director", "coordinator", "case_manager", "staff", "manager", "volunteer"}
    ),
    "volunteer_gaps": frozenset(
        {"admin", "director", "program_director", "coordinator", "case_manager", "staff", "manager", "volunteer"}
    ),
    "overdue_followups": frozenset(
        {"admin", "director", "program_director", "coordinator", "case_manager", "caseworker", "staff", "manager"}
    ),
    "failed_communications": frozenset(
        {"admin", "director", "program_director", "coordinator", "case_manager", "caseworker", "staff", "manager"}
    ),
    "general": frozenset(
        {"admin", "director", "program_director", "coordinator", "case_manager", "caseworker", "staff", "manager"}
    ),
}

CATEGORY_LABELS: Dict[str, str] = {
    "appointments_distributions": "Today's Appointments & Distributions",
    "urgent_requests": "Unresolved Urgent Requests",
    "low_stock": "Low Stock Alerts",
    "near_expiry_held_stock": "Near-Expiry & Held Stock",
    "volunteer_gaps": "Volunteer Shift Gaps",
    "overdue_followups": "Overdue Follow-Ups",
    "failed_communications": "Failed Communications",
    "general": "General Operational Exceptions",
}

SEVERITY_RANK: Dict[str, int] = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _m():
    import main as m

    return m


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")


def _today_str() -> str:
    return _now_utc().date().isoformat()


def _org_id(request: Request) -> int:
    m = _m()
    org = m._current_org_id.get()
    if org is not None:
        return int(org)
    return int(m.DEFAULT_ORG_ID)


def _actor(request: Request) -> str:
    u = getattr(request.state, "user", None)
    if isinstance(u, dict) and u.get("email"):
        return str(u["email"])
    return request.headers.get("X-Actor", "coordinator@harborlight.local")


def _role(request: Request) -> str:
    u = getattr(request.state, "user", None)
    if isinstance(u, dict) and u.get("role"):
        return str(u["role"]).strip().lower()
    hdr = request.headers.get("X-User-Role")
    if hdr:
        return hdr.strip().lower()
    return "coordinator"


def _require_staff(request: Request) -> Tuple[str, str]:
    role = _role(request)
    if role not in STAFF_MUTATION_ROLES:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized to manage operational exceptions.",
        )
    return _actor(request), role


def _is_category_authorized(category: str, role: str) -> bool:
    allowed = CATEGORY_ALLOWED_ROLES.get(category, STAFF_MUTATION_ROLES)
    return role in allowed


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    raw = str(ts).strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        try:
            d = date.fromisoformat(raw[:10])
            return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        except ValueError:
            return None


def _compute_age(created_at: Optional[str], now: Optional[datetime] = None) -> Tuple[float, str]:
    ref = now or _now_utc()
    dt = _parse_iso(created_at)
    if dt is None:
        return 0.0, "0m"
    delta_secs = max(0.0, (ref - dt).total_seconds())
    hours = round(delta_secs / 3600.0, 2)
    total_mins = int(delta_secs // 60)
    if total_mins < 60:
        return hours, f"{total_mins}m"
    total_hours = total_mins // 60
    rem_mins = total_mins % 60
    if total_hours < 24:
        return hours, f"{total_hours}h {rem_mins}m"
    days = total_hours // 24
    rem_hours = total_hours % 24
    return hours, f"{days}d {rem_hours}h"


def _table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn, table_name: str) -> Set[str]:
    if not _table_exists(conn, table_name):
        return set()
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _ensure_tables(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ops_exceptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL DEFAULT 1,
            exception_key TEXT,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            severity TEXT NOT NULL DEFAULT 'medium',
            status TEXT NOT NULL DEFAULT 'open',
            owner TEXT,
            next_action TEXT NOT NULL,
            source_type TEXT NOT NULL,
            source_id TEXT NOT NULL,
            source_link TEXT NOT NULL,
            resolution_note TEXT,
            resolved_by TEXT,
            resolved_at TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_ops_exceptions_org_key
        ON ops_exceptions (org_id, exception_key)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ops_exception_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            org_id INTEGER NOT NULL DEFAULT 1,
            exception_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            actor TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            details_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()


def _record_audit(
    conn,
    org_id: int,
    exception_id: int,
    action: str,
    actor: str,
    actor_role: str,
    details: Dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO ops_exception_audit
            (org_id, exception_id, action, actor, actor_role, details_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (org_id, exception_id, action, actor, actor_role, json.dumps(details, sort_keys=True), _now_iso()),
    )


# ---------------------------------------------------------------------------
# Deterministic Brief Collectors (zero fabrication, direct DB queries)
# ---------------------------------------------------------------------------

def _collect_appointments_distributions(conn, org_id: int, brief_date: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if _table_exists(conn, "distribution_appointments"):
        cols = _table_columns(conn, "distribution_appointments")
        where_org = "AND org_id = ?" if "org_id" in cols else ""
        params: List[Any] = [brief_date]
        if where_org:
            params.append(org_id)
        rows = conn.execute(
            f"""
            SELECT id, status, created_at
            FROM distribution_appointments
            WHERE substr(COALESCE(appointment_date, scheduled_date, created_at, ''), 1, 10) = ?
              {where_org}
            ORDER BY id ASC
            """,
            params,
        ).fetchall()
        for r in rows:
            appt_id = r["id"]
            status = str(r["status"] or "scheduled")
            sev = "medium" if status.lower() not in {"completed", "fulfilled", "cancelled"} else "low"
            items.append(
                {
                    "item_key": f"appt:{appt_id}",
                    "category": "appointments_distributions",
                    "title": f"Distribution appointment #{appt_id} ({status})",
                    "severity": sev,
                    "source_type": "distribution_appointment",
                    "source_id": str(appt_id),
                    "source_link": f"/api/distribution/appointments/{appt_id}/reconciliation",
                    "next_action": "Confirm package readiness and check-in household"
                    if status.lower() not in {"completed", "fulfilled"}
                    else "Verify reconciliation record",
                    "detected_at": r["created_at"] or _now_iso(),
                    "details": {"status": status, "date": brief_date},
                }
            )

    if _table_exists(conn, "logistics_deliveries"):
        cols = _table_columns(conn, "logistics_deliveries")
        date_col = "scheduled_for" if "scheduled_for" in cols else "created_at"
        where_org = "AND org_id = ?" if "org_id" in cols else ""
        params = [brief_date]
        if where_org:
            params.append(org_id)
        rows = conn.execute(
            f"""
            SELECT id, status, {date_col} AS sched_ts
            FROM logistics_deliveries
            WHERE substr(COALESCE({date_col}, ''), 1, 10) = ?
              {where_org}
            ORDER BY id ASC
            """,
            params,
        ).fetchall()
        for r in rows:
            deliv_id = r["id"]
            status = str(r["status"] or "scheduled")
            sev = "high" if status.lower() in {"failed", "delayed"} else "medium"
            items.append(
                {
                    "item_key": f"delivery:{deliv_id}",
                    "category": "appointments_distributions",
                    "title": f"Logistics delivery #{deliv_id} ({status})",
                    "severity": sev,
                    "source_type": "logistics_delivery",
                    "source_id": str(deliv_id),
                    "source_link": f"/api/network/logistics/{deliv_id}",
                    "next_action": "Confirm driver dispatch and proof-of-delivery",
                    "detected_at": r["sched_ts"] or _now_iso(),
                    "details": {"status": status, "date": brief_date},
                }
            )
    return items


def _collect_urgent_requests(conn, org_id: int) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if not _table_exists(conn, "requests"):
        return items
    cols = _table_columns(conn, "requests")
    where_org = "AND org_id = ?" if "org_id" in cols else ""
    urgency_col = "urgency" if "urgency" in cols else ("priority" if "priority" in cols else None)
    if not urgency_col:
        return items
    need_col = "need" if "need" in cols else ("need_type" if "need_type" in cols else ("category" if "category" in cols else "''"))
    created_col = "created_at" if "created_at" in cols else "''"
    params: List[Any] = [org_id] if where_org else []
    rows = conn.execute(
        f"""
        SELECT id, {urgency_col} AS urgency, status, {need_col} AS need_type, {created_col} AS created_at
        FROM requests
        WHERE lower(COALESCE({urgency_col}, '')) IN ('urgent', 'high', 'critical', 'emergency')
          AND lower(COALESCE(status, 'open')) NOT IN ('fulfilled', 'completed', 'closed', 'cancelled', 'resolved')
          {where_org}
        ORDER BY id ASC
        """,
        params,
    ).fetchall()
    for r in rows:
        req_id = r["id"]
        urg = str(r["urgency"] or "urgent").lower()
        sev = "critical" if urg in {"critical", "emergency"} else "high"
        need = str(r["need_type"] or "assistance")
        items.append(
            {
                "item_key": f"urgent_request:{req_id}",
                "category": "urgent_requests",
                "title": f"Urgent request #{req_id}: {need} ({r['status']})",
                "severity": sev,
                "source_type": "request",
                "source_id": str(req_id),
                "source_link": f"/api/cases/{req_id}",
                "next_action": "Assign caseworker and complete urgent assessment",
                "detected_at": r["created_at"] or _now_iso(),
                "details": {"urgency": r["urgency"], "status": r["status"], "need_type": need},
            }
        )
    return items


def _collect_low_stock(conn, org_id: int) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if _table_exists(conn, "inventory"):
        cols = _table_columns(conn, "inventory")
        where_org = "AND org_id = ?" if "org_id" in cols else ""
        qty_col = "qty" if "qty" in cols else ("quantity" if "quantity" in cols else None)
        if qty_col:
            reorder_expr = (
                "COALESCE(reorder_at, 5)"
                if "reorder_at" in cols
                else ("COALESCE(reorder_point, 5)" if "reorder_point" in cols else "5")
            )
            name_col = "name" if "name" in cols else ("item_name" if "item_name" in cols else "id")
            updated_col = "updated_at" if "updated_at" in cols else "''"
            params: List[Any] = [org_id] if where_org else []
            rows = conn.execute(
                f"""
                SELECT id, {name_col} AS item_name, {qty_col} AS qty, {reorder_expr} AS threshold, {updated_col} AS updated_at
                FROM inventory
                WHERE COALESCE({qty_col}, 0) <= {reorder_expr}
                  {where_org}
                ORDER BY COALESCE({qty_col}, 0) ASC, id ASC
                """,
                params,
            ).fetchall()
            for r in rows:
                inv_id = r["id"]
                qty = float(r["qty"] or 0)
                threshold = float(r["threshold"] or 5)
                sev = "critical" if qty <= 0 else "high"
                items.append(
                    {
                        "item_key": f"low_stock:{inv_id}",
                        "category": "low_stock",
                        "title": f"Low stock: {r['item_name']} ({qty:g} remaining, threshold {threshold:g})",
                        "severity": sev,
                        "source_type": "inventory_item",
                        "source_id": str(inv_id),
                        "source_link": "/food-inventory",
                        "next_action": "Replenish stock or activate approved substitution rule",
                        "detected_at": r["updated_at"] or _now_iso(),
                        "details": {"item_name": r["item_name"], "qty": qty, "threshold": threshold},
                    }
                )
    return items


def _collect_near_expiry_held_stock(
    conn, org_id: int, brief_date: str, near_expiry_days: int = 7
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    try:
        base_d = date.fromisoformat(brief_date)
    except ValueError:
        base_d = _now_utc().date()
    cutoff_d = (base_d + timedelta(days=max(1, near_expiry_days))).isoformat()

    if _table_exists(conn, "food_safety_lots"):
        cols = _table_columns(conn, "food_safety_lots")
        where_org = "AND org_id = ?" if "org_id" in cols else ""
        params: List[Any] = [cutoff_d]
        if where_org:
            params.append(org_id)
        rows = conn.execute(
            f"""
            SELECT id, lot_number, item_name, status, expiry_date, created_at
            FROM food_safety_lots
            WHERE (
                lower(COALESCE(status, '')) IN ('quarantined', 'recalled', 'held', 'expired')
                OR (expiry_date IS NOT NULL AND expiry_date != '' AND substr(expiry_date, 1, 10) <= ?)
            )
              AND lower(COALESCE(status, '')) NOT IN ('disposed', 'returned')
              {where_org}
            ORDER BY expiry_date ASC, id ASC
            """,
            params,
        ).fetchall()
        for r in rows:
            lot_id = r["id"]
            st = str(r["status"] or "available").lower()
            exp = r["expiry_date"]
            if st in {"recalled", "expired"}:
                sev = "critical"
                next_act = "Verify physical segregation and complete disposal/recall log"
            elif st in {"quarantined", "held"}:
                sev = "high"
                next_act = "Inspect held lot and release or dispose"
            else:
                sev = "medium"
                next_act = "Prioritize FEFO distribution after staff inspection"
            items.append(
                {
                    "item_key": f"lot:{lot_id}",
                    "category": "near_expiry_held_stock",
                    "title": f"Lot {r['lot_number'] or lot_id} ({r['item_name']}): {st}"
                    + (f", exp {exp}" if exp else ""),
                    "severity": sev,
                    "source_type": "food_safety_lot",
                    "source_id": str(lot_id),
                    "source_link": "/food-safety",
                    "next_action": next_act,
                    "detected_at": r["created_at"] or _now_iso(),
                    "details": {"lot_number": r["lot_number"], "status": st, "expiry_date": exp},
                }
            )
    elif _table_exists(conn, "inventory"):
        cols = _table_columns(conn, "inventory")
        if "expiry_date" in cols or "status" in cols:
            where_org = "AND org_id = ?" if "org_id" in cols else ""
            exp_cond = "(expiry_date IS NOT NULL AND expiry_date != '' AND substr(expiry_date, 1, 10) <= ?)" if "expiry_date" in cols else "0"
            st_cond = "lower(COALESCE(status, '')) IN ('quarantined', 'recalled', 'held', 'expired')" if "status" in cols else "0"
            params = [cutoff_d] if "expiry_date" in cols else []
            if where_org:
                params.append(org_id)
            exp_sel = "expiry_date" if "expiry_date" in cols else "NULL AS expiry_date"
            st_sel = "status" if "status" in cols else "'available' AS status"
            name_col = "name" if "name" in cols else "id"
            rows = conn.execute(
                f"""
                SELECT id, {name_col} AS item_name, {st_sel}, {exp_sel}
                FROM inventory
                WHERE ({exp_cond} OR {st_cond})
                  {where_org}
                ORDER BY id ASC
                """,
                params,
            ).fetchall()
            for r in rows:
                inv_id = r["id"]
                st = str(r["status"] or "available").lower()
                exp = r["expiry_date"]
                sev = "high" if st in {"quarantined", "recalled", "held", "expired"} else "medium"
                items.append(
                    {
                        "item_key": f"inv_expiry:{inv_id}",
                        "category": "near_expiry_held_stock",
                        "title": f"Stock item #{inv_id} ({r['item_name']}): {st}" + (f", exp {exp}" if exp else ""),
                        "severity": sev,
                        "source_type": "inventory_item",
                        "source_id": str(inv_id),
                        "source_link": "/food-safety",
                        "next_action": "Inspect stock and prioritize FEFO or quarantine",
                        "detected_at": _now_iso(),
                        "details": {"status": st, "expiry_date": exp},
                    }
                )
    return items


def _collect_volunteer_gaps(conn, org_id: int, brief_date: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if not _table_exists(conn, "shifts"):
        return items
    cols = _table_columns(conn, "shifts")
    where_org = "AND s.org_id = ?" if "org_id" in cols else ""
    date_col = "shift_date" if "shift_date" in cols else ("date" if "date" in cols else None)
    if not date_col:
        return items
    min_col = "min_volunteers" if "min_volunteers" in cols else ("capacity" if "capacity" in cols else "1")
    title_col = "title" if "title" in cols else ("role_name" if "role_name" in cols else "'Shift'")
    status_cond = "AND lower(COALESCE(s.status, 'scheduled')) != 'cancelled'" if "status" in cols else ""
    params: List[Any] = [brief_date]
    if where_org:
        params.append(org_id)

    has_assignments = _table_exists(conn, "volunteer_shift_assignments")
    if has_assignments:
        rows = conn.execute(
            f"""
            SELECT s.id, s.{title_col} AS title, s.{date_col} AS shift_date,
                   COALESCE(s.{min_col}, 1) AS min_needed,
                   COUNT(a.id) AS assigned_count
            FROM shifts s
            LEFT JOIN volunteer_shift_assignments a
              ON a.shift_id = s.id
             AND lower(COALESCE(a.status, 'assigned')) NOT IN ('cancelled', 'no-show')
            WHERE substr(COALESCE(s.{date_col}, ''), 1, 10) = ?
              {status_cond}
              {where_org}
            GROUP BY s.id
            HAVING assigned_count < min_needed
            ORDER BY s.id ASC
            """,
            params,
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT s.id, s.{title_col} AS title, s.{date_col} AS shift_date,
                   COALESCE(s.{min_col}, 1) AS min_needed,
                   0 AS assigned_count
            FROM shifts s
            WHERE substr(COALESCE(s.{date_col}, ''), 1, 10) = ?
              {status_cond}
              {where_org}
            ORDER BY s.id ASC
            """,
            params,
        ).fetchall()

    for r in rows:
        shift_id = r["id"]
        assigned = int(r["assigned_count"] or 0)
        needed = int(r["min_needed"] or 1)
        gap = max(1, needed - assigned)
        sev = "critical" if assigned == 0 else "high"
        items.append(
            {
                "item_key": f"vol_gap:{shift_id}",
                "category": "volunteer_gaps",
                "title": f"Understaffed shift #{shift_id} ({r['title']}): {assigned}/{needed} volunteers",
                "severity": sev,
                "source_type": "volunteer_shift",
                "source_id": str(shift_id),
                "source_link": "/volunteers",
                "next_action": f"Fill {gap} open volunteer slot(s) for {brief_date}",
                "detected_at": _now_iso(),
                "details": {"assigned": assigned, "min_needed": needed, "gap": gap, "date": brief_date},
            }
        )
    return items


def _collect_overdue_followups(conn, org_id: int, brief_date: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if _table_exists(conn, "referrals"):
        cols = _table_columns(conn, "referrals")
        followup_col = (
            "follow_up_at"
            if "follow_up_at" in cols
            else ("followup_date" if "followup_date" in cols else ("follow_up_date" if "follow_up_date" in cols else None))
        )
        if followup_col:
            where_org = "AND org_id = ?" if "org_id" in cols else ""
            params: List[Any] = [brief_date]
            if where_org:
                params.append(org_id)
            rows = conn.execute(
                f"""
                SELECT id, status, {followup_col} AS followup_date
                FROM referrals
                WHERE {followup_col} IS NOT NULL
                  AND {followup_col} != ''
                  AND substr({followup_col}, 1, 10) < ?
                  AND lower(COALESCE(status, 'open')) NOT IN ('declined', 'service confirmed', 'service not received', 'cancelled', 'closed', 'completed')
                  {where_org}
                ORDER BY {followup_col} ASC, id ASC
                """,
                params,
            ).fetchall()
            for r in rows:
                ref_id = r["id"]
                items.append(
                    {
                        "item_key": f"ref_followup:{ref_id}",
                        "category": "overdue_followups",
                        "title": f"Overdue referral follow-up #{ref_id} (due {r['followup_date']}, status: {r['status']})",
                        "severity": "high",
                        "source_type": "referral",
                        "source_id": str(ref_id),
                        "source_link": "/referrals",
                        "next_action": "Contact partner or household and record referral outcome",
                        "detected_at": r["followup_date"],
                        "details": {"followup_date": r["followup_date"], "status": r["status"]},
                    }
                )

    if _table_exists(conn, "provider_followup_tasks"):
        cols = _table_columns(conn, "provider_followup_tasks")
        due_col = "due_date" if "due_date" in cols else None
        if due_col:
            where_org = "AND org_id = ?" if "org_id" in cols else ""
            params = [brief_date]
            if where_org:
                params.append(org_id)
            title_col = "title" if "title" in cols else ("notes" if "notes" in cols else "'Follow-up task'")
            rows = conn.execute(
                f"""
                SELECT id, {title_col} AS title, status, {due_col} AS due_date
                FROM provider_followup_tasks
                WHERE {due_col} IS NOT NULL
                  AND {due_col} != ''
                  AND substr({due_col}, 1, 10) < ?
                  AND lower(COALESCE(status, 'open')) NOT IN ('completed', 'done', 'closed', 'cancelled')
                  {where_org}
                ORDER BY {due_col} ASC, id ASC
                """,
                params,
            ).fetchall()
            for r in rows:
                tid = r["id"]
                items.append(
                    {
                        "item_key": f"task_followup:{tid}",
                        "category": "overdue_followups",
                        "title": f"Overdue follow-up task #{tid}: {r['title']} (due {r['due_date']})",
                        "severity": "medium",
                        "source_type": "followup_task",
                        "source_id": str(tid),
                        "source_link": "/referrals",
                        "next_action": "Complete overdue follow-up task and log update",
                        "detected_at": r["due_date"],
                        "details": {"due_date": r["due_date"], "status": r["status"]},
                    }
                )
    return items


def _collect_failed_communications(conn, org_id: int) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if _table_exists(conn, "message_delivery_attempts"):
        cols = _table_columns(conn, "message_delivery_attempts")
        where_org = "AND org_id = ?" if "org_id" in cols else ""
        params: List[Any] = [org_id] if where_org else []
        msg_col = "message_id" if "message_id" in cols else "id"
        err_col = (
            "error_code"
            if "error_code" in cols
            else ("error_message" if "error_message" in cols else ("failure_reason" if "failure_reason" in cols else "''"))
        )
        ts_col = "attempted_at" if "attempted_at" in cols else ("created_at" if "created_at" in cols else "''")
        rows = conn.execute(
            f"""
            SELECT id, {msg_col} AS message_id, status, {err_col} AS error_detail, {ts_col} AS attempted_at
            FROM message_delivery_attempts
            WHERE lower(COALESCE(status, '')) IN ('failed', 'bounced', 'error', 'undelivered')
              {where_org}
            ORDER BY id DESC
            LIMIT 50
            """,
            params,
        ).fetchall()
        for r in rows:
            att_id = r["id"]
            msg_id = r["message_id"]
            err = str(r["error_detail"] or r["status"])
            items.append(
                {
                    "item_key": f"comm_fail:{att_id}",
                    "category": "failed_communications",
                    "title": f"Failed delivery attempt #{att_id} for message #{msg_id} ({err})",
                    "severity": "medium",
                    "source_type": "message_delivery_attempt",
                    "source_id": str(att_id),
                    "source_link": f"/api/communications/messages/{msg_id}",
                    "next_action": "Verify recipient contact channel/consent and retry or use fallback",
                    "detected_at": r["attempted_at"] or _now_iso(),
                    "details": {"message_id": msg_id, "status": r["status"], "error": err},
                }
            )
    return items


def _build_deterministic_brief(
    conn,
    org_id: int,
    role: str,
    brief_date: str,
    near_expiry_days: int = 7,
) -> Dict[str, Any]:
    collectors = {
        "appointments_distributions": lambda: _collect_appointments_distributions(conn, org_id, brief_date),
        "urgent_requests": lambda: _collect_urgent_requests(conn, org_id),
        "low_stock": lambda: _collect_low_stock(conn, org_id),
        "near_expiry_held_stock": lambda: _collect_near_expiry_held_stock(conn, org_id, brief_date, near_expiry_days),
        "volunteer_gaps": lambda: _collect_volunteer_gaps(conn, org_id, brief_date),
        "overdue_followups": lambda: _collect_overdue_followups(conn, org_id, brief_date),
        "failed_communications": lambda: _collect_failed_communications(conn, org_id),
    }

    now = _now_utc()
    sections: Dict[str, List[Dict[str, Any]]] = {}
    counts: Dict[str, int] = {}
    omitted_categories: List[str] = []
    source_links: List[str] = []
    seen_links: Set[str] = set()

    for cat, fn in collectors.items():
        if not _is_category_authorized(cat, role):
            omitted_categories.append(cat)
            continue
        raw_items = fn()
        enriched: List[Dict[str, Any]] = []
        for item in raw_items:
            age_hours, age_label = _compute_age(item.get("detected_at"), now=now)
            item_out = {**item, "age_hours": age_hours, "age_label": age_label}
            enriched.append(item_out)
            link = item_out["source_link"]
            if link and link not in seen_links:
                seen_links.add(link)
                source_links.append(link)
        sections[cat] = enriched
        counts[cat] = len(enriched)

    total_items = sum(counts.values())
    return {
        "brief_date": brief_date,
        "generated_at": _now_iso(),
        "org_id": org_id,
        "viewer_role": role,
        "deterministic": True,
        "brief_available_without_ai": True,
        "authorized_only": True,
        "omitted_categories": omitted_categories,
        "total_items": total_items,
        "counts": counts,
        "sections": sections,
        "source_links": source_links,
    }


def _build_grounded_ai_summary(brief: Dict[str, Any]) -> Dict[str, Any]:
    """Build a strictly grounded summary from the deterministic brief.

    Never invents counts, facts, or unsupported recommendations, and preserves
    every authorized source link from the underlying deterministic brief.
    """
    counts: Dict[str, int] = brief["counts"]
    sections: Dict[str, List[Dict[str, Any]]] = brief["sections"]
    non_zero = [(cat, cnt) for cat, cnt in counts.items() if cnt > 0]

    if not non_zero:
        summary_text = (
            f"Daily operations brief for {brief['brief_date']}: "
            "0 actionable items detected across all authorized operational categories."
        )
        highlights: List[Dict[str, Any]] = []
    else:
        parts = [f"{cnt} {CATEGORY_LABELS.get(cat, cat).lower()}" for cat, cnt in non_zero]
        summary_text = (
            f"Daily operations brief for {brief['brief_date']} ({brief['total_items']} total item(s)): "
            + ", ".join(parts)
            + "."
        )
        highlights = []
        for cat, items in sections.items():
            for item in items[:3]:
                highlights.append(
                    {
                        "category": cat,
                        "title": item["title"],
                        "severity": item["severity"],
                        "next_action": item["next_action"],
                        "source_link": item["source_link"],
                    }
                )

    return {
        "ai_generated": True,
        "ai_label": "AI-Generated Operational Summary (Grounded in Deterministic Brief)",
        "disclaimer": (
            "This summary is derived strictly from the deterministic brief counts and authorized source records. "
            "Verify source records before taking action."
        ),
        "summary_text": summary_text,
        "grounded_counts": dict(counts),
        "grounded_total_items": brief["total_items"],
        "highlights": highlights,
        "source_links": list(brief["source_links"]),
    }


def _serialize_exception(row, now: Optional[datetime] = None) -> Dict[str, Any]:
    age_hours, age_label = _compute_age(row["created_at"], now=now)
    return {
        "id": row["id"],
        "org_id": row["org_id"],
        "exception_key": row["exception_key"],
        "category": row["category"],
        "title": row["title"],
        "description": row["description"],
        "severity": row["severity"],
        "status": row["status"],
        "owner": row["owner"],
        "next_action": row["next_action"],
        "source_type": row["source_type"],
        "source_id": row["source_id"],
        "source_link": row["source_link"],
        "age_hours": age_hours,
        "age_label": age_label,
        "resolution_note": row["resolution_note"],
        "resolved_by": row["resolved_by"],
        "resolved_at": row["resolved_at"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# ---------------------------------------------------------------------------
# Pydantic Request Models
# ---------------------------------------------------------------------------

class ExceptionCreateRequest(BaseModel):
    category: str = Field(..., description="Operational category")
    title: str = Field(..., min_length=3, max_length=240)
    description: str = Field("", max_length=2000)
    severity: str = Field("medium")
    owner: Optional[str] = Field(None, max_length=160)
    next_action: str = Field(..., min_length=3, max_length=500)
    source_type: str = Field(..., min_length=2, max_length=80)
    source_id: str = Field(..., min_length=1, max_length=80)
    source_link: str = Field(..., min_length=1, max_length=300)


class ExceptionAssignRequest(BaseModel):
    owner: str = Field(..., min_length=2, max_length=160)
    next_action: Optional[str] = Field(None, min_length=3, max_length=500)
    note: Optional[str] = Field(None, max_length=500)


class ExceptionResolveRequest(BaseModel):
    resolution_note: str = Field(..., min_length=3, max_length=1000)
    status: str = Field("resolved", description="resolved or dismissed")


class ExceptionReopenRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------

@router.get("/daily")
def get_daily_operations_brief(
    request: Request,
    brief_date: Optional[str] = Query(None, description="ISO date YYYY-MM-DD (defaults to today UTC)"),
    include_ai_summary: bool = Query(False, description="Optionally include a grounded AI summary"),
    ai_available: bool = Query(True, description="Simulate AI availability; brief works even when false"),
    near_expiry_days: int = Query(7, ge=1, le=90),
) -> Dict[str, Any]:
    target_date = brief_date or _today_str()
    try:
        date.fromisoformat(target_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="brief_date must be a valid YYYY-MM-DD date.")

    m = _m()
    org_id = _org_id(request)
    role = _role(request)
    with m.connect() as conn:
        _ensure_tables(conn)
        brief = _build_deterministic_brief(conn, org_id, role, target_date, near_expiry_days=near_expiry_days)

    if include_ai_summary and ai_available:
        brief["ai_summary"] = _build_grounded_ai_summary(brief)
        brief["ai_status"] = "included"
    elif include_ai_summary and not ai_available:
        brief["ai_summary"] = None
        brief["ai_status"] = "unavailable_deterministic_fallback"
    else:
        brief["ai_summary"] = None
        brief["ai_status"] = "disabled"

    return brief


@router.post("/exceptions/sync")
def sync_exceptions_from_brief(
    request: Request,
    brief_date: Optional[str] = Query(None),
    near_expiry_days: int = Query(7, ge=1, le=90),
) -> Dict[str, Any]:
    actor, role = _require_staff(request)
    target_date = brief_date or _today_str()
    m = _m()
    org_id = _org_id(request)
    created_ids: List[int] = []
    skipped_existing = 0

    with m.connect() as conn:
        _ensure_tables(conn)
        brief = _build_deterministic_brief(conn, org_id, role, target_date, near_expiry_days=near_expiry_days)
        now_iso = _now_iso()
        for cat, items in brief["sections"].items():
            for item in items:
                key = item["item_key"]
                existing = conn.execute(
                    """
                    SELECT id FROM ops_exceptions
                    WHERE org_id = ? AND exception_key = ? AND status IN ('open', 'assigned')
                    """,
                    (org_id, key),
                ).fetchone()
                if existing:
                    skipped_existing += 1
                    continue
                cur = conn.execute(
                    """
                    INSERT INTO ops_exceptions
                        (org_id, exception_key, category, title, description, severity, status,
                         owner, next_action, source_type, source_id, source_link,
                         created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'open', NULL, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        org_id,
                        key,
                        cat,
                        item["title"],
                        json.dumps(item.get("details", {}), sort_keys=True),
                        item["severity"],
                        item["next_action"],
                        item["source_type"],
                        item["source_id"],
                        item["source_link"],
                        actor,
                        item.get("detected_at") or now_iso,
                        now_iso,
                    ),
                )
                exc_id = int(cur.lastrowid)
                created_ids.append(exc_id)
                _record_audit(
                    conn,
                    org_id,
                    exc_id,
                    "created",
                    actor,
                    role,
                    {"source": "deterministic_brief_sync", "exception_key": key, "severity": item["severity"]},
                )
        conn.commit()

    return {
        "brief_date": target_date,
        "created_count": len(created_ids),
        "created_ids": created_ids,
        "skipped_existing": skipped_existing,
    }


@router.get("/exceptions")
def list_exceptions(
    request: Request,
    status: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    owner: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
) -> Dict[str, Any]:
    m = _m()
    org_id = _org_id(request)
    role = _role(request)
    clauses = ["org_id = ?"]
    params: List[Any] = [org_id]

    if status:
        st = status.strip().lower()
        if st not in ALLOWED_STATUSES:
            raise HTTPException(status_code=422, detail=f"Invalid status '{status}'.")
        clauses.append("status = ?")
        params.append(st)
    if severity:
        sev = severity.strip().lower()
        if sev not in ALLOWED_SEVERITIES:
            raise HTTPException(status_code=422, detail=f"Invalid severity '{severity}'.")
        clauses.append("severity = ?")
        params.append(sev)
    if owner:
        clauses.append("owner = ?")
        params.append(owner.strip())
    if category:
        cat = category.strip().lower()
        if cat not in ALLOWED_CATEGORIES:
            raise HTTPException(status_code=422, detail=f"Invalid category '{category}'.")
        clauses.append("category = ?")
        params.append(cat)

    now = _now_utc()
    with m.connect() as conn:
        _ensure_tables(conn)
        rows = conn.execute(
            f"SELECT * FROM ops_exceptions WHERE {' AND '.join(clauses)} ORDER BY id DESC",
            params,
        ).fetchall()

    items = [
        _serialize_exception(r, now=now)
        for r in rows
        if _is_category_authorized(r["category"], role)
    ]
    items.sort(key=lambda x: (SEVERITY_RANK.get(x["severity"], 9), -x["age_hours"], x["id"]))
    return {"count": len(items), "viewer_role": role, "items": items}


@router.post("/exceptions", status_code=201)
def create_exception(request: Request, payload: ExceptionCreateRequest) -> Dict[str, Any]:
    actor, role = _require_staff(request)
    cat = payload.category.strip().lower()
    if cat not in ALLOWED_CATEGORIES:
        raise HTTPException(status_code=422, detail=f"Invalid category '{payload.category}'.")
    sev = payload.severity.strip().lower()
    if sev not in ALLOWED_SEVERITIES:
        raise HTTPException(status_code=422, detail=f"Invalid severity '{payload.severity}'.")

    m = _m()
    org_id = _org_id(request)
    now_iso = _now_iso()
    initial_status = "assigned" if payload.owner else "open"

    with m.connect() as conn:
        _ensure_tables(conn)
        cur = conn.execute(
            """
            INSERT INTO ops_exceptions
                (org_id, exception_key, category, title, description, severity, status,
                 owner, next_action, source_type, source_id, source_link,
                 created_by, created_at, updated_at)
            VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                cat,
                payload.title.strip(),
                payload.description.strip(),
                sev,
                initial_status,
                payload.owner.strip() if payload.owner else None,
                payload.next_action.strip(),
                payload.source_type.strip(),
                payload.source_id.strip(),
                payload.source_link.strip(),
                actor,
                now_iso,
                now_iso,
            ),
        )
        exc_id = int(cur.lastrowid)
        _record_audit(
            conn,
            org_id,
            exc_id,
            "created",
            actor,
            role,
            {"severity": sev, "owner": payload.owner, "source_link": payload.source_link},
        )
        conn.commit()
        row = conn.execute("SELECT * FROM ops_exceptions WHERE id = ?", (exc_id,)).fetchone()
    return _serialize_exception(row)


@router.post("/exceptions/{exception_id}/assign")
def assign_exception(request: Request, exception_id: int, payload: ExceptionAssignRequest) -> Dict[str, Any]:
    actor, role = _require_staff(request)
    m = _m()
    org_id = _org_id(request)
    now_iso = _now_iso()

    with m.connect() as conn:
        _ensure_tables(conn)
        row = conn.execute(
            "SELECT * FROM ops_exceptions WHERE id = ? AND org_id = ?",
            (exception_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Exception not found.")
        if row["status"] in {"resolved", "dismissed"}:
            raise HTTPException(status_code=409, detail="Cannot assign a resolved or dismissed exception; reopen first.")

        prev_owner = row["owner"]
        new_owner = payload.owner.strip()
        new_next_action = payload.next_action.strip() if payload.next_action else row["next_action"]
        action_name = "reassigned" if prev_owner else "assigned"

        conn.execute(
            """
            UPDATE ops_exceptions
            SET owner = ?, status = 'assigned', next_action = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (new_owner, new_next_action, now_iso, exception_id, org_id),
        )
        _record_audit(
            conn,
            org_id,
            exception_id,
            action_name,
            actor,
            role,
            {"previous_owner": prev_owner, "new_owner": new_owner, "next_action": new_next_action, "note": payload.note},
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM ops_exceptions WHERE id = ?", (exception_id,)).fetchone()
    return _serialize_exception(updated)


@router.post("/exceptions/{exception_id}/resolve")
def resolve_exception(request: Request, exception_id: int, payload: ExceptionResolveRequest) -> Dict[str, Any]:
    actor, role = _require_staff(request)
    target_status = payload.status.strip().lower()
    if target_status not in {"resolved", "dismissed"}:
        raise HTTPException(status_code=422, detail="status must be 'resolved' or 'dismissed'.")

    m = _m()
    org_id = _org_id(request)
    now_iso = _now_iso()

    with m.connect() as conn:
        _ensure_tables(conn)
        row = conn.execute(
            "SELECT * FROM ops_exceptions WHERE id = ? AND org_id = ?",
            (exception_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Exception not found.")

        conn.execute(
            """
            UPDATE ops_exceptions
            SET status = ?, resolution_note = ?, resolved_by = ?, resolved_at = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (target_status, payload.resolution_note.strip(), actor, now_iso, now_iso, exception_id, org_id),
        )
        _record_audit(
            conn,
            org_id,
            exception_id,
            target_status,
            actor,
            role,
            {"previous_status": row["status"], "resolution_note": payload.resolution_note.strip()},
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM ops_exceptions WHERE id = ?", (exception_id,)).fetchone()
    return _serialize_exception(updated)


@router.post("/exceptions/{exception_id}/reopen")
def reopen_exception(request: Request, exception_id: int, payload: ExceptionReopenRequest) -> Dict[str, Any]:
    actor, role = _require_staff(request)
    m = _m()
    org_id = _org_id(request)
    now_iso = _now_iso()

    with m.connect() as conn:
        _ensure_tables(conn)
        row = conn.execute(
            "SELECT * FROM ops_exceptions WHERE id = ? AND org_id = ?",
            (exception_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Exception not found.")
        if row["status"] not in {"resolved", "dismissed"}:
            raise HTTPException(status_code=409, detail="Exception is already active.")

        conn.execute(
            """
            UPDATE ops_exceptions
            SET status = 'open', resolved_by = NULL, resolved_at = NULL, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (now_iso, exception_id, org_id),
        )
        _record_audit(
            conn,
            org_id,
            exception_id,
            "reopened",
            actor,
            role,
            {"previous_status": row["status"], "reason": payload.reason.strip()},
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM ops_exceptions WHERE id = ?", (exception_id,)).fetchone()
    return _serialize_exception(updated)


@router.get("/exceptions/{exception_id}/audit")
def get_exception_audit(request: Request, exception_id: int) -> Dict[str, Any]:
    m = _m()
    org_id = _org_id(request)
    role = _role(request)

    with m.connect() as conn:
        _ensure_tables(conn)
        exc = conn.execute(
            "SELECT id, category FROM ops_exceptions WHERE id = ? AND org_id = ?",
            (exception_id, org_id),
        ).fetchone()
        if not exc:
            raise HTTPException(status_code=404, detail="Exception not found.")
        if not _is_category_authorized(exc["category"], role):
            raise HTTPException(status_code=403, detail="Not authorized to view this exception's audit trail.")
        rows = conn.execute(
            """
            SELECT id, action, actor, actor_role, details_json, created_at
            FROM ops_exception_audit
            WHERE org_id = ? AND exception_id = ?
            ORDER BY id ASC
            """,
            (org_id, exception_id),
        ).fetchall()

    return {
        "exception_id": exception_id,
        "count": len(rows),
        "events": [
            {
                "id": r["id"],
                "action": r["action"],
                "actor": r["actor"],
                "actor_role": r["actor_role"],
                "details": json.loads(r["details_json"] or "{}"),
                "created_at": r["created_at"],
            }
            for r in rows
        ],
    }


# ---------------------------------------------------------------------------
# Accessible Staff UI (/operations-brief)
# ---------------------------------------------------------------------------

@ui_router.get("/operations-brief", response_class=HTMLResponse)
def operations_brief_ui(
    request: Request,
    brief_date: Optional[str] = Query(None),
    include_ai_summary: bool = Query(False),
) -> HTMLResponse:
    target_date = brief_date or _today_str()
    m = _m()
    org_id = _org_id(request)
    role = _role(request)

    with m.connect() as conn:
        _ensure_tables(conn)
        brief = _build_deterministic_brief(conn, org_id, role, target_date)
        exc_rows = conn.execute(
            "SELECT * FROM ops_exceptions WHERE org_id = ? ORDER BY id DESC LIMIT 50",
            (org_id,),
        ).fetchall()

    now = _now_utc()
    exceptions = [
        _serialize_exception(r, now=now)
        for r in exc_rows
        if _is_category_authorized(r["category"], role)
    ]
    ai_block = _build_grounded_ai_summary(brief) if include_ai_summary else None

    kpi_cards = []
    for cat, count in brief["counts"].items():
        label = html.escape(CATEGORY_LABELS.get(cat, cat))
        kpi_cards.append(
            f'<div class="kpi-card"><div class="kpi-label">{label}</div>'
            f'<div class="kpi-value">{count}</div></div>'
        )

    section_html_parts = []
    for cat, items in brief["sections"].items():
        label = html.escape(CATEGORY_LABELS.get(cat, cat))
        if not items:
            body = '<p class="muted">No items requiring attention.</p>'
        else:
            li_parts = []
            for it in items:
                sev = html.escape(it["severity"])
                title = html.escape(it["title"])
                nxt = html.escape(it["next_action"])
                link = html.escape(it["source_link"])
                li_parts.append(
                    f'<li><span class="pill pill-{sev}">{sev}</span> '
                    f'<strong>{title}</strong> — <span>Next: {nxt}</span> '
                    f'<a href="{link}">Source record</a></li>'
                )
            body = f'<ul class="brief-list">{"".join(li_parts)}</ul>'
        section_html_parts.append(f'<section class="card"><h3>{label} ({len(items)})</h3>{body}</section>')

    exc_rows_html = []
    for ex in exceptions:
        sev = html.escape(ex["severity"])
        st = html.escape(ex["status"])
        owner = html.escape(ex["owner"] or "Unassigned")
        exc_rows_html.append(
            f"<tr>"
            f"<td>#{ex['id']}</td>"
            f"<td>{html.escape(ex['title'])}</td>"
            f"<td><span class='pill pill-{sev}'>{sev}</span></td>"
            f"<td><span class='pill pill-{st}'>{st}</span></td>"
            f"<td>{owner}</td>"
            f"<td>{html.escape(ex['age_label'])}</td>"
            f"<td>{html.escape(ex['next_action'])}</td>"
            f"<td><a href='{html.escape(ex['source_link'])}'>View Source</a></td>"
            f"</tr>"
        )
    exc_table = (
        "".join(exc_rows_html)
        if exc_rows_html
        else '<tr><td colspan="8" class="muted">No exceptions in queue.</td></tr>'
    )

    ai_section = ""
    if ai_block:
        links_html = ", ".join(
            f'<a href="{html.escape(lnk)}">{html.escape(lnk)}</a>' for lnk in ai_block["source_links"]
        ) or "None"
        ai_section = (
            '<section class="card ai-banner" aria-label="AI Operational Summary">'
            f'<h2>{html.escape(ai_block["ai_label"])}</h2>'
            f'<p>{html.escape(ai_block["summary_text"])}</p>'
            f'<p class="muted">{html.escape(ai_block["disclaimer"])}</p>'
            f'<p><strong>Source Links:</strong> {links_html}</p>'
            "</section>"
        )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Daily Operations Brief &amp; Exception Queue — Harborlight</title>
  <style>
    body {{ font-family: Inter, -apple-system, Segoe UI, sans-serif; background: #F8FAFC; color: #0F2942; margin: 0; }}
    .skip-link {{ position: absolute; left: -9999px; }}
    .skip-link:focus {{ left: 1rem; top: 1rem; background: #D97706; color: #fff; padding: .5rem 1rem; z-index: 100; }}
    header {{ background: #0F2942; color: #fff; padding: 1rem 1.5rem; display: flex; justify-content: space-between; align-items: center; }}
    main {{ max-width: 1200px; margin: 1.5rem auto; padding: 0 1rem; }}
    .banner {{ background: #FEF3C7; border-left: 4px solid #D97706; padding: .75rem 1rem; margin-bottom: 1rem; border-radius: 4px; }}
    .ai-banner {{ background: #EFF6FF; border-left: 4px solid #0F2942; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: .75rem; margin-bottom: 1.25rem; }}
    .kpi-card, .card {{ background: #fff; border: 1px solid #E2E8F0; border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }}
    .kpi-label {{ font-size: .8rem; color: #475569; }}
    .kpi-value {{ font-size: 1.75rem; font-weight: 700; font-variant-numeric: tabular-nums; }}
    .pill {{ display: inline-block; padding: .15rem .5rem; border-radius: 999px; font-size: .75rem; font-weight: 600; text-transform: uppercase; }}
    .pill-critical, .pill-high {{ background: #FEE2E2; color: #991B1B; }}
    .pill-medium, .pill-open, .pill-assigned {{ background: #FEF3C7; color: #92400E; }}
    .pill-low, .pill-resolved {{ background: #DCFCE7; color: #15803D; }}
    table {{ width: 100%; border-collapse: collapse; font-size: .9rem; }}
    th, td {{ text-align: left; padding: .6rem; border-bottom: 1px solid #E2E8F0; }}
    a:focus, button:focus {{ outline: 3px solid #D97706; outline-offset: 2px; }}
    .muted {{ color: #64748B; font-size: .875rem; }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header role="banner">
    <div><strong>Harborlight</strong> — Daily Operations Brief &amp; Exception Queue ({html.escape(target_date)})</div>
    <div>Role: <strong>{html.escape(role)}</strong></div>
  </header>
  <main id="main-content" role="main">
    <div class="banner" role="status" aria-live="polite">
      <strong>Deterministic Brief — Always Available Without AI.</strong>
      All counts and items are computed directly from authorized source records.
    </div>
    {ai_section}
    <section aria-label="Daily Brief KPIs" class="kpi-grid">
      {"".join(kpi_cards)}
    </section>
    <section aria-label="Brief Categories">
      {"".join(section_html_parts)}
    </section>
    <section class="card" aria-label="Exception Queue">
      <h2>Exception Queue ({len(exceptions)})</h2>
      <table>
        <thead>
          <tr>
            <th>ID</th><th>Title</th><th>Severity</th><th>Status</th>
            <th>Owner</th><th>Age</th><th>Next Action</th><th>Source</th>
          </tr>
        </thead>
        <tbody>{exc_table}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
    return HTMLResponse(content=page)
