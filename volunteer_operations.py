"""Harborlight PR 1.7 — 3.7 Volunteer operations.

Supports:
- Volunteer profiles with contact preferences, skills/roles, and availability
- Privacy-by-design: rejects unnecessary sensitive fields (SSN, DOB, gov ID, etc.)
  and restricts personal information (email, phone, emergency contact) to authorized roles
- Shift creation, updates, cancellation, and capacity/min-staffing management
- Volunteer shift assignments with duplicate, capacity, active-status, and overlap guards
- Attendance lifecycle (Assigned -> Confirmed -> Checked in -> Completed, plus Cancelled / No-show)
- Automatic or explicit hours logging and period-based volunteer hours summaries
- Daily operational roster and understaffed-shift indicators
"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/volunteers", tags=["volunteer-operations"])

ALLOWED_CONTACT_PREFERENCES = frozenset({"email", "sms", "phone", "none"})
ALLOWED_PROFILE_STATUSES = frozenset({"Active", "Inactive", "On Hold"})
ALLOWED_SHIFT_STATUSES = frozenset({"Scheduled", "Completed", "Cancelled"})

ASSIGNMENT_TRANSITIONS: Dict[str, frozenset[str]] = {
    "Assigned": frozenset({"Confirmed", "Checked in", "Cancelled", "No-show"}),
    "Confirmed": frozenset({"Checked in", "Cancelled", "No-show"}),
    "Checked in": frozenset({"Completed"}),
    "Completed": frozenset(),
    "Cancelled": frozenset(),
    "No-show": frozenset(),
}

# Roles permitted to view volunteer PII (email, phone, emergency contact) and manage operations.
PII_AUTHORIZED_ROLES = frozenset({"admin", "director", "coordinator", "staff", "manager"})
MUTATION_AUTHORIZED_ROLES = frozenset({"admin", "director", "coordinator", "staff", "manager"})

# Unnecessary sensitive fields that must never be collected on volunteer profiles.
DISALLOWED_SENSITIVE_FIELDS = frozenset(
    {
        "ssn",
        "social_security_number",
        "dob",
        "date_of_birth",
        "birth_date",
        "drivers_license",
        "driver_license",
        "passport_number",
        "government_id",
        "gov_id",
        "bank_account",
        "routing_number",
        "medical_history",
        "medical_conditions",
        "immigration_status",
    }
)


def _m():
    import main as m

    return m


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


def _can_view_pii(request: Request) -> bool:
    return _role(request) in PII_AUTHORIZED_ROLES


def _require_mutation_role(request: Request) -> None:
    role = _role(request)
    if role not in MUTATION_AUTHORIZED_ROLES:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized to modify volunteer operations.",
        )


def ensure_volunteer_operations_tables() -> None:
    """Create volunteer operations tables if they do not exist."""
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS volunteer_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                person_id INTEGER,
                display_name TEXT NOT NULL,
                role_title TEXT NOT NULL DEFAULT 'Volunteer',
                status TEXT NOT NULL DEFAULT 'Active',
                email TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                preferred_contact TEXT NOT NULL DEFAULT 'email',
                emergency_contact_name TEXT NOT NULL DEFAULT '',
                emergency_contact_phone TEXT NOT NULL DEFAULT '',
                skills_json TEXT NOT NULL DEFAULT '[]',
                availability_json TEXT NOT NULL DEFAULT '[]',
                availability_notes TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS volunteer_shifts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                shift_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                location TEXT NOT NULL DEFAULT 'Main Pantry',
                capacity INTEGER NOT NULL DEFAULT 4,
                min_staffing INTEGER NOT NULL DEFAULT 2,
                required_skills_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'Scheduled',
                notes TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS volunteer_assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                shift_id INTEGER NOT NULL,
                volunteer_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'Assigned',
                check_in_at TEXT,
                check_out_at TEXT,
                hours_logged REAL NOT NULL DEFAULT 0.0,
                cancelled_at TEXT,
                cancellation_reason TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_vol_profiles_org ON volunteer_profiles(org_id, status)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_vol_shifts_org_date ON volunteer_shifts(org_id, shift_date, status)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_vol_assign_shift ON volunteer_assignments(org_id, shift_id, status)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_vol_assign_vol ON volunteer_assignments(org_id, volunteer_id, status)"
        )
        c.commit()


def _parse_json_list(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except (TypeError, ValueError):
        pass
    return []


def _scheduled_duration_hours(start_time: str, end_time: str) -> float:
    a = datetime.strptime(start_time, "%H:%M")
    b = datetime.strptime(end_time, "%H:%M")
    return round((b - a).total_seconds() / 3600.0, 2)


def _serialize_profile(row: Dict[str, Any], include_pii: bool) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "id": row["id"],
        "org_id": row["org_id"],
        "person_id": row["person_id"],
        "display_name": row["display_name"],
        "role_title": row["role_title"],
        "status": row["status"],
        "preferred_contact": row["preferred_contact"],
        "skills": _parse_json_list(row["skills_json"]),
        "availability": _parse_json_list(row["availability_json"]),
        "availability_notes": row["availability_notes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "pii_redacted": not include_pii,
    }
    if include_pii:
        out["email"] = row["email"]
        out["phone"] = row["phone"]
        out["emergency_contact_name"] = row["emergency_contact_name"]
        out["emergency_contact_phone"] = row["emergency_contact_phone"]
    return out


def _serialize_shift(row: Dict[str, Any], assigned_count: int) -> Dict[str, Any]:
    capacity = int(row["capacity"])
    min_staffing = int(row["min_staffing"])
    open_slots = max(0, capacity - assigned_count)
    is_understaffed = row["status"] == "Scheduled" and assigned_count < min_staffing
    return {
        "id": row["id"],
        "org_id": row["org_id"],
        "title": row["title"],
        "shift_date": row["shift_date"],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "duration_hours": _scheduled_duration_hours(row["start_time"], row["end_time"]),
        "location": row["location"],
        "capacity": capacity,
        "min_staffing": min_staffing,
        "assigned_count": assigned_count,
        "open_slots": open_slots,
        "is_understaffed": is_understaffed,
        "shortfall": max(0, min_staffing - assigned_count) if is_understaffed else 0,
        "required_skills": _parse_json_list(row["required_skills_json"]),
        "status": row["status"],
        "notes": row["notes"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _reject_disallowed_sensitive_fields(payload: Dict[str, Any]) -> None:
    present = sorted(k for k in payload.keys() if k.strip().lower() in DISALLOWED_SENSITIVE_FIELDS)
    if present:
        raise HTTPException(
            status_code=422,
            detail=(
                "Unnecessary sensitive personal fields are not permitted on volunteer profiles: "
                + ", ".join(present)
            ),
        )


def _validate_shift_times(shift_date: str, start_time: str, end_time: str) -> None:
    try:
        date.fromisoformat(shift_date)
        a = datetime.strptime(start_time, "%H:%M")
        b = datetime.strptime(end_time, "%H:%M")
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Use YYYY-MM-DD for shift_date and HH:MM (24-hour) for start_time/end_time.",
        ) from exc
    if b <= a:
        raise HTTPException(status_code=400, detail="Shift end_time must be after start_time.")


class VolunteerProfileCreate(BaseModel):
    model_config = ConfigDict(extra="allow")

    display_name: str = Field(..., min_length=1, max_length=160)
    role_title: str = Field(default="Volunteer", max_length=120)
    status: str = Field(default="Active")
    email: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=40)
    preferred_contact: str = Field(default="email")
    emergency_contact_name: str = Field(default="", max_length=160)
    emergency_contact_phone: str = Field(default="", max_length=40)
    skills: List[str] = Field(default_factory=list)
    availability: List[str] = Field(default_factory=list)
    availability_notes: str = Field(default="", max_length=500)
    person_id: Optional[int] = None


class VolunteerProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="allow")

    display_name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    role_title: Optional[str] = Field(default=None, max_length=120)
    status: Optional[str] = None
    email: Optional[str] = Field(default=None, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=40)
    preferred_contact: Optional[str] = None
    emergency_contact_name: Optional[str] = Field(default=None, max_length=160)
    emergency_contact_phone: Optional[str] = Field(default=None, max_length=40)
    skills: Optional[List[str]] = None
    availability: Optional[List[str]] = None
    availability_notes: Optional[str] = Field(default=None, max_length=500)


class VolunteerShiftCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    shift_date: str
    start_time: str
    end_time: str
    location: str = Field(default="Main Pantry", max_length=160)
    capacity: int = Field(default=4, ge=1, le=200)
    min_staffing: Optional[int] = Field(default=None, ge=1, le=200)
    required_skills: List[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=1000)


class VolunteerShiftUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    location: Optional[str] = Field(default=None, max_length=160)
    capacity: Optional[int] = Field(default=None, ge=1, le=200)
    min_staffing: Optional[int] = Field(default=None, ge=1, le=200)
    required_skills: Optional[List[str]] = None
    status: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=1000)


class VolunteerAssignmentCreate(BaseModel):
    volunteer_id: int
    notes: str = Field(default="", max_length=500)


class VolunteerAttendanceUpdate(BaseModel):
    status: str
    hours_logged: Optional[float] = Field(default=None, gt=0, le=24)
    cancellation_reason: str = Field(default="", max_length=500)
    notes: Optional[str] = Field(default=None, max_length=500)


# ---------------------------------------------------------------------------
# Volunteer Profiles
# ---------------------------------------------------------------------------


@router.post("/profiles", status_code=201)
def create_volunteer_profile(body: VolunteerProfileCreate, request: Request):
    _require_mutation_role(request)
    ensure_volunteer_operations_tables()
    raw = body.model_dump()
    _reject_disallowed_sensitive_fields(raw)
    if body.status not in ALLOWED_PROFILE_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid volunteer status.")
    pref = body.preferred_contact.strip().lower()
    if pref not in ALLOWED_CONTACT_PREFERENCES:
        raise HTTPException(status_code=400, detail="Invalid preferred_contact value.")

    m = _m()
    org_id = _org_id(request)
    now = m.stamp()
    skills_clean = [s.strip() for s in body.skills if s.strip()]
    avail_clean = [a.strip() for a in body.availability if a.strip()]

    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO volunteer_profiles(
                org_id, person_id, display_name, role_title, status,
                email, phone, preferred_contact,
                emergency_contact_name, emergency_contact_phone,
                skills_json, availability_json, availability_notes,
                created_by, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                org_id,
                body.person_id,
                body.display_name.strip(),
                body.role_title.strip() or "Volunteer",
                body.status,
                body.email.strip(),
                body.phone.strip(),
                pref,
                body.emergency_contact_name.strip(),
                body.emergency_contact_phone.strip(),
                json.dumps(skills_clean),
                json.dumps(avail_clean),
                body.availability_notes.strip(),
                _actor(request),
                now,
                now,
            ),
        )
        vid = cur.lastrowid
        c.commit()
        row = c.execute("SELECT * FROM volunteer_profiles WHERE id=?", (vid,)).fetchone()
    return _serialize_profile(dict(row), include_pii=_can_view_pii(request))


@router.get("/profiles")
def list_volunteer_profiles(
    request: Request,
    status: Optional[str] = Query(default=None),
    skill: Optional[str] = Query(default=None),
):
    ensure_volunteer_operations_tables()
    m = _m()
    org_id = _org_id(request)
    include_pii = _can_view_pii(request)

    sql = "SELECT * FROM volunteer_profiles WHERE org_id=?"
    params: List[Any] = [org_id]
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY display_name, id"

    with m.connect() as c:
        rows = [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]

    profiles = [_serialize_profile(r, include_pii=include_pii) for r in rows]
    if skill:
        needle = skill.strip().lower()
        profiles = [
            p for p in profiles if any(needle in s.lower() for s in p["skills"])
        ]
    return {"volunteers": profiles, "count": len(profiles), "pii_redacted": not include_pii}


@router.get("/profiles/{volunteer_id}")
def get_volunteer_profile(volunteer_id: int, request: Request):
    ensure_volunteer_operations_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM volunteer_profiles WHERE id=? AND org_id=?",
            (volunteer_id, org_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Volunteer profile not found.")
    return _serialize_profile(dict(row), include_pii=_can_view_pii(request))


@router.patch("/profiles/{volunteer_id}")
def update_volunteer_profile(
    volunteer_id: int, body: VolunteerProfileUpdate, request: Request
):
    _require_mutation_role(request)
    ensure_volunteer_operations_tables()
    raw = body.model_dump(exclude_unset=True)
    _reject_disallowed_sensitive_fields(raw)

    if body.status is not None and body.status not in ALLOWED_PROFILE_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid volunteer status.")
    if body.preferred_contact is not None:
        if body.preferred_contact.strip().lower() not in ALLOWED_CONTACT_PREFERENCES:
            raise HTTPException(status_code=400, detail="Invalid preferred_contact value.")

    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM volunteer_profiles WHERE id=? AND org_id=?",
            (volunteer_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Volunteer profile not found.")
        ex = dict(existing)

        c.execute(
            """
            UPDATE volunteer_profiles
            SET display_name=?, role_title=?, status=?, email=?, phone=?,
                preferred_contact=?, emergency_contact_name=?, emergency_contact_phone=?,
                skills_json=?, availability_json=?, availability_notes=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (
                body.display_name.strip() if body.display_name is not None else ex["display_name"],
                body.role_title.strip() if body.role_title is not None else ex["role_title"],
                body.status if body.status is not None else ex["status"],
                body.email.strip() if body.email is not None else ex["email"],
                body.phone.strip() if body.phone is not None else ex["phone"],
                body.preferred_contact.strip().lower()
                if body.preferred_contact is not None
                else ex["preferred_contact"],
                body.emergency_contact_name.strip()
                if body.emergency_contact_name is not None
                else ex["emergency_contact_name"],
                body.emergency_contact_phone.strip()
                if body.emergency_contact_phone is not None
                else ex["emergency_contact_phone"],
                json.dumps([s.strip() for s in body.skills if s.strip()])
                if body.skills is not None
                else ex["skills_json"],
                json.dumps([a.strip() for a in body.availability if a.strip()])
                if body.availability is not None
                else ex["availability_json"],
                body.availability_notes.strip()
                if body.availability_notes is not None
                else ex["availability_notes"],
                m.stamp(),
                volunteer_id,
                org_id,
            ),
        )
        c.commit()
        updated = c.execute(
            "SELECT * FROM volunteer_profiles WHERE id=? AND org_id=?",
            (volunteer_id, org_id),
        ).fetchone()
    return _serialize_profile(dict(updated), include_pii=_can_view_pii(request))


