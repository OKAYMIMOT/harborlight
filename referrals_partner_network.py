"""Harborlight PR 1.8 — 3.8 Referrals and partner network.

Provides:
- Community partner & resource directory with service categories, service area,
  contact method/details, operating hours, eligibility notes, verification date,
  and stale-directory reminders.
- Referral lifecycle tracking with explicit consent gating, follow-up dates,
  outcome recording, and immutable audit trail.
- Clear distinction between a referral being sent and confirmed service delivery:
  reports never count an unconfirmed referral as a completed service.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/referrals-network", tags=["referrals-partner-network"])

ALLOWED_CONTACT_METHODS = frozenset({"Phone", "Email", "Portal", "In person", "Fax", "Other"})
ALLOWED_CONSENT_METHODS = frozenset({"Written", "Verbal", "Digital", "Not required"})
WRITE_ROLES = frozenset({"Admin", "Coordinator", "Caseworker"})

REFERRAL_STATUSES = (
    "Draft",
    "Sent",
    "Acknowledged",
    "Accepted",
    "Declined",
    "No Response",
    "Service Confirmed",
    "Service Not Received",
    "Cancelled",
)

ALLOWED_REFERRAL_TRANSITIONS: Dict[str, frozenset[str]] = {
    "Draft": frozenset({"Sent", "Cancelled"}),
    "Sent": frozenset({"Acknowledged", "Accepted", "Declined", "No Response", "Service Confirmed", "Service Not Received", "Cancelled"}),
    "Acknowledged": frozenset({"Accepted", "Declined", "No Response", "Service Confirmed", "Service Not Received", "Cancelled"}),
    "Accepted": frozenset({"Service Confirmed", "Service Not Received", "Cancelled"}),
    "No Response": frozenset({"Sent", "Service Not Received", "Cancelled"}),
    "Declined": frozenset(),
    "Service Confirmed": frozenset(),
    "Service Not Received": frozenset(),
    "Cancelled": frozenset(),
}

CLOSED_STATUSES = frozenset({"Declined", "Service Confirmed", "Service Not Received", "Cancelled"})


def _m():
    import main as m

    return m


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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
        return None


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


def _require_role(request: Request, *, write: bool = False) -> None:
    m = _m()
    if getattr(m, "AUTH_DISABLED", False):
        return
    u = getattr(request.state, "user", None)
    if not isinstance(u, dict):
        raise HTTPException(status_code=401, detail="Authentication required.")
    role = str(u.get("role") or "")
    if write and role not in WRITE_ROLES:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized to modify partner directory or referral records.",
        )


def ensure_referrals_partner_tables() -> None:
    """Create partner directory, referrals, and audit tables if they do not exist."""
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS community_partners (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                service_categories_json TEXT NOT NULL DEFAULT '[]',
                service_area TEXT NOT NULL DEFAULT '',
                contact_name TEXT NOT NULL DEFAULT '',
                contact_method TEXT NOT NULL DEFAULT 'Phone',
                contact_email TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                website TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                operating_hours TEXT NOT NULL DEFAULT '',
                eligibility_notes TEXT NOT NULL DEFAULT '',
                referral_instructions TEXT NOT NULL DEFAULT '',
                requires_consent INTEGER NOT NULL DEFAULT 1,
                last_verified_at TEXT,
                verified_by TEXT NOT NULL DEFAULT '',
                stale_after_days INTEGER NOT NULL DEFAULT 90,
                active INTEGER NOT NULL DEFAULT 1,
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS partner_referrals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                partner_id INTEGER NOT NULL,
                request_id INTEGER,
                household_id INTEGER,
                household_name TEXT NOT NULL DEFAULT '',
                service_category TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Draft',
                referral_method TEXT NOT NULL DEFAULT '',
                consent_required INTEGER NOT NULL DEFAULT 1,
                consent_granted INTEGER NOT NULL DEFAULT 0,
                consent_method TEXT NOT NULL DEFAULT '',
                consent_recorded_at TEXT,
                consent_recorded_by TEXT NOT NULL DEFAULT '',
                consent_notes TEXT NOT NULL DEFAULT '',
                follow_up_date TEXT,
                follow_up_notes TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                outcome TEXT NOT NULL DEFAULT '',
                outcome_recorded_at TEXT,
                outcome_recorded_by TEXT NOT NULL DEFAULT '',
                sent_at TEXT,
                acknowledged_at TEXT,
                accepted_at TEXT,
                service_confirmed_at TEXT,
                closed_at TEXT,
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(partner_id) REFERENCES community_partners(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS partner_referral_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                referral_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                from_status TEXT NOT NULL DEFAULT '',
                to_status TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT '',
                reason TEXT NOT NULL DEFAULT '',
                details_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY(referral_id) REFERENCES partner_referrals(id)
            )
            """
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_community_partners_org ON community_partners(org_id, active)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_partner_referrals_org_status ON partner_referrals(org_id, status)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_partner_referrals_followup ON partner_referrals(org_id, follow_up_date)"
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_partner_referral_audit_ref ON partner_referral_audit(org_id, referral_id)"
        )


