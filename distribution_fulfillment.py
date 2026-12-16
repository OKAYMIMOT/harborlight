"""Harborlight PR 1.6 — 3.6 Distribution and fulfillment.

Supports the end-to-end pantry distribution and fulfillment workflow:
- Distribution sessions and appointment windows with configurable capacity and walk-in support.
- Household scheduling, rescheduling, cancellation, check-in, walk-in entry, and no-show handling.
- Expected-household and required-resource operational day view.
- Reusable food package templates and staff-editable household packages with substitutions.
- Atomic stock reservation and release against the canonical food inventory ledger.
- Full and partial fulfillment with unavailable items, substitutions, and follow-up tracking.
- Completion records, household/request history updates, and idempotent fulfillment
  preventing duplicate fulfillment and inventory double-decrement.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/distribution", tags=["distribution-fulfillment"])
ui_router = APIRouter(tags=["distribution-fulfillment-ui"])

SESSION_STATUSES = ("open", "closed", "cancelled")
APPOINTMENT_STATUSES = (
    "scheduled",
    "checked_in",
    "fulfilled",
    "partially_fulfilled",
    "cancelled",
    "no_show",
)
ACTIVE_CAPACITY_STATUSES = ("scheduled", "checked_in", "fulfilled", "partially_fulfilled")


def _m():
    import main as m

    return m


def _fi():
    import food_inventory as fi

    return fi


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
    return request.headers.get("X-Actor", "staff")


def ensure_distribution_tables() -> None:
    """Create distribution sessions, appointments, package templates, packages, and completion tables."""
    _fi().ensure_food_inventory_tables()
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                session_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                location TEXT DEFAULT '',
                capacity INTEGER NOT NULL DEFAULT 25,
                allow_walk_ins INTEGER NOT NULL DEFAULT 1,
                operating_hours_note TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                created_by TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_package_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                min_household_size INTEGER NOT NULL DEFAULT 1,
                max_household_size INTEGER NOT NULL DEFAULT 10,
                dietary_tags TEXT DEFAULT '',
                items_json TEXT NOT NULL DEFAULT '[]',
                created_by TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                session_id INTEGER NOT NULL,
                household_id INTEGER,
                household_name TEXT NOT NULL,
                household_size INTEGER NOT NULL DEFAULT 1,
                request_id INTEGER,
                entry_type TEXT NOT NULL DEFAULT 'appointment' CHECK(entry_type IN ('appointment', 'walk_in')),
                status TEXT NOT NULL DEFAULT 'scheduled',
                notes TEXT DEFAULT '',
                checked_in_at TEXT,
                checked_in_by TEXT DEFAULT '',
                follow_up_needed INTEGER NOT NULL DEFAULT 0,
                follow_up_notes TEXT DEFAULT '',
                created_by TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(session_id) REFERENCES distribution_sessions(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_package_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                appointment_id INTEGER NOT NULL,
                inventory_item_id INTEGER NOT NULL,
                item_name TEXT NOT NULL,
                unit TEXT DEFAULT 'units',
                requested_qty REAL NOT NULL DEFAULT 0,
                reserved_qty REAL NOT NULL DEFAULT 0,
                distributed_qty REAL NOT NULL DEFAULT 0,
                substituted_for TEXT DEFAULT '',
                unavailable INTEGER NOT NULL DEFAULT 0,
                unavailable_reason TEXT DEFAULT '',
                reservation_status TEXT NOT NULL DEFAULT 'unreserved',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(appointment_id) REFERENCES distribution_appointments(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_completions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                appointment_id INTEGER NOT NULL UNIQUE,
                session_id INTEGER NOT NULL,
                completion_number TEXT NOT NULL UNIQUE,
                idempotency_key TEXT,
                fulfillment_status TEXT NOT NULL,
                total_requested_qty REAL NOT NULL DEFAULT 0,
                total_distributed_qty REAL NOT NULL DEFAULT 0,
                substitutions_count INTEGER NOT NULL DEFAULT 0,
                unavailable_count INTEGER NOT NULL DEFAULT 0,
                follow_up_needed INTEGER NOT NULL DEFAULT 0,
                follow_up_notes TEXT DEFAULT '',
                summary_json TEXT NOT NULL DEFAULT '{}',
                completed_by TEXT DEFAULT '',
                completed_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(appointment_id) REFERENCES distribution_appointments(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_household_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                household_id INTEGER,
                household_name TEXT NOT NULL,
                request_id INTEGER,
                appointment_id INTEGER NOT NULL,
                session_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                details_json TEXT NOT NULL DEFAULT '{}',
                actor TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_operating_config (
                org_id INTEGER PRIMARY KEY,
                distribution_mode TEXT NOT NULL DEFAULT 'both',
                default_capacity INTEGER NOT NULL DEFAULT 25,
                require_walk_in_authorization INTEGER NOT NULL DEFAULT 0,
                operating_hours_json TEXT NOT NULL DEFAULT '[]',
                director_confirmed_by TEXT DEFAULT '',
                director_confirmed_at TEXT DEFAULT '',
                updated_by TEXT DEFAULT '',
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_session_staff (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                session_id INTEGER NOT NULL,
                staff_name TEXT NOT NULL,
                staff_email TEXT DEFAULT '',
                role TEXT NOT NULL DEFAULT 'staff',
                shift_start TEXT DEFAULT '',
                shift_end TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'assigned',
                notes TEXT DEFAULT '',
                created_by TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(session_id) REFERENCES distribution_sessions(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_allocation_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                category TEXT DEFAULT '',
                inventory_item_id INTEGER,
                base_qty REAL NOT NULL DEFAULT 1,
                per_person_qty REAL NOT NULL DEFAULT 0,
                max_qty REAL,
                need_tags TEXT DEFAULT '',
                priority INTEGER NOT NULL DEFAULT 100,
                active INTEGER NOT NULL DEFAULT 1,
                notes TEXT DEFAULT '',
                created_by TEXT DEFAULT '',
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_dist_alloc_rules_org ON distribution_allocation_rules(org_id, active, priority)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_dist_sessions_org ON distribution_sessions(org_id, session_date)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_dist_appts_session ON distribution_appointments(org_id, session_id)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_dist_lines_appt ON distribution_package_lines(org_id, appointment_id)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_dist_staff_session ON distribution_session_staff(org_id, session_id)"
        )
        c.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_dist_comp_idem ON distribution_completions(org_id, idempotency_key) WHERE idempotency_key IS NOT NULL AND idempotency_key != ''"
        )
        # Safe additive columns for PR 1.21 (PR B6) on existing databases
        appt_cols = {r[1] for r in c.execute("PRAGMA table_info(distribution_appointments)").fetchall()}
        if "authorized_by" not in appt_cols:
            c.execute("ALTER TABLE distribution_appointments ADD COLUMN authorized_by TEXT DEFAULT ''")
        if "authorization_reason" not in appt_cols:
            c.execute("ALTER TABLE distribution_appointments ADD COLUMN authorization_reason TEXT DEFAULT ''")
        c.commit()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class OperatingHourWindow(BaseModel):
    day_of_week: str = Field(..., min_length=3, max_length=16)
    start_time: str = Field(..., min_length=3, max_length=32)
    end_time: str = Field(..., min_length=3, max_length=32)
    enabled: bool = True
    default_capacity: Optional[int] = Field(None, ge=1, le=5000)


class DistributionConfigUpdate(BaseModel):
    distribution_mode: str = Field("both", pattern="^(appointments_only|walk_ins_only|both)$")
    default_capacity: int = Field(25, ge=1, le=5000)
    require_walk_in_authorization: bool = False
    operating_hours: List[OperatingHourWindow] = Field(default_factory=list)
    director_confirmed_by: str = ""


class SessionCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    session_date: str = Field(..., min_length=8, max_length=32)
    start_time: str = Field(..., min_length=3, max_length=32)
    end_time: str = Field(..., min_length=3, max_length=32)
    location: str = ""
    capacity: Optional[int] = Field(None, ge=1, le=5000)
    allow_walk_ins: Optional[bool] = None
    operating_hours_note: str = ""


class SessionUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    start_time: Optional[str] = Field(None, min_length=3, max_length=32)
    end_time: Optional[str] = Field(None, min_length=3, max_length=32)
    location: Optional[str] = None
    capacity: Optional[int] = Field(None, ge=1, le=5000)
    allow_walk_ins: Optional[bool] = None
    operating_hours_note: Optional[str] = None


class SessionStatusUpdate(BaseModel):
    status: str = Field(..., pattern="^(open|closed|cancelled)$")


class RosterEntryCreate(BaseModel):
    staff_name: str = Field(..., min_length=1, max_length=200)
    staff_email: str = ""
    role: str = Field("staff", pattern="^(lead|check_in|intake|packing|volunteer|staff)$")
    shift_start: str = ""
    shift_end: str = ""
    notes: str = ""


class RosterEntryUpdate(BaseModel):
    role: Optional[str] = Field(None, pattern="^(lead|check_in|intake|packing|volunteer|staff)$")
    shift_start: Optional[str] = None
    shift_end: Optional[str] = None
    status: Optional[str] = Field(None, pattern="^(assigned|checked_in|completed|cancelled)$")
    notes: Optional[str] = None


class TemplateItemSpec(BaseModel):
    inventory_item_id: int
    quantity: float = Field(..., gt=0)


class PackageTemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    min_household_size: int = Field(1, ge=1)
    max_household_size: int = Field(10, ge=1)
    dietary_tags: str = ""
    items: List[TemplateItemSpec] = Field(default_factory=list)


class AppointmentCreate(BaseModel):
    household_id: Optional[int] = None
    household_name: str = Field(..., min_length=1, max_length=200)
    household_size: int = Field(1, ge=1, le=50)
    request_id: Optional[int] = None
    entry_type: str = Field("appointment", pattern="^(appointment|walk_in)$")
    notes: str = ""
    template_id: Optional[int] = None
    authorized_by: str = ""
    authorization_reason: str = ""


class RescheduleRequest(BaseModel):
    target_session_id: int
    reason: str = ""


class PackageLineInput(BaseModel):
    inventory_item_id: int
    requested_qty: float = Field(..., gt=0)
    substituted_for: str = ""


class PackageSetRequest(BaseModel):
    lines: List[PackageLineInput] = Field(..., min_length=1)
    reserve_immediately: bool = False


class FulfillmentLineInput(BaseModel):
    line_id: int
    distributed_qty: float = Field(..., ge=0)
    substituted_for: Optional[str] = None
    unavailable: bool = False
    unavailable_reason: str = ""


class FulfillmentRequest(BaseModel):
    idempotency_key: Optional[str] = None
    lines: List[FulfillmentLineInput] = Field(..., min_length=1)
    follow_up_needed: bool = False
    follow_up_notes: str = ""


class NoShowOrCancelRequest(BaseModel):
    reason: str = ""
    follow_up_needed: bool = False
    follow_up_notes: str = ""


class AllocationRuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    category: str = ""
    inventory_item_id: Optional[int] = None
    base_qty: float = Field(1.0, ge=0)
    per_person_qty: float = Field(0.0, ge=0)
    max_qty: Optional[float] = Field(None, gt=0)
    need_tags: List[str] = Field(default_factory=list)
    priority: int = Field(100, ge=1, le=1000)
    active: bool = True
    notes: str = ""


class AllocationRuleUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    category: Optional[str] = None
    inventory_item_id: Optional[int] = None
    base_qty: Optional[float] = Field(None, ge=0)
    per_person_qty: Optional[float] = Field(None, ge=0)
    max_qty: Optional[float] = Field(None, gt=0)
    need_tags: Optional[List[str]] = None
    priority: Optional[int] = Field(None, ge=1, le=1000)
    active: Optional[bool] = None
    notes: Optional[str] = None


class PackageSuggestionRequest(BaseModel):
    household_size: int = Field(1, ge=1, le=50)
    need_tags: List[str] = Field(default_factory=list)
    apply_to_appointment: bool = False
    reserve_immediately: bool = False


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _record_history(
    c,
    org_id: int,
    appt: Dict[str, Any],
    event_type: str,
    details: Dict[str, Any],
    actor: str,
) -> None:
    c.execute(
        """
        INSERT INTO distribution_household_history
            (org_id, household_id, household_name, request_id, appointment_id, session_id, event_type, details_json, actor)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id,
            appt.get("household_id"),
            appt["household_name"],
            appt.get("request_id"),
            appt["id"],
            appt["session_id"],
            event_type,
            json.dumps(details),
            actor,
        ),
    )


