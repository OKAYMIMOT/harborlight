"""PR 1.9 — 3.9 Communications and Consent (Harborlight).

Maintains separate, explicit consent records per communication channel and
purpose, staff-reviewed templates, preference & opt-out enforcement, human-only
send guardrails (blocking AI-initiated sends), delivery status & failure
handling, and an append-only communications audit trail.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/communications", tags=["communications-consent"])

# ---------------------------------------------------------------------------
# Constants & Policy Definitions
# ---------------------------------------------------------------------------

VALID_CHANNELS: Set[str] = {"email", "sms", "phone", "mail"}
VALID_PURPOSES: Set[str] = {
    "appointment_reminders",
    "intake_follow_up",
    "urgent_alerts",
    "referral_updates",
    "general_updates",
}
VALID_CONSENT_STATUSES: Set[str] = {"opted_in", "opted_out", "pending"}
VALID_TEMPLATE_STATUSES: Set[str] = {"draft", "approved", "archived"}
VALID_MESSAGE_STATUSES: Set[str] = {
    "draft",
    "approved",
    "accepted",
    "delivered",
    "failed",
    "blocked",
}

ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    "admin": {
        "view",
        "manage_consent",
        "record_opt_out",
        "manage_preferences",
        "create_template",
        "approve_template",
        "create_draft",
        "approve_message",
        "send_message",
        "view_audit",
    },
    "coordinator": {
        "view",
        "manage_consent",
        "record_opt_out",
        "manage_preferences",
        "create_template",
        "approve_template",
        "create_draft",
        "approve_message",
        "send_message",
        "view_audit",
    },
    "staff": {
        "view",
        "manage_consent",
        "record_opt_out",
        "manage_preferences",
        "create_template",
        "create_draft",
        "view_audit",
    },
    "volunteer": {
        "view",
        "record_opt_out",
        "create_draft",
    },
}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9\-\(\)\s]{7,24}$")
PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
OPT_OUT_KEYWORDS: Set[str] = {"STOP", "UNSUBSCRIBE", "CANCEL", "END", "QUIT", "OPT-OUT", "OPTOUT"}

# Optional injectable transport hook for tests or real provider adapters:
# Signature: (channel: str, recipient: str, subject: str, body: str, metadata: dict) -> dict
_TRANSPORT_HOOK: Optional[Callable[[str, str, str, str, Dict[str, Any]], Dict[str, Any]]] = None


def set_transport_hook(
    hook: Optional[Callable[[str, str, str, str, Dict[str, Any]], Dict[str, Any]]]
) -> None:
    """Register or clear a custom delivery transport hook (primarily for testing/adapters)."""
    global _TRANSPORT_HOOK
    _TRANSPORT_HOOK = hook


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _normalize_recipient(channel: str, recipient: str) -> str:
    raw = (recipient or "").strip()
    if not raw:
        raise HTTPException(400, "Recipient contact is required.")
    if channel == "email":
        norm = raw.lower()
        if not EMAIL_RE.match(norm):
            raise HTTPException(400, "Invalid email address format.")
        return norm
    if channel in {"sms", "phone"}:
        if not PHONE_RE.match(raw):
            raise HTTPException(400, "Invalid phone number format.")
        digits = re.sub(r"[^0-9+]", "", raw)
        if len(re.sub(r"[^0-9]", "", digits)) < 7:
            raise HTTPException(400, "Phone number must contain at least 7 digits.")
        return digits
    if channel == "mail":
        if len(raw) < 5:
            raise HTTPException(400, "Mailing address is too short.")
        return " ".join(raw.split())
    raise HTTPException(400, f"Unsupported channel: {channel}")


def _hash_recipient(channel: str, normalized_recipient: str) -> str:
    secret = os.getenv("SESSION_SECRET", "harborlight-comms-consent-key").encode("utf-8")
    msg = f"{channel}:{normalized_recipient}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def _mask_recipient(channel: str, normalized_recipient: str) -> str:
    if channel == "email" and "@" in normalized_recipient:
        local, domain = normalized_recipient.split("@", 1)
        prefix = local[:2] if len(local) > 2 else local[:1]
        return f"{prefix}***@{domain}"
    if channel in {"sms", "phone"}:
        return "***" + normalized_recipient[-4:]
    return normalized_recipient[:6] + "***"


def _require_permission(request: Request, permission: str) -> Dict[str, Any]:
    import main as m

    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and not user:
        raise HTTPException(401, "Authentication required.")
    if not user:
        return {"email": "local-dev@harborlight.local", "role": "admin"}
    role = (user.get("role") or "volunteer").lower()
    allowed = ROLE_PERMISSIONS.get(role, set())
    if permission not in allowed:
        raise HTTPException(403, f"Role '{role}' is not authorized for '{permission}'.")
    return user


def _ensure_tables() -> None:
    import main as m

    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS comms_channel_consents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                household_id INTEGER,
                recipient_hash TEXT NOT NULL,
                recipient_masked TEXT NOT NULL,
                channel TEXT NOT NULL,
                purpose TEXT NOT NULL,
                status TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0,
                consent_source TEXT NOT NULL,
                recorded_by TEXT NOT NULL,
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(recipient_hash, channel, purpose)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS comms_preferences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                household_id INTEGER,
                recipient_hash TEXT NOT NULL UNIQUE,
                recipient_masked TEXT NOT NULL,
                preferred_channel TEXT DEFAULT '',
                preferred_language TEXT DEFAULT 'en',
                quiet_hours_start TEXT DEFAULT '',
                quiet_hours_end TEXT DEFAULT '',
                do_not_contact INTEGER NOT NULL DEFAULT 0,
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS comms_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                channel TEXT NOT NULL,
                purpose TEXT NOT NULL,
                subject_template TEXT DEFAULT '',
                body_template TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                ai_generated INTEGER NOT NULL DEFAULT 0,
                created_by TEXT NOT NULL,
                approved_by TEXT DEFAULT '',
                approved_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS comms_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                household_id INTEGER,
                template_id INTEGER,
                channel TEXT NOT NULL,
                purpose TEXT NOT NULL,
                recipient_hash TEXT NOT NULL,
                recipient_masked TEXT NOT NULL,
                subject TEXT DEFAULT '',
                body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                ai_recommended INTEGER NOT NULL DEFAULT 0,
                created_by TEXT NOT NULL,
                approved_by TEXT DEFAULT '',
                approved_at TEXT DEFAULT '',
                sent_by TEXT DEFAULT '',
                sent_at TEXT DEFAULT '',
                attempt_count INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                last_error_code TEXT DEFAULT '',
                last_error_summary TEXT DEFAULT '',
                provider_message_id TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS comms_delivery_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL,
                attempt_number INTEGER NOT NULL,
                channel TEXT NOT NULL,
                purpose TEXT NOT NULL,
                recipient_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                provider TEXT NOT NULL,
                provider_message_id TEXT DEFAULT '',
                error_code TEXT DEFAULT '',
                error_summary TEXT DEFAULT '',
                triggered_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS comms_audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                actor TEXT NOT NULL,
                actor_role TEXT NOT NULL,
                channel TEXT DEFAULT '',
                purpose TEXT DEFAULT '',
                recipient_hash TEXT DEFAULT '',
                details_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )


def _record_audit(
    event_type: str,
    entity_type: str,
    entity_id: Any,
    actor: str,
    actor_role: str,
    channel: str = "",
    purpose: str = "",
    recipient_hash: str = "",
    details: Optional[Dict[str, Any]] = None,
) -> None:
    import main as m

    with m.connect() as c:
        c.execute(
            """
            INSERT INTO comms_audit_events
            (event_type, entity_type, entity_id, actor, actor_role, channel, purpose, recipient_hash, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_type,
                entity_type,
                str(entity_id),
                actor,
                actor_role,
                channel,
                purpose,
                recipient_hash,
                json.dumps(details or {}, sort_keys=True),
                _now(),
            ),
        )