def _record_audit(
    c: Any,
    *,
    org_id: int,
    referral_id: int,
    event_type: str,
    actor: str,
    from_status: str = "",
    to_status: str = "",
    reason: str = "",
    details: Optional[Dict[str, Any]] = None,
) -> None:
    c.execute(
        """
        INSERT INTO partner_referral_audit
            (org_id, referral_id, event_type, from_status, to_status, actor, reason, details_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id,
            referral_id,
            event_type,
            from_status,
            to_status,
            actor,
            reason,
            json.dumps(details or {}, sort_keys=True),
            _now_iso(),
        ),
    )


def _serialize_partner(row: Any, *, now_dt: Optional[datetime] = None) -> Dict[str, Any]:
    d = dict(row)
    now_dt = now_dt or datetime.now(timezone.utc)
    try:
        categories = json.loads(d.get("service_categories_json") or "[]")
        if not isinstance(categories, list):
            categories = []
    except Exception:
        categories = []

    last_verified_at = d.get("last_verified_at")
    stale_after_days = int(d.get("stale_after_days") or 90)
    verified_dt = _parse_iso(last_verified_at)
    if verified_dt is None:
        days_since_verified: Optional[int] = None
        is_stale = True
        stale_reason = "never_verified"
    else:
        days_since_verified = max(0, (now_dt - verified_dt).days)
        is_stale = days_since_verified >= stale_after_days
        stale_reason = "overdue" if is_stale else "current"

    return {
        "id": d["id"],
        "org_id": d["org_id"],
        "name": d["name"],
        "service_categories": categories,
        "service_area": d["service_area"],
        "contact_name": d["contact_name"],
        "contact_method": d["contact_method"],
        "contact_email": d["contact_email"],
        "phone": d["phone"],
        "website": d["website"],
        "address": d["address"],
        "operating_hours": d["operating_hours"],
        "eligibility_notes": d["eligibility_notes"],
        "referral_instructions": d["referral_instructions"],
        "requires_consent": bool(d["requires_consent"]),
        "last_verified_at": last_verified_at,
        "verified_by": d["verified_by"],
        "stale_after_days": stale_after_days,
        "days_since_verified": days_since_verified,
        "is_stale": is_stale,
        "stale_reason": stale_reason,
        "active": bool(d["active"]),
        "created_by": d["created_by"],
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


def _serialize_referral(row: Any, *, partner_name: Optional[str] = None) -> Dict[str, Any]:
    d = dict(row)
    status = d["status"]
    referral_sent = bool(d.get("sent_at"))
    service_delivery_confirmed = status == "Service Confirmed" and bool(d.get("service_confirmed_at"))
    return {
        "id": d["id"],
        "org_id": d["org_id"],
        "partner_id": d["partner_id"],
        "partner_name": partner_name if partner_name is not None else d.get("partner_name", ""),
        "request_id": d["request_id"],
        "household_id": d["household_id"],
        "household_name": d["household_name"],
        "service_category": d["service_category"],
        "status": status,
        "referral_sent": referral_sent,
        "service_delivery_confirmed": service_delivery_confirmed,
        "referral_method": d["referral_method"],
        "consent_required": bool(d["consent_required"]),
        "consent_granted": bool(d["consent_granted"]),
        "consent_method": d["consent_method"],
        "consent_recorded_at": d["consent_recorded_at"],
        "consent_recorded_by": d["consent_recorded_by"],
        "consent_notes": d["consent_notes"],
        "follow_up_date": d["follow_up_date"],
        "follow_up_notes": d["follow_up_notes"],
        "notes": d["notes"],
        "outcome": d["outcome"],
        "outcome_recorded_at": d["outcome_recorded_at"],
        "outcome_recorded_by": d["outcome_recorded_by"],
        "sent_at": d["sent_at"],
        "acknowledged_at": d["acknowledged_at"],
        "accepted_at": d["accepted_at"],
        "service_confirmed_at": d["service_confirmed_at"],
        "closed_at": d["closed_at"],
        "created_by": d["created_by"],
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class PartnerCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    service_categories: List[str] = Field(..., min_length=1)
    service_area: str = Field("", max_length=200)
    contact_name: str = Field("", max_length=120)
    contact_method: str = Field("Phone", max_length=40)
    contact_email: str = Field("", max_length=200)
    phone: str = Field("", max_length=60)
    website: str = Field("", max_length=300)
    address: str = Field("", max_length=300)
    operating_hours: str = Field("", max_length=200)
    eligibility_notes: str = Field("", max_length=1000)
    referral_instructions: str = Field("", max_length=1000)
    requires_consent: bool = True
    last_verified_at: Optional[str] = None
    stale_after_days: int = Field(90, ge=1, le=3650)
    active: bool = True


class PartnerUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    service_categories: Optional[List[str]] = None
    service_area: Optional[str] = Field(None, max_length=200)
    contact_name: Optional[str] = Field(None, max_length=120)
    contact_method: Optional[str] = Field(None, max_length=40)
    contact_email: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=60)
    website: Optional[str] = Field(None, max_length=300)
    address: Optional[str] = Field(None, max_length=300)
    operating_hours: Optional[str] = Field(None, max_length=200)
    eligibility_notes: Optional[str] = Field(None, max_length=1000)
    referral_instructions: Optional[str] = Field(None, max_length=1000)
    requires_consent: Optional[bool] = None
    stale_after_days: Optional[int] = Field(None, ge=1, le=3650)
    active: Optional[bool] = None


class PartnerVerifyPayload(BaseModel):
    verified_at: Optional[str] = None
    notes: str = Field("", max_length=500)


class ReferralCreate(BaseModel):
    partner_id: int
    request_id: Optional[int] = None
    household_id: Optional[int] = None
    household_name: str = Field("", max_length=200)
    service_category: str = Field("", max_length=120)
    referral_method: str = Field("", max_length=40)
    consent_required: Optional[bool] = None
    consent_granted: bool = False
    consent_method: str = Field("", max_length=40)
    consent_notes: str = Field("", max_length=500)
    follow_up_date: Optional[str] = None
    follow_up_notes: str = Field("", max_length=500)
    notes: str = Field("", max_length=2000)


class ReferralConsentPayload(BaseModel):
    consent_granted: bool
    consent_method: str = Field("Written", max_length=40)
    consent_notes: str = Field("", max_length=500)


class ReferralStatusTransition(BaseModel):
    status: str
    reason: str = Field("", max_length=500)
    outcome: Optional[str] = Field(None, max_length=1000)
    follow_up_date: Optional[str] = None
    follow_up_notes: Optional[str] = Field(None, max_length=500)


class ReferralFollowUpUpdate(BaseModel):
    follow_up_date: Optional[str] = None
    follow_up_notes: str = Field("", max_length=500)
    outcome: Optional[str] = Field(None, max_length=1000)


# ---------------------------------------------------------------------------
# Partner Directory endpoints
# ---------------------------------------------------------------------------


@router.post("/partners", status_code=201)
def create_partner(payload: PartnerCreate, request: Request) -> Dict[str, Any]:
    _require_role(request, write=True)
    ensure_referrals_partner_tables()
    if payload.contact_method not in ALLOWED_CONTACT_METHODS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid contact_method '{payload.contact_method}'. Allowed: {sorted(ALLOWED_CONTACT_METHODS)}",
        )
    categories = [c.strip() for c in payload.service_categories if c and c.strip()]
    if not categories:
        raise HTTPException(status_code=400, detail="At least one non-empty service category is required.")

    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    verified_at = payload.last_verified_at
    verified_by = actor if verified_at else ""

    m = _m()
    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO community_partners (
                org_id, name, service_categories_json, service_area,
                contact_name, contact_method, contact_email, phone, website, address,
                operating_hours, eligibility_notes, referral_instructions,
                requires_consent, last_verified_at, verified_by, stale_after_days,
                active, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                payload.name.strip(),
                json.dumps(categories),
                payload.service_area.strip(),
                payload.contact_name.strip(),
                payload.contact_method,
                payload.contact_email.strip(),
                payload.phone.strip(),
                payload.website.strip(),
                payload.address.strip(),
                payload.operating_hours.strip(),
                payload.eligibility_notes.strip(),
                payload.referral_instructions.strip(),
                1 if payload.requires_consent else 0,
                verified_at,
                verified_by,
                payload.stale_after_days,
                1 if payload.active else 0,
                actor,
                now,
                now,
            ),
        )
        pid = cur.lastrowid
        row = c.execute(
            "SELECT * FROM community_partners WHERE id=? AND org_id=?", (pid, org_id)
        ).fetchone()
    return _serialize_partner(row)


@router.get("/partners")
def list_partners(
    request: Request,
    service_category: Optional[str] = Query(None),
    service_area: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    active_only: bool = Query(True),
    stale_only: bool = Query(False),
) -> Dict[str, Any]:
    _require_role(request, write=False)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        if active_only:
            rows = c.execute(
                "SELECT * FROM community_partners WHERE org_id=? AND active=1 ORDER BY name ASC",
                (org_id,),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT * FROM community_partners WHERE org_id=? ORDER BY name ASC",
                (org_id,),
            ).fetchall()

    now_dt = datetime.now(timezone.utc)
    items = [_serialize_partner(r, now_dt=now_dt) for r in rows]

    if service_category:
        cat_l = service_category.strip().lower()
        items = [
            p for p in items if any(cat_l in c.lower() for c in p["service_categories"])
        ]
    if service_area:
        area_l = service_area.strip().lower()
        items = [p for p in items if area_l in p["service_area"].lower()]
    if q:
        ql = q.strip().lower()
        items = [
            p
            for p in items
            if ql in p["name"].lower()
            or ql in p["eligibility_notes"].lower()
            or ql in p["service_area"].lower()
            or any(ql in c.lower() for c in p["service_categories"])
        ]
    if stale_only:
        items = [p for p in items if p["is_stale"]]

    return {"partners": items, "count": len(items)}


@router.get("/partners/stale")
def list_stale_partners(
    request: Request,
    max_age_days: Optional[int] = Query(None, ge=1, le=3650),
) -> Dict[str, Any]:
    """Return stale-directory reminders for active partners needing re-verification."""
    _require_role(request, write=False)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = c.execute(
            "SELECT * FROM community_partners WHERE org_id=? AND active=1 ORDER BY name ASC",
            (org_id,),
        ).fetchall()

    now_dt = datetime.now(timezone.utc)
    reminders: List[Dict[str, Any]] = []
    for r in rows:
        p = _serialize_partner(r, now_dt=now_dt)
        threshold = max_age_days if max_age_days is not None else p["stale_after_days"]
        is_stale = p["days_since_verified"] is None or p["days_since_verified"] >= threshold
        if is_stale:
            reminders.append(
                {
                    "partner_id": p["id"],
                    "name": p["name"],
                    "service_categories": p["service_categories"],
                    "last_verified_at": p["last_verified_at"],
                    "days_since_verified": p["days_since_verified"],
                    "stale_after_days": threshold,
                    "reminder_level": "never_verified" if p["days_since_verified"] is None else "overdue",
                }
            )
    return {"reminders": reminders, "count": len(reminders)}


@router.get("/partners/{partner_id}")
def get_partner(partner_id: int, request: Request) -> Dict[str, Any]:
    _require_role(request, write=False)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM community_partners WHERE id=? AND org_id=?",
            (partner_id, org_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Partner not found.")
    return _serialize_partner(row)


@router.patch("/partners/{partner_id}")
def update_partner(partner_id: int, payload: PartnerUpdate, request: Request) -> Dict[str, Any]:
    _require_role(request, write=True)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    m = _m()

    updates: Dict[str, Any] = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip()
    if payload.service_categories is not None:
        cats = [c.strip() for c in payload.service_categories if c and c.strip()]
        if not cats:
            raise HTTPException(status_code=400, detail="service_categories cannot be empty.")
        updates["service_categories_json"] = json.dumps(cats)
    if payload.service_area is not None:
        updates["service_area"] = payload.service_area.strip()
    if payload.contact_name is not None:
        updates["contact_name"] = payload.contact_name.strip()
    if payload.contact_method is not None:
        if payload.contact_method not in ALLOWED_CONTACT_METHODS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid contact_method '{payload.contact_method}'.",
            )
        updates["contact_method"] = payload.contact_method
    if payload.contact_email is not None:
        updates["contact_email"] = payload.contact_email.strip()
    if payload.phone is not None:
        updates["phone"] = payload.phone.strip()
    if payload.website is not None:
        updates["website"] = payload.website.strip()
    if payload.address is not None:
        updates["address"] = payload.address.strip()
    if payload.operating_hours is not None:
        updates["operating_hours"] = payload.operating_hours.strip()
    if payload.eligibility_notes is not None:
        updates["eligibility_notes"] = payload.eligibility_notes.strip()
    if payload.referral_instructions is not None:
        updates["referral_instructions"] = payload.referral_instructions.strip()
    if payload.requires_consent is not None:
        updates["requires_consent"] = 1 if payload.requires_consent else 0
    if payload.stale_after_days is not None:
        updates["stale_after_days"] = payload.stale_after_days
    if payload.active is not None:
        updates["active"] = 1 if payload.active else 0

    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM community_partners WHERE id=? AND org_id=?",
            (partner_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Partner not found.")
        if updates:
            updates["updated_at"] = _now_iso()
            set_clause = ", ".join(f"{k}=?" for k in updates.keys())
            params = list(updates.values()) + [partner_id, org_id]
            c.execute(
                f"UPDATE community_partners SET {set_clause} WHERE id=? AND org_id=?",
                params,
            )
        row = c.execute(
            "SELECT * FROM community_partners WHERE id=? AND org_id=?",
            (partner_id, org_id),
        ).fetchone()
    return _serialize_partner(row)


@router.post("/partners/{partner_id}/verify")
def verify_partner(
    partner_id: int, payload: PartnerVerifyPayload, request: Request
) -> Dict[str, Any]:
    _require_role(request, write=True)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    verified_at = payload.verified_at or now
    if _parse_iso(verified_at) is None:
        raise HTTPException(status_code=400, detail="verified_at must be a valid ISO timestamp.")

    m = _m()
    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM community_partners WHERE id=? AND org_id=?",
            (partner_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Partner not found.")
        c.execute(
            """
            UPDATE community_partners
            SET last_verified_at=?, verified_by=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (verified_at, actor, now, partner_id, org_id),
        )
        row = c.execute(
            "SELECT * FROM community_partners WHERE id=? AND org_id=?",
            (partner_id, org_id),
        ).fetchone()
    return _serialize_partner(row)