# ---------------------------------------------------------------------------
# Shifts & Understaffed Indicators
# ---------------------------------------------------------------------------


def _active_assigned_count(c: Any, org_id: int, shift_id: int) -> int:
    row = c.execute(
        """
        SELECT COUNT(*) AS total FROM volunteer_assignments
        WHERE org_id=? AND shift_id=? AND status NOT IN ('Cancelled', 'No-show')
        """,
        (org_id, shift_id),
    ).fetchone()
    return int(row["total"]) if row else 0


@router.post("/shifts", status_code=201)
def create_volunteer_shift(body: VolunteerShiftCreate, request: Request):
    _require_mutation_role(request)
    ensure_volunteer_operations_tables()
    _validate_shift_times(body.shift_date, body.start_time, body.end_time)

    min_staffing = body.min_staffing if body.min_staffing is not None else body.capacity
    if min_staffing > body.capacity:
        raise HTTPException(
            status_code=400, detail="min_staffing cannot exceed shift capacity."
        )

    m = _m()
    org_id = _org_id(request)
    now = m.stamp()
    skills_clean = [s.strip() for s in body.required_skills if s.strip()]

    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO volunteer_shifts(
                org_id, title, shift_date, start_time, end_time, location,
                capacity, min_staffing, required_skills_json, status, notes,
                created_by, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,'Scheduled',?,?,?,?)
            """,
            (
                org_id,
                body.title.strip(),
                body.shift_date,
                body.start_time,
                body.end_time,
                body.location.strip() or "Main Pantry",
                body.capacity,
                min_staffing,
                json.dumps(skills_clean),
                body.notes.strip(),
                _actor(request),
                now,
                now,
            ),
        )
        sid = cur.lastrowid
        c.commit()
        row = c.execute("SELECT * FROM volunteer_shifts WHERE id=?", (sid,)).fetchone()
    return _serialize_shift(dict(row), assigned_count=0)


@router.get("/shifts")
def list_volunteer_shifts(
    request: Request,
    shift_date: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    understaffed_only: bool = Query(default=False),
):
    ensure_volunteer_operations_tables()
    m = _m()
    org_id = _org_id(request)
    sql = "SELECT * FROM volunteer_shifts WHERE org_id=?"
    params: List[Any] = [org_id]
    if shift_date:
        sql += " AND shift_date=?"
        params.append(shift_date)
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY shift_date, start_time, id"

    with m.connect() as c:
        rows = [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]
        shifts = [
            _serialize_shift(r, assigned_count=_active_assigned_count(c, org_id, r["id"]))
            for r in rows
        ]
    if understaffed_only:
        shifts = [s for s in shifts if s["is_understaffed"]]
    return {"shifts": shifts, "count": len(shifts)}


@router.get("/shifts/understaffed")
def list_understaffed_shifts(request: Request):
    ensure_volunteer_operations_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        rows = [
            dict(r)
            for r in c.execute(
                """
                SELECT * FROM volunteer_shifts
                WHERE org_id=? AND status='Scheduled'
                ORDER BY shift_date, start_time, id
                """,
                (org_id,),
            ).fetchall()
        ]
        shifts = [
            _serialize_shift(r, assigned_count=_active_assigned_count(c, org_id, r["id"]))
            for r in rows
        ]
    understaffed = [s for s in shifts if s["is_understaffed"]]
    return {"understaffed_shifts": understaffed, "count": len(understaffed)}


@router.patch("/shifts/{shift_id}")
def update_volunteer_shift(
    shift_id: int, body: VolunteerShiftUpdate, request: Request
):
    _require_mutation_role(request)
    ensure_volunteer_operations_tables()
    if body.status is not None and body.status not in ALLOWED_SHIFT_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid shift status.")

    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM volunteer_shifts WHERE id=? AND org_id=?",
            (shift_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Volunteer shift not found.")
        ex = dict(existing)
        assigned_count = _active_assigned_count(c, org_id, shift_id)

        new_capacity = body.capacity if body.capacity is not None else int(ex["capacity"])
        new_min = body.min_staffing if body.min_staffing is not None else int(ex["min_staffing"])
        if new_min > new_capacity:
            raise HTTPException(
                status_code=400, detail="min_staffing cannot exceed shift capacity."
            )
        if new_capacity < assigned_count:
            raise HTTPException(
                status_code=409,
                detail="Capacity cannot be reduced below current active assignments.",
            )

        c.execute(
            """
            UPDATE volunteer_shifts
            SET title=?, location=?, capacity=?, min_staffing=?,
                required_skills_json=?, status=?, notes=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (
                body.title.strip() if body.title is not None else ex["title"],
                body.location.strip() if body.location is not None else ex["location"],
                new_capacity,
                new_min,
                json.dumps([s.strip() for s in body.required_skills if s.strip()])
                if body.required_skills is not None
                else ex["required_skills_json"],
                body.status if body.status is not None else ex["status"],
                body.notes.strip() if body.notes is not None else ex["notes"],
                m.stamp(),
                shift_id,
                org_id,
            ),
        )
        c.commit()
        updated = c.execute(
            "SELECT * FROM volunteer_shifts WHERE id=? AND org_id=?",
            (shift_id, org_id),
        ).fetchone()
    return _serialize_shift(dict(updated), assigned_count=assigned_count)


