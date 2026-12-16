"""Harborlight PR 1.1 — 3.1 Household and intake operations.

Provides tenant-scoped household identity management, safe duplicate detection
(without silent merging), separate communication preferences and channel-specific
consent records, staff and public intake workflows with draft/resumption support,
server-side validation, permitted status transitions, anti-abuse controls, and
full auditable edit/decision history.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

router = APIRouter(tags=["household-intake"])

# ---------------------------------------------------------------------------
# Constants & State Machine
# ---------------------------------------------------------------------------

VALID_CONTACT_PREFERENCES = frozenset({"phone", "email", "sms", "in_person", "none"})
VALID_CONSENT_CHANNELS = frozenset({"sms", "email", "phone", "mail"})
VALID_CONSENT_PURPOSES = frozenset(
    {"service_updates", "appointment_reminders", "follow_up", "general"}
)
VALID_CONSENT_STATUSES = frozenset({"opted_in", "opted_out", "pending"})

VALID_INTAKE_SOURCES = frozenset({"staff", "public", "phone", "walk_in", "referral"})
VALID_URGENCY_LEVELS = frozenset({"Low", "Standard", "Urgent", "Emergency"})
VALID_INTAKE_STATUSES = frozenset(
    {
        "Draft",
        "Received",
        "Needs Review",
        "Information Needed",
        "Ready for Assessment",
        "Closed",
    }
)

PERMITTED_INTAKE_TRANSITIONS: Dict[str, frozenset] = {
    "Draft": frozenset({"Received", "Needs Review", "Closed"}),
    "Received": frozenset({"Needs Review", "Information Needed", "Ready for Assessment", "Closed"}),
    "Needs Review": frozenset({"Information Needed", "Ready for Assessment", "Closed"}),
    "Information Needed": frozenset({"Needs Review", "Ready for Assessment", "Closed"}),
    "Ready for Assessment": frozenset({"Needs Review", "Closed"}),
    "Closed": frozenset({"Needs Review"}),
}

STAFF_WRITE_ROLES = frozenset({"admin", "staff", "coordinator", "case_manager"})
STAFF_READ_ROLES = frozenset({"admin", "staff", "coordinator", "case_manager", "volunteer"})

PUBLIC_INTAKE_WINDOW_SECONDS = 300
PUBLIC_INTAKE_MAX_SUBMISSIONS = 5
PUBLIC_INTAKE_DISCLOSURE = (
    "Harborlight collects only the minimum information needed to review your "
    "assistance request. Submitting this form does not guarantee eligibility or "
    "assistance. Staff will review your request and follow up using your "
    "preferred contact method."
)


def _m():
    import main as m

    return m


def _org_id(request: Request) -> int:
    m = _m()
    user = getattr(request.state, "user", None)
    if isinstance(user, dict) and user.get("org_id"):
        return int(user["org_id"])
    org = m._current_org_id.get()
    if org is not None:
        return int(org)
    return int(m.DEFAULT_ORG_ID)


def _actor(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if isinstance(user, dict) and user.get("email"):
        return str(user["email"])
    return request.headers.get("X-Actor", "staff")


def _require_role(request: Request, allowed_roles: frozenset) -> None:
    m = _m()
    if m.AUTH_DISABLED:
        return
    user = getattr(request.state, "user", None)
    if not isinstance(user, dict):
        raise HTTPException(status_code=401, detail="Authentication required.")
    role = str(user.get("role") or "").strip().lower()
    if role not in allowed_roles:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role or 'unknown'}' is not authorized for this operation.",
        )


def _normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D+", "", str(phone or ""))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits


def _normalize_email(email: str) -> str:
    return str(email or "").strip().lower()


def _hash_contact(kind: str, value: str) -> str:
    normalized = _normalize_phone(value) if kind == "phone" else _normalize_email(value)
    if not normalized:
        return ""
    return hashlib.sha256(f"{kind}:{normalized}".encode("utf-8")).hexdigest()


def _new_code(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(4).upper()}"


# ---------------------------------------------------------------------------
# Schema Initialization
# ---------------------------------------------------------------------------


def ensure_household_intake_tables() -> None:
    """Create tenant-scoped household, consent, intake, and history tables."""
    m = _m()
    with m.connect() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS households(
                id INTEGER PRIMARY KEY,
                org_id INTEGER NOT NULL DEFAULT 1,
                household_code TEXT UNIQUE NOT NULL,
                primary_name TEXT NOT NULL,
                household_size INTEGER NOT NULL DEFAULT 1,
                phone_hash TEXT NOT NULL DEFAULT '',
                email_hash TEXT NOT NULL DEFAULT '',
                contact_preference TEXT NOT NULL DEFAULT 'phone',
                preferred_language TEXT NOT NULL DEFAULT 'English',
                accessibility_needs TEXT NOT NULL DEFAULT '',
                referral_source TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT 'staff',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS household_consents(
                id INTEGER PRIMARY KEY,
                org_id INTEGER NOT NULL DEFAULT 1,
                household_id INTEGER NOT NULL,
                channel TEXT NOT NULL,
                purpose TEXT NOT NULL DEFAULT 'service_updates',
                status TEXT NOT NULL DEFAULT 'pending',
                consent_source TEXT NOT NULL DEFAULT 'staff_intake',
                recorded_by TEXT NOT NULL DEFAULT 'staff',
                recorded_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(org_id, household_id, channel, purpose)
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS intake_records(
                id INTEGER PRIMARY KEY,
                org_id INTEGER NOT NULL DEFAULT 1,
                ref TEXT UNIQUE NOT NULL,
                household_id INTEGER,
                source TEXT NOT NULL DEFAULT 'staff',
                status TEXT NOT NULL DEFAULT 'Received',
                applicant_name TEXT NOT NULL DEFAULT '',
                household_size INTEGER NOT NULL DEFAULT 1,
                requested_support TEXT NOT NULL DEFAULT '',
                urgency TEXT NOT NULL DEFAULT 'Standard',
                urgency_indicators TEXT NOT NULL DEFAULT '[]',
                missing_information TEXT NOT NULL DEFAULT '[]',
                referral_source TEXT NOT NULL DEFAULT '',
                assigned_to TEXT NOT NULL DEFAULT '',
                internal_notes TEXT NOT NULL DEFAULT '',
                is_draft INTEGER NOT NULL DEFAULT 0,
                received_at TEXT NOT NULL,
                created_by TEXT NOT NULL DEFAULT 'staff',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS intake_history(
                id INTEGER PRIMARY KEY,
                org_id INTEGER NOT NULL DEFAULT 1,
                entity_type TEXT NOT NULL,
                entity_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                field_changes TEXT NOT NULL DEFAULT '{}',
                reason TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT 'staff',
                created_at TEXT NOT NULL
            )"""
        )
        c.commit()