def _evaluate_consent(recipient_hash: str, channel: str, purpose: str) -> Tuple[bool, str]:
    """Strictly verify explicit consent and preferences. Never infer consent."""
    import main as m

    pref = m.one(
        "SELECT do_not_contact FROM comms_preferences WHERE recipient_hash=?",
        (recipient_hash,),
    )
    if pref and int(pref["do_not_contact"]) == 1:
        return False, "Recipient has an active do-not-contact preference."

    global_opt_out = m.one(
        "SELECT status FROM comms_channel_consents WHERE recipient_hash=? AND channel=? AND purpose='all'",
        (recipient_hash, channel),
    )
    if global_opt_out and global_opt_out["status"] == "opted_out":
        return False, f"Recipient has opted out of all '{channel}' communications."

    row = m.one(
        "SELECT status, verified FROM comms_channel_consents WHERE recipient_hash=? AND channel=? AND purpose=?",
        (recipient_hash, channel, purpose),
    )
    if not row:
        return (
            False,
            f"No explicit consent record for channel='{channel}' and purpose='{purpose}'. Consent is never inferred from contact info.",
        )
    if row["status"] == "opted_out":
        return False, f"Recipient has opted out of '{channel}' for '{purpose}'."
    if row["status"] != "opted_in" or int(row["verified"]) != 1:
        return False, f"Consent for '{channel}'/'{purpose}' is not verified opted_in."
    return True, "verified_opted_in"


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class ConsentRecordIn(BaseModel):
    household_id: Optional[int] = None
    recipient: str = Field(min_length=3, max_length=256)
    channel: str
    purpose: str
    status: str
    verified: bool = False
    consent_source: str = Field(min_length=3, max_length=200)
    notes: str = Field(default="", max_length=500)