# ---------------------------------------------------------------------------
# Referrals endpoints
# ---------------------------------------------------------------------------


@router.post("/referrals", status_code=201)
def create_referral(payload: ReferralCreate, request: Request) -> Dict[str, Any]:
    _require_role(request, write=True)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()

    if payload.consent_method and payload.consent_method not in ALLOWED_CONSENT_METHODS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid consent_method '{payload.consent_method}'. Allowed: {sorted(ALLOWED_CONSENT_METHODS)}",
        )

    m = _m()
    with m.connect() as c:
        partner = c.execute(
            "SELECT * FROM community_partners WHERE id=? AND org_id=?",
            (payload.partner_id, org_id),
        ).fetchone()
        if not partner:
            raise HTTPException(status_code=404, detail="Partner not found.")
        if not partner["active"]:
            raise HTTPException(status_code=400, detail="Cannot create referral for an inactive partner.")

        consent_required = (
            bool(partner["requires_consent"])
            if payload.consent_required is None
            else bool(payload.consent_required)
        )
        consent_granted = bool(payload.consent_granted)
        consent_recorded_at = now if consent_granted else None
        consent_recorded_by = actor if consent_granted else ""
        consent_method = payload.consent_method or ("Written" if consent_granted else "")
        referral_method = payload.referral_method.strip() or partner["contact_method"]

        cur = c.execute(
            """
            INSERT INTO partner_referrals (
                org_id, partner_id, request_id, household_id, household_name,
                service_category, status, referral_method,
                consent_required, consent_granted, consent_method,
                consent_recorded_at, consent_recorded_by, consent_notes,
                follow_up_date, follow_up_notes, notes,
                created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'Draft', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                payload.partner_id,
                payload.request_id,
                payload.household_id,
                payload.household_name.strip(),
                payload.service_category.strip(),
                referral_method,
                1 if consent_required else 0,
                1 if consent_granted else 0,
                consent_method,
                consent_recorded_at,
                consent_recorded_by,
                payload.consent_notes.strip(),
                payload.follow_up_date,
                payload.follow_up_notes.strip(),
                payload.notes.strip(),
                actor,
                now,
                now,
            ),
        )
        rid = cur.lastrowid
        _record_audit(
            c,
            org_id=org_id,
            referral_id=rid,
            event_type="created",
            actor=actor,
            to_status="Draft",
            details={
                "partner_id": payload.partner_id,
                "consent_required": consent_required,
                "consent_granted": consent_granted,
            },
        )
        row = c.execute(
            """
            SELECT r.*, p.name AS partner_name
            FROM partner_referrals r
            JOIN community_partners p ON p.id = r.partner_id
            WHERE r.id=? AND r.org_id=?
            """,
            (rid, org_id),
        ).fetchone()
    return _serialize_referral(row)


@router.get("/referrals")
def list_referrals(
    request: Request,
    status: Optional[str] = Query(None),
    partner_id: Optional[int] = Query(None),
    request_id: Optional[int] = Query(None),
    household_id: Optional[int] = Query(None),
    service_confirmed_only: bool = Query(False),
) -> Dict[str, Any]:
    _require_role(request, write=False)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    clauses = ["r.org_id=?"]
    params: List[Any] = [org_id]
    if status:
        clauses.append("r.status=?")
        params.append(status)
    if partner_id is not None:
        clauses.append("r.partner_id=?")
        params.append(partner_id)
    if request_id is not None:
        clauses.append("r.request_id=?")
        params.append(request_id)
    if household_id is not None:
        clauses.append("r.household_id=?")
        params.append(household_id)
    if service_confirmed_only:
        clauses.append("r.status='Service Confirmed'")

    where = " AND ".join(clauses)
    m = _m()
    with m.connect() as c:
        rows = c.execute(
            f"""
            SELECT r.*, p.name AS partner_name
            FROM partner_referrals r
            JOIN community_partners p ON p.id = r.partner_id
            WHERE {where}
            ORDER BY r.id DESC
            """,
            params,
        ).fetchall()
    items = [_serialize_referral(r) for r in rows]
    return {"referrals": items, "count": len(items)}


@router.get("/referrals/follow-ups")
def list_follow_ups(
    request: Request,
    overdue_only: bool = Query(False),
) -> Dict[str, Any]:
    _require_role(request, write=False)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    now_dt = datetime.now(timezone.utc)
    m = _m()
    with m.connect() as c:
        rows = c.execute(
            """
            SELECT r.*, p.name AS partner_name
            FROM partner_referrals r
            JOIN community_partners p ON p.id = r.partner_id
            WHERE r.org_id=?
              AND r.follow_up_date IS NOT NULL
              AND r.follow_up_date != ''
              AND r.status NOT IN ('Declined', 'Service Confirmed', 'Service Not Received', 'Cancelled')
            ORDER BY r.follow_up_date ASC
            """,
            (org_id,),
        ).fetchall()

    items: List[Dict[str, Any]] = []
    for r in rows:
        item = _serialize_referral(r)
        fu_dt = _parse_iso(item["follow_up_date"])
        is_overdue = fu_dt is not None and fu_dt < now_dt
        item["is_overdue"] = is_overdue
        if overdue_only and not is_overdue:
            continue
        items.append(item)
    return {"follow_ups": items, "count": len(items)}


@router.get("/referrals/{referral_id}")
def get_referral(referral_id: int, request: Request) -> Dict[str, Any]:
    _require_role(request, write=False)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            """
            SELECT r.*, p.name AS partner_name
            FROM partner_referrals r
            JOIN community_partners p ON p.id = r.partner_id
            WHERE r.id=? AND r.org_id=?
            """,
            (referral_id, org_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Referral not found.")
    return _serialize_referral(row)


@router.post("/referrals/{referral_id}/consent")
def record_referral_consent(
    referral_id: int, payload: ReferralConsentPayload, request: Request
) -> Dict[str, Any]:
    _require_role(request, write=True)
    ensure_referrals_partner_tables()
    if payload.consent_method not in ALLOWED_CONSENT_METHODS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid consent_method '{payload.consent_method}'.",
        )
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()
    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM partner_referrals WHERE id=? AND org_id=?",
            (referral_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Referral not found.")

        c.execute(
            """
            UPDATE partner_referrals
            SET consent_granted=?, consent_method=?, consent_recorded_at=?,
                consent_recorded_by=?, consent_notes=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (
                1 if payload.consent_granted else 0,
                payload.consent_method,
                now,
                actor,
                payload.consent_notes.strip(),
                now,
                referral_id,
                org_id,
            ),
        )
        _record_audit(
            c,
            org_id=org_id,
            referral_id=referral_id,
            event_type="consent_updated",
            actor=actor,
            from_status=existing["status"],
            to_status=existing["status"],
            details={
                "consent_granted": payload.consent_granted,
                "consent_method": payload.consent_method,
            },
        )
        row = c.execute(
            """
            SELECT r.*, p.name AS partner_name
            FROM partner_referrals r
            JOIN community_partners p ON p.id = r.partner_id
            WHERE r.id=? AND r.org_id=?
            """,
            (referral_id, org_id),
        ).fetchone()
    return _serialize_referral(row)