def _record_history(
    conn: Any,
    org_id: int,
    entity_type: str,
    entity_id: int,
    action: str,
    field_changes: Dict[str, Any],
    actor: str,
    reason: str = "",
) -> None:
    m = _m()
    conn.execute(
        """INSERT INTO intake_history(org_id,entity_type,entity_id,action,field_changes,reason,actor,created_at)
           VALUES(?,?,?,?,?,?,?,?)""",
        (
            org_id,
            entity_type,
            entity_id,
            action,
            json.dumps(field_changes, sort_keys=True),
            reason.strip(),
            actor,
            m.stamp(),
        ),
    )


def _find_potential_duplicates(
    conn: Any,
    org_id: int,
    primary_name: str,
    household_size: int,
    phone_hash: str,
    email_hash: str,
    exclude_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Safe duplicate detection using permitted matching fields without silent merging."""
    clauses: List[str] = []
    params: List[Any] = [org_id]

    if phone_hash:
        clauses.append("phone_hash = ?")
        params.append(phone_hash)
    if email_hash:
        clauses.append("email_hash = ?")
        params.append(email_hash)
    if primary_name.strip():
        clauses.append("(LOWER(primary_name) = LOWER(?) AND household_size = ?)")
        params.extend([primary_name.strip(), household_size])

    if not clauses:
        return []

    sql = (
        "SELECT id, household_code, primary_name, household_size, preferred_language, created_at "
        "FROM households WHERE org_id = ? AND (" + " OR ".join(clauses) + ")"
    )
    if exclude_id is not None:
        sql += " AND id != ?"
        params.append(exclude_id)
    sql += " ORDER BY id DESC LIMIT 10"

    rows = conn.execute(sql, tuple(params)).fetchall()
    return [dict(r) for r in rows]


def _serialize_intake(row: Any) -> Dict[str, Any]:
    data = dict(row)
    for field in ("urgency_indicators", "missing_information"):
        raw = data.get(field) or "[]"
        try:
            data[field] = json.loads(raw) if isinstance(raw, str) else list(raw)
        except Exception:
            data[field] = []
    data["is_draft"] = bool(data.get("is_draft"))
    return data


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class HouseholdCreate(BaseModel):
    primary_name: str = Field(..., min_length=1, max_length=120)
    household_size: int = Field(default=1, ge=1, le=30)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=120)
    contact_preference: str = Field(default="phone")
    preferred_language: str = Field(default="English", max_length=60)
    accessibility_needs: str = Field(default="", max_length=500)
    referral_source: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1000)

    @field_validator("primary_name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("primary_name cannot be blank.")
        return cleaned

    @field_validator("contact_preference")
    @classmethod
    def _valid_pref(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in VALID_CONTACT_PREFERENCES:
            raise ValueError(f"contact_preference must be one of {sorted(VALID_CONTACT_PREFERENCES)}.")
        return val


class HouseholdUpdate(BaseModel):
    primary_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    household_size: Optional[int] = Field(default=None, ge=1, le=30)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[str] = Field(default=None, max_length=120)
    contact_preference: Optional[str] = None
    preferred_language: Optional[str] = Field(default=None, max_length=60)
    accessibility_needs: Optional[str] = Field(default=None, max_length=500)
    referral_source: Optional[str] = Field(default=None, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=1000)
    reason: str = Field(default="", max_length=300)

    @field_validator("contact_preference")
    @classmethod
    def _valid_pref(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        val = v.strip().lower()
        if val not in VALID_CONTACT_PREFERENCES:
            raise ValueError(f"contact_preference must be one of {sorted(VALID_CONTACT_PREFERENCES)}.")
        return val


class ConsentRecordIn(BaseModel):
    channel: str
    purpose: str = Field(default="service_updates")
    status: str = Field(default="opted_in")
    consent_source: str = Field(default="staff_intake", max_length=120)
    reason: str = Field(default="", max_length=300)

    @field_validator("channel")
    @classmethod
    def _valid_channel(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in VALID_CONSENT_CHANNELS:
            raise ValueError(f"channel must be one of {sorted(VALID_CONSENT_CHANNELS)}.")
        return val

    @field_validator("purpose")
    @classmethod
    def _valid_purpose(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in VALID_CONSENT_PURPOSES:
            raise ValueError(f"purpose must be one of {sorted(VALID_CONSENT_PURPOSES)}.")
        return val

    @field_validator("status")
    @classmethod
    def _valid_status(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in VALID_CONSENT_STATUSES:
            raise ValueError(f"status must be one of {sorted(VALID_CONSENT_STATUSES)}.")
        return val


class IntakeCreate(BaseModel):
    household_id: Optional[int] = None
    applicant_name: str = Field(..., min_length=1, max_length=120)
    household_size: int = Field(default=1, ge=1, le=30)
    requested_support: str = Field(..., min_length=1, max_length=500)
    source: str = Field(default="staff")
    urgency: str = Field(default="Standard")
    urgency_indicators: List[str] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    referral_source: str = Field(default="", max_length=120)
    assigned_to: str = Field(default="", max_length=120)
    internal_notes: str = Field(default="", max_length=1000)

    @field_validator("source")
    @classmethod
    def _valid_source(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in VALID_INTAKE_SOURCES:
            raise ValueError(f"source must be one of {sorted(VALID_INTAKE_SOURCES)}.")
        return val

    @field_validator("urgency")
    @classmethod
    def _valid_urgency(cls, v: str) -> str:
        if v not in VALID_URGENCY_LEVELS:
            raise ValueError(f"urgency must be one of {sorted(VALID_URGENCY_LEVELS)}.")
        return v


class IntakeDraftCreate(BaseModel):
    household_id: Optional[int] = None
    applicant_name: str = Field(default="", max_length=120)
    household_size: int = Field(default=1, ge=1, le=30)
    requested_support: str = Field(default="", max_length=500)
    source: str = Field(default="staff")
    urgency: str = Field(default="Standard")
    urgency_indicators: List[str] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    referral_source: str = Field(default="", max_length=120)
    assigned_to: str = Field(default="", max_length=120)
    internal_notes: str = Field(default="", max_length=1000)

    @field_validator("source")
    @classmethod
    def _valid_source(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in VALID_INTAKE_SOURCES:
            raise ValueError(f"source must be one of {sorted(VALID_INTAKE_SOURCES)}.")
        return val

    @field_validator("urgency")
    @classmethod
    def _valid_urgency(cls, v: str) -> str:
        if v not in VALID_URGENCY_LEVELS:
            raise ValueError(f"urgency must be one of {sorted(VALID_URGENCY_LEVELS)}.")
        return v


class IntakeUpdate(BaseModel):
    household_id: Optional[int] = None
    applicant_name: Optional[str] = Field(default=None, max_length=120)
    household_size: Optional[int] = Field(default=None, ge=1, le=30)
    requested_support: Optional[str] = Field(default=None, max_length=500)
    urgency: Optional[str] = None
    urgency_indicators: Optional[List[str]] = None
    missing_information: Optional[List[str]] = None
    referral_source: Optional[str] = Field(default=None, max_length=120)
    assigned_to: Optional[str] = Field(default=None, max_length=120)
    internal_notes: Optional[str] = Field(default=None, max_length=1000)
    finalize_draft: bool = False
    reason: str = Field(default="", max_length=300)

    @field_validator("urgency")
    @classmethod
    def _valid_urgency(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        if v not in VALID_URGENCY_LEVELS:
            raise ValueError(f"urgency must be one of {sorted(VALID_URGENCY_LEVELS)}.")
        return v


class IntakeTransitionIn(BaseModel):
    status: str
    reason: str = Field(default="", max_length=300)

    @field_validator("status")
    @classmethod
    def _valid_status(cls, v: str) -> str:
        if v not in VALID_INTAKE_STATUSES:
            raise ValueError(f"status must be one of {sorted(VALID_INTAKE_STATUSES)}.")
        return v


class PublicHouseholdIntakeIn(BaseModel):
    applicant_name: str = Field(..., min_length=1, max_length=120)
    household_size: int = Field(default=1, ge=1, le=30)
    requested_support: str = Field(..., min_length=1, max_length=500)
    contact_preference: str = Field(default="phone")
    preferred_language: str = Field(default="English", max_length=60)
    accessibility_needs: str = Field(default="", max_length=500)
    urgency: str = Field(default="Standard")
    urgency_indicators: List[str] = Field(default_factory=list)
    referral_source: str = Field(default="", max_length=120)
    privacy_acknowledged: bool = False
    # Honeypot anti-spam field: must remain empty
    website: str = Field(default="", max_length=100)

    @field_validator("applicant_name", "requested_support")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("contact_preference")
    @classmethod
    def _valid_pref(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in VALID_CONTACT_PREFERENCES:
            raise ValueError(f"contact_preference must be one of {sorted(VALID_CONTACT_PREFERENCES)}.")
        return val

    @field_validator("urgency")
    @classmethod
    def _valid_urgency(cls, v: str) -> str:
        if v not in VALID_URGENCY_LEVELS:
            raise ValueError(f"urgency must be one of {sorted(VALID_URGENCY_LEVELS)}.")
        return v


# ---------------------------------------------------------------------------
# Household Endpoints
# ---------------------------------------------------------------------------


class HouseholdDuplicateCheckIn(BaseModel):
    primary_name: str = Field(..., min_length=1, max_length=160)
    household_size: int = Field(default=1, ge=1, le=30)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=160)

    @field_validator("primary_name")
    @classmethod
    def _clean_dup_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Primary name is required.")
        return cleaned


@router.post("/api/households/duplicate-check")
def check_household_duplicates(payload: HouseholdDuplicateCheckIn, request: Request):
    """Safe pre-create duplicate check using permitted matching fields without silent merging."""
    _require_role(request, STAFF_READ_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    phone_hash = _hash_contact("phone", payload.phone)
    email_hash = _hash_contact("email", payload.email)
    with m.connect() as c:
        duplicates = _find_potential_duplicates(
            c,
            org_id,
            payload.primary_name,
            payload.household_size,
            phone_hash,
            email_hash,
        )
    return {
        "duplicate_warning": len(duplicates) > 0,
        "potential_duplicates": duplicates,
        "auto_merged": False,
    }


@router.post("/api/households")
def create_household(payload: HouseholdCreate, request: Request):
    _require_role(request, STAFF_WRITE_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    phone_hash = _hash_contact("phone", payload.phone)
    email_hash = _hash_contact("email", payload.email)
    code = _new_code("HH")

    with m.connect() as c:
        duplicates = _find_potential_duplicates(
            c,
            org_id,
            payload.primary_name,
            payload.household_size,
            phone_hash,
            email_hash,
        )
        cur = c.execute(
            """INSERT INTO households(
                org_id,household_code,primary_name,household_size,phone_hash,email_hash,
                contact_preference,preferred_language,accessibility_needs,referral_source,
                notes,created_by,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                org_id,
                code,
                payload.primary_name,
                payload.household_size,
                phone_hash,
                email_hash,
                payload.contact_preference,
                payload.preferred_language.strip() or "English",
                payload.accessibility_needs.strip(),
                payload.referral_source.strip(),
                payload.notes.strip(),
                actor,
                now,
                now,
            ),
        )
        hh_id = cur.lastrowid
        _record_history(
            c,
            org_id,
            "household",
            hh_id,
            "created",
            {
                "primary_name": payload.primary_name,
                "household_size": payload.household_size,
                "contact_preference": payload.contact_preference,
                "preferred_language": payload.preferred_language.strip() or "English",
            },
            actor,
        )
        c.commit()
        row = c.execute(
            "SELECT * FROM households WHERE id = ? AND org_id = ?", (hh_id, org_id)
        ).fetchone()

    return {
        "household": dict(row),
        "duplicate_warning": len(duplicates) > 0,
        "potential_duplicates": duplicates,
        "auto_merged": False,
    }