class PreferenceIn(BaseModel):
    household_id: Optional[int] = None
    recipient: str = Field(min_length=3, max_length=256)
    channel: str
    preferred_channel: str = ""
    preferred_language: str = "en"
    quiet_hours_start: str = ""
    quiet_hours_end: str = ""
    do_not_contact: bool = False


class InboundOptOutIn(BaseModel):
    recipient: str = Field(min_length=3, max_length=256)
    channel: str
    purpose: str = "all"
    keyword: str = "STOP"
    source: str = "inbound_opt_out"


class TemplateCreateIn(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    channel: str
    purpose: str
    subject_template: str = Field(default="", max_length=200)
    body_template: str = Field(min_length=2, max_length=2000)
    ai_generated: bool = False


class MessageDraftIn(BaseModel):
    household_id: Optional[int] = None
    template_id: Optional[int] = None
    template_variables: Dict[str, str] = Field(default_factory=dict)
    channel: str
    purpose: str
    recipient: str = Field(min_length=3, max_length=256)
    subject: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=2000)
    ai_recommended: bool = False


class MessageSendIn(BaseModel):
    recipient: str = Field(min_length=3, max_length=256)
    initiated_by_ai: bool = False
    actor_type: str = "human"
    source: str = "staff_action"


# ---------------------------------------------------------------------------
# Consent & Preferences Endpoints
# ---------------------------------------------------------------------------


@router.post("/consents")
def record_consent(payload: ConsentRecordIn, request: Request):
    """Record explicit, channel- and purpose-specific communication consent."""
    _ensure_tables()
    channel = payload.channel.strip().lower()
    purpose = payload.purpose.strip().lower()
    status = payload.status.strip().lower()

    if channel not in VALID_CHANNELS:
        raise HTTPException(400, f"Invalid channel. Must be one of: {sorted(VALID_CHANNELS)}")
    if purpose not in VALID_PURPOSES and not (status == "opted_out" and purpose == "all"):
        raise HTTPException(400, f"Invalid purpose. Must be one of: {sorted(VALID_PURPOSES)}")
    if status not in VALID_CONSENT_STATUSES:
        raise HTTPException(400, f"Invalid status. Must be one of: {sorted(VALID_CONSENT_STATUSES)}")

    perm = "record_opt_out" if status == "opted_out" else "manage_consent"
    user = _require_permission(request, perm)

    if status == "opted_in" and not payload.verified:
        raise HTTPException(400, "Opt-in consent requires verified=true and a documented consent_source.")

    norm = _normalize_recipient(channel, payload.recipient)
    r_hash = _hash_recipient(channel, norm)
    r_mask = _mask_recipient(channel, norm)
    now = _now()

    import main as m

    with m.connect() as c:
        c.execute(
            """
            INSERT INTO comms_channel_consents
            (household_id, recipient_hash, recipient_masked, channel, purpose, status, verified, consent_source, recorded_by, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(recipient_hash, channel, purpose) DO UPDATE SET
                household_id=COALESCE(excluded.household_id, comms_channel_consents.household_id),
                recipient_masked=excluded.recipient_masked,
                status=excluded.status,
                verified=excluded.verified,
                consent_source=excluded.consent_source,
                recorded_by=excluded.recorded_by,
                notes=excluded.notes,
                updated_at=excluded.updated_at
            """,
            (
                payload.household_id,
                r_hash,
                r_mask,
                channel,
                purpose,
                status,
                1 if payload.verified else 0,
                payload.consent_source.strip(),
                user["email"],
                payload.notes.strip(),
                now,
                now,
            ),
        )

    _record_audit(
        event_type="consent_recorded",
        entity_type="consent",
        entity_id=f"{r_hash[:12]}:{channel}:{purpose}",
        actor=user["email"],
        actor_role=user.get("role", ""),
        channel=channel,
        purpose=purpose,
        recipient_hash=r_hash,
        details={"status": status, "verified": payload.verified, "source": payload.consent_source.strip()},
    )
    return {
        "ok": True,
        "recipient_hash": r_hash,
        "recipient_masked": r_mask,
        "channel": channel,
        "purpose": purpose,
        "status": status,
        "verified": payload.verified,
        "recorded_by": user["email"],
        "updated_at": now,
    }