def _session_capacity_counts(c, org_id: int, session_id: int) -> Dict[str, int]:
    rows = c.execute(
        """
        SELECT entry_type, status, COUNT(*) AS cnt
        FROM distribution_appointments
        WHERE org_id = ? AND session_id = ?
        GROUP BY entry_type, status
        """,
        (org_id, session_id),
    ).fetchall()
    active = 0
    scheduled = 0
    walk_ins = 0
    checked_in = 0
    fulfilled = 0
    cancelled = 0
    no_show = 0
    for r in rows:
        cnt = int(r["cnt"])
        st = r["status"]
        et = r["entry_type"]
        if st in ACTIVE_CAPACITY_STATUSES:
            active += cnt
            if et == "walk_in":
                walk_ins += cnt
            else:
                scheduled += cnt
        if st == "checked_in":
            checked_in += cnt
        elif st in ("fulfilled", "partially_fulfilled"):
            fulfilled += cnt
        elif st == "cancelled":
            cancelled += cnt
        elif st == "no_show":
            no_show += cnt
    return {
        "active_count": active,
        "scheduled_count": scheduled,
        "walk_in_count": walk_ins,
        "checked_in_count": checked_in,
        "fulfilled_count": fulfilled,
        "cancelled_count": cancelled,
        "no_show_count": no_show,
    }


def _release_appointment_reservations(c, org_id: int, appointment_id: int, actor: str, reason: str) -> float:
    """Release all reserved stock on an appointment back to available inventory."""
    lines = c.execute(
        """
        SELECT id, inventory_item_id, reserved_qty, reservation_status
        FROM distribution_package_lines
        WHERE org_id = ? AND appointment_id = ? AND reservation_status = 'reserved' AND reserved_qty > 0
        """,
        (org_id, appointment_id),
    ).fetchall()
    total_released = 0.0
    for ln in lines:
        qty = float(ln["reserved_qty"])
        item_id = int(ln["inventory_item_id"])
        item = c.execute(
            "SELECT quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND id = ?",
            (org_id, item_id),
        ).fetchone()
        if item:
            new_reserved = max(0, int(item["reserved_quantity"]) - int(round(qty)))
            c.execute(
                "UPDATE food_inventory_items SET reserved_quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE org_id = ? AND id = ?",
                (new_reserved, org_id, item_id),
            )
            c.execute(
                """
                INSERT INTO food_inventory_ledger
                    (org_id, item_id, tx_type, delta_on_hand, delta_reserved, reason_code, note, actor, created_at)
                VALUES (?, ?, 'RELEASE', 0, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    org_id,
                    item_id,
                    -int(round(qty)),
                    reason or "distribution_release",
                    f"Released {qty} for appointment #{appointment_id}",
                    actor,
                ),
            )
        c.execute(
            """
            UPDATE distribution_package_lines
            SET reserved_qty = 0, reservation_status = 'released'
            WHERE org_id = ? AND id = ?
            """,
            (org_id, int(ln["id"])),
        )
        total_released += qty
    return total_released


def _fetch_appointment_detail(c, org_id: int, appointment_id: int) -> Dict[str, Any]:
    row = c.execute(
        "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
        (org_id, appointment_id),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Appointment not found")
    appt = dict(row)
    appt["follow_up_needed"] = bool(appt["follow_up_needed"])
    lines = [
        dict(r)
        for r in c.execute(
            "SELECT * FROM distribution_package_lines WHERE org_id = ? AND appointment_id = ? ORDER BY id ASC",
            (org_id, appointment_id),
        ).fetchall()
    ]
    for ln in lines:
        ln["unavailable"] = bool(ln["unavailable"])
    appt["package_lines"] = lines
    comp = c.execute(
        "SELECT * FROM distribution_completions WHERE org_id = ? AND appointment_id = ?",
        (org_id, appointment_id),
    ).fetchone()
    if comp:
        comp_d = dict(comp)
        comp_d["follow_up_needed"] = bool(comp_d["follow_up_needed"])
        comp_d["summary"] = json.loads(comp_d.pop("summary_json") or "{}")
        appt["completion"] = comp_d
    else:
        appt["completion"] = None
    return appt


# ---------------------------------------------------------------------------
# Helpers: Operating config & schedulable stock availability (PR 1.21 / B6)
# ---------------------------------------------------------------------------


def _get_org_config(c, org_id: int) -> Dict[str, Any]:
    row = c.execute(
        "SELECT * FROM distribution_operating_config WHERE org_id = ?",
        (org_id,),
    ).fetchone()
    if not row:
        return {
            "org_id": org_id,
            "distribution_mode": "both",
            "default_capacity": 25,
            "require_walk_in_authorization": False,
            "operating_hours": [],
            "director_confirmed_by": "",
            "director_confirmed_at": "",
            "updated_by": "",
            "updated_at": None,
        }
    d = dict(row)
    d["require_walk_in_authorization"] = bool(d["require_walk_in_authorization"])
    d["operating_hours"] = json.loads(d.pop("operating_hours_json", "[]") or "[]")
    return d


def _schedulable_available_qty(c, org_id: int, item_id: int) -> tuple[float, Optional[Dict[str, Any]]]:
    """Return (schedulable_qty, item_row) accounting for on_hand, reserved, and unreserved active promises."""
    item = c.execute(
        "SELECT id, name, unit, quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND id = ?",
        (org_id, item_id),
    ).fetchone()
    if not item:
        return 0.0, None
    unreserved_row = c.execute(
        """
        SELECT COALESCE(SUM(l.requested_qty), 0) AS promised
        FROM distribution_package_lines l
        JOIN distribution_appointments a ON a.id = l.appointment_id
        WHERE l.org_id = ? AND l.inventory_item_id = ?
          AND l.reservation_status != 'reserved'
          AND a.status IN ('scheduled', 'checked_in')
        """,
        (org_id, item_id),
    ).fetchone()
    unreserved_promised = float(unreserved_row["promised"] or 0.0)
    avail = float(item["quantity_on_hand"]) - float(item["reserved_quantity"]) - unreserved_promised
    return max(0.0, avail), dict(item)


# ---------------------------------------------------------------------------
# Routes: Operating hours & capacity config (PR 1.21 / B6)
# ---------------------------------------------------------------------------


@router.get("/config")
def get_distribution_config(request: Request):
    """Return configurable operating hours, capacity defaults, and distribution mode."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        return _get_org_config(c, org_id)


@router.put("/config")
def update_distribution_config(payload: DistributionConfigUpdate, request: Request):
    """Configure org operating hours, default capacity, walk-in authorization, and director confirmation."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    hours_json = json.dumps([w.model_dump() for w in payload.operating_hours])
    confirmed_by = payload.director_confirmed_by.strip()
    with m.connect() as c:
        existing = c.execute(
            "SELECT director_confirmed_at FROM distribution_operating_config WHERE org_id = ?",
            (org_id,),
        ).fetchone()
        confirmed_at = (
            existing["director_confirmed_at"]
            if existing and not confirmed_by
            else (m.stamp() if confirmed_by else "")
        )
        c.execute(
            """
            INSERT INTO distribution_operating_config
                (org_id, distribution_mode, default_capacity, require_walk_in_authorization,
                 operating_hours_json, director_confirmed_by, director_confirmed_at, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(org_id) DO UPDATE SET
                distribution_mode = excluded.distribution_mode,
                default_capacity = excluded.default_capacity,
                require_walk_in_authorization = excluded.require_walk_in_authorization,
                operating_hours_json = excluded.operating_hours_json,
                director_confirmed_by = excluded.director_confirmed_by,
                director_confirmed_at = excluded.director_confirmed_at,
                updated_by = excluded.updated_by,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                org_id,
                payload.distribution_mode,
                payload.default_capacity,
                1 if payload.require_walk_in_authorization else 0,
                hours_json,
                confirmed_by,
                confirmed_at,
                actor,
            ),
        )
        c.commit()
        return _get_org_config(c, org_id)