@router.get("/api/households")
def list_households(
    request: Request,
    q: str = Query(default="", max_length=120),
    language: str = Query(default="", max_length=60),
    min_size: Optional[int] = Query(default=None, ge=1, le=30),
    max_size: Optional[int] = Query(default=None, ge=1, le=30),
):
    _require_role(request, STAFF_READ_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)

    clauses = ["org_id = ?"]
    params: List[Any] = [org_id]

    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(household_code LIKE ? OR primary_name LIKE ? OR preferred_language LIKE ? OR referral_source LIKE ?)"
        )
        params.extend([like, like, like, like])
    if language.strip():
        clauses.append("LOWER(preferred_language) = LOWER(?)")
        params.append(language.strip())
    if min_size is not None:
        clauses.append("household_size >= ?")
        params.append(min_size)
    if max_size is not None:
        clauses.append("household_size <= ?")
        params.append(max_size)

    sql = "SELECT * FROM households WHERE " + " AND ".join(clauses) + " ORDER BY id DESC"
    with m.connect() as c:
        rows = c.execute(sql, tuple(params)).fetchall()
    return {"households": [dict(r) for r in rows], "count": len(rows)}


@router.get("/api/households/{household_id}")
def get_household(household_id: int, request: Request):
    _require_role(request, STAFF_READ_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM households WHERE id = ? AND org_id = ?", (household_id, org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Household not found.")
        consents = c.execute(
            "SELECT * FROM household_consents WHERE household_id = ? AND org_id = ? ORDER BY id ASC",
            (household_id, org_id),
        ).fetchall()
        intakes = c.execute(
            "SELECT * FROM intake_records WHERE household_id = ? AND org_id = ? ORDER BY id DESC",
            (household_id, org_id),
        ).fetchall()
    return {
        "household": dict(row),
        "consents": [dict(x) for x in consents],
        "intakes": [_serialize_intake(x) for x in intakes],
    }