@router.get("/consents/check")
def check_consent(
    request: Request,
    recipient: str = Query(..., min_length=3),
    channel: str = Query(...),
    purpose: str = Query(...),
):
    """Check whether sending to a recipient on a channel+purpose is currently permitted."""
    _ensure_tables()
    _require_permission(request, "view")
    ch = channel.strip().lower()
    pu = purpose.strip().lower()
    if ch not in VALID_CHANNELS:
        raise HTTPException(400, f"Invalid channel: {ch}")
    if pu not in VALID_PURPOSES:
        raise HTTPException(400, f"Invalid purpose: {pu}")
    norm = _normalize_recipient(ch, recipient)
    r_hash = _hash_recipient(ch, norm)
    allowed, reason = _evaluate_consent(r_hash, ch, pu)
    return {
        "allowed": allowed,
        "reason": reason,
        "channel": ch,
        "purpose": pu,
        "recipient_hash": r_hash,
        "recipient_masked": _mask_recipient(ch, norm),
    }


@router.post("/preferences")
def upsert_preferences(payload: PreferenceIn, request: Request):
    """Set communication preferences including preferred channel, language, quiet hours, and do-not-contact."""
    _ensure_tables()
    user = _require_permission(request, "manage_preferences")
    ch = payload.channel.strip().lower()
    if ch not in VALID_CHANNELS:
        raise HTTPException(400, f"Invalid channel: {ch}")
    if payload.preferred_channel and payload.preferred_channel.strip().lower() not in VALID_CHANNELS:
        raise HTTPException(400, f"Invalid preferred_channel: {payload.preferred_channel}")

    norm = _normalize_recipient(ch, payload.recipient)
    r_hash = _hash_recipient(ch, norm)
    r_mask = _mask_recipient(ch, norm)
    now = _now()

    import main as m

    with m.connect() as c:
        c.execute(
            """
            INSERT INTO comms_preferences
            (household_id, recipient_hash, recipient_masked, preferred_channel, preferred_language, quiet_hours_start, quiet_hours_end, do_not_contact, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(recipient_hash) DO UPDATE SET
                household_id=COALESCE(excluded.household_id, comms_preferences.household_id),
                preferred_channel=excluded.preferred_channel,
                preferred_language=excluded.preferred_language,
                quiet_hours_start=excluded.quiet_hours_start,
                quiet_hours_end=excluded.quiet_hours_end,
                do_not_contact=excluded.do_not_contact,
                updated_by=excluded.updated_by,
                updated_at=excluded.updated_at
            """,
            (
                payload.household_id,
                r_hash,
                r_mask,
                payload.preferred_channel.strip().lower(),
                payload.preferred_language.strip().lower() or "en",
                payload.quiet_hours_start.strip(),
                payload.quiet_hours_end.strip(),
                1 if payload.do_not_contact else 0,
                user["email"],
                now,
            ),
        )

    _record_audit(
        event_type="preferences_updated",
        entity_type="preference",
        entity_id=r_hash[:12],
        actor=user["email"],
        actor_role=user.get("role", ""),
        channel=ch,
        recipient_hash=r_hash,
        details={
            "preferred_channel": payload.preferred_channel.strip().lower(),
            "preferred_language": payload.preferred_language.strip().lower() or "en",
            "do_not_contact": payload.do_not_contact,
        },
    )
    return {
        "ok": True,
        "recipient_hash": r_hash,
        "recipient_masked": r_mask,
        "do_not_contact": payload.do_not_contact,
        "preferred_channel": payload.preferred_channel.strip().lower(),
        "preferred_language": payload.preferred_language.strip().lower() or "en",
        "updated_at": now,
    }