# ---------------------------------------------------------------------------
# Assignments, Attendance, Cancellations & Hours
# ---------------------------------------------------------------------------


@router.post("/shifts/{shift_id}/assignments", status_code=201)
def assign_volunteer_to_shift(
    shift_id: int, body: VolunteerAssignmentCreate, request: Request
):
    _require_mutation_role(request)
    ensure_volunteer_operations_tables()
    m = _m()
    org_id = _org_id(request)
    now = m.stamp()

    with m.connect() as c:
        shift = c.execute(
            "SELECT * FROM volunteer_shifts WHERE id=? AND org_id=?",
            (shift_id, org_id),
        ).fetchone()
        if not shift:
            raise HTTPException(status_code=404, detail="Volunteer shift not found.")
        if shift["status"] != "Scheduled":
            raise HTTPException(
                status_code=409, detail="Only scheduled shifts can accept assignments."
            )

        vol = c.execute(
            "SELECT * FROM volunteer_profiles WHERE id=? AND org_id=?",
            (body.volunteer_id, org_id),
        ).fetchone()
        if not vol:
            raise HTTPException(status_code=404, detail="Volunteer profile not found.")
        if vol["status"] != "Active":
            raise HTTPException(
                status_code=409, detail="Only active volunteers can be assigned to shifts."
            )

        dup = c.execute(
            """
            SELECT id FROM volunteer_assignments
            WHERE org_id=? AND shift_id=? AND volunteer_id=?
              AND status NOT IN ('Cancelled', 'No-show')
            """,
            (org_id, shift_id, body.volunteer_id),
        ).fetchone()
        if dup:
            raise HTTPException(
                status_code=409,
                detail="Volunteer is already assigned to this shift.",
            )

        assigned_count = _active_assigned_count(c, org_id, shift_id)
        if assigned_count >= int(shift["capacity"]):
            raise HTTPException(
                status_code=409, detail="Shift has reached its volunteer capacity."
            )

        overlap = c.execute(
            """
            SELECT a.id FROM volunteer_assignments a
            JOIN volunteer_shifts s ON s.id = a.shift_id
            WHERE a.org_id=? AND a.volunteer_id=?
              AND a.status NOT IN ('Cancelled', 'No-show')
              AND s.status='Scheduled'
              AND s.shift_date=?
              AND s.start_time < ? AND s.end_time > ?
            LIMIT 1
            """,
            (
                org_id,
                body.volunteer_id,
                shift["shift_date"],
                shift["end_time"],
                shift["start_time"],
            ),
        ).fetchone()
        if overlap:
            raise HTTPException(
                status_code=409,
                detail="Volunteer already has an overlapping scheduled shift.",
            )

        cur = c.execute(
            """
            INSERT INTO volunteer_assignments(
                org_id, shift_id, volunteer_id, status, notes,
                created_by, created_at, updated_at
            ) VALUES (?,?,?,'Assigned',?,?,?,?)
            """,
            (
                org_id,
                shift_id,
                body.volunteer_id,
                body.notes.strip(),
                _actor(request),
                now,
                now,
            ),
        )
        aid = cur.lastrowid
        c.commit()
        row = c.execute(
            "SELECT * FROM volunteer_assignments WHERE id=?", (aid,)
        ).fetchone()
    return dict(row)