@router.patch("/api/households/{household_id}")
def update_household(household_id: int, payload: HouseholdUpdate, request: Request):
    _require_role(request, STAFF_WRITE_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM households WHERE id = ? AND org_id = ?", (household_id, org_id)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Household not found.")
        existing_dict = dict(existing)

        updates: Dict[str, Any] = {}
        changes: Dict[str, Any] = {}

        for field in (
            "primary_name",
            "household_size",
            "contact_preference",
            "preferred_language",
            "accessibility_needs",
            "referral_source",
            "notes",
        ):
            val = getattr(payload, field)
            if val is not None:
                cleaned = val.strip() if isinstance(val, str) else val
                if cleaned != existing_dict[field]:
                    updates[field] = cleaned
                    changes[field] = {"from": existing_dict[field], "to": cleaned}

        if payload.phone is not None:
            new_hash = _hash_contact("phone", payload.phone)
            if new_hash != existing_dict["phone_hash"]:
                updates["phone_hash"] = new_hash
                changes["phone_hash"] = {"updated": True}
        if payload.email is not None:
            new_hash = _hash_contact("email", payload.email)
            if new_hash != existing_dict["email_hash"]:
                updates["email_hash"] = new_hash
                changes["email_hash"] = {"updated": True}

        if updates:
            updates["updated_at"] = now
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            c.execute(
                f"UPDATE households SET {set_clause} WHERE id = ? AND org_id = ?",
                (*updates.values(), household_id, org_id),
            )
            _record_history(
                c,
                org_id,
                "household",
                household_id,
                "updated",
                changes,
                actor,
                reason=payload.reason,
            )
            c.commit()

        row = c.execute(
            "SELECT * FROM households WHERE id = ? AND org_id = ?", (household_id, org_id)
        ).fetchone()

    return {"household": dict(row), "changes": changes}