@router.post("/opt-out")
def process_opt_out(payload: InboundOptOutIn, request: Request):
    """Immediately honor an opt-out request (e.g., STOP reply or unsubscribe)."""
    _ensure_tables()
    user = _require_permission(request, "record_opt_out")
    ch = payload.channel.strip().lower()
    pu = payload.purpose.strip().lower()
    if ch not in VALID_CHANNELS:
        raise HTTPException(400, f"Invalid channel: {ch}")
    if pu != "all" and pu not in VALID_PURPOSES:
        raise HTTPException(400, f"Invalid purpose: {pu}")
    kw = payload.keyword.strip().upper()
    if kw not in OPT_OUT_KEYWORDS:
        raise HTTPException(400, f"Unrecognized opt-out keyword: {payload.keyword}")

    norm = _normalize_recipient(ch, payload.recipient)
    r_hash = _hash_recipient(ch, norm)
    r_mask = _mask_recipient(ch, norm)
    now = _now()

    import main as m

    with m.connect() as c:
        c.execute(
            """
            INSERT INTO comms_channel_consents
            (household_id, recipient_hash, recipient_masked, channel, purpose, status, verified, consent_source, recorded_by, notes, created_at, updated_at)
            VALUES (NULL, ?, ?, ?, ?, 'opted_out', 1, ?, ?, ?, ?, ?)
            ON CONFLICT(recipient_hash, channel, purpose) DO UPDATE SET
                status='opted_out',
                verified=1,
                consent_source=excluded.consent_source,
                recorded_by=excluded.recorded_by,
                notes=excluded.notes,
                updated_at=excluded.updated_at
            """,
            (r_hash, r_mask, ch, pu, payload.source, user["email"], f"Keyword: {kw}", now, now),
        )

    _record_audit(
        event_type="opt_out_processed",
        entity_type="consent",
        entity_id=f"{r_hash[:12]}:{ch}:{pu}",
        actor=user["email"],
        actor_role=user.get("role", ""),
        channel=ch,
        purpose=pu,
        recipient_hash=r_hash,
        details={"keyword": kw, "source": payload.source},
    )
    return {
        "ok": True,
        "status": "opted_out",
        "channel": ch,
        "purpose": pu,
        "recipient_hash": r_hash,
        "recipient_masked": r_mask,
    }


# ---------------------------------------------------------------------------
# Staff-Reviewed Templates Endpoints
# ---------------------------------------------------------------------------