@router.post("/referrals/{referral_id}/transition")
def transition_referral_status(
    referral_id: int, payload: ReferralStatusTransition, request: Request
) -> Dict[str, Any]:
    _require_role(request, write=True)
    ensure_referrals_partner_tables()
    target = payload.status
    if target not in REFERRAL_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{target}'. Allowed: {list(REFERRAL_STATUSES)}",
        )

    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()
    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM partner_referrals WHERE id=? AND org_id=?",
            (referral_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Referral not found.")

        current = existing["status"]
        allowed = ALLOWED_REFERRAL_TRANSITIONS.get(current, frozenset())
        if target not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid transition from '{current}' to '{target}'. Allowed: {sorted(allowed)}",
            )

        # Enforce consent gate before sending a referral
        if target == "Sent" and bool(existing["consent_required"]) and not bool(existing["consent_granted"]):
            raise HTTPException(
                status_code=400,
                detail="Household consent is required before sending this referral.",
            )

        sent_at = existing["sent_at"]
        acknowledged_at = existing["acknowledged_at"]
        accepted_at = existing["accepted_at"]
        service_confirmed_at = existing["service_confirmed_at"]
        closed_at = existing["closed_at"]

        if target == "Sent":
            sent_at = now
        elif target == "Acknowledged":
            acknowledged_at = now
        elif target == "Accepted":
            accepted_at = now
        elif target == "Service Confirmed":
            service_confirmed_at = now
            closed_at = now
        elif target in CLOSED_STATUSES:
            closed_at = now

        outcome = existing["outcome"]
        outcome_recorded_at = existing["outcome_recorded_at"]
        outcome_recorded_by = existing["outcome_recorded_by"]
        if payload.outcome is not None:
            outcome = payload.outcome.strip()
            outcome_recorded_at = now
            outcome_recorded_by = actor

        follow_up_date = (
            payload.follow_up_date if payload.follow_up_date is not None else existing["follow_up_date"]
        )
        follow_up_notes = (
            payload.follow_up_notes.strip()
            if payload.follow_up_notes is not None
            else existing["follow_up_notes"]
        )

        c.execute(
            """
            UPDATE partner_referrals
            SET status=?, sent_at=?, acknowledged_at=?, accepted_at=?,
                service_confirmed_at=?, closed_at=?,
                outcome=?, outcome_recorded_at=?, outcome_recorded_by=?,
                follow_up_date=?, follow_up_notes=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (
                target,
                sent_at,
                acknowledged_at,
                accepted_at,
                service_confirmed_at,
                closed_at,
                outcome,
                outcome_recorded_at,
                outcome_recorded_by,
                follow_up_date,
                follow_up_notes,
                now,
                referral_id,
                org_id,
            ),
        )
        _record_audit(
            c,
            org_id=org_id,
            referral_id=referral_id,
            event_type="status_transition",
            actor=actor,
            from_status=current,
            to_status=target,
            reason=payload.reason.strip(),
            details={"outcome": outcome} if payload.outcome is not None else {},
        )
        row = c.execute(
            """
            SELECT r.*, p.name AS partner_name
            FROM partner_referrals r
            JOIN community_partners p ON p.id = r.partner_id
            WHERE r.id=? AND r.org_id=?
            """,
            (referral_id, org_id),
        ).fetchone()
    return _serialize_referral(row)


@router.patch("/referrals/{referral_id}/follow-up")
def update_referral_follow_up(
    referral_id: int, payload: ReferralFollowUpUpdate, request: Request
) -> Dict[str, Any]:
    _require_role(request, write=True)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()
    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM partner_referrals WHERE id=? AND org_id=?",
            (referral_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Referral not found.")

        outcome = existing["outcome"]
        outcome_recorded_at = existing["outcome_recorded_at"]
        outcome_recorded_by = existing["outcome_recorded_by"]
        if payload.outcome is not None:
            outcome = payload.outcome.strip()
            outcome_recorded_at = now
            outcome_recorded_by = actor

        c.execute(
            """
            UPDATE partner_referrals
            SET follow_up_date=?, follow_up_notes=?, outcome=?,
                outcome_recorded_at=?, outcome_recorded_by=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (
                payload.follow_up_date if payload.follow_up_date is not None else existing["follow_up_date"],
                payload.follow_up_notes.strip(),
                outcome,
                outcome_recorded_at,
                outcome_recorded_by,
                now,
                referral_id,
                org_id,
            ),
        )
        _record_audit(
            c,
            org_id=org_id,
            referral_id=referral_id,
            event_type="follow_up_updated",
            actor=actor,
            from_status=existing["status"],
            to_status=existing["status"],
            details={
                "follow_up_date": payload.follow_up_date,
                "outcome_updated": payload.outcome is not None,
            },
        )
        row = c.execute(
            """
            SELECT r.*, p.name AS partner_name
            FROM partner_referrals r
            JOIN community_partners p ON p.id = r.partner_id
            WHERE r.id=? AND r.org_id=?
            """,
            (referral_id, org_id),
        ).fetchone()
    return _serialize_referral(row)