@router.post("/api/households/{household_id}/consents")
def record_household_consent(household_id: int, payload: ConsentRecordIn, request: Request):
    """Store channel-specific communication consent separately from contact preferences."""
    _require_role(request, STAFF_WRITE_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        hh = c.execute(
            "SELECT id FROM households WHERE id = ? AND org_id = ?", (household_id, org_id)
        ).fetchone()
        if not hh:
            raise HTTPException(status_code=404, detail="Household not found.")

        c.execute(
            """INSERT INTO household_consents(
                org_id,household_id,channel,purpose,status,consent_source,recorded_by,recorded_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(org_id,household_id,channel,purpose) DO UPDATE SET
                status=excluded.status,
                consent_source=excluded.consent_source,
                recorded_by=excluded.recorded_by,
                updated_at=excluded.updated_at""",
            (
                org_id,
                household_id,
                payload.channel,
                payload.purpose,
                payload.status,
                payload.consent_source.strip() or "staff_intake",
                actor,
                now,
                now,
            ),
        )
        _record_history(
            c,
            org_id,
            "household",
            household_id,
            "consent_recorded",
            {
                "channel": payload.channel,
                "purpose": payload.purpose,
                "status": payload.status,
            },
            actor,
            reason=payload.reason,
        )
        c.commit()
        row = c.execute(
            """SELECT * FROM household_consents
               WHERE org_id = ? AND household_id = ? AND channel = ? AND purpose = ?""",
            (org_id, household_id, payload.channel, payload.purpose),
        ).fetchone()
    return {"consent": dict(row)}


@router.get("/api/households/{household_id}/history")
def get_household_history(household_id: int, request: Request):
    _require_role(request, STAFF_READ_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        hh = c.execute(
            "SELECT id FROM households WHERE id = ? AND org_id = ?", (household_id, org_id)
        ).fetchone()
        if not hh:
            raise HTTPException(status_code=404, detail="Household not found.")
        rows = c.execute(
            """SELECT * FROM intake_history
               WHERE org_id = ? AND entity_type = 'household' AND entity_id = ?
               ORDER BY id ASC""",
            (org_id, household_id),
        ).fetchall()
    history = []
    for r in rows:
        item = dict(r)
        item["field_changes"] = json.loads(item["field_changes"] or "{}")
        history.append(item)
    return {"household_id": household_id, "history": history}


# ---------------------------------------------------------------------------
# Staff Intake & Draft Endpoints
# ---------------------------------------------------------------------------


@router.post("/api/intake")
def create_staff_intake(payload: IntakeCreate, request: Request):
    _require_role(request, STAFF_WRITE_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    ref = _new_code("INT")

    with m.connect() as c:
        if payload.household_id is not None:
            hh = c.execute(
                "SELECT id FROM households WHERE id = ? AND org_id = ?",
                (payload.household_id, org_id),
            ).fetchone()
            if not hh:
                raise HTTPException(status_code=404, detail="Linked household not found.")

        cur = c.execute(
            """INSERT INTO intake_records(
                org_id,ref,household_id,source,status,applicant_name,household_size,
                requested_support,urgency,urgency_indicators,missing_information,
                referral_source,assigned_to,internal_notes,is_draft,received_at,
                created_by,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?)""",
            (
                org_id,
                ref,
                payload.household_id,
                payload.source,
                "Received",
                payload.applicant_name.strip(),
                payload.household_size,
                payload.requested_support.strip(),
                payload.urgency,
                json.dumps(payload.urgency_indicators),
                json.dumps(payload.missing_information),
                payload.referral_source.strip(),
                payload.assigned_to.strip(),
                payload.internal_notes.strip(),
                now,
                actor,
                now,
                now,
            ),
        )
        intake_id = cur.lastrowid
        _record_history(
            c,
            org_id,
            "intake",
            intake_id,
            "created",
            {
                "status": "Received",
                "source": payload.source,
                "urgency": payload.urgency,
                "assigned_to": payload.assigned_to.strip(),
            },
            actor,
        )
        c.commit()
        row = c.execute(
            "SELECT * FROM intake_records WHERE id = ? AND org_id = ?", (intake_id, org_id)
        ).fetchone()
    return {"intake": _serialize_intake(row)}


@router.post("/api/intake/draft")
def create_intake_draft(payload: IntakeDraftCreate, request: Request):
    """Save an incomplete intake without losing work so staff can resume later."""
    _require_role(request, STAFF_WRITE_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    ref = _new_code("DRF")

    with m.connect() as c:
        cur = c.execute(
            """INSERT INTO intake_records(
                org_id,ref,household_id,source,status,applicant_name,household_size,
                requested_support,urgency,urgency_indicators,missing_information,
                referral_source,assigned_to,internal_notes,is_draft,received_at,
                created_by,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?)""",
            (
                org_id,
                ref,
                payload.household_id,
                payload.source,
                "Draft",
                payload.applicant_name.strip(),
                payload.household_size,
                payload.requested_support.strip(),
                payload.urgency,
                json.dumps(payload.urgency_indicators),
                json.dumps(payload.missing_information),
                payload.referral_source.strip(),
                payload.assigned_to.strip(),
                payload.internal_notes.strip(),
                now,
                actor,
                now,
                now,
            ),
        )
        intake_id = cur.lastrowid
        _record_history(
            c,
            org_id,
            "intake",
            intake_id,
            "draft_saved",
            {"status": "Draft", "missing_information": payload.missing_information},
            actor,
        )
        c.commit()
        row = c.execute(
            "SELECT * FROM intake_records WHERE id = ? AND org_id = ?", (intake_id, org_id)
        ).fetchone()
    return {"intake": _serialize_intake(row)}


@router.get("/api/intake")
def list_intakes(
    request: Request,
    status: str = Query(default="", max_length=40),
    urgency: str = Query(default="", max_length=40),
    source: str = Query(default="", max_length=40),
    assigned_to: str = Query(default="", max_length=120),
    is_draft: Optional[bool] = Query(default=None),
    q: str = Query(default="", max_length=120),
):
    _require_role(request, STAFF_READ_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)

    clauses = ["org_id = ?"]
    params: List[Any] = [org_id]

    if status.strip():
        clauses.append("status = ?")
        params.append(status.strip())
    if urgency.strip():
        clauses.append("urgency = ?")
        params.append(urgency.strip())
    if source.strip():
        clauses.append("source = ?")
        params.append(source.strip().lower())
    if assigned_to.strip():
        clauses.append("assigned_to = ?")
        params.append(assigned_to.strip())
    if is_draft is not None:
        clauses.append("is_draft = ?")
        params.append(1 if is_draft else 0)
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append(
            "(ref LIKE ? OR applicant_name LIKE ? OR requested_support LIKE ? OR referral_source LIKE ?)"
        )
        params.extend([like, like, like, like])

    sql = "SELECT * FROM intake_records WHERE " + " AND ".join(clauses) + " ORDER BY id DESC"
    with m.connect() as c:
        rows = c.execute(sql, tuple(params)).fetchall()
    return {"intakes": [_serialize_intake(r) for r in rows], "count": len(rows)}


@router.get("/api/intake/{intake_id}")
def get_intake(intake_id: int, request: Request):
    """Retrieve a single intake request with linked household summary, permitted transitions, and history."""
    _require_role(request, STAFF_READ_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM intake_records WHERE id = ? AND org_id = ?", (intake_id, org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Intake record not found.")
        intake = _serialize_intake(row)
        household = None
        if intake.get("household_id"):
            hh_row = c.execute(
                "SELECT id, household_code, primary_name, household_size, contact_preference, preferred_language FROM households WHERE id = ? AND org_id = ?",
                (intake["household_id"], org_id),
            ).fetchone()
            if hh_row:
                household = dict(hh_row)
        hist_rows = c.execute(
            "SELECT * FROM intake_history WHERE org_id = ? AND entity_type = 'intake' AND entity_id = ? ORDER BY id ASC",
            (org_id, intake_id),
        ).fetchall()
    permitted = sorted(PERMITTED_INTAKE_TRANSITIONS.get(intake["status"], frozenset()))
    history = []
    for h in hist_rows:
        item = dict(h)
        item["field_changes"] = json.loads(item.get("field_changes") or "{}")
        history.append(item)
    return {
        "intake": intake,
        "household": household,
        "permitted_transitions": permitted,
        "history": history,
    }


@router.patch("/api/intake/{intake_id}")
def update_intake(intake_id: int, payload: IntakeUpdate, request: Request):
    """Resume a draft or correct intake details while preserving auditable history."""
    _require_role(request, STAFF_WRITE_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM intake_records WHERE id = ? AND org_id = ?", (intake_id, org_id)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Intake record not found.")
        ex = _serialize_intake(existing)

        updates: Dict[str, Any] = {}
        changes: Dict[str, Any] = {}

        scalar_fields = (
            "household_id",
            "applicant_name",
            "household_size",
            "requested_support",
            "urgency",
            "referral_source",
            "assigned_to",
            "internal_notes",
        )
        for field in scalar_fields:
            val = getattr(payload, field)
            if val is not None:
                cleaned = val.strip() if isinstance(val, str) else val
                if cleaned != ex[field]:
                    updates[field] = cleaned
                    changes[field] = {"from": ex[field], "to": cleaned}

        for list_field in ("urgency_indicators", "missing_information"):
            val = getattr(payload, list_field)
            if val is not None and val != ex[list_field]:
                updates[list_field] = json.dumps(val)
                changes[list_field] = {"from": ex[list_field], "to": val}

        if payload.finalize_draft and ex["is_draft"]:
            final_name = updates.get("applicant_name", ex["applicant_name"]).strip()
            final_support = updates.get("requested_support", ex["requested_support"]).strip()
            if not final_name or not final_support:
                raise HTTPException(
                    status_code=422,
                    detail="Cannot finalize draft without applicant_name and requested_support.",
                )
            updates["is_draft"] = 0
            updates["status"] = "Received"
            changes["is_draft"] = {"from": True, "to": False}
            changes["status"] = {"from": ex["status"], "to": "Received"}

        if updates:
            updates["updated_at"] = now
            set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
            c.execute(
                f"UPDATE intake_records SET {set_clause} WHERE id = ? AND org_id = ?",
                (*updates.values(), intake_id, org_id),
            )
            action = "draft_finalized" if payload.finalize_draft and ex["is_draft"] else "updated"
            _record_history(
                c,
                org_id,
                "intake",
                intake_id,
                action,
                changes,
                actor,
                reason=payload.reason,
            )
            c.commit()

        row = c.execute(
            "SELECT * FROM intake_records WHERE id = ? AND org_id = ?", (intake_id, org_id)
        ).fetchone()
    return {"intake": _serialize_intake(row), "changes": changes}


@router.post("/api/intake/{intake_id}/transition")
def transition_intake_status(intake_id: int, payload: IntakeTransitionIn, request: Request):
    _require_role(request, STAFF_WRITE_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM intake_records WHERE id = ? AND org_id = ?", (intake_id, org_id)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Intake record not found.")

        current_status = existing["status"]
        target_status = payload.status
        allowed = PERMITTED_INTAKE_TRANSITIONS.get(current_status, frozenset())
        if target_status not in allowed:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Invalid intake status transition from '{current_status}' to '{target_status}'. "
                    f"Permitted: {sorted(allowed)}."
                ),
            )
        if current_status == "Closed" and not payload.reason.strip():
            raise HTTPException(
                status_code=422,
                detail="Reopening a closed intake requires a non-empty reason.",
            )

        is_draft = 0 if target_status != "Draft" else existing["is_draft"]
        c.execute(
            "UPDATE intake_records SET status = ?, is_draft = ?, updated_at = ? WHERE id = ? AND org_id = ?",
            (target_status, is_draft, now, intake_id, org_id),
        )
        _record_history(
            c,
            org_id,
            "intake",
            intake_id,
            "status_transition",
            {"status": {"from": current_status, "to": target_status}},
            actor,
            reason=payload.reason,
        )
        c.commit()
        row = c.execute(
            "SELECT * FROM intake_records WHERE id = ? AND org_id = ?", (intake_id, org_id)
        ).fetchone()
    return {"intake": _serialize_intake(row)}


@router.get("/api/intake/{intake_id}/history")
def get_intake_history(intake_id: int, request: Request):
    _require_role(request, STAFF_READ_ROLES)
    ensure_household_intake_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        existing = c.execute(
            "SELECT id FROM intake_records WHERE id = ? AND org_id = ?", (intake_id, org_id)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Intake record not found.")
        rows = c.execute(
            """SELECT * FROM intake_history
               WHERE org_id = ? AND entity_type = 'intake' AND entity_id = ?
               ORDER BY id ASC""",
            (org_id, intake_id),
        ).fetchall()
    history = []
    for r in rows:
        item = dict(r)
        item["field_changes"] = json.loads(item["field_changes"] or "{}")
        history.append(item)
    return {"intake_id": intake_id, "history": history}


# ---------------------------------------------------------------------------
# Public Intake Endpoints (Anti-abuse, No Household Enumeration)
# ---------------------------------------------------------------------------


@router.get("/api/public/intake/{org_slug}/disclosure")
def public_intake_disclosure(org_slug: str):
    m = _m()
    org = m._public_intake_org(org_slug)
    return {
        "organization": org["name"],
        "disclosure": PUBLIC_INTAKE_DISCLOSURE,
        "eligibility_promised": False,
        "required_fields": ["applicant_name", "household_size", "requested_support", "privacy_acknowledged"],
    }


@router.post("/api/public/intake/{org_slug}/household-request")
def submit_public_household_intake(
    org_slug: str, payload: PublicHouseholdIntakeIn, request: Request
):
    """Public intake path: validates inputs, resists spam/abuse, never exposes existing households."""
    m = _m()
    ensure_household_intake_tables()
    org = m._public_intake_org(org_slug)
    org_id = int(org["id"])

    if payload.website.strip():
        raise HTTPException(status_code=400, detail="Spam check failed.")
    if not payload.privacy_acknowledged:
        raise HTTPException(
            status_code=422,
            detail="You must acknowledge the privacy and non-guarantee disclosure before submitting.",
        )

    client_ip = (request.client.host if request.client else "unknown") or "unknown"
    rate_secret = m.PUBLIC_INTAKE_RATE_LIMIT_SECRET or "harborlight-development-only"
    bucket_hash = hashlib.sha256(
        f"household_public:{org_id}:{client_ip}:{rate_secret}".encode("utf-8")
    ).hexdigest()
    now_ts = time.time()
    now = m.stamp()
    ref = _new_code("INT")

    with m.connect() as c:
        existing_rl = c.execute(
            "SELECT window_started, submissions, blocked_until FROM public_intake_rate_limits WHERE bucket_hash = ?",
            (bucket_hash,),
        ).fetchone()
        if existing_rl:
            if existing_rl["blocked_until"] > now_ts:
                raise HTTPException(
                    status_code=429,
                    detail="Too many public intake submissions. Please try again later.",
                )
            if existing_rl["window_started"] + PUBLIC_INTAKE_WINDOW_SECONDS <= now_ts:
                c.execute(
                    "UPDATE public_intake_rate_limits SET window_started = ?, submissions = 1, blocked_until = 0 WHERE bucket_hash = ?",
                    (now_ts, bucket_hash),
                )
            else:
                new_count = int(existing_rl["submissions"]) + 1
                blocked_until = (
                    now_ts + PUBLIC_INTAKE_WINDOW_SECONDS
                    if new_count > PUBLIC_INTAKE_MAX_SUBMISSIONS
                    else 0
                )
                c.execute(
                    "UPDATE public_intake_rate_limits SET submissions = ?, blocked_until = ? WHERE bucket_hash = ?",
                    (new_count, blocked_until, bucket_hash),
                )
                if new_count > PUBLIC_INTAKE_MAX_SUBMISSIONS:
                    c.commit()
                    raise HTTPException(
                        status_code=429,
                        detail="Too many public intake submissions. Please try again later.",
                    )
        else:
            c.execute(
                "INSERT INTO public_intake_rate_limits(bucket_hash, window_started, submissions, blocked_until) VALUES(?,?,1,0)",
                (bucket_hash, now_ts),
            )

        cur = c.execute(
            """INSERT INTO intake_records(
                org_id,ref,household_id,source,status,applicant_name,household_size,
                requested_support,urgency,urgency_indicators,missing_information,
                referral_source,assigned_to,internal_notes,is_draft,received_at,
                created_by,created_at,updated_at
            ) VALUES(?,?,NULL,'public','Received',?,?,?,?,?,?,?,'','',0,?,'public',?,?)""",
            (
                org_id,
                ref,
                payload.applicant_name,
                payload.household_size,
                payload.requested_support,
                payload.urgency,
                json.dumps(payload.urgency_indicators),
                json.dumps([]),
                payload.referral_source.strip(),
                now,
                now,
                now,
            ),
        )
        intake_id = cur.lastrowid
        _record_history(
            c,
            org_id,
            "intake",
            intake_id,
            "public_submitted",
            {
                "status": "Received",
                "source": "public",
                "contact_preference": payload.contact_preference,
                "preferred_language": payload.preferred_language.strip() or "English",
            },
            "public",
        )
        c.commit()

    # Never expose existing household records or private data in the public response.
    return {
        "ok": True,
        "reference": ref,
        "status": "Received",
        "eligibility_promised": False,
        "message": (
            "Your request has been received for staff review. "
            "Submission does not guarantee eligibility or assistance."
        ),
    }