@router.post("/templates")
def create_template(payload: TemplateCreateIn, request: Request):
    """Create a communication template in 'draft' status (requires staff approval before use)."""
    _ensure_tables()
    user = _require_permission(request, "create_template")
    ch = payload.channel.strip().lower()
    pu = payload.purpose.strip().lower()
    if ch not in VALID_CHANNELS:
        raise HTTPException(400, f"Invalid channel: {ch}")
    if pu not in VALID_PURPOSES:
        raise HTTPException(400, f"Invalid purpose: {pu}")

    now = _now()
    import main as m

    existing = m.one("SELECT id FROM comms_templates WHERE code=?", (payload.code.strip(),))
    if existing:
        raise HTTPException(409, f"Template code '{payload.code}' already exists.")

    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO comms_templates
            (code, name, channel, purpose, subject_template, body_template, status, ai_generated, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?)
            """,
            (
                payload.code.strip(),
                payload.name.strip(),
                ch,
                pu,
                payload.subject_template.strip(),
                payload.body_template.strip(),
                1 if payload.ai_generated else 0,
                user["email"],
                now,
                now,
            ),
        )
        tid = cur.lastrowid

    _record_audit(
        event_type="template_created",
        entity_type="template",
        entity_id=tid,
        actor=user["email"],
        actor_role=user.get("role", ""),
        channel=ch,
        purpose=pu,
        details={"code": payload.code.strip(), "ai_generated": payload.ai_generated, "status": "draft"},
    )
    return {
        "id": tid,
        "code": payload.code.strip(),
        "name": payload.name.strip(),
        "channel": ch,
        "purpose": pu,
        "status": "draft",
        "ai_generated": payload.ai_generated,
        "created_by": user["email"],
    }


@router.post("/templates/{template_id}/approve")
def approve_template(template_id: int, request: Request):
    """Approve a draft template after staff review."""
    _ensure_tables()
    user = _require_permission(request, "approve_template")
    import main as m

    tpl = m.one("SELECT * FROM comms_templates WHERE id=?", (template_id,))
    if not tpl:
        raise HTTPException(404, "Template not found.")
    if tpl["status"] == "archived":
        raise HTTPException(409, "Archived templates cannot be approved.")

    now = _now()
    with m.connect() as c:
        c.execute(
            "UPDATE comms_templates SET status='approved', approved_by=?, approved_at=?, updated_at=? WHERE id=?",
            (user["email"], now, now, template_id),
        )

    _record_audit(
        event_type="template_approved",
        entity_type="template",
        entity_id=template_id,
        actor=user["email"],
        actor_role=user.get("role", ""),
        channel=tpl["channel"],
        purpose=tpl["purpose"],
        details={"code": tpl["code"]},
    )
    return {"id": template_id, "status": "approved", "approved_by": user["email"], "approved_at": now}


@router.get("/templates")
def list_templates(
    request: Request,
    status: Optional[str] = Query(default=None),
    channel: Optional[str] = Query(default=None),
):
    """List communication templates."""
    _ensure_tables()
    _require_permission(request, "view")
    import main as m

    sql = "SELECT * FROM comms_templates WHERE 1=1"
    params: List[Any] = []
    if status:
        sql += " AND status=?"
        params.append(status.strip().lower())
    if channel:
        sql += " AND channel=?"
        params.append(channel.strip().lower())
    sql += " ORDER BY id DESC"
    return m.query(sql, tuple(params))


# ---------------------------------------------------------------------------
# Message Drafting, Approval, Consent-Gated Send & Failure Handling
# ---------------------------------------------------------------------------


def _render_template(text: str, variables: Dict[str, str]) -> str:
    missing: List[str] = []

    def repl(match: re.Match) -> str:
        key = match.group(1)
        if key not in variables or not str(variables[key]).strip():
            missing.append(key)
            return match.group(0)
        return str(variables[key]).strip()

    rendered = PLACEHOLDER_RE.sub(repl, text)
    if missing:
        raise HTTPException(400, f"Missing required template variables: {', '.join(sorted(set(missing)))}")
    return rendered


@router.post("/messages/drafts")
def create_message_draft(payload: MessageDraftIn, request: Request):
    """Create a message draft (optionally from a staff-approved template)."""
    _ensure_tables()
    user = _require_permission(request, "create_draft")
    ch = payload.channel.strip().lower()
    pu = payload.purpose.strip().lower()
    if ch not in VALID_CHANNELS:
        raise HTTPException(400, f"Invalid channel: {ch}")
    if pu not in VALID_PURPOSES:
        raise HTTPException(400, f"Invalid purpose: {pu}")

    norm = _normalize_recipient(ch, payload.recipient)
    r_hash = _hash_recipient(ch, norm)
    r_mask = _mask_recipient(ch, norm)

    subject = payload.subject.strip()
    body = payload.body.strip()

    import main as m

    if payload.template_id is not None:
        tpl = m.one("SELECT * FROM comms_templates WHERE id=?", (payload.template_id,))
        if not tpl:
            raise HTTPException(404, "Template not found.")
        if tpl["status"] != "approved":
            raise HTTPException(409, "Only staff-approved templates can be used to draft messages.")
        if tpl["channel"] != ch or tpl["purpose"] != pu:
            raise HTTPException(400, "Template channel and purpose must match the message channel and purpose.")
        subject = _render_template(tpl["subject_template"] or "", payload.template_variables)
        body = _render_template(tpl["body_template"], payload.template_variables)
    elif not body:
        raise HTTPException(400, "Message body is required when not using a template.")

    now = _now()
    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO comms_messages
            (household_id, template_id, channel, purpose, recipient_hash, recipient_masked, subject, body, status, ai_recommended, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?)
            """,
            (
                payload.household_id,
                payload.template_id,
                ch,
                pu,
                r_hash,
                r_mask,
                subject,
                body,
                1 if payload.ai_recommended else 0,
                user["email"],
                now,
                now,
            ),
        )
        mid = cur.lastrowid

    _record_audit(
        event_type="message_drafted",
        entity_type="message",
        entity_id=mid,
        actor=user["email"],
        actor_role=user.get("role", ""),
        channel=ch,
        purpose=pu,
        recipient_hash=r_hash,
        details={"template_id": payload.template_id, "ai_recommended": payload.ai_recommended},
    )
    return {
        "id": mid,
        "status": "draft",
        "channel": ch,
        "purpose": pu,
        "recipient_hash": r_hash,
        "recipient_masked": r_mask,
        "subject": subject,
        "body": body,
        "ai_recommended": payload.ai_recommended,
        "created_by": user["email"],
    }