# ---------------------------------------------------------------------------
# Routes: Distribution sessions
# ---------------------------------------------------------------------------


@router.post("/sessions", status_code=201)
def create_session(payload: SessionCreate, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    start_t = payload.start_time.strip()
    end_t = payload.end_time.strip()
    if len(start_t) == 5 and len(end_t) == 5 and start_t >= end_t:
        raise HTTPException(status_code=400, detail="end_time must be after start_time")
    m = _m()
    with m.connect() as c:
        cfg = _get_org_config(c, org_id)
        capacity = payload.capacity if payload.capacity is not None else int(cfg["default_capacity"])
        if payload.allow_walk_ins is not None:
            allow_walk_ins = payload.allow_walk_ins
        else:
            allow_walk_ins = cfg["distribution_mode"] != "appointments_only"
        cur = c.execute(
            """
            INSERT INTO distribution_sessions
                (org_id, title, session_date, start_time, end_time, location, capacity, allow_walk_ins, operating_hours_note, status, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (
                org_id,
                payload.title.strip(),
                payload.session_date.strip(),
                start_t,
                end_t,
                payload.location.strip(),
                capacity,
                1 if allow_walk_ins else 0,
                payload.operating_hours_note.strip(),
                actor,
            ),
        )
        sid = cur.lastrowid
        c.commit()
        row = dict(c.execute("SELECT * FROM distribution_sessions WHERE id = ?", (sid,)).fetchone())
        row["allow_walk_ins"] = bool(row["allow_walk_ins"])
        counts = _session_capacity_counts(c, org_id, sid)
        row.update(counts)
        row["remaining_capacity"] = max(0, int(row["capacity"]) - counts["active_count"])
        return row


@router.patch("/sessions/{session_id}")
def update_session(session_id: int, payload: SessionUpdate, request: Request):
    """Update configurable session time window, capacity, or walk-in settings with server-side capacity guard."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_sessions WHERE org_id = ? AND id = ?",
            (org_id, session_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Distribution session not found")
        counts = _session_capacity_counts(c, org_id, session_id)
        new_cap = payload.capacity if payload.capacity is not None else int(row["capacity"])
        if new_cap < counts["active_count"]:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot reduce capacity to {new_cap} below current active bookings ({counts['active_count']})",
            )
        new_start = payload.start_time.strip() if payload.start_time is not None else row["start_time"]
        new_end = payload.end_time.strip() if payload.end_time is not None else row["end_time"]
        if len(new_start) == 5 and len(new_end) == 5 and new_start >= new_end:
            raise HTTPException(status_code=400, detail="end_time must be after start_time")
        c.execute(
            """
            UPDATE distribution_sessions
            SET title = ?, start_time = ?, end_time = ?, location = ?,
                capacity = ?, allow_walk_ins = ?, operating_hours_note = ?
            WHERE org_id = ? AND id = ?
            """,
            (
                payload.title.strip() if payload.title is not None else row["title"],
                new_start,
                new_end,
                payload.location.strip() if payload.location is not None else row["location"],
                new_cap,
                (1 if payload.allow_walk_ins else 0) if payload.allow_walk_ins is not None else row["allow_walk_ins"],
                payload.operating_hours_note.strip() if payload.operating_hours_note is not None else row["operating_hours_note"],
                org_id,
                session_id,
            ),
        )
        c.commit()
        updated = dict(
            c.execute("SELECT * FROM distribution_sessions WHERE org_id = ? AND id = ?", (org_id, session_id)).fetchone()
        )
        updated["allow_walk_ins"] = bool(updated["allow_walk_ins"])
        updated.update(counts)
        updated["remaining_capacity"] = max(0, int(updated["capacity"]) - counts["active_count"])
        return updated


@router.get("/sessions")
def list_sessions(request: Request, session_date: Optional[str] = None, status: Optional[str] = None):
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        sql = "SELECT * FROM distribution_sessions WHERE org_id = ?"
        params: List[Any] = [org_id]
        if session_date:
            sql += " AND session_date = ?"
            params.append(session_date)
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY session_date ASC, start_time ASC, id ASC"
        rows = [dict(r) for r in c.execute(sql, params).fetchall()]
        for r in rows:
            r["allow_walk_ins"] = bool(r["allow_walk_ins"])
            counts = _session_capacity_counts(c, org_id, int(r["id"]))
            r.update(counts)
            r["remaining_capacity"] = max(0, int(r["capacity"]) - counts["active_count"])
        return {"sessions": rows}


@router.patch("/sessions/{session_id}/status")
def update_session_status(session_id: int, payload: SessionStatusUpdate, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_sessions WHERE org_id = ? AND id = ?",
            (org_id, session_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Distribution session not found")
        c.execute(
            "UPDATE distribution_sessions SET status = ? WHERE org_id = ? AND id = ?",
            (payload.status, org_id, session_id),
        )
        c.commit()
        updated = dict(
            c.execute("SELECT * FROM distribution_sessions WHERE org_id = ? AND id = ?", (org_id, session_id)).fetchone()
        )
        updated["allow_walk_ins"] = bool(updated["allow_walk_ins"])
        return updated


@router.get("/sessions/{session_id}/day-view")
def get_session_day_view(session_id: int, request: Request):
    """Unified operational view for a distribution day: capacity, expected households, and required resources."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        sess = c.execute(
            "SELECT * FROM distribution_sessions WHERE org_id = ? AND id = ?",
            (org_id, session_id),
        ).fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Distribution session not found")
        sess_d = dict(sess)
        sess_d["allow_walk_ins"] = bool(sess_d["allow_walk_ins"])
        counts = _session_capacity_counts(c, org_id, session_id)
        sess_d.update(counts)
        sess_d["remaining_capacity"] = max(0, int(sess_d["capacity"]) - counts["active_count"])

        appts = c.execute(
            "SELECT id FROM distribution_appointments WHERE org_id = ? AND session_id = ? ORDER BY id ASC",
            (org_id, session_id),
        ).fetchall()
        expected_households = [_fetch_appointment_detail(c, org_id, int(a["id"])) for a in appts]

        req_rows = c.execute(
            """
            SELECT l.inventory_item_id, l.item_name, l.unit,
                   SUM(l.requested_qty) AS total_requested,
                   SUM(l.reserved_qty) AS total_reserved,
                   SUM(l.distributed_qty) AS total_distributed
            FROM distribution_package_lines l
            JOIN distribution_appointments a ON a.id = l.appointment_id
            WHERE l.org_id = ? AND a.session_id = ? AND a.status IN ('scheduled', 'checked_in', 'fulfilled', 'partially_fulfilled')
            GROUP BY l.inventory_item_id, l.item_name, l.unit
            ORDER BY l.item_name ASC
            """,
            (org_id, session_id),
        ).fetchall()
        required_resources = [dict(r) for r in req_rows]

        staff_rows = c.execute(
            """
            SELECT * FROM distribution_session_staff
            WHERE org_id = ? AND session_id = ?
            ORDER BY CASE role WHEN 'lead' THEN 0 ELSE 1 END, id ASC
            """,
            (org_id, session_id),
        ).fetchall()
        staff_roster = [dict(r) for r in staff_rows]

        return {
            "session": sess_d,
            "operating_config": _get_org_config(c, org_id),
            "staff_roster": staff_roster,
            "expected_households": expected_households,
            "required_resources": required_resources,
        }


# ---------------------------------------------------------------------------
# Routes: Staff roster per distribution session (PR 1.21 / B6)
# ---------------------------------------------------------------------------


@router.post("/sessions/{session_id}/roster", status_code=201)
def add_session_staff(session_id: int, payload: RosterEntryCreate, request: Request):
    """Assign a staff member or volunteer to a distribution session roster."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        sess = c.execute(
            "SELECT id, start_time, end_time FROM distribution_sessions WHERE org_id = ? AND id = ?",
            (org_id, session_id),
        ).fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Distribution session not found")
        cur = c.execute(
            """
            INSERT INTO distribution_session_staff
                (org_id, session_id, staff_name, staff_email, role, shift_start, shift_end, status, notes, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'assigned', ?, ?)
            """,
            (
                org_id,
                session_id,
                payload.staff_name.strip(),
                payload.staff_email.strip(),
                payload.role,
                payload.shift_start.strip() or sess["start_time"],
                payload.shift_end.strip() or sess["end_time"],
                payload.notes.strip(),
                actor,
            ),
        )
        rid = cur.lastrowid
        c.commit()
        return dict(c.execute("SELECT * FROM distribution_session_staff WHERE id = ?", (rid,)).fetchone())


@router.get("/sessions/{session_id}/roster")
def list_session_staff(session_id: int, request: Request):
    """List the staff roster for a distribution session."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        sess = c.execute(
            "SELECT id FROM distribution_sessions WHERE org_id = ? AND id = ?",
            (org_id, session_id),
        ).fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Distribution session not found")
        rows = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM distribution_session_staff WHERE org_id = ? AND session_id = ? ORDER BY id ASC",
                (org_id, session_id),
            ).fetchall()
        ]
        return {"session_id": session_id, "staff_roster": rows}


@router.patch("/sessions/{session_id}/roster/{roster_id}")
def update_session_staff(session_id: int, roster_id: int, payload: RosterEntryUpdate, request: Request):
    """Update a staff roster assignment (role, shift window, status, notes)."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_session_staff WHERE org_id = ? AND session_id = ? AND id = ?",
            (org_id, session_id, roster_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Staff roster entry not found")
        c.execute(
            """
            UPDATE distribution_session_staff
            SET role = ?, shift_start = ?, shift_end = ?, status = ?, notes = ?
            WHERE org_id = ? AND session_id = ? AND id = ?
            """,
            (
                payload.role if payload.role is not None else row["role"],
                payload.shift_start.strip() if payload.shift_start is not None else row["shift_start"],
                payload.shift_end.strip() if payload.shift_end is not None else row["shift_end"],
                payload.status if payload.status is not None else row["status"],
                payload.notes.strip() if payload.notes is not None else row["notes"],
                org_id,
                session_id,
                roster_id,
            ),
        )
        c.commit()
        return dict(
            c.execute("SELECT * FROM distribution_session_staff WHERE id = ?", (roster_id,)).fetchone()
        )


@router.delete("/sessions/{session_id}/roster/{roster_id}")
def remove_session_staff(session_id: int, roster_id: int, request: Request):
    """Remove a staff member from a distribution session roster."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT id FROM distribution_session_staff WHERE org_id = ? AND session_id = ? AND id = ?",
            (org_id, session_id, roster_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Staff roster entry not found")
        c.execute(
            "DELETE FROM distribution_session_staff WHERE org_id = ? AND session_id = ? AND id = ?",
            (org_id, session_id, roster_id),
        )
        c.commit()
        return {"deleted": True, "roster_id": roster_id}


# ---------------------------------------------------------------------------
# Routes: Package templates
# ---------------------------------------------------------------------------


@router.post("/templates", status_code=201)
def create_package_template(payload: PackageTemplateCreate, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    if payload.max_household_size < payload.min_household_size:
        raise HTTPException(status_code=400, detail="max_household_size must be >= min_household_size")
    m = _m()
    with m.connect() as c:
        items_data = [{"inventory_item_id": it.inventory_item_id, "quantity": it.quantity} for it in payload.items]
        cur = c.execute(
            """
            INSERT INTO distribution_package_templates
                (org_id, name, min_household_size, max_household_size, dietary_tags, items_json, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                payload.name.strip(),
                payload.min_household_size,
                payload.max_household_size,
                payload.dietary_tags.strip(),
                json.dumps(items_data),
                actor,
            ),
        )
        tid = cur.lastrowid
        c.commit()
        row = dict(c.execute("SELECT * FROM distribution_package_templates WHERE id = ?", (tid,)).fetchone())
        row["items"] = json.loads(row.pop("items_json") or "[]")
        return row


@router.get("/templates")
def list_package_templates(request: Request, household_size: Optional[int] = None):
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        sql = "SELECT * FROM distribution_package_templates WHERE org_id = ?"
        params: List[Any] = [org_id]
        if household_size is not None:
            sql += " AND min_household_size <= ? AND max_household_size >= ?"
            params.extend([household_size, household_size])
        sql += " ORDER BY min_household_size ASC, id ASC"
        rows = [dict(r) for r in c.execute(sql, params).fetchall()]
        for r in rows:
            r["items"] = json.loads(r.pop("items_json") or "[]")
        return {"templates": rows}


# ---------------------------------------------------------------------------
# Routes: Appointments, walk-ins, check-in, reschedule, cancel, no-show
# ---------------------------------------------------------------------------


@router.post("/sessions/{session_id}/appointments", status_code=201)
def schedule_appointment_or_walkin(session_id: int, payload: AppointmentCreate, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        sess = c.execute(
            "SELECT * FROM distribution_sessions WHERE org_id = ? AND id = ?",
            (org_id, session_id),
        ).fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Distribution session not found")
        if sess["status"] != "open":
            raise HTTPException(status_code=409, detail=f"Session is {sess['status']} and cannot accept bookings")

        cfg = _get_org_config(c, org_id)
        if cfg["distribution_mode"] == "appointments_only" and payload.entry_type == "walk_in":
            raise HTTPException(status_code=400, detail="Organization policy is appointments-only; walk-ins are disabled")
        if cfg["distribution_mode"] == "walk_ins_only" and payload.entry_type == "appointment":
            raise HTTPException(status_code=400, detail="Organization policy is walk-ins-only; advance appointments are disabled")
        if payload.entry_type == "walk_in" and not bool(sess["allow_walk_ins"]):
            raise HTTPException(status_code=400, detail="Walk-ins are not enabled for this distribution session")

        auth_by = payload.authorized_by.strip()
        auth_reason = payload.authorization_reason.strip()
        if payload.entry_type == "walk_in" and cfg["require_walk_in_authorization"] and not auth_by:
            raise HTTPException(status_code=403, detail="Walk-in entry requires staff authorization (authorized_by)")

        counts = _session_capacity_counts(c, org_id, session_id)
        if counts["active_count"] >= int(sess["capacity"]):
            raise HTTPException(status_code=409, detail="Distribution session is at full capacity")

        # Validate template resource availability BEFORE creating appointment so scheduling never promises unavailable stock
        template_items: List[tuple[Dict[str, Any], float]] = []
        if payload.template_id is not None:
            tmpl = c.execute(
                "SELECT * FROM distribution_package_templates WHERE org_id = ? AND id = ?",
                (org_id, payload.template_id),
            ).fetchone()
            if not tmpl:
                raise HTTPException(status_code=404, detail="Package template not found")
            for spec in json.loads(tmpl["items_json"] or "[]"):
                avail, item = _schedulable_available_qty(c, org_id, int(spec["inventory_item_id"]))
                if not item:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Template inventory item {spec['inventory_item_id']} is no longer available",
                    )
                req_qty = float(spec["quantity"])
                if req_qty > avail + 1e-9:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Insufficient available stock for '{item['name']}' (requested {req_qty}, schedulable {avail}) — cannot promise unavailable resources",
                    )
                template_items.append((item, req_qty))

        initial_status = "checked_in" if payload.entry_type == "walk_in" else "scheduled"
        checked_in_by = actor if payload.entry_type == "walk_in" else ""

        cur = c.execute(
            """
            INSERT INTO distribution_appointments
                (org_id, session_id, household_id, household_name, household_size, request_id,
                 entry_type, status, notes, checked_in_at, checked_in_by, authorized_by, authorization_reason, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CASE WHEN ? = 'walk_in' THEN CURRENT_TIMESTAMP ELSE NULL END, ?, ?, ?, ?)
            """,
            (
                org_id,
                session_id,
                payload.household_id,
                payload.household_name.strip(),
                payload.household_size,
                payload.request_id,
                payload.entry_type,
                initial_status,
                payload.notes.strip(),
                payload.entry_type,
                checked_in_by,
                auth_by,
                auth_reason,
                actor,
            ),
        )
        appt_id = cur.lastrowid

        for item, req_qty in template_items:
            c.execute(
                """
                INSERT INTO distribution_package_lines
                    (org_id, appointment_id, inventory_item_id, item_name, unit, requested_qty)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (org_id, appt_id, int(item["id"]), item["name"], item["unit"], req_qty),
            )

        appt_row = dict(
            c.execute("SELECT * FROM distribution_appointments WHERE id = ?", (appt_id,)).fetchone()
        )
        _record_history(
            c,
            org_id,
            appt_row,
            "walk_in_registered" if payload.entry_type == "walk_in" else "appointment_scheduled",
            {
                "session_id": session_id,
                "entry_type": payload.entry_type,
                "authorized_by": auth_by,
                "authorization_reason": auth_reason,
            },
            actor,
        )
        c.commit()
        return _fetch_appointment_detail(c, org_id, appt_id)


@router.get("/appointments/{appointment_id}")
def get_appointment(appointment_id: int, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        return _fetch_appointment_detail(c, org_id, appointment_id)


@router.post("/appointments/{appointment_id}/check-in")
def check_in_appointment(appointment_id: int, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")
        if row["status"] not in ("scheduled", "checked_in"):
            raise HTTPException(status_code=409, detail=f"Cannot check in appointment in status '{row['status']}'")
        c.execute(
            """
            UPDATE distribution_appointments
            SET status = 'checked_in', checked_in_at = COALESCE(checked_in_at, CURRENT_TIMESTAMP),
                checked_in_by = ?, updated_at = CURRENT_TIMESTAMP
            WHERE org_id = ? AND id = ?
            """,
            (actor, org_id, appointment_id),
        )
        _record_history(c, org_id, dict(row), "checked_in", {"checked_in_by": actor}, actor)
        c.commit()
        return _fetch_appointment_detail(c, org_id, appointment_id)


@router.post("/appointments/{appointment_id}/reschedule")
def reschedule_appointment(appointment_id: int, payload: RescheduleRequest, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")
        if row["status"] not in ("scheduled", "checked_in"):
            raise HTTPException(status_code=409, detail=f"Cannot reschedule appointment in status '{row['status']}'")

        target = c.execute(
            "SELECT * FROM distribution_sessions WHERE org_id = ? AND id = ?",
            (org_id, payload.target_session_id),
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Target distribution session not found")
        if target["status"] != "open":
            raise HTTPException(status_code=409, detail="Target distribution session is not open")

        counts = _session_capacity_counts(c, org_id, payload.target_session_id)
        if counts["active_count"] >= int(target["capacity"]):
            raise HTTPException(status_code=409, detail="Target distribution session is at full capacity")

        old_session_id = int(row["session_id"])
        c.execute(
            """
            UPDATE distribution_appointments
            SET session_id = ?, status = 'scheduled', updated_at = CURRENT_TIMESTAMP
            WHERE org_id = ? AND id = ?
            """,
            (payload.target_session_id, org_id, appointment_id),
        )
        updated_row = dict(row)
        updated_row["session_id"] = payload.target_session_id
        _record_history(
            c,
            org_id,
            updated_row,
            "rescheduled",
            {"from_session_id": old_session_id, "to_session_id": payload.target_session_id, "reason": payload.reason},
            actor,
        )
        c.commit()
        return _fetch_appointment_detail(c, org_id, appointment_id)


@router.post("/appointments/{appointment_id}/cancel")
def cancel_appointment(appointment_id: int, payload: NoShowOrCancelRequest, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")
        if row["status"] in ("fulfilled", "partially_fulfilled"):
            raise HTTPException(status_code=409, detail="Cannot cancel a completed fulfillment")
        released = _release_appointment_reservations(c, org_id, appointment_id, actor, "appointment_cancelled")
        c.execute(
            """
            UPDATE distribution_appointments
            SET status = 'cancelled', follow_up_needed = ?, follow_up_notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE org_id = ? AND id = ?
            """,
            (1 if payload.follow_up_needed else 0, payload.follow_up_notes.strip(), org_id, appointment_id),
        )
        _record_history(
            c,
            org_id,
            dict(row),
            "cancelled",
            {"reason": payload.reason, "released_qty": released},
            actor,
        )
        c.commit()
        detail = _fetch_appointment_detail(c, org_id, appointment_id)
        detail["released_qty"] = released
        return detail


@router.post("/appointments/{appointment_id}/no-show")
def mark_no_show(appointment_id: int, payload: NoShowOrCancelRequest, request: Request):
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")
        if row["status"] in ("fulfilled", "partially_fulfilled", "cancelled"):
            raise HTTPException(status_code=409, detail=f"Cannot mark no-show from status '{row['status']}'")
        released = _release_appointment_reservations(c, org_id, appointment_id, actor, "appointment_no_show")
        c.execute(
            """
            UPDATE distribution_appointments
            SET status = 'no_show', follow_up_needed = ?, follow_up_notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE org_id = ? AND id = ?
            """,
            (1 if payload.follow_up_needed else 0, payload.follow_up_notes.strip(), org_id, appointment_id),
        )
        _record_history(
            c,
            org_id,
            dict(row),
            "no_show",
            {"reason": payload.reason, "released_qty": released, "follow_up_needed": payload.follow_up_needed},
            actor,
        )
        c.commit()
        detail = _fetch_appointment_detail(c, org_id, appointment_id)
        detail["released_qty"] = released
        return detail


# ---------------------------------------------------------------------------
# Routes: Package editing, atomic reservation, and release
# ---------------------------------------------------------------------------


@router.put("/appointments/{appointment_id}/package")
def set_appointment_package(appointment_id: int, payload: PackageSetRequest, request: Request):
    """Replace or edit food package contents (including substitutions) and optionally reserve stock."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")
        if row["status"] in ("fulfilled", "partially_fulfilled", "cancelled", "no_show"):
            raise HTTPException(status_code=409, detail=f"Cannot edit package in status '{row['status']}'")

        # Release any prior reservations before replacing lines
        _release_appointment_reservations(c, org_id, appointment_id, actor, "package_edited")
        c.execute(
            "DELETE FROM distribution_package_lines WHERE org_id = ? AND appointment_id = ?",
            (org_id, appointment_id),
        )

        for ln in payload.lines:
            item = c.execute(
                "SELECT id, name, unit, quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND id = ?",
                (org_id, ln.inventory_item_id),
            ).fetchone()
            if not item:
                raise HTTPException(status_code=404, detail=f"Inventory item {ln.inventory_item_id} not found")
            reserved_qty = 0.0
            res_status = "unreserved"
            if payload.reserve_immediately:
                available = float(item["quantity_on_hand"]) - float(item["reserved_quantity"])
                if ln.requested_qty > available + 1e-9:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Insufficient available stock for '{item['name']}' (requested {ln.requested_qty}, available {available})",
                    )
                req_int = int(round(ln.requested_qty))
                new_reserved = int(item["reserved_quantity"]) + req_int
                c.execute(
                    "UPDATE food_inventory_items SET reserved_quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE org_id = ? AND id = ?",
                    (new_reserved, org_id, int(item["id"])),
                )
                c.execute(
                    """
                    INSERT INTO food_inventory_ledger
                        (org_id, item_id, tx_type, delta_on_hand, delta_reserved, reason_code, note, actor, created_at)
                    VALUES (?, ?, 'RESERVE', 0, ?, 'distribution_reserve', ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        org_id,
                        int(item["id"]),
                        req_int,
                        f"Reserved {ln.requested_qty} for appointment #{appointment_id}",
                        actor,
                    ),
                )
                reserved_qty = float(ln.requested_qty)
                res_status = "reserved"

            c.execute(
                """
                INSERT INTO distribution_package_lines
                    (org_id, appointment_id, inventory_item_id, item_name, unit, requested_qty, reserved_qty, substituted_for, reservation_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    org_id,
                    appointment_id,
                    int(item["id"]),
                    item["name"],
                    item["unit"],
                    float(ln.requested_qty),
                    reserved_qty,
                    ln.substituted_for.strip(),
                    res_status,
                ),
            )
        c.commit()
        return _fetch_appointment_detail(c, org_id, appointment_id)


@router.post("/appointments/{appointment_id}/reserve")
def reserve_package_stock(appointment_id: int, request: Request):
    """Atomically reserve available stock for all unreserved lines on an appointment."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")
        if row["status"] in ("fulfilled", "partially_fulfilled", "cancelled", "no_show"):
            raise HTTPException(status_code=409, detail=f"Cannot reserve stock in status '{row['status']}'")

        lines = c.execute(
            """
            SELECT * FROM distribution_package_lines
            WHERE org_id = ? AND appointment_id = ? AND reservation_status != 'reserved'
            ORDER BY id ASC
            """,
            (org_id, appointment_id),
        ).fetchall()
        if not lines:
            return _fetch_appointment_detail(c, org_id, appointment_id)

        for ln in lines:
            item = c.execute(
                "SELECT id, name, quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND id = ?",
                (org_id, int(ln["inventory_item_id"])),
            ).fetchone()
            if not item:
                raise HTTPException(status_code=404, detail=f"Inventory item {ln['inventory_item_id']} not found")
            req_qty = float(ln["requested_qty"])
            available = float(item["quantity_on_hand"]) - float(item["reserved_quantity"])
            if req_qty > available + 1e-9:
                raise HTTPException(
                    status_code=409,
                    detail=f"Insufficient available stock for '{item['name']}' (requested {req_qty}, available {available})",
                )
            req_int = int(round(req_qty))
            new_reserved = int(item["reserved_quantity"]) + req_int
            c.execute(
                "UPDATE food_inventory_items SET reserved_quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE org_id = ? AND id = ?",
                (new_reserved, org_id, int(item["id"])),
            )
            c.execute(
                """
                INSERT INTO food_inventory_ledger
                    (org_id, item_id, tx_type, delta_on_hand, delta_reserved, reason_code, note, actor, created_at)
                VALUES (?, ?, 'RESERVE', 0, ?, 'distribution_reserve', ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    org_id,
                    int(item["id"]),
                    req_int,
                    f"Reserved {req_qty} for appointment #{appointment_id}",
                    actor,
                ),
            )
            c.execute(
                """
                UPDATE distribution_package_lines
                SET reserved_qty = ?, reservation_status = 'reserved'
                WHERE org_id = ? AND id = ?
                """,
                (req_qty, org_id, int(ln["id"])),
            )
        c.commit()
        return _fetch_appointment_detail(c, org_id, appointment_id)