@router.get("/referrals/{referral_id}/audit")
def get_referral_audit(referral_id: int, request: Request) -> Dict[str, Any]:
    _require_role(request, write=False)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        existing = c.execute(
            "SELECT id FROM partner_referrals WHERE id=? AND org_id=?",
            (referral_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Referral not found.")
        rows = c.execute(
            """
            SELECT * FROM partner_referral_audit
            WHERE referral_id=? AND org_id=?
            ORDER BY id ASC
            """,
            (referral_id, org_id),
        ).fetchall()
    events = []
    for r in rows:
        d = dict(r)
        try:
            d["details"] = json.loads(d.pop("details_json", "{}"))
        except Exception:
            d["details"] = {}
        events.append(d)
    return {"referral_id": referral_id, "events": events, "count": len(events)}


# ---------------------------------------------------------------------------
# Reporting / Summary endpoint
# ---------------------------------------------------------------------------


@router.get("/summary")
def referrals_network_summary(request: Request) -> Dict[str, Any]:
    """Operational summary that strictly separates referrals sent from confirmed service delivery."""
    _require_role(request, write=False)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    now_dt = datetime.now(timezone.utc)
    m = _m()
    with m.connect() as c:
        partner_rows = c.execute(
            "SELECT * FROM community_partners WHERE org_id=? AND active=1",
            (org_id,),
        ).fetchall()
        referral_rows = c.execute(
            "SELECT * FROM partner_referrals WHERE org_id=?",
            (org_id,),
        ).fetchall()

    stale_partners_count = sum(
        1 for r in partner_rows if _serialize_partner(r, now_dt=now_dt)["is_stale"]
    )

    by_status: Dict[str, int] = {}
    by_category: Dict[str, int] = {}
    referrals_sent = 0
    confirmed_services_delivered = 0
    unconfirmed_sent_referrals = 0
    overdue_followups_count = 0

    for r in referral_rows:
        st = r["status"]
        by_status[st] = by_status.get(st, 0) + 1
        cat = r["service_category"] or "Uncategorized"
        by_category[cat] = by_category.get(cat, 0) + 1

        if r["sent_at"]:
            referrals_sent += 1
        if st == "Service Confirmed" and r["service_confirmed_at"]:
            confirmed_services_delivered += 1
        elif r["sent_at"] and st not in CLOSED_STATUSES:
            unconfirmed_sent_referrals += 1

        if r["follow_up_date"] and st not in CLOSED_STATUSES:
            fu_dt = _parse_iso(r["follow_up_date"])
            if fu_dt is not None and fu_dt < now_dt:
                overdue_followups_count += 1

    return {
        "active_partners_count": len(partner_rows),
        "stale_partners_count": stale_partners_count,
        "total_referrals": len(referral_rows),
        "referrals_sent": referrals_sent,
        "confirmed_services_delivered": confirmed_services_delivered,
        "unconfirmed_sent_referrals": unconfirmed_sent_referrals,
        "overdue_followups_count": overdue_followups_count,
        "by_status": by_status,
        "by_category": by_category,
        "metric_definitions": {
            "referrals_sent": "Count of referrals transmitted to a partner (sent_at is recorded).",
            "confirmed_services_delivered": (
                "Count of referrals with status 'Service Confirmed' and confirmed delivery timestamp. "
                "Unconfirmed, sent, acknowledged, or accepted referrals are never counted as completed services."
            ),
            "unconfirmed_sent_referrals": "Sent referrals still open and awaiting confirmed service delivery.",
        },
    }
