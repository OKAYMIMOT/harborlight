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
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/referrals-network", tags=["referrals-partner-network"])
ui_router = APIRouter(tags=["referrals-partner-network-ui"])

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


# ---------------------------------------------------------------------------
# Dedicated Outcome Recording Endpoint (PR 1.24 / PR B9)
# ---------------------------------------------------------------------------


class ReferralOutcomePayload(BaseModel):
    outcome: str = Field(..., min_length=1, max_length=1000)
    confirm_service_delivered: bool = False
    reason: str = Field("", max_length=500)


@router.post("/referrals/{referral_id}/outcome")
def record_referral_outcome(
    referral_id: int,
    payload: ReferralOutcomePayload,
    request: Request,
) -> Dict[str, Any]:
    """Record or update an auditable outcome on a partner referral.

    When ``confirm_service_delivered=True``, transitions an eligible open referral
    to ``Service Confirmed`` (requiring that the referral was already sent).
    """
    _require_role(request, write=True)
    ensure_referrals_partner_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    outcome_text = payload.outcome.strip()
    if not outcome_text:
        raise HTTPException(status_code=422, detail="Outcome text must not be empty.")

    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM partner_referrals WHERE id=? AND org_id=?",
            (referral_id, org_id),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Referral not found.")

        old_status = existing["status"]
        new_status = old_status
        service_confirmed_at = existing["service_confirmed_at"]
        closed_at = existing["closed_at"]

        if payload.confirm_service_delivered and old_status != "Service Confirmed":
            if not existing["sent_at"]:
                raise HTTPException(
                    status_code=409,
                    detail="Cannot confirm service delivery before the referral has been sent.",
                )
            if "Service Confirmed" not in ALLOWED_REFERRAL_TRANSITIONS.get(old_status, frozenset()):
                raise HTTPException(
                    status_code=409,
                    detail=f"Cannot confirm service delivery from status '{old_status}'.",
                )
            new_status = "Service Confirmed"
            service_confirmed_at = now
            closed_at = now

        c.execute(
            """
            UPDATE partner_referrals
            SET status=?, outcome=?, outcome_recorded_at=?, outcome_recorded_by=?,
                service_confirmed_at=?, closed_at=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (
                new_status,
                outcome_text,
                now,
                actor,
                service_confirmed_at,
                closed_at,
                now,
                referral_id,
                org_id,
            ),
        )
        _record_audit(
            c,
            org_id=org_id,
            referral_id=referral_id,
            event_type="outcome_recorded",
            actor=actor,
            from_status=old_status,
            to_status=new_status,
            reason=payload.reason.strip() or "Outcome recorded",
            details={
                "outcome": outcome_text,
                "previous_outcome": existing["outcome"],
                "confirm_service_delivered": payload.confirm_service_delivered,
            },
        )
        row = c.execute(
            """
            SELECT r.*, p.name AS partner_name
            FROM partner_referrals r
            LEFT JOIN community_partners p ON p.id = r.partner_id
            WHERE r.id=? AND r.org_id=?
            """,
            (referral_id, org_id),
        ).fetchone()
    return _serialize_referral(row)


# ---------------------------------------------------------------------------
# Accessible Staff UI View (/referrals) — PR 1.24 / PR B9
# ---------------------------------------------------------------------------


_REFERRALS_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Community Partner Referrals — Harborlight</title>
  <style>
    :root {
      --bg: #F9F7F4;
      --surface: #FFFFFF;
      --primary: #1E3A5F;
      --primary-hover: #162B47;
      --text: #1F2937;
      --muted: #4B5563;
      --border: #E5E7EB;
      --green-bg: #DCFCE7;
      --green-text: #166534;
      --amber-bg: #FEF3C7;
      --amber-text: #92400E;
      --red-bg: #FEE2E2;
      --red-text: #991B1B;
      --blue-bg: #DBEAFE;
      --blue-text: #1E40AF;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .skip-link {
      position: absolute;
      left: -9999px;
      top: 0;
      background: var(--primary);
      color: #fff;
      padding: 0.5rem 1rem;
      z-index: 100;
    }
    .skip-link:focus { left: 0.5rem; top: 0.5rem; }
    header {
      background: var(--primary);
      color: #fff;
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 1rem;
    }
    header h1 { margin: 0; font-size: 1.35rem; }
    header nav a {
      color: #E5E7EB;
      text-decoration: none;
      margin-left: 1rem;
      font-size: 0.92rem;
    }
    header nav a:hover, header nav a:focus { color: #fff; text-decoration: underline; }
    main { max-width: 1200px; margin: 1.5rem auto; padding: 0 1.25rem 3rem; }
    .advisory {
      background: var(--amber-bg);
      color: var(--amber-text);
      border-left: 4px solid #D97706;
      padding: 0.85rem 1rem;
      border-radius: 6px;
      margin-bottom: 1.25rem;
      font-size: 0.93rem;
    }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 1rem;
      margin-bottom: 1.5rem;
    }
    .kpi-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 1rem;
    }
    .kpi-label { font-size: 0.82rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.03em; }
    .kpi-value { font-size: 1.85rem; font-weight: 700; font-variant-numeric: tabular-nums; margin-top: 0.25rem; color: var(--primary); }
    section.panel {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 1.25rem;
      margin-bottom: 1.5rem;
    }
    section.panel h2 { margin: 0 0 0.75rem; font-size: 1.1rem; color: var(--primary); }
    table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
    th, td { text-align: left; padding: 0.6rem 0.65rem; border-bottom: 1px solid var(--border); vertical-align: top; }
    th { font-size: 0.8rem; text-transform: uppercase; color: var(--muted); letter-spacing: 0.03em; }
    .pill {
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 600;
    }
    .pill-green { background: var(--green-bg); color: var(--green-text); }
    .pill-amber { background: var(--amber-bg); color: var(--amber-text); }
    .pill-red { background: var(--red-bg); color: var(--red-text); }
    .pill-blue { background: var(--blue-bg); color: var(--blue-text); }
    .btn {
      background: var(--primary);
      color: #fff;
      border: none;
      border-radius: 6px;
      padding: 0.45rem 0.85rem;
      cursor: pointer;
      font-size: 0.85rem;
    }
    .btn:hover { background: var(--primary-hover); }
    .btn-sm { padding: 0.25rem 0.55rem; font-size: 0.78rem; }
    .form-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 0.75rem;
      margin-bottom: 0.75rem;
    }
    label { display: flex; flex-direction: column; font-size: 0.83rem; color: var(--muted); gap: 0.25rem; }
    input, select {
      padding: 0.45rem 0.6rem;
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.9rem;
    }
    #status-region { margin-bottom: 1rem; font-size: 0.9rem; color: var(--primary); min-height: 1.25rem; }
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header role="banner">
    <h1>Harborlight — Community Partner Referrals</h1>
    <nav aria-label="Primary navigation">
      <a href="/">Dashboard</a>
      <a href="/food-inventory">Inventory</a>
      <a href="/food-safety">Food Safety</a>
      <a href="/referrals" aria-current="page">Partner Referrals</a>
    </nav>
  </header>
  <main id="main-content" role="main">
    <div class="advisory" role="note">
      <strong>Reporting Integrity:</strong> A referral being <em>sent</em> is strictly distinguished from a
      <em>confirmed service received</em>. Unconfirmed referrals are never counted as completed services in operational or director reports.
    </div>
    <div id="status-region" aria-live="polite">Loading partner directory and referrals...</div>

    <section aria-label="Referral summary metrics" class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Active Partners</div><div class="kpi-value" id="kpi-partners">0</div></div>
      <div class="kpi-card"><div class="kpi-label">Stale Directory Reminders</div><div class="kpi-value" id="kpi-stale">0</div></div>
      <div class="kpi-card"><div class="kpi-label">Referrals Sent</div><div class="kpi-value" id="kpi-sent">0</div></div>
      <div class="kpi-card"><div class="kpi-label">Confirmed Services</div><div class="kpi-value" id="kpi-confirmed">0</div></div>
      <div class="kpi-card"><div class="kpi-label">Unconfirmed Sent</div><div class="kpi-value" id="kpi-unconfirmed">0</div></div>
      <div class="kpi-card"><div class="kpi-label">Overdue Follow-Ups</div><div class="kpi-value" id="kpi-overdue">0</div></div>
    </section>

    <section class="panel" aria-labelledby="stale-heading">
      <h2 id="stale-heading">Stale-Directory Reminders</h2>
      <div id="stale-list">No stale partner records.</div>
    </section>

    <section class="panel" aria-labelledby="directory-heading">
      <h2 id="directory-heading">Community Partner Directory</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>Partner</th>
              <th>Categories</th>
              <th>Service Area</th>
              <th>Contact &amp; Hours</th>
              <th>Eligibility</th>
              <th>Verification</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody id="partners-tbody">
            <tr><td colspan="7">Loading...</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="panel" aria-labelledby="referrals-heading">
      <h2 id="referrals-heading">Partner Referrals &amp; Outcomes</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Household</th>
              <th>Partner</th>
              <th>Category</th>
              <th>Consent</th>
              <th>Status</th>
              <th>Sent vs Confirmed</th>
              <th>Follow-Up</th>
              <th>Outcome</th>
            </tr>
          </thead>
          <tbody id="referrals-tbody">
            <tr><td colspan="9">Loading...</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  </main>
  <script>
    async function loadReferralsDashboard() {
      const statusEl = document.getElementById("status-region");
      try {
        const [summaryRes, partnersRes, staleRes, referralsRes] = await Promise.all([
          fetch("/api/referrals-network/summary"),
          fetch("/api/referrals-network/partners"),
          fetch("/api/referrals-network/partners/stale"),
          fetch("/api/referrals-network/referrals")
        ]);
        const summary = await summaryRes.json();
        const partners = await partnersRes.json();
        const stale = await staleRes.json();
        const referrals = await referralsRes.json();

        document.getElementById("kpi-partners").textContent = summary.active_partners_count ?? 0;
        document.getElementById("kpi-stale").textContent = summary.stale_partners_count ?? 0;
        document.getElementById("kpi-sent").textContent = summary.referrals_sent ?? 0;
        document.getElementById("kpi-confirmed").textContent = summary.confirmed_services_delivered ?? 0;
        document.getElementById("kpi-unconfirmed").textContent = summary.unconfirmed_sent_referrals ?? 0;
        document.getElementById("kpi-overdue").textContent = summary.overdue_followups_count ?? 0;

        const staleEl = document.getElementById("stale-list");
        const staleItems = stale.stale_partners || [];
        if (staleItems.length === 0) {
          staleEl.innerHTML = '<span class="pill pill-green">All active partners verified</span>';
        } else {
          staleEl.innerHTML = staleItems.map(p =>
            `<div style="margin-bottom:0.4rem;">
              <span class="pill pill-amber">${p.stale_reason === "never_verified" ? "Never Verified" : "Overdue"}</span>
              <strong>${p.name}</strong> (${p.service_area || "Area unspecified"})
              <button class="btn btn-sm" onclick="verifyPartner(${p.id})">Mark Verified</button>
            </div>`
          ).join("");
        }

        const pBody = document.getElementById("partners-tbody");
        const pList = partners.partners || [];
        pBody.innerHTML = pList.length ? pList.map(p => `
          <tr>
            <td><strong>${p.name}</strong></td>
            <td>${(p.service_categories || []).join(", ")}</td>
            <td>${p.service_area || "—"}</td>
            <td>${p.contact_method || ""} ${p.phone || p.contact_email || ""}<br/><small>${p.operating_hours || ""}</small></td>
            <td>${p.eligibility_notes || "—"}</td>
            <td><span class="pill ${p.is_stale ? "pill-amber" : "pill-green"}">${p.is_stale ? "Stale" : "Current"}</span><br/><small>${p.last_verified_at || "Never"}</small></td>
            <td><button class="btn btn-sm" onclick="verifyPartner(${p.id})">Verify</button></td>
          </tr>
        `).join("") : '<tr><td colspan="7">No community partners registered yet.</td></tr>';

        const rBody = document.getElementById("referrals-tbody");
        const rList = referrals.referrals || [];
        rBody.innerHTML = rList.length ? rList.map(r => `
          <tr>
            <td>#${r.id}</td>
            <td>${r.household_name || ("Household " + (r.household_id || "—"))}</td>
            <td>${r.partner_name || ("Partner #" + r.partner_id)}</td>
            <td>${r.service_category || "—"}</td>
            <td><span class="pill ${r.consent_granted || !r.consent_required ? "pill-green" : "pill-amber"}">${!r.consent_required ? "Not Required" : (r.consent_granted ? "Granted" : "Pending")}</span></td>
            <td><span class="pill ${r.status === "Service Confirmed" ? "pill-green" : (r.status === "Declined" || r.status === "Cancelled" ? "pill-red" : "pill-blue")}">${r.status}</span></td>
            <td>${r.referral_sent ? "Sent" : "Not Sent"} / ${r.service_delivery_confirmed ? "<strong>Confirmed</strong>" : "Unconfirmed"}</td>
            <td>${r.follow_up_date || "—"}</td>
            <td>${r.outcome || "—"}</td>
          </tr>
        `).join("") : '<tr><td colspan="9">No partner referrals recorded yet.</td></tr>';

        statusEl.textContent = "Partner directory and referrals loaded.";
      } catch (err) {
        statusEl.textContent = "Unable to load referrals data: " + err;
      }
    }

    async function verifyPartner(partnerId) {
      await fetch(`/api/referrals-network/partners/${partnerId}/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      loadReferralsDashboard();
    }

    loadReferralsDashboard();
  </script>
</body>
</html>
"""


@ui_router.get("/referrals", response_class=HTMLResponse)
def referrals_ui_page() -> HTMLResponse:
    """Serve the accessible Community Partner Referrals staff workspace."""
    return HTMLResponse(content=_REFERRALS_UI_HTML)