@router.post("/appointments/{appointment_id}/release")
def release_package_stock(appointment_id: int, request: Request):
    """Release reserved stock for an appointment without cancelling it."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")
        released = _release_appointment_reservations(c, org_id, appointment_id, actor, "manual_release")
        c.commit()
        detail = _fetch_appointment_detail(c, org_id, appointment_id)
        detail["released_qty"] = released
        return detail


# ---------------------------------------------------------------------------
# Routes: Fulfillment (idempotent, single-transaction stock decrement)
# ---------------------------------------------------------------------------


@router.post("/appointments/{appointment_id}/fulfill")
def fulfill_appointment(appointment_id: int, payload: FulfillmentRequest, request: Request):
    """Record actual distributed quantities, handle partial/substitutions/unavailable, and decrement stock once."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    idem_key = (payload.idempotency_key or "").strip()
    m = _m()
    with m.connect() as c:
        # 1. Idempotency check by key
        if idem_key:
            existing_idem = c.execute(
                "SELECT appointment_id FROM distribution_completions WHERE org_id = ? AND idempotency_key = ?",
                (org_id, idem_key),
            ).fetchone()
            if existing_idem:
                detail = _fetch_appointment_detail(c, org_id, int(existing_idem["appointment_id"]))
                detail["idempotent_replay"] = True
                return detail

        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")

        # 2. Prevent duplicate fulfillment / double decrement
        existing_comp = c.execute(
            "SELECT id FROM distribution_completions WHERE org_id = ? AND appointment_id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if existing_comp:
            raise HTTPException(status_code=409, detail="Appointment has already been fulfilled")

        if row["status"] in ("cancelled", "no_show"):
            raise HTTPException(status_code=409, detail=f"Cannot fulfill appointment in status '{row['status']}'")

        existing_lines = {
            int(r["id"]): dict(r)
            for r in c.execute(
                "SELECT * FROM distribution_package_lines WHERE org_id = ? AND appointment_id = ?",
                (org_id, appointment_id),
            ).fetchall()
        }
        if not existing_lines:
            raise HTTPException(status_code=400, detail="Appointment has no package lines to fulfill")

        total_requested = 0.0
        total_distributed = 0.0
        substitutions_count = 0
        unavailable_count = 0
        line_summaries: List[Dict[str, Any]] = []

        for inp in payload.lines:
            if inp.line_id not in existing_lines:
                raise HTTPException(status_code=404, detail=f"Package line {inp.line_id} not found on appointment")
            ln = existing_lines[inp.line_id]
            item_id = int(ln["inventory_item_id"])
            item = c.execute(
                "SELECT id, name, quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND id = ?",
                (org_id, item_id),
            ).fetchone()
            if not item:
                raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")

            dist_qty = 0.0 if inp.unavailable else float(inp.distributed_qty)
            prev_reserved = float(ln["reserved_qty"]) if ln["reservation_status"] == "reserved" else 0.0
            on_hand = float(item["quantity_on_hand"])
            current_reserved = float(item["reserved_quantity"])

            # Check available stock (current available + this line's own reservation)
            available_for_line = (on_hand - current_reserved) + prev_reserved
            if dist_qty > available_for_line + 1e-9:
                raise HTTPException(
                    status_code=409,
                    detail=f"Insufficient stock to distribute {dist_qty} of '{item['name']}' (available {available_for_line})",
                )

            dist_int = int(round(dist_qty))
            prev_res_int = int(round(prev_reserved))
            before_on_hand = int(item["quantity_on_hand"])
            before_reserved = int(item["reserved_quantity"])
            new_on_hand = max(0, before_on_hand - dist_int)
            new_reserved = max(0, before_reserved - prev_res_int)
            c.execute(
                "UPDATE food_inventory_items SET quantity_on_hand = ?, reserved_quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE org_id = ? AND id = ?",
                (new_on_hand, new_reserved, org_id, item_id),
            )
            if dist_int > 0 or prev_res_int > 0:
                c.execute(
                    """
                    INSERT INTO food_inventory_ledger
                        (org_id, item_id, tx_type, delta_on_hand, delta_reserved, reason_code, note, actor, created_at)
                    VALUES (?, ?, 'DISTRIBUTE', ?, ?, 'distribution_fulfillment', ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        org_id,
                        item_id,
                        -dist_int,
                        -prev_res_int,
                        f"Distributed {dist_qty} for appointment #{appointment_id}",
                        actor,
                    ),
                )

            sub_for = inp.substituted_for if inp.substituted_for is not None else ln["substituted_for"]
            c.execute(
                """
                UPDATE distribution_package_lines
                SET distributed_qty = ?, reserved_qty = 0, reservation_status = 'fulfilled',
                    substituted_for = ?, unavailable = ?, unavailable_reason = ?
                WHERE org_id = ? AND id = ?
                """,
                (
                    dist_qty,
                    (sub_for or "").strip(),
                    1 if inp.unavailable else 0,
                    inp.unavailable_reason.strip(),
                    org_id,
                    inp.line_id,
                ),
            )

            req_qty = float(ln["requested_qty"])
            unmet_qty = max(0.0, round(req_qty - dist_qty, 4))
            total_requested += req_qty
            total_distributed += dist_qty
            if (sub_for or "").strip():
                substitutions_count += 1
            if inp.unavailable:
                unavailable_count += 1

            line_summaries.append(
                {
                    "line_id": inp.line_id,
                    "inventory_item_id": item_id,
                    "item_name": ln["item_name"],
                    "requested_qty": req_qty,
                    "reserved_qty": prev_reserved,
                    "distributed_qty": dist_qty,
                    "unmet_qty": unmet_qty,
                    "before_on_hand": before_on_hand,
                    "after_on_hand": new_on_hand,
                    "before_reserved": before_reserved,
                    "after_reserved": new_reserved,
                    "substituted_for": (sub_for or "").strip(),
                    "unavailable": inp.unavailable,
                    "unavailable_reason": inp.unavailable_reason.strip(),
                }
            )

        # Release any reservations on omitted lines so reserved stock never leaks
        submitted_line_ids = {inp.line_id for inp in payload.lines}
        for omitted_id, omitted_ln in existing_lines.items():
            if omitted_id in submitted_line_ids:
                continue
            omitted_req = float(omitted_ln["requested_qty"])
            omitted_res = float(omitted_ln["reserved_qty"]) if omitted_ln["reservation_status"] == "reserved" else 0.0
            total_requested += omitted_req
            unavailable_count += 1
            omitted_item_id = int(omitted_ln["inventory_item_id"])
            omitted_item = c.execute(
                "SELECT id, quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND id = ?",
                (org_id, omitted_item_id),
            ).fetchone()
            before_oh = int(omitted_item["quantity_on_hand"]) if omitted_item else 0
            before_res = int(omitted_item["reserved_quantity"]) if omitted_item else 0
            after_res = max(0, before_res - int(round(omitted_res)))
            if omitted_item and omitted_res > 0:
                c.execute(
                    "UPDATE food_inventory_items SET reserved_quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE org_id = ? AND id = ?",
                    (after_res, org_id, omitted_item_id),
                )
                c.execute(
                    """
                    INSERT INTO food_inventory_ledger
                        (org_id, item_id, tx_type, delta_on_hand, delta_reserved, reason_code, note, actor, created_at)
                    VALUES (?, ?, 'RELEASE', 0, ?, 'distribution_omitted_release', ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        org_id,
                        omitted_item_id,
                        -int(round(omitted_res)),
                        f"Released omitted line for appointment #{appointment_id}",
                        actor,
                    ),
                )
            c.execute(
                """
                UPDATE distribution_package_lines
                SET distributed_qty = 0, reserved_qty = 0, reservation_status = 'fulfilled',
                    unavailable = 1, unavailable_reason = 'omitted_at_checkout'
                WHERE org_id = ? AND id = ?
                """,
                (org_id, omitted_id),
            )
            line_summaries.append(
                {
                    "line_id": omitted_id,
                    "inventory_item_id": omitted_item_id,
                    "item_name": omitted_ln["item_name"],
                    "requested_qty": omitted_req,
                    "reserved_qty": omitted_res,
                    "distributed_qty": 0.0,
                    "unmet_qty": omitted_req,
                    "before_on_hand": before_oh,
                    "after_on_hand": before_oh,
                    "before_reserved": before_res,
                    "after_reserved": after_res,
                    "substituted_for": (omitted_ln["substituted_for"] or "").strip(),
                    "unavailable": True,
                    "unavailable_reason": "omitted_at_checkout",
                }
            )

        is_partial = (total_distributed + 1e-9 < total_requested) or (unavailable_count > 0)
        fulfillment_status = "partially_fulfilled" if is_partial else "fulfilled"
        completion_number = f"DIST-{uuid.uuid4().hex[:10].upper()}"
        summary_payload = {
            "lines": line_summaries,
            "household_name": row["household_name"],
            "household_size": row["household_size"],
            "entry_type": row["entry_type"],
        }

        c.execute(
            """
            INSERT INTO distribution_completions
                (org_id, appointment_id, session_id, completion_number, idempotency_key,
                 fulfillment_status, total_requested_qty, total_distributed_qty,
                 substitutions_count, unavailable_count, follow_up_needed, follow_up_notes,
                 summary_json, completed_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                appointment_id,
                int(row["session_id"]),
                completion_number,
                idem_key or None,
                fulfillment_status,
                total_requested,
                total_distributed,
                substitutions_count,
                unavailable_count,
                1 if payload.follow_up_needed else 0,
                payload.follow_up_notes.strip(),
                json.dumps(summary_payload),
                actor,
            ),
        )
        c.execute(
            """
            UPDATE distribution_appointments
            SET status = ?, checked_in_at = COALESCE(checked_in_at, CURRENT_TIMESTAMP),
                follow_up_needed = ?, follow_up_notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE org_id = ? AND id = ?
            """,
            (
                fulfillment_status,
                1 if payload.follow_up_needed else 0,
                payload.follow_up_notes.strip(),
                org_id,
                appointment_id,
            ),
        )
        _record_history(
            c,
            org_id,
            dict(row),
            fulfillment_status,
            {
                "completion_number": completion_number,
                "total_requested_qty": total_requested,
                "total_distributed_qty": total_distributed,
                "substitutions_count": substitutions_count,
                "unavailable_count": unavailable_count,
                "follow_up_needed": payload.follow_up_needed,
            },
            actor,
        )
        c.commit()
        detail = _fetch_appointment_detail(c, org_id, appointment_id)
        detail["idempotent_replay"] = False
        return detail


@router.get("/history")
def list_household_distribution_history(
    request: Request,
    household_id: Optional[int] = None,
    request_id: Optional[int] = None,
):
    """Query distribution and fulfillment history for a household or assistance request."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        sql = "SELECT * FROM distribution_household_history WHERE org_id = ?"
        params: List[Any] = [org_id]
        if household_id is not None:
            sql += " AND household_id = ?"
            params.append(household_id)
        if request_id is not None:
            sql += " AND request_id = ?"
            params.append(request_id)
        sql += " ORDER BY id ASC"
        rows = [dict(r) for r in c.execute(sql, params).fetchall()]
        for r in rows:
            r["details"] = json.loads(r.pop("details_json") or "{}")
        return {"history": rows}


# ---------------------------------------------------------------------------
# PR 1.22 (PR B7): Configurable allocation rules, transparent package
# suggestions, stock reconciliation, and /distribution UI
# ---------------------------------------------------------------------------


def _serialize_allocation_rule(row: Dict[str, Any]) -> Dict[str, Any]:
    tags_raw = str(row.get("need_tags") or "")
    tags = [t.strip() for t in tags_raw.split(",") if t.strip()]
    return {
        "id": int(row["id"]),
        "org_id": int(row["org_id"]),
        "name": row["name"],
        "category": row.get("category") or "",
        "inventory_item_id": row.get("inventory_item_id"),
        "base_qty": float(row["base_qty"]),
        "per_person_qty": float(row["per_person_qty"]),
        "max_qty": float(row["max_qty"]) if row.get("max_qty") is not None else None,
        "need_tags": tags,
        "priority": int(row["priority"]),
        "active": bool(row["active"]),
        "notes": row.get("notes") or "",
        "created_by": row.get("created_by") or "",
        "updated_at": row.get("updated_at") or "",
    }


@router.get("/allocation-rules")
def list_allocation_rules(request: Request, active_only: bool = True):
    """List transparent, configurable household-size and need-based allocation rules."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        sql = "SELECT * FROM distribution_allocation_rules WHERE org_id = ?"
        params: List[Any] = [org_id]
        if active_only:
            sql += " AND active = 1"
        sql += " ORDER BY priority ASC, id ASC"
        rows = [dict(r) for r in c.execute(sql, params).fetchall()]
        return {"rules": [_serialize_allocation_rule(r) for r in rows]}


@router.post("/allocation-rules", status_code=201)
def create_allocation_rule(payload: AllocationRuleCreate, request: Request):
    """Create a configurable allocation rule for household-size/need-based package suggestions."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    tags_str = ",".join(sorted({t.strip().lower() for t in payload.need_tags if t.strip()}))
    m = _m()
    with m.connect() as c:
        if payload.inventory_item_id is not None:
            item = c.execute(
                "SELECT id FROM food_inventory_items WHERE org_id = ? AND id = ?",
                (org_id, payload.inventory_item_id),
            ).fetchone()
            if not item:
                raise HTTPException(status_code=404, detail="Inventory item not found")
        cur = c.execute(
            """
            INSERT INTO distribution_allocation_rules
                (org_id, name, category, inventory_item_id, base_qty, per_person_qty,
                 max_qty, need_tags, priority, active, notes, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                payload.name.strip(),
                payload.category.strip(),
                payload.inventory_item_id,
                float(payload.base_qty),
                float(payload.per_person_qty),
                float(payload.max_qty) if payload.max_qty is not None else None,
                tags_str,
                int(payload.priority),
                1 if payload.active else 0,
                payload.notes.strip(),
                actor,
            ),
        )
        c.commit()
        row = dict(
            c.execute(
                "SELECT * FROM distribution_allocation_rules WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
        )
        return _serialize_allocation_rule(row)


@router.put("/allocation-rules/{rule_id}")
def update_allocation_rule(rule_id: int, payload: AllocationRuleUpdate, request: Request):
    """Update a configurable allocation rule."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM distribution_allocation_rules WHERE org_id = ? AND id = ?",
            (org_id, rule_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Allocation rule not found")
        ex = dict(existing)
        name = payload.name.strip() if payload.name is not None else ex["name"]
        category = payload.category.strip() if payload.category is not None else ex["category"]
        inv_id = payload.inventory_item_id if payload.inventory_item_id is not None else ex["inventory_item_id"]
        base_qty = float(payload.base_qty) if payload.base_qty is not None else float(ex["base_qty"])
        per_person_qty = float(payload.per_person_qty) if payload.per_person_qty is not None else float(ex["per_person_qty"])
        max_qty = float(payload.max_qty) if payload.max_qty is not None else ex["max_qty"]
        need_tags = (
            ",".join(sorted({t.strip().lower() for t in payload.need_tags if t.strip()}))
            if payload.need_tags is not None
            else ex["need_tags"]
        )
        priority = int(payload.priority) if payload.priority is not None else int(ex["priority"])
        active = (1 if payload.active else 0) if payload.active is not None else int(ex["active"])
        notes = payload.notes.strip() if payload.notes is not None else ex["notes"]
        c.execute(
            """
            UPDATE distribution_allocation_rules
            SET name = ?, category = ?, inventory_item_id = ?, base_qty = ?, per_person_qty = ?,
                max_qty = ?, need_tags = ?, priority = ?, active = ?, notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE org_id = ? AND id = ?
            """,
            (name, category, inv_id, base_qty, per_person_qty, max_qty, need_tags, priority, active, notes, org_id, rule_id),
        )
        c.commit()
        row = dict(
            c.execute("SELECT * FROM distribution_allocation_rules WHERE id = ?", (rule_id,)).fetchone()
        )
        return _serialize_allocation_rule(row)


@router.delete("/allocation-rules/{rule_id}")
def delete_allocation_rule(rule_id: int, request: Request):
    """Deactivate/delete an allocation rule."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        cur = c.execute(
            "DELETE FROM distribution_allocation_rules WHERE org_id = ? AND id = ?",
            (org_id, rule_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Allocation rule not found")
        c.commit()
        return {"deleted": True, "id": rule_id}


def _compute_package_suggestions(
    c, org_id: int, household_size: int, need_tags: List[str]
) -> Dict[str, Any]:
    """Compute transparent, stock-aware food package suggestions from configurable rules."""
    normalized_needs = {t.strip().lower() for t in need_tags if t.strip()}
    rules = [
        _serialize_allocation_rule(dict(r))
        for r in c.execute(
            """
            SELECT * FROM distribution_allocation_rules
            WHERE org_id = ? AND active = 1
            ORDER BY priority ASC, id ASC
            """,
            (org_id,),
        ).fetchall()
    ]
    inventory_items = [
        dict(r)
        for r in c.execute(
            """
            SELECT id, name, category, unit, quantity_on_hand, reserved_quantity
            FROM food_inventory_items
            WHERE org_id = ?
            ORDER BY id ASC
            """,
            (org_id,),
        ).fetchall()
    ]
    suggestions: List[Dict[str, Any]] = []
    seen_item_ids: set[int] = set()

    for rule in rules:
        rule_tags = set(rule["need_tags"])
        # If rule specifies need_tags, require at least one matching household need tag
        if rule_tags and not (rule_tags & normalized_needs):
            continue

        raw_qty = rule["base_qty"] + rule["per_person_qty"] * household_size
        if rule["max_qty"] is not None:
            raw_qty = min(raw_qty, rule["max_qty"])
        ideal_qty = max(1, int(round(raw_qty))) if raw_qty > 0 else 0
        if ideal_qty <= 0:
            continue

        # Match specific item or category
        candidates = []
        if rule["inventory_item_id"] is not None:
            candidates = [it for it in inventory_items if int(it["id"]) == int(rule["inventory_item_id"])]
        elif rule["category"]:
            cat_lower = rule["category"].lower()
            candidates = [it for it in inventory_items if (it.get("category") or "").lower() == cat_lower]
        else:
            candidates = list(inventory_items)

        # Pick first candidate not yet suggested that has available stock (or highest available)
        candidates.sort(
            key=lambda it: float(it["quantity_on_hand"]) - float(it["reserved_quantity"]),
            reverse=True,
        )
        chosen = None
        for cand in candidates:
            if int(cand["id"]) not in seen_item_ids:
                chosen = cand
                break
        if not chosen:
            continue

        available = max(0.0, float(chosen["quantity_on_hand"]) - float(chosen["reserved_quantity"]))
        suggested_qty = min(float(ideal_qty), available)
        shortfall_qty = max(0.0, float(ideal_qty) - suggested_qty)
        seen_item_ids.add(int(chosen["id"]))

        formula = f"base({rule['base_qty']}) + per_person({rule['per_person_qty']}) * size({household_size})"
        if rule["max_qty"] is not None:
            formula += f", capped at {rule['max_qty']}"
        suggestions.append(
            {
                "inventory_item_id": int(chosen["id"]),
                "item_name": chosen["name"],
                "category": chosen.get("category") or "",
                "unit": chosen.get("unit") or "units",
                "ideal_qty": float(ideal_qty),
                "suggested_qty": float(suggested_qty),
                "available_qty": float(available),
                "shortfall_qty": float(shortfall_qty),
                "stock_constrained": shortfall_qty > 0,
                "rule_id": rule["id"],
                "rule_name": rule["name"],
                "matched_need_tags": sorted(rule_tags & normalized_needs),
                "explanation": f"Rule '{rule['name']}': {formula} -> ideal {ideal_qty}, available {available}",
            }
        )

    # Fallback transparent default rule if no org-specific rules matched
    if not rules:
        for it in inventory_items:
            available = max(0.0, float(it["quantity_on_hand"]) - float(it["reserved_quantity"]))
            if available <= 0:
                continue
            ideal_qty = max(1, min(6, household_size))
            suggested_qty = min(float(ideal_qty), available)
            shortfall_qty = max(0.0, float(ideal_qty) - suggested_qty)
            suggestions.append(
                {
                    "inventory_item_id": int(it["id"]),
                    "item_name": it["name"],
                    "category": it.get("category") or "",
                    "unit": it.get("unit") or "units",
                    "ideal_qty": float(ideal_qty),
                    "suggested_qty": float(suggested_qty),
                    "available_qty": float(available),
                    "shortfall_qty": float(shortfall_qty),
                    "stock_constrained": shortfall_qty > 0,
                    "rule_id": None,
                    "rule_name": "default_household_size_rule",
                    "matched_need_tags": [],
                    "explanation": f"Default rule: 1 unit per household member (size={household_size}, cap=6) -> ideal {ideal_qty}, available {available}",
                }
            )

    return {
        "household_size": household_size,
        "need_tags": sorted(normalized_needs),
        "rules_evaluated": len(rules),
        "suggestions": suggestions,
    }


@router.post("/suggest-package")
def suggest_package(payload: PackageSuggestionRequest, request: Request):
    """Generate a transparent, stock-aware food package suggestion from configurable rules."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        return _compute_package_suggestions(c, org_id, payload.household_size, payload.need_tags)


@router.post("/appointments/{appointment_id}/suggest-package")
def suggest_appointment_package(
    appointment_id: int, payload: PackageSuggestionRequest, request: Request
):
    """Generate (and optionally apply) a transparent package suggestion for an appointment."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM distribution_appointments WHERE org_id = ? AND id = ?",
            (org_id, appointment_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Appointment not found")
        hsize = payload.household_size or int(row["household_size"])
        result = _compute_package_suggestions(c, org_id, hsize, payload.need_tags)
        if payload.apply_to_appointment:
            if row["status"] in ("fulfilled", "partially_fulfilled", "cancelled", "no_show"):
                raise HTTPException(
                    status_code=409, detail=f"Cannot apply package in status '{row['status']}'"
                )
            applicable = [s for s in result["suggestions"] if s["suggested_qty"] > 0]
            _release_appointment_reservations(c, org_id, appointment_id, actor, "suggestion_applied")
            c.execute(
                "DELETE FROM distribution_package_lines WHERE org_id = ? AND appointment_id = ?",
                (org_id, appointment_id),
            )
            for s in applicable:
                reserved_qty = 0.0
                res_status = "unreserved"
                if payload.reserve_immediately:
                    item = c.execute(
                        "SELECT id, quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND id = ?",
                        (org_id, s["inventory_item_id"]),
                    ).fetchone()
                    req_int = int(round(s["suggested_qty"]))
                    new_res = int(item["reserved_quantity"]) + req_int
                    c.execute(
                        "UPDATE food_inventory_items SET reserved_quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE org_id = ? AND id = ?",
                        (new_res, org_id, s["inventory_item_id"]),
                    )
                    c.execute(
                        """
                        INSERT INTO food_inventory_ledger
                            (org_id, item_id, tx_type, delta_on_hand, delta_reserved, reason_code, note, actor, created_at)
                        VALUES (?, ?, 'RESERVE', 0, ?, 'distribution_reserve', ?, ?, CURRENT_TIMESTAMP)
                        """,
                        (
                            org_id,
                            s["inventory_item_id"],
                            req_int,
                            f"Reserved {s['suggested_qty']} via suggestion for appointment #{appointment_id}",
                            actor,
                        ),
                    )
                    reserved_qty = float(s["suggested_qty"])
                    res_status = "reserved"
                c.execute(
                    """
                    INSERT INTO distribution_package_lines
                        (org_id, appointment_id, inventory_item_id, item_name, unit, requested_qty, reserved_qty, substituted_for, reservation_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)
                    """,
                    (
                        org_id,
                        appointment_id,
                        s["inventory_item_id"],
                        s["item_name"],
                        s["unit"],
                        float(s["suggested_qty"]),
                        reserved_qty,
                        res_status,
                    ),
                )
            c.commit()
            result["appointment"] = _fetch_appointment_detail(c, org_id, appointment_id)
        return result


@router.get("/appointments/{appointment_id}/reconciliation")
def get_appointment_reconciliation(appointment_id: int, request: Request):
    """Return requested, reserved, substituted, distributed, unmet, and before/after stock reconciliation."""
    ensure_distribution_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        detail = _fetch_appointment_detail(c, org_id, appointment_id)
        comp = detail.get("completion")
        line_audit: List[Dict[str, Any]] = []
        stock_reconciliation: List[Dict[str, Any]] = []
        all_reconciled = True

        if comp and comp.get("summary", {}).get("lines"):
            for ln in comp["summary"]["lines"]:
                item = c.execute(
                    "SELECT id, name, quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND id = ?",
                    (org_id, int(ln["inventory_item_id"])),
                ).fetchone()
                before_oh = ln.get("before_on_hand")
                after_oh = ln.get("after_on_hand")
                dist_int = int(round(float(ln["distributed_qty"])))
                expected_after = (before_oh - dist_int) if before_oh is not None else None
                reconciled = (expected_after == after_oh) if (expected_after is not None and after_oh is not None) else True
                if not reconciled:
                    all_reconciled = False
                line_audit.append(
                    {
                        "line_id": ln["line_id"],
                        "inventory_item_id": ln["inventory_item_id"],
                        "item_name": ln["item_name"],
                        "requested_qty": float(ln["requested_qty"]),
                        "reserved_qty": float(ln.get("reserved_qty", 0)),
                        "substituted_for": ln.get("substituted_for", ""),
                        "distributed_qty": float(ln["distributed_qty"]),
                        "unmet_qty": float(ln.get("unmet_qty", max(0.0, float(ln["requested_qty"]) - float(ln["distributed_qty"])))),
                        "unavailable": bool(ln.get("unavailable", False)),
                        "unavailable_reason": ln.get("unavailable_reason", ""),
                    }
                )
                stock_reconciliation.append(
                    {
                        "inventory_item_id": ln["inventory_item_id"],
                        "item_name": ln["item_name"],
                        "before_on_hand": before_oh,
                        "distributed_qty": dist_int,
                        "expected_after_on_hand": expected_after,
                        "after_on_hand": after_oh,
                        "current_on_hand": int(item["quantity_on_hand"]) if item else None,
                        "current_reserved": int(item["reserved_quantity"]) if item else None,
                        "reconciled": reconciled,
                    }
                )
        else:
            for ln in detail["package_lines"]:
                line_audit.append(
                    {
                        "line_id": ln["id"],
                        "inventory_item_id": ln["inventory_item_id"],
                        "item_name": ln["item_name"],
                        "requested_qty": float(ln["requested_qty"]),
                        "reserved_qty": float(ln["reserved_qty"]),
                        "substituted_for": ln.get("substituted_for") or "",
                        "distributed_qty": float(ln["distributed_qty"]),
                        "unmet_qty": max(0.0, float(ln["requested_qty"]) - float(ln["distributed_qty"])),
                        "unavailable": bool(ln["unavailable"]),
                        "unavailable_reason": ln.get("unavailable_reason") or "",
                    }
                )

        ledger_rows = [
            dict(r)
            for r in c.execute(
                """
                SELECT id, item_id, tx_type, delta_on_hand, delta_reserved, reason_code, note, actor, created_at
                FROM food_inventory_ledger
                WHERE org_id = ? AND note LIKE ?
                ORDER BY id ASC
                """,
                (org_id, f"%appointment #{appointment_id}%"),
            ).fetchall()
        ]
        return {
            "appointment_id": appointment_id,
            "household_name": detail["household_name"],
            "household_size": detail["household_size"],
            "status": detail["status"],
            "completion_number": comp["completion_number"] if comp else None,
            "follow_up_needed": bool(detail["follow_up_needed"]),
            "follow_up_notes": detail["follow_up_notes"],
            "requested_vs_distributed": line_audit,
            "stock_reconciliation": stock_reconciliation,
            "all_reconciled": all_reconciled,
            "ledger_entries": ledger_rows,
        }


@ui_router.get("/distribution", response_class=HTMLResponse)
def distribution_ui():
    """Staff UI for Food Package Allocation, Suggestions, Substitutions, and Fulfillment Reconciliation."""
    return HTMLResponse(
        """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight — Food Package Allocation &amp; Fulfillment</title>
  <style>
    :root { --bg:#f8fafc; --card:#ffffff; --ink:#0f172a; --muted:#475569; --accent:#0f766e; --border:#e2e8f0; }
    body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--ink); }
    header { background:var(--ink); color:#fff; padding:1rem 1.5rem; display:flex; justify-content:space-between; align-items:center; }
    main { max-width:1120px; margin:1.5rem auto; padding:0 1rem; display:grid; gap:1.25rem; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:1rem 1.25rem; }
    h1 { font-size:1.25rem; margin:0; }
    h2 { font-size:1.05rem; margin:0 0 .75rem 0; color:var(--accent); }
    .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:.75rem; }
    label { display:block; font-size:.85rem; color:var(--muted); margin-bottom:.25rem; }
    input, button { font:inherit; padding:.45rem .65rem; border-radius:6px; border:1px solid var(--border); }
    button { background:var(--accent); color:#fff; border:none; cursor:pointer; }
    table { width:100%; border-collapse:collapse; font-size:.9rem; margin-top:.75rem; }
    th, td { text-align:left; padding:.5rem; border-bottom:1px solid var(--border); }
    .badge { display:inline-block; padding:.15rem .5rem; border-radius:999px; font-size:.75rem; background:#e2e8f0; }
    .skip-link { position:absolute; left:-9999px; top:0; background:#0F2942; color:#fff; padding:10px 14px; z-index:1000; }
    .skip-link:focus { left:12px; top:12px; outline:3px solid #D97706; }
  </style>
</head>
<body>
  <a class="skip-link" href="#distribution-main">Skip to distribution workspace</a>
  <header>
    <h1>Harborlight — Food Package Allocation &amp; Fulfillment</h1>
    <a href="/" style="color:#99f6e4;text-decoration:none;">&larr; Dashboard</a>
  </header>
  <main id="distribution-main" tabindex="-1">
    <section class="card">
      <h2>1. Transparent Package Suggestion (Household Size &amp; Needs)</h2>
      <div class="grid">
        <div><label for="hhSize">Household Size</label><input id="hhSize" type="number" min="1" value="4" /></div>
        <div><label for="needTags">Need Tags (comma-separated)</label><input id="needTags" placeholder="infant, vegetarian, diabetic" /></div>
        <div style="align-self:end;"><button type="button" onclick="loadSuggestions()">Generate Suggestion</button></div>
      </div>
      <div id="suggestOut" aria-live="polite"></div>
    </section>
    <section class="card">
      <h2>2. Appointment Reconciliation (Requested / Reserved / Substituted / Distributed)</h2>
      <div class="grid">
        <div><label>Appointment ID</label><input id="apptId" type="number" min="1" value="1" /></div>
        <div style="align-self:end;"><button onclick="loadReconciliation()">Inspect Reconciliation</button></div>
      </div>
      <div id="reconOut"></div>
    </section>
  </main>
  <script>
    async function loadSuggestions() {
      const size = Number(document.getElementById('hhSize').value || 1);
      const tags = document.getElementById('needTags').value.split(',').map(s => s.trim()).filter(Boolean);
      const r = await fetch('/api/distribution/suggest-package', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({household_size: size, need_tags: tags})
      });
      const data = await r.json();
      const rows = (data.suggestions || []).map(s =>
        `<tr><td>${s.item_name}</td><td>${s.suggested_qty} ${s.unit}</td><td>${s.available_qty}</td><td>${s.explanation}</td></tr>`
      ).join('');
      document.getElementById('suggestOut').innerHTML = rows
        ? `<table><thead><tr><th>Item</th><th>Suggested</th><th>Available</th><th>Rule / Explanation</th></tr></thead><tbody>${rows}</tbody></table>`
        : '<p>No stock-available suggestions found.</p>';
    }
    async function loadReconciliation() {
      const id = Number(document.getElementById('apptId').value || 1);
      const r = await fetch(`/api/distribution/appointments/${id}/reconciliation`);
      if (!r.ok) { document.getElementById('reconOut').innerHTML = '<p>Appointment not found.</p>'; return; }
      const d = await r.json();
      const rows = (d.requested_vs_distributed || []).map(l =>
        `<tr><td>${l.item_name}</td><td>${l.requested_qty}</td><td>${l.reserved_qty}</td><td>${l.substituted_for || '-'}</td><td>${l.distributed_qty}</td><td>${l.unmet_qty}</td></tr>`
      ).join('');
      document.getElementById('reconOut').innerHTML =
        `<p>Status: <span class="badge">${d.status}</span> | Reconciled: <strong>${d.all_reconciled ? 'YES' : 'NO'}</strong></p>` +
        `<table><thead><tr><th>Item</th><th>Requested</th><th>Reserved</th><th>Substituted For</th><th>Distributed</th><th>Unmet</th></tr></thead><tbody>${rows}</tbody></table>`;
    }
  </script>
</body>
</html>"""
    )