@router.post("/messages/{message_id}/approve")
def approve_message(message_id: int, request: Request):
    """Human staff approval required before any message can be sent."""
    _ensure_tables()
    user = _require_permission(request, "approve_message")
    import main as m

    msg = m.one("SELECT * FROM comms_messages WHERE id=?", (message_id,))
    if not msg:
        raise HTTPException(404, "Message not found.")
    if msg["status"] in {"accepted", "delivered"}:
        raise HTTPException(409, "Message has already been sent.")

    now = _now()
    with m.connect() as c:
        c.execute(
            "UPDATE comms_messages SET status='approved', approved_by=?, approved_at=?, updated_at=? WHERE id=?",
            (user["email"], now, now, message_id),
        )

    _record_audit(
        event_type="message_approved",
        entity_type="message",
        entity_id=message_id,
        actor=user["email"],
        actor_role=user.get("role", ""),
        channel=msg["channel"],
        purpose=msg["purpose"],
        recipient_hash=msg["recipient_hash"],
        details={"ai_recommended": bool(msg["ai_recommended"])},
    )
    return {
        "id": message_id,
        "status": "approved",
        "approved_by": user["email"],
        "approved_at": now,
    }


@router.post("/messages/{message_id}/send")
def send_message(message_id: int, payload: MessageSendIn, request: Request):
    """Send an approved message after strict human-only and consent verification."""
    _ensure_tables()
    user = _require_permission(request, "send_message")

    # Guardrail: Never send messages merely because an AI agent recommends doing so.
    if (
        payload.initiated_by_ai
        or payload.actor_type.strip().lower() in {"ai", "agent", "bot", "automated_ai"}
        or payload.source.strip().lower() in {"ai_recommendation", "ai_agent", "auto_ai"}
    ):
        _record_audit(
            event_type="send_blocked_ai_guardrail",
            entity_type="message",
            entity_id=message_id,
            actor=user["email"],
            actor_role=user.get("role", ""),
            details={
                "initiated_by_ai": payload.initiated_by_ai,
                "actor_type": payload.actor_type,
                "source": payload.source,
            },
        )
        raise HTTPException(
            403,
            "AI agents cannot send outbound communications. An authorized human staff member must explicitly trigger delivery.",
        )

    import main as m

    msg = m.one("SELECT * FROM comms_messages WHERE id=?", (message_id,))
    if not msg:
        raise HTTPException(404, "Message not found.")
    if msg["status"] in {"accepted", "delivered"}:
        raise HTTPException(409, "Message has already been accepted for delivery.")
    if msg["status"] not in {"approved", "failed"}:
        raise HTTPException(409, f"Message must be approved by staff before sending (current status: '{msg['status']}').")
    if int(msg["attempt_count"]) >= int(msg["max_attempts"]):
        raise HTTPException(409, "Maximum delivery retry attempts reached for this message.")

    ch = msg["channel"]
    pu = msg["purpose"]
    norm = _normalize_recipient(ch, payload.recipient)
    r_hash = _hash_recipient(ch, norm)
    if r_hash != msg["recipient_hash"]:
        raise HTTPException(400, "Provided recipient does not match the drafted message recipient.")

    # Strict consent & preference check right before dispatch (and on every retry)
    allowed, reason = _evaluate_consent(r_hash, ch, pu)
    now = _now()
    if not allowed:
        with m.connect() as c:
            c.execute(
                "UPDATE comms_messages SET status='blocked', last_error_code='CONSENT_BLOCKED', last_error_summary=?, updated_at=? WHERE id=?",
                (reason, now, message_id),
            )
        _record_audit(
            event_type="send_blocked_consent",
            entity_type="message",
            entity_id=message_id,
            actor=user["email"],
            actor_role=user.get("role", ""),
            channel=ch,
            purpose=pu,
            recipient_hash=r_hash,
            details={"reason": reason},
        )
        raise HTTPException(409, reason)

    attempt_num = int(msg["attempt_count"]) + 1
    provider = "dry_run"
    provider_msg_id = ""
    try:
        if _TRANSPORT_HOOK is not None:
            result = _TRANSPORT_HOOK(
                ch,
                norm,
                msg["subject"] or "",
                msg["body"],
                {"message_id": message_id, "purpose": pu, "attempt": attempt_num},
            )
            provider = str(result.get("provider", "custom_transport"))
            provider_msg_id = str(result.get("provider_message_id", f"msg-{message_id}-{attempt_num}"))
            delivery_status = str(result.get("status", "accepted")).lower()
            if delivery_status not in {"accepted", "delivered"}:
                delivery_status = "accepted"
        else:
            provider = "dry_run"
            provider_msg_id = f"dryrun-{message_id}-{attempt_num}"
            delivery_status = "accepted"
    except Exception as exc:
        err_code = type(exc).__name__
        err_summary = "Delivery provider failed to accept message."
        with m.connect() as c:
            c.execute(
                """
                UPDATE comms_messages
                SET status='failed', attempt_count=?, last_error_code=?, last_error_summary=?, updated_at=?
                WHERE id=?
                """,
                (attempt_num, err_code, err_summary, now, message_id),
            )
            c.execute(
                """
                INSERT INTO comms_delivery_attempts
                (message_id, attempt_number, channel, purpose, recipient_hash, status, provider, error_code, error_summary, triggered_by, created_at)
                VALUES (?, ?, ?, ?, ?, 'failed', ?, ?, ?, ?, ?)
                """,
                (message_id, attempt_num, ch, pu, r_hash, provider, err_code, err_summary, user["email"], now),
            )
        _record_audit(
            event_type="delivery_failed",
            entity_type="message",
            entity_id=message_id,
            actor=user["email"],
            actor_role=user.get("role", ""),
            channel=ch,
            purpose=pu,
            recipient_hash=r_hash,
            details={"attempt": attempt_num, "error_code": err_code},
        )
        raise HTTPException(502, f"Delivery failed ({err_code}). Attempt {attempt_num}/{msg['max_attempts']} recorded.")

    with m.connect() as c:
        c.execute(
            """
            UPDATE comms_messages
            SET status=?, sent_by=?, sent_at=?, attempt_count=?, last_error_code='', last_error_summary='', provider_message_id=?, updated_at=?
            WHERE id=?
            """,
            (delivery_status, user["email"], now, attempt_num, provider_msg_id, now, message_id),
        )
        c.execute(
            """
            INSERT INTO comms_delivery_attempts
            (message_id, attempt_number, channel, purpose, recipient_hash, status, provider, provider_message_id, triggered_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (message_id, attempt_num, ch, pu, r_hash, delivery_status, provider, provider_msg_id, user["email"], now),
        )

    _record_audit(
        event_type="delivery_accepted",
        entity_type="message",
        entity_id=message_id,
        actor=user["email"],
        actor_role=user.get("role", ""),
        channel=ch,
        purpose=pu,
        recipient_hash=r_hash,
        details={"attempt": attempt_num, "provider": provider, "status": delivery_status},
    )
    return {
        "ok": True,
        "id": message_id,
        "status": delivery_status,
        "provider": provider,
        "provider_message_id": provider_msg_id,
        "attempt_count": attempt_num,
        "recipient_masked": msg["recipient_masked"],
        "sent_by": user["email"],
        "sent_at": now,
    }


@router.get("/messages")
def list_messages(
    request: Request,
    status: Optional[str] = Query(default=None),
    channel: Optional[str] = Query(default=None),
    purpose: Optional[str] = Query(default=None),
):
    """List outbound messages with safe masked recipients."""
    _ensure_tables()
    _require_permission(request, "view")
    import main as m

    sql = "SELECT * FROM comms_messages WHERE 1=1"
    params: List[Any] = []
    if status:
        sql += " AND status=?"
        params.append(status.strip().lower())
    if channel:
        sql += " AND channel=?"
        params.append(channel.strip().lower())
    if purpose:
        sql += " AND purpose=?"
        params.append(purpose.strip().lower())
    sql += " ORDER BY id DESC"
    return m.query(sql, tuple(params))


@router.get("/messages/{message_id}/attempts")
def list_delivery_attempts(message_id: int, request: Request):
    """Return delivery attempt history for a specific message."""
    _ensure_tables()
    _require_permission(request, "view")
    import main as m

    return m.query(
        "SELECT * FROM comms_delivery_attempts WHERE message_id=? ORDER BY attempt_number ASC",
        (message_id,),
    )


@router.get("/audit")
def list_comms_audit(
    request: Request,
    event_type: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    """Return the communications & consent audit trail (no raw PII)."""
    _ensure_tables()
    _require_permission(request, "view_audit")
    import main as m

    sql = "SELECT * FROM comms_audit_events WHERE 1=1"
    params: List[Any] = []
    if event_type:
        sql += " AND event_type=?"
        params.append(event_type.strip())
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    return m.query(sql, tuple(params))