@router.patch("/assignments/{assignment_id}")
def update_volunteer_attendance(
    assignment_id: int, body: VolunteerAttendanceUpdate, request: Request
):
    _require_mutation_role(request)
    ensure_volunteer_operations_tables()
    m = _m()
    org_id = _org_id(request)
    now = m.stamp()

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM volunteer_assignments WHERE id=? AND org_id=?",
            (assignment_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Volunteer assignment not found.")
        ex = dict(row)

        target = body.status
        allowed = ASSIGNMENT_TRANSITIONS.get(ex["status"], frozenset())
        if target not in allowed:
            raise HTTPException(
                status_code=409,
                detail=f"Transition from '{ex['status']}' to '{target}' is not permitted.",
            )

        shift = c.execute(
            "SELECT * FROM volunteer_shifts WHERE id=? AND org_id=?",
            (ex["shift_id"], org_id),
        ).fetchone()

        check_in_at = ex["check_in_at"]
        check_out_at = ex["check_out_at"]
        hours_logged = float(ex["hours_logged"] or 0.0)
        cancelled_at = ex["cancelled_at"]
        cancellation_reason = ex["cancellation_reason"]

        if target == "Checked in":
            check_in_at = now
        elif target == "Completed":
            check_out_at = now
            if body.hours_logged is not None:
                hours_logged = round(float(body.hours_logged), 2)
            elif shift:
                hours_logged = _scheduled_duration_hours(
                    shift["start_time"], shift["end_time"]
                )
        elif target == "Cancelled":
            cancelled_at = now
            cancellation_reason = body.cancellation_reason.strip()

        notes = body.notes.strip() if body.notes is not None else ex["notes"]

        c.execute(
            """
            UPDATE volunteer_assignments
            SET status=?, check_in_at=?, check_out_at=?, hours_logged=?,
                cancelled_at=?, cancellation_reason=?, notes=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (
                target,
                check_in_at,
                check_out_at,
                hours_logged,
                cancelled_at,
                cancellation_reason,
                notes,
                now,
                assignment_id,
                org_id,
            ),
        )
        c.commit()
        updated = c.execute(
            "SELECT * FROM volunteer_assignments WHERE id=? AND org_id=?",
            (assignment_id, org_id),
        ).fetchone()
    return dict(updated)


# ---------------------------------------------------------------------------
# Daily Roster & Hours Summary
# ---------------------------------------------------------------------------


@router.get("/roster")
def get_daily_roster(
    request: Request,
    roster_date: str = Query(..., alias="date", description="YYYY-MM-DD"),
):
    ensure_volunteer_operations_tables()
    try:
        date.fromisoformat(roster_date)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="Use YYYY-MM-DD format for date."
        ) from exc

    m = _m()
    org_id = _org_id(request)
    include_pii = _can_view_pii(request)

    with m.connect() as c:
        shift_rows = [
            dict(r)
            for r in c.execute(
                """
                SELECT * FROM volunteer_shifts
                WHERE org_id=? AND shift_date=?
                ORDER BY start_time, id
                """,
                (org_id, roster_date),
            ).fetchall()
        ]

        roster_shifts: List[Dict[str, Any]] = []
        total_capacity = 0
        total_assigned = 0
        total_checked_in = 0
        understaffed_count = 0

        for s in shift_rows:
            assign_rows = [
                dict(a)
                for a in c.execute(
                    """
                    SELECT a.*, v.display_name, v.role_title, v.email, v.phone,
                           v.preferred_contact, v.skills_json
                    FROM volunteer_assignments a
                    JOIN volunteer_profiles v ON v.id = a.volunteer_id
                    WHERE a.org_id=? AND a.shift_id=?
                    ORDER BY a.id
                    """,
                    (org_id, s["id"]),
                ).fetchall()
            ]
            active = [a for a in assign_rows if a["status"] not in ("Cancelled", "No-show")]
            checked_in = [a for a in active if a["status"] in ("Checked in", "Completed")]
            serialized = _serialize_shift(s, assigned_count=len(active))
            if serialized["is_understaffed"]:
                understaffed_count += 1
            if s["status"] == "Scheduled":
                total_capacity += int(s["capacity"])
                total_assigned += len(active)
                total_checked_in += len(checked_in)

            roster_assignments = []
            for a in assign_rows:
                entry: Dict[str, Any] = {
                    "assignment_id": a["id"],
                    "volunteer_id": a["volunteer_id"],
                    "display_name": a["display_name"],
                    "role_title": a["role_title"],
                    "preferred_contact": a["preferred_contact"],
                    "skills": _parse_json_list(a["skills_json"]),
                    "status": a["status"],
                    "check_in_at": a["check_in_at"],
                    "check_out_at": a["check_out_at"],
                    "hours_logged": float(a["hours_logged"] or 0.0),
                }
                if include_pii:
                    entry["email"] = a["email"]
                    entry["phone"] = a["phone"]
                roster_assignments.append(entry)

            serialized["assignments"] = roster_assignments
            roster_shifts.append(serialized)

    return {
        "date": roster_date,
        "pii_redacted": not include_pii,
        "summary": {
            "total_shifts": len(roster_shifts),
            "understaffed_shifts": understaffed_count,
            "total_capacity": total_capacity,
            "total_assigned": total_assigned,
            "total_checked_in": total_checked_in,
        },
        "shifts": roster_shifts,
    }


@router.get("/hours")
def get_volunteer_hours_summary(
    request: Request,
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    volunteer_id: Optional[int] = Query(default=None),
):
    ensure_volunteer_operations_tables()
    for label, val in (("start_date", start_date), ("end_date", end_date)):
        if val:
            try:
                date.fromisoformat(val)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400, detail=f"Use YYYY-MM-DD format for {label}."
                ) from exc

    m = _m()
    org_id = _org_id(request)
    sql = """
        SELECT a.volunteer_id, v.display_name, v.role_title, a.status, a.hours_logged
        FROM volunteer_assignments a
        JOIN volunteer_shifts s ON s.id = a.shift_id
        JOIN volunteer_profiles v ON v.id = a.volunteer_id
        WHERE a.org_id=?
    """
    params: List[Any] = [org_id]
    if start_date:
        sql += " AND s.shift_date >= ?"
        params.append(start_date)
    if end_date:
        sql += " AND s.shift_date <= ?"
        params.append(end_date)
    if volunteer_id is not None:
        sql += " AND a.volunteer_id = ?"
        params.append(volunteer_id)

    with m.connect() as c:
        rows = [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]

    by_vol: Dict[int, Dict[str, Any]] = {}
    total_hours = 0.0
    total_completed = 0

    for r in rows:
        vid = int(r["volunteer_id"])
        bucket = by_vol.setdefault(
            vid,
            {
                "volunteer_id": vid,
                "display_name": r["display_name"],
                "role_title": r["role_title"],
                "completed_shifts": 0,
                "cancelled_shifts": 0,
                "no_show_shifts": 0,
                "hours_logged": 0.0,
            },
        )
        if r["status"] == "Completed":
            bucket["completed_shifts"] += 1
            hrs = float(r["hours_logged"] or 0.0)
            bucket["hours_logged"] = round(bucket["hours_logged"] + hrs, 2)
            total_hours = round(total_hours + hrs, 2)
            total_completed += 1
        elif r["status"] == "Cancelled":
            bucket["cancelled_shifts"] += 1
        elif r["status"] == "No-show":
            bucket["no_show_shifts"] += 1

    return {
        "start_date": start_date,
        "end_date": end_date,
        "total_completed_shifts": total_completed,
        "total_hours_logged": total_hours,
        "volunteers": sorted(by_vol.values(), key=lambda x: (-x["hours_logged"], x["display_name"])),
    }
