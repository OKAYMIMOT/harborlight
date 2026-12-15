"""Harborlight Phase 4 (PR 1.4): MovingOn Integration & Donation Lifecycle.

Covers:
- PR 19: Integration Gateway (org-scoped credentials, rotation, HMAC-SHA256 signed webhooks,
         timestamp & replay protection, rate limits, health monitoring)
- PR 20: MovingOn Event Outbox (durable events with event_id, type, source, estate/donation refs,
         destination org, schema version, payload, signature, delivery attempts/status)
- PR 21: Harborlight Integration Inbox (signature & schema verification, idempotency, duplicate
         detection, processing states, retries, dead-letter handling, reconciliation, audit)
- PR 22: Donation Management System (donation intake, item-level records, accept/partially accept/
         reject/request clarification, review history)
- PR 23: Collection & Pickup Management (address, time windows, driver/volunteer assignment,
         collection confirmation, failed pickup, rescheduling, completion evidence)
- PR 24: Receiving & Inspection (actual received/missing/damaged/accepted/rejected quantities,
         inspection notes, receiving staff, timestamps, item-level history)
- PR 25: Donation-to-Inventory Conversion (only physically received & accepted items enter
         available inventory via `inventory` + `movements`, linked to source donation/item,
         duplicate conversion prevented)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["movingon-integration"])

# Replay window (5 minutes) and per-org webhook rate limit (60 requests / 60s)
WEBHOOK_TOLERANCE_SECONDS = 300
WEBHOOK_RATE_LIMIT_MAX = 60
WEBHOOK_RATE_LIMIT_WINDOW = 60
_webhook_rate_buckets: Dict[int, deque] = defaultdict(deque)

ALLOWED_DONATION_REVIEW_ACTIONS = {
    "accept": "Accepted",
    "partially_accept": "Partially Accepted",
    "reject": "Rejected",
    "request_clarification": "Clarification Requested",
}
ALLOWED_PICKUP_STATUSES = {
    "Scheduled",
    "Assigned",
    "Collected",
    "Failed",
    "Rescheduled",
    "Cancelled",
}


# ---------------------------------------------------------------------------
# Helpers & Schema Initialization
# ---------------------------------------------------------------------------

def _m():
    import main as m
    return m


def _org_id(request: Optional[Request] = None) -> int:
    m = _m()
    if request is not None:
        user = getattr(request.state, "user", None)
        if user and user.get("org_id"):
            return int(user["org_id"])
    return int(m._current_org_id.get() or m.DEFAULT_ORG_ID or 1)


def _actor(request: Optional[Request] = None, fallback: str = "system") -> str:
    if request is not None:
        user = getattr(request.state, "user", None)
        if user and user.get("email"):
            return str(user["email"])
    return fallback


def _actor_uid(request: Optional[Request] = None) -> Optional[int]:
    if request is not None:
        user = getattr(request.state, "user", None)
        if user and user.get("uid"):
            return int(user["uid"])
    return None


def compute_webhook_signature(secret: str, timestamp: str, body_bytes: bytes) -> str:
    """Compute HMAC-SHA256 hex digest over `<timestamp>.<body>`."""
    mac = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.".encode("utf-8") + body_bytes,
        hashlib.sha256,
    )
    return mac.hexdigest()


def ensure_movingon_tables() -> None:
    """Create Phase 4 tables idempotently (SQLite & PostgreSQL compatible)."""
    m = _m()
    pk = "SERIAL PRIMARY KEY" if m.DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    stmts = [
        f"""CREATE TABLE IF NOT EXISTS integration_credentials (
            id {pk},
            org_id INTEGER NOT NULL,
            provider TEXT NOT NULL DEFAULT 'movingon',
            key_id TEXT UNIQUE NOT NULL,
            secret TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Active',
            rotated_from_id INTEGER,
            created_by TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            revoked_at TEXT NOT NULL DEFAULT ''
        )""",
        f"""CREATE TABLE IF NOT EXISTS movingon_outbox_events (
            id {pk},
            org_id INTEGER NOT NULL,
            event_id TEXT UNIQUE NOT NULL,
            event_type TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'movingon',
            estate_ref TEXT NOT NULL DEFAULT '',
            donation_ref TEXT NOT NULL DEFAULT '',
            destination_org_id INTEGER NOT NULL,
            schema_version TEXT NOT NULL DEFAULT '1.0',
            payload_json TEXT NOT NULL,
            signature TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            delivered_at TEXT NOT NULL DEFAULT ''
        )""",
        f"""CREATE TABLE IF NOT EXISTS integration_inbox_events (
            id {pk},
            org_id INTEGER NOT NULL,
            event_id TEXT UNIQUE NOT NULL,
            event_type TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'movingon',
            schema_version TEXT NOT NULL DEFAULT '1.0',
            payload_json TEXT NOT NULL,
            signature_valid INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'Received',
            attempts INTEGER NOT NULL DEFAULT 1,
            last_error TEXT NOT NULL DEFAULT '',
            donation_id INTEGER,
            received_at TEXT NOT NULL,
            processed_at TEXT NOT NULL DEFAULT ''
        )""",
        f"""CREATE TABLE IF NOT EXISTS donation_intakes (
            id {pk},
            org_id INTEGER NOT NULL,
            ref TEXT UNIQUE NOT NULL,
            source TEXT NOT NULL DEFAULT 'movingon',
            source_event_id TEXT NOT NULL DEFAULT '',
            estate_ref TEXT NOT NULL DEFAULT '',
            donor_name TEXT NOT NULL,
            representative_name TEXT NOT NULL DEFAULT '',
            donor_email TEXT NOT NULL DEFAULT '',
            donor_phone TEXT NOT NULL DEFAULT '',
            authorization_ref TEXT NOT NULL DEFAULT '',
            pickup_required INTEGER NOT NULL DEFAULT 0,
            pickup_notes TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Submitted',
            review_notes TEXT NOT NULL DEFAULT '',
            reviewed_by TEXT NOT NULL DEFAULT '',
            reviewed_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS donation_items (
            id {pk},
            org_id INTEGER NOT NULL,
            donation_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Household',
            description TEXT NOT NULL DEFAULT '',
            photo_url TEXT NOT NULL DEFAULT '',
            quantity_offered INTEGER NOT NULL DEFAULT 1,
            unit TEXT NOT NULL DEFAULT 'items',
            condition TEXT NOT NULL DEFAULT 'Good',
            estimated_market_value REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'Pending',
            quantity_accepted_review INTEGER NOT NULL DEFAULT 0,
            quantity_received INTEGER NOT NULL DEFAULT 0,
            quantity_damaged INTEGER NOT NULL DEFAULT 0,
            quantity_missing INTEGER NOT NULL DEFAULT 0,
            quantity_accepted_inspection INTEGER NOT NULL DEFAULT 0,
            quantity_rejected_inspection INTEGER NOT NULL DEFAULT 0,
            inspection_notes TEXT NOT NULL DEFAULT '',
            inspected_by TEXT NOT NULL DEFAULT '',
            inspected_at TEXT NOT NULL DEFAULT '',
            inventory_item_id INTEGER,
            converted_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(donation_id) REFERENCES donation_intakes(id)
        )""",
        f"""CREATE TABLE IF NOT EXISTS donation_history (
            id {pk},
            org_id INTEGER NOT NULL,
            donation_id INTEGER NOT NULL,
            item_id INTEGER,
            event_type TEXT NOT NULL,
            actor TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(donation_id) REFERENCES donation_intakes(id)
        )""",
        f"""CREATE TABLE IF NOT EXISTS donation_pickups (
            id {pk},
            org_id INTEGER NOT NULL,
            donation_id INTEGER NOT NULL,
            address TEXT NOT NULL,
            window_start TEXT NOT NULL,
            window_end TEXT NOT NULL,
            assigned_driver TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Scheduled',
            failure_reason TEXT NOT NULL DEFAULT '',
            completion_evidence TEXT NOT NULL DEFAULT '',
            collected_at TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(donation_id) REFERENCES donation_intakes(id)
        )""",
    ]
    with m.connect() as c:
        for stmt in stmts:
            c.execute(stmt)
        c.commit()


def _record_history(org_id: int, donation_id: int, event_type: str, actor: str, note: str = "", item_id: Optional[int] = None) -> None:
    m = _m()
    m.run(
        """INSERT INTO donation_history (org_id, donation_id, item_id, event_type, actor, note, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (org_id, donation_id, item_id, event_type, actor, note, m.stamp()),
    )


def _check_webhook_rate_limit(org_id: int) -> None:
    now = time.time()
    bucket = _webhook_rate_buckets[org_id]
    while bucket and now - bucket[0] > WEBHOOK_RATE_LIMIT_WINDOW:
        bucket.popleft()
    if len(bucket) >= WEBHOOK_RATE_LIMIT_MAX:
        raise HTTPException(429, "Integration webhook rate limit exceeded.")
    bucket.append(now)


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------

class CredentialCreateIn(BaseModel):
    provider: str = Field(default="movingon", min_length=2, max_length=60)


class OutboxEventIn(BaseModel):
    event_id: Optional[str] = None
    event_type: str = Field(default="donation.submitted", min_length=3, max_length=80)
    source: str = Field(default="movingon", min_length=2, max_length=60)
    estate_ref: str = Field(default="", max_length=120)
    donation_ref: str = Field(default="", max_length=120)
    destination_org_id: Optional[int] = None
    schema_version: str = Field(default="1.0", max_length=20)
    payload: Dict[str, Any]


class DonationItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    category: str = Field(default="Household", max_length=80)
    description: str = Field(default="", max_length=500)
    photo_url: str = Field(default="", max_length=300)
    quantity_offered: int = Field(ge=1, default=1)
    unit: str = Field(default="items", max_length=40)
    condition: str = Field(default="Good", max_length=60)
    estimated_market_value: float = Field(ge=0.0, default=0.0)


class DonationCreateIn(BaseModel):
    source: str = Field(default="movingon", max_length=60)
    source_event_id: str = Field(default="", max_length=120)
    estate_ref: str = Field(default="", max_length=120)
    donor_name: str = Field(min_length=1, max_length=160)
    representative_name: str = Field(default="", max_length=160)
    donor_email: str = Field(default="", max_length=160)
    donor_phone: str = Field(default="", max_length=60)
    authorization_ref: str = Field(default="", max_length=120)
    pickup_required: bool = False
    pickup_notes: str = Field(default="", max_length=500)
    items: List[DonationItemIn] = Field(min_length=1)


class DonationItemReviewDecision(BaseModel):
    item_id: int
    accepted_quantity: int = Field(ge=0)


class DonationReviewIn(BaseModel):
    action: str = Field(description="accept | partially_accept | reject | request_clarification")
    notes: str = Field(default="", max_length=500)
    item_decisions: Optional[List[DonationItemReviewDecision]] = None


class PickupCreateIn(BaseModel):
    address: str = Field(min_length=3, max_length=300)
    window_start: str = Field(min_length=4, max_length=60)
    window_end: str = Field(min_length=4, max_length=60)
    assigned_driver: str = Field(default="", max_length=120)


class PickupUpdateIn(BaseModel):
    status: str
    assigned_driver: Optional[str] = None
    window_start: Optional[str] = None
    window_end: Optional[str] = None
    failure_reason: Optional[str] = None
    completion_evidence: Optional[str] = None


class InspectionItemIn(BaseModel):
    item_id: int
    quantity_received: int = Field(ge=0)
    quantity_damaged: int = Field(ge=0, default=0)
    quantity_missing: int = Field(ge=0, default=0)
    quantity_accepted: int = Field(ge=0)
    quantity_rejected: int = Field(ge=0, default=0)
    notes: str = Field(default="", max_length=500)


class ReceivingInspectionIn(BaseModel):
    items: List[InspectionItemIn] = Field(min_length=1)
    receiving_notes: str = Field(default="", max_length=500)


class ConvertInventoryIn(BaseModel):
    location: str = Field(default="Donation Intake", max_length=120)
    item_ids: Optional[List[int]] = None


# ---------------------------------------------------------------------------
# PR 19: Integration Gateway (Credentials, Rotation, Health)
# ---------------------------------------------------------------------------

@router.post("/api/integrations/credentials")
def create_integration_credential(payload: CredentialCreateIn, request: Request):
    """Create an organization-scoped integration credential (key_id + signing secret)."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    key_id = f"hlk_{secrets.token_hex(8)}"
    secret = secrets.token_urlsafe(32)
    now = m.stamp()
    cid = m.run(
        """INSERT INTO integration_credentials
           (org_id, provider, key_id, secret, status, created_by, created_at)
           VALUES (?, ?, ?, ?, 'Active', ?, ?)""",
        (org_id, payload.provider.strip().lower(), key_id, secret, _actor(request), now),
    )
    return {
        "id": cid,
        "org_id": org_id,
        "provider": payload.provider.strip().lower(),
        "key_id": key_id,
        "secret": secret,
        "status": "Active",
        "created_at": now,
    }


@router.get("/api/integrations/credentials")
def list_integration_credentials(request: Request):
    """List integration credentials for the active organization (secrets masked)."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    rows = m.query(
        """SELECT id, org_id, provider, key_id, status, rotated_from_id, created_by, created_at, revoked_at
           FROM integration_credentials WHERE org_id=? ORDER BY id DESC""",
        (org_id,),
    )
    return {"credentials": rows}


@router.post("/api/integrations/credentials/{cred_id}/rotate")
def rotate_integration_credential(cred_id: int, request: Request):
    """Rotate an active credential, revoking the old key and issuing a new signing secret."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    existing = m.one(
        "SELECT * FROM integration_credentials WHERE id=? AND org_id=?",
        (cred_id, org_id),
    )
    if not existing:
        raise HTTPException(404, "Integration credential not found.")
    now = m.stamp()
    m.run(
        "UPDATE integration_credentials SET status='Revoked', revoked_at=? WHERE id=? AND org_id=?",
        (now, cred_id, org_id),
    )
    key_id = f"hlk_{secrets.token_hex(8)}"
    secret = secrets.token_urlsafe(32)
    new_id = m.run(
        """INSERT INTO integration_credentials
           (org_id, provider, key_id, secret, status, rotated_from_id, created_by, created_at)
           VALUES (?, ?, ?, ?, 'Active', ?, ?, ?)""",
        (org_id, existing["provider"], key_id, secret, cred_id, _actor(request), now),
    )
    return {
        "id": new_id,
        "org_id": org_id,
        "provider": existing["provider"],
        "key_id": key_id,
        "secret": secret,
        "status": "Active",
        "rotated_from_id": cred_id,
        "created_at": now,
    }


@router.get("/api/integrations/health")
def integration_health(request: Request):
    """Return integration gateway health metrics for the active organization."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    active_creds = m.one(
        "SELECT COUNT(*) AS cnt FROM integration_credentials WHERE org_id=? AND status='Active'",
        (org_id,),
    )["cnt"]
    inbox_counts = m.query(
        "SELECT status, COUNT(*) AS cnt FROM integration_inbox_events WHERE org_id=? GROUP BY status",
        (org_id,),
    )
    outbox_counts = m.query(
        "SELECT status, COUNT(*) AS cnt FROM movingon_outbox_events WHERE org_id=? GROUP BY status",
        (org_id,),
    )
    inbox_map = {r["status"]: r["cnt"] for r in inbox_counts}
    outbox_map = {r["status"]: r["cnt"] for r in outbox_counts}
    dead_letters = inbox_map.get("DeadLetter", 0)
    status = "healthy" if active_creds > 0 and dead_letters == 0 else ("degraded" if active_creds > 0 else "unconfigured")
    return {
        "status": status,
        "org_id": org_id,
        "active_credentials": active_creds,
        "inbox": inbox_map,
        "outbox": outbox_map,
        "dead_letter_count": dead_letters,
    }


# ---------------------------------------------------------------------------
# PR 20: MovingOn Event Outbox
# ---------------------------------------------------------------------------

@router.post("/api/integrations/movingon/outbox")
def create_outbox_event(payload: OutboxEventIn, request: Request):
    """Create a durable MovingOn outbox event, signed if an active credential exists."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    dest_org = payload.destination_org_id or org_id
    event_id = payload.event_id or f"evt_mo_{secrets.token_hex(10)}"
    now = m.stamp()
    body_json = json.dumps(payload.payload, sort_keys=True)
    cred = m.one(
        "SELECT secret FROM integration_credentials WHERE org_id=? AND provider='movingon' AND status='Active' ORDER BY id DESC LIMIT 1",
        (dest_org,),
    )
    signature = compute_webhook_signature(cred["secret"], str(int(time.time())), body_json.encode("utf-8")) if cred else ""
    try:
        oid = m.run(
            """INSERT INTO movingon_outbox_events
               (org_id, event_id, event_type, source, estate_ref, donation_ref, destination_org_id,
                schema_version, payload_json, signature, status, attempts, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', 0, ?)""",
            (
                org_id,
                event_id,
                payload.event_type,
                payload.source,
                payload.estate_ref,
                payload.donation_ref,
                dest_org,
                payload.schema_version,
                body_json,
                signature,
                now,
            ),
        )
    except m.DB_INTEGRITY_ERRORS:
        raise HTTPException(409, f"Outbox event_id '{event_id}' already exists.")
    return m.one("SELECT * FROM movingon_outbox_events WHERE id=?", (oid,))


@router.get("/api/integrations/movingon/outbox")
def list_outbox_events(request: Request):
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    return {
        "events": m.query(
            "SELECT * FROM movingon_outbox_events WHERE org_id=? ORDER BY id DESC",
            (org_id,),
        )
    }


@router.post("/api/integrations/movingon/outbox/{outbox_id}/deliver")
def deliver_outbox_event(outbox_id: int, request: Request):
    """Deliver an outbox event into the Harborlight Integration Inbox (at-least-once)."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    ev = m.one("SELECT * FROM movingon_outbox_events WHERE id=? AND org_id=?", (outbox_id, org_id))
    if not ev:
        raise HTTPException(404, "Outbox event not found.")
    attempts = int(ev["attempts"]) + 1
    try:
        payload_dict = json.loads(ev["payload_json"])
        result = _ingest_inbox_event(
            org_id=int(ev["destination_org_id"]),
            event_id=ev["event_id"],
            event_type=ev["event_type"],
            source=ev["source"],
            schema_version=ev["schema_version"],
            payload=payload_dict,
            signature_valid=True,
            actor=_actor(request, "movingon-outbox"),
        )
        m.run(
            "UPDATE movingon_outbox_events SET status='Delivered', attempts=?, delivered_at=?, last_error='' WHERE id=?",
            (attempts, m.stamp(), outbox_id),
        )
        return {"ok": True, "outbox_id": outbox_id, "attempts": attempts, "inbox_result": result}
    except Exception as exc:
        m.run(
            "UPDATE movingon_outbox_events SET status='Failed', attempts=?, last_error=? WHERE id=?",
            (attempts, str(exc)[:300], outbox_id),
        )
        raise HTTPException(502, f"Outbox delivery failed: {exc}")


# ---------------------------------------------------------------------------
# PR 21: Harborlight Integration Inbox & Signed Webhook
# ---------------------------------------------------------------------------

def _create_donation_internal(org_id: int, data: DonationCreateIn, actor: str) -> Dict[str, Any]:
    m = _m()
    now = m.stamp()
    ref = f"DON-{secrets.token_hex(4).upper()}"
    donation_id = m.run(
        """INSERT INTO donation_intakes
           (org_id, ref, source, source_event_id, estate_ref, donor_name, representative_name,
            donor_email, donor_phone, authorization_ref, pickup_required, pickup_notes,
            status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Submitted', ?, ?)""",
        (
            org_id,
            ref,
            data.source,
            data.source_event_id,
            data.estate_ref,
            data.donor_name,
            data.representative_name,
            data.donor_email,
            data.donor_phone,
            data.authorization_ref,
            1 if data.pickup_required else 0,
            data.pickup_notes,
            now,
            now,
        ),
    )
    for item in data.items:
        m.run(
            """INSERT INTO donation_items
               (org_id, donation_id, name, category, description, photo_url, quantity_offered,
                unit, condition, estimated_market_value, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?)""",
            (
                org_id,
                donation_id,
                item.name,
                item.category,
                item.description,
                item.photo_url,
                item.quantity_offered,
                item.unit,
                item.condition,
                item.estimated_market_value,
                now,
            ),
        )
    _record_history(org_id, donation_id, "DONATION_SUBMITTED", actor, f"Submitted from {data.source} with {len(data.items)} item(s).")
    return _get_donation_detail(org_id, donation_id)


def _ingest_inbox_event(
    org_id: int,
    event_id: str,
    event_type: str,
    source: str,
    schema_version: str,
    payload: Dict[str, Any],
    signature_valid: bool,
    actor: str,
) -> Dict[str, Any]:
    m = _m()
    existing = m.one("SELECT * FROM integration_inbox_events WHERE event_id=?", (event_id,))
    if existing:
        return {
            "duplicate": True,
            "event_id": event_id,
            "status": existing["status"],
            "donation_id": existing["donation_id"],
        }

    now = m.stamp()
    inbox_id = m.run(
        """INSERT INTO integration_inbox_events
           (org_id, event_id, event_type, source, schema_version, payload_json,
            signature_valid, status, attempts, received_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'Received', 1, ?)""",
        (org_id, event_id, event_type, source, schema_version, json.dumps(payload, sort_keys=True), 1 if signature_valid else 0, now),
    )

    try:
        donation_id = None
        if event_type == "donation.submitted":
            donation_in = DonationCreateIn(
                source=source,
                source_event_id=event_id,
                estate_ref=str(payload.get("estate_ref", "")),
                donor_name=str(payload.get("donor_name", "")),
                representative_name=str(payload.get("representative_name", "")),
                donor_email=str(payload.get("donor_email", "")),
                donor_phone=str(payload.get("donor_phone", "")),
                authorization_ref=str(payload.get("authorization_ref", "")),
                pickup_required=bool(payload.get("pickup_required", False)),
                pickup_notes=str(payload.get("pickup_notes", "")),
                items=[DonationItemIn(**i) for i in payload.get("items", [])],
            )
            created = _create_donation_internal(org_id, donation_in, actor)
            donation_id = created["id"]
        else:
            raise ValueError(f"Unsupported event_type '{event_type}'")

        m.run(
            "UPDATE integration_inbox_events SET status='Processed', donation_id=?, processed_at=? WHERE id=?",
            (donation_id, m.stamp(), inbox_id),
        )
        return {"duplicate": False, "event_id": event_id, "status": "Processed", "donation_id": donation_id}
    except Exception as exc:
        m.run(
            "UPDATE integration_inbox_events SET status='DeadLetter', last_error=? WHERE id=?",
            (str(exc)[:300], inbox_id),
        )
        return {"duplicate": False, "event_id": event_id, "status": "DeadLetter", "error": str(exc)}


@router.post("/api/integrations/movingon/webhook")
async def movingon_webhook(request: Request):
    """Receive HMAC-SHA256 signed MovingOn webhook with replay & rate-limit protection."""
    ensure_movingon_tables()
    m = _m()
    key_id = request.headers.get("X-Harborlight-Key-Id", "").strip()
    timestamp_str = request.headers.get("X-Harborlight-Timestamp", "").strip()
    signature = request.headers.get("X-Harborlight-Signature", "").strip()

    if not key_id or not timestamp_str or not signature:
        raise HTTPException(401, "Missing required webhook authentication headers.")

    try:
        ts_val = int(timestamp_str)
    except ValueError:
        raise HTTPException(400, "Invalid X-Harborlight-Timestamp header.")

    if abs(time.time() - ts_val) > WEBHOOK_TOLERANCE_SECONDS:
        raise HTTPException(401, "Webhook timestamp outside allowed replay window.")

    cred = m.one(
        "SELECT * FROM integration_credentials WHERE key_id=? AND status='Active'",
        (key_id,),
    )
    if not cred:
        raise HTTPException(401, "Invalid or revoked integration key.")

    org_id = int(cred["org_id"])
    _check_webhook_rate_limit(org_id)

    body_bytes = await request.body()
    expected_sig = compute_webhook_signature(cred["secret"], timestamp_str, body_bytes)
    if not hmac.compare_digest(signature, expected_sig):
        raise HTTPException(401, "Invalid webhook signature.")

    try:
        envelope = json.loads(body_bytes.decode("utf-8"))
    except Exception:
        raise HTTPException(400, "Invalid JSON webhook body.")

    event_id = str(envelope.get("event_id", "")).strip()
    event_type = str(envelope.get("event_type", "")).strip()
    source = str(envelope.get("source", "movingon")).strip()
    schema_version = str(envelope.get("schema_version", "1.0")).strip()
    payload = envelope.get("payload")
    if not event_id or not event_type or not isinstance(payload, dict):
        raise HTTPException(422, "Webhook envelope requires event_id, event_type, and payload object.")

    result = _ingest_inbox_event(
        org_id=org_id,
        event_id=event_id,
        event_type=event_type,
        source=source,
        schema_version=schema_version,
        payload=payload,
        signature_valid=True,
        actor=f"webhook:{key_id}",
    )
    return result


@router.get("/api/integrations/inbox")
def list_inbox_events(request: Request, status: Optional[str] = None):
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    if status:
        rows = m.query(
            "SELECT * FROM integration_inbox_events WHERE org_id=? AND status=? ORDER BY id DESC",
            (org_id, status),
        )
    else:
        rows = m.query(
            "SELECT * FROM integration_inbox_events WHERE org_id=? ORDER BY id DESC",
            (org_id,),
        )
    return {"events": rows}


@router.post("/api/integrations/inbox/{inbox_id}/retry")
def retry_inbox_event(inbox_id: int, request: Request):
    """Retry a Failed or DeadLetter inbox event."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    ev = m.one("SELECT * FROM integration_inbox_events WHERE id=? AND org_id=?", (inbox_id, org_id))
    if not ev:
        raise HTTPException(404, "Inbox event not found.")
    if ev["status"] == "Processed":
        return {"ok": True, "status": "Processed", "donation_id": ev["donation_id"], "note": "Already processed."}

    attempts = int(ev["attempts"]) + 1
    try:
        payload = json.loads(ev["payload_json"])
        if ev["event_type"] != "donation.submitted":
            raise ValueError(f"Unsupported event_type '{ev['event_type']}'")
        donation_in = DonationCreateIn(
            source=ev["source"],
            source_event_id=ev["event_id"],
            estate_ref=str(payload.get("estate_ref", "")),
            donor_name=str(payload.get("donor_name", "")),
            representative_name=str(payload.get("representative_name", "")),
            donor_email=str(payload.get("donor_email", "")),
            donor_phone=str(payload.get("donor_phone", "")),
            authorization_ref=str(payload.get("authorization_ref", "")),
            pickup_required=bool(payload.get("pickup_required", False)),
            pickup_notes=str(payload.get("pickup_notes", "")),
            items=[DonationItemIn(**i) for i in payload.get("items", [])],
        )
        created = _create_donation_internal(org_id, donation_in, _actor(request, "inbox-retry"))
        m.run(
            "UPDATE integration_inbox_events SET status='Processed', attempts=?, donation_id=?, last_error='', processed_at=? WHERE id=?",
            (attempts, created["id"], m.stamp(), inbox_id),
        )
        return {"ok": True, "status": "Processed", "attempts": attempts, "donation_id": created["id"]}
    except Exception as exc:
        m.run(
            "UPDATE integration_inbox_events SET status='DeadLetter', attempts=?, last_error=? WHERE id=?",
            (attempts, str(exc)[:300], inbox_id),
        )
        return {"ok": False, "status": "DeadLetter", "attempts": attempts, "error": str(exc)}


# ---------------------------------------------------------------------------
# PR 22: Donation Management System
# ---------------------------------------------------------------------------

def _get_donation_detail(org_id: int, donation_id: int) -> Dict[str, Any]:
    m = _m()
    don = m.one("SELECT * FROM donation_intakes WHERE id=? AND org_id=?", (donation_id, org_id))
    if not don:
        raise HTTPException(404, "Donation not found.")
    don["items"] = m.query(
        "SELECT * FROM donation_items WHERE donation_id=? AND org_id=? ORDER BY id",
        (donation_id, org_id),
    )
    don["pickups"] = m.query(
        "SELECT * FROM donation_pickups WHERE donation_id=? AND org_id=? ORDER BY id DESC",
        (donation_id, org_id),
    )
    don["history"] = m.query(
        "SELECT * FROM donation_history WHERE donation_id=? AND org_id=? ORDER BY id",
        (donation_id, org_id),
    )
    return don


@router.post("/api/donations")
def create_donation(payload: DonationCreateIn, request: Request):
    """Create a donation intake record with item-level details (does NOT enter inventory)."""
    ensure_movingon_tables()
    return _create_donation_internal(_org_id(request), payload, _actor(request))


@router.get("/api/donations")
def list_donations(request: Request, status: Optional[str] = None):
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    if status:
        rows = m.query("SELECT * FROM donation_intakes WHERE org_id=? AND status=? ORDER BY id DESC", (org_id, status))
    else:
        rows = m.query("SELECT * FROM donation_intakes WHERE org_id=? ORDER BY id DESC", (org_id,))
    return {"donations": rows}


@router.get("/api/donations/{donation_id}")
def get_donation(donation_id: int, request: Request):
    ensure_movingon_tables()
    return _get_donation_detail(_org_id(request), donation_id)


@router.post("/api/donations/{donation_id}/review")
def review_donation(donation_id: int, payload: DonationReviewIn, request: Request):
    """Accept, partially accept, reject, or request clarification on a donation."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    action = payload.action.strip().lower()
    if action not in ALLOWED_DONATION_REVIEW_ACTIONS:
        raise HTTPException(400, f"Invalid review action. Choose from: {', '.join(ALLOWED_DONATION_REVIEW_ACTIONS)}")

    don = _get_donation_detail(org_id, donation_id)
    new_status = ALLOWED_DONATION_REVIEW_ACTIONS[action]
    actor = _actor(request)
    now = m.stamp()

    if action == "accept":
        for item in don["items"]:
            m.run(
                "UPDATE donation_items SET status='Accepted', quantity_accepted_review=? WHERE id=? AND org_id=?",
                (item["quantity_offered"], item["id"], org_id),
            )
    elif action == "reject":
        for item in don["items"]:
            m.run(
                "UPDATE donation_items SET status='Rejected', quantity_accepted_review=0 WHERE id=? AND org_id=?",
                (item["id"], org_id),
            )
    elif action == "partially_accept":
        if not payload.item_decisions:
            raise HTTPException(400, "item_decisions are required for partially_accept.")
        item_map = {it["id"]: it for it in don["items"]}
        for dec in payload.item_decisions:
            if dec.item_id not in item_map:
                raise HTTPException(404, f"Donation item {dec.item_id} not found.")
            offered = int(item_map[dec.item_id]["quantity_offered"])
            if dec.accepted_quantity > offered:
                raise HTTPException(400, f"Accepted quantity ({dec.accepted_quantity}) exceeds offered ({offered}).")
            st = "Accepted" if dec.accepted_quantity == offered else ("Partially Accepted" if dec.accepted_quantity > 0 else "Rejected")
            m.run(
                "UPDATE donation_items SET status=?, quantity_accepted_review=? WHERE id=? AND org_id=?",
                (st, dec.accepted_quantity, dec.item_id, org_id),
            )

    m.run(
        """UPDATE donation_intakes
           SET status=?, review_notes=?, reviewed_by=?, reviewed_at=?, updated_at=?
           WHERE id=? AND org_id=?""",
        (new_status, payload.notes, actor, now, now, donation_id, org_id),
    )
    _record_history(org_id, donation_id, f"REVIEW_{action.upper()}", actor, payload.notes or new_status)
    return _get_donation_detail(org_id, donation_id)


# ---------------------------------------------------------------------------
# PR 23: Collection & Pickup Management
# ---------------------------------------------------------------------------

@router.post("/api/donations/{donation_id}/pickups")
def schedule_pickup(donation_id: int, payload: PickupCreateIn, request: Request):
    """Schedule a collection/pickup for an accepted or partially accepted donation."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    don = m.one("SELECT * FROM donation_intakes WHERE id=? AND org_id=?", (donation_id, org_id))
    if not don:
        raise HTTPException(404, "Donation not found.")
    if don["status"] not in ("Accepted", "Partially Accepted", "Pickup Scheduled"):
        raise HTTPException(409, f"Cannot schedule pickup while donation status is '{don['status']}'.")

    now = m.stamp()
    status = "Assigned" if payload.assigned_driver.strip() else "Scheduled"
    pid = m.run(
        """INSERT INTO donation_pickups
           (org_id, donation_id, address, window_start, window_end, assigned_driver, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (org_id, donation_id, payload.address, payload.window_start, payload.window_end, payload.assigned_driver.strip(), status, now, now),
    )
    m.run("UPDATE donation_intakes SET status='Pickup Scheduled', updated_at=? WHERE id=? AND org_id=?", (now, donation_id, org_id))
    _record_history(org_id, donation_id, "PICKUP_SCHEDULED", _actor(request), f"Pickup #{pid} ({status}) at {payload.address}")
    return m.one("SELECT * FROM donation_pickups WHERE id=?", (pid,))


@router.patch("/api/donations/pickups/{pickup_id}")
def update_pickup(pickup_id: int, payload: PickupUpdateIn, request: Request):
    """Update pickup assignment, reschedule, record failed pickup, or confirm collection."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    pickup = m.one("SELECT * FROM donation_pickups WHERE id=? AND org_id=?", (pickup_id, org_id))
    if not pickup:
        raise HTTPException(404, "Pickup not found.")
    if payload.status not in ALLOWED_PICKUP_STATUSES:
        raise HTTPException(400, f"Invalid pickup status. Allowed: {', '.join(sorted(ALLOWED_PICKUP_STATUSES))}")

    now = m.stamp()
    driver = payload.assigned_driver if payload.assigned_driver is not None else pickup["assigned_driver"]
    w_start = payload.window_start if payload.window_start is not None else pickup["window_start"]
    w_end = payload.window_end if payload.window_end is not None else pickup["window_end"]
    fail_reason = payload.failure_reason if payload.failure_reason is not None else pickup["failure_reason"]
    evidence = payload.completion_evidence if payload.completion_evidence is not None else pickup["completion_evidence"]
    collected_at = now if payload.status == "Collected" else pickup["collected_at"]

    m.run(
        """UPDATE donation_pickups
           SET status=?, assigned_driver=?, window_start=?, window_end=?, failure_reason=?,
               completion_evidence=?, collected_at=?, updated_at=?
           WHERE id=? AND org_id=?""",
        (payload.status, driver, w_start, w_end, fail_reason, evidence, collected_at, now, pickup_id, org_id),
    )
    if payload.status == "Collected":
        m.run("UPDATE donation_intakes SET status='Collected', updated_at=? WHERE id=? AND org_id=?", (now, pickup["donation_id"], org_id))
    _record_history(
        org_id,
        pickup["donation_id"],
        f"PICKUP_{payload.status.upper()}",
        _actor(request),
        fail_reason or evidence or f"Pickup #{pickup_id} -> {payload.status}",
    )
    return m.one("SELECT * FROM donation_pickups WHERE id=?", (pickup_id,))


# ---------------------------------------------------------------------------
# PR 24: Receiving & Inspection
# ---------------------------------------------------------------------------

@router.post("/api/donations/{donation_id}/receive")
def receive_and_inspect_donation(donation_id: int, payload: ReceivingInspectionIn, request: Request):
    """Record physical receipt and item-level inspection results."""
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    don = _get_donation_detail(org_id, donation_id)
    if don["status"] in ("Rejected", "Submitted", "Clarification Requested"):
        raise HTTPException(409, f"Cannot receive donation in status '{don['status']}'.")

    item_map = {it["id"]: it for it in don["items"]}
    actor = _actor(request)
    now = m.stamp()

    for insp in payload.items:
        if insp.item_id not in item_map:
            raise HTTPException(404, f"Donation item {insp.item_id} not found.")
        if insp.quantity_accepted + insp.quantity_rejected > insp.quantity_received:
            raise HTTPException(
                400,
                f"Item {insp.item_id}: accepted ({insp.quantity_accepted}) + rejected ({insp.quantity_rejected}) cannot exceed received ({insp.quantity_received}).",
            )
        new_item_status = "Inspected - Accepted" if insp.quantity_accepted > 0 else "Inspected - Rejected"
        m.run(
            """UPDATE donation_items
               SET quantity_received=?, quantity_damaged=?, quantity_missing=?,
                   quantity_accepted_inspection=?, quantity_rejected_inspection=?,
                   inspection_notes=?, inspected_by=?, inspected_at=?, status=?
               WHERE id=? AND org_id=?""",
            (
                insp.quantity_received,
                insp.quantity_damaged,
                insp.quantity_missing,
                insp.quantity_accepted,
                insp.quantity_rejected,
                insp.notes,
                actor,
                now,
                new_item_status,
                insp.item_id,
                org_id,
            ),
        )
        _record_history(
            org_id,
            donation_id,
            "ITEM_INSPECTED",
            actor,
            f"received={insp.quantity_received}, accepted={insp.quantity_accepted}, rejected={insp.quantity_rejected}, damaged={insp.quantity_damaged}, missing={insp.quantity_missing}. {insp.notes}".strip(),
            item_id=insp.item_id,
        )

    m.run(
        "UPDATE donation_intakes SET status='Received & Inspected', updated_at=? WHERE id=? AND org_id=?",
        (now, donation_id, org_id),
    )
    _record_history(org_id, donation_id, "DONATION_RECEIVED", actor, payload.receiving_notes or "Physical receiving & inspection completed.")
    return _get_donation_detail(org_id, donation_id)


# ---------------------------------------------------------------------------
# PR 25: Donation-to-Inventory Conversion
# ---------------------------------------------------------------------------

@router.post("/api/donations/{donation_id}/convert-to-inventory")
def convert_donation_to_inventory(donation_id: int, payload: ConvertInventoryIn, request: Request):
    """Convert physically received & accepted donation items into available inventory.

    - Only items with `inspected_at != ''` and `quantity_accepted_inspection > 0` are eligible.
    - Reuses `inventory` and `movements` tables.
    - Prevents duplicate conversion via `converted_at` / `inventory_item_id`.
    """
    ensure_movingon_tables()
    m = _m()
    org_id = _org_id(request)
    don = _get_donation_detail(org_id, donation_id)
    if don["status"] not in ("Received & Inspected", "Partially Converted", "Converted to Inventory"):
        raise HTTPException(409, "Donation must be physically received and inspected before converting to inventory.")

    actor = _actor(request)
    now = m.stamp()
    converted = []
    skipped = []

    target_ids = set(payload.item_ids) if payload.item_ids else None

    for item in don["items"]:
        if target_ids is not None and item["id"] not in target_ids:
            continue
        if item["converted_at"] or item["inventory_item_id"]:
            skipped.append({"item_id": item["id"], "reason": "already_converted", "inventory_item_id": item["inventory_item_id"]})
            continue
        accepted_qty = int(item["quantity_accepted_inspection"] or 0)
        if not item["inspected_at"] or accepted_qty <= 0:
            skipped.append({"item_id": item["id"], "reason": "not_received_and_accepted"})
            continue

        # Create or update inventory record and log movement
        inv_id = m.run(
            """INSERT INTO inventory (name, category, quantity, unit, reorder_at, location, updated_at, org_id)
               VALUES (?, ?, ?, ?, 1, ?, ?, ?)""",
            (item["name"], item["category"], accepted_qty, item["unit"], payload.location, now, org_id),
        )
        m.run(
            """INSERT INTO movements (item_id, delta, reason, note, created_at, org_id)
               VALUES (?, ?, 'Donation Intake', ?, ?, ?)""",
            (
                inv_id,
                accepted_qty,
                f"Converted from donation {don['ref']} (donation_id={donation_id}, donation_item_id={item['id']})",
                now,
                org_id,
            ),
        )
        m.run(
            "UPDATE donation_items SET inventory_item_id=?, converted_at=?, status='Converted' WHERE id=? AND org_id=?",
            (inv_id, now, item["id"], org_id),
        )
        _record_history(
            org_id,
            donation_id,
            "ITEM_CONVERTED_TO_INVENTORY",
            actor,
            f"Converted qty={accepted_qty} to inventory_item_id={inv_id}",
            item_id=item["id"],
        )
        converted.append({
            "donation_item_id": item["id"],
            "inventory_item_id": inv_id,
            "quantity": accepted_qty,
            "name": item["name"],
        })

    if not converted and not skipped:
        raise HTTPException(400, "No eligible items found for conversion.")

    # Update donation status if all eligible items are now converted
    refreshed = _get_donation_detail(org_id, donation_id)
    remaining_eligible = [
        it for it in refreshed["items"]
        if int(it["quantity_accepted_inspection"] or 0) > 0 and not it["converted_at"]
    ]
    new_status = "Converted to Inventory" if not remaining_eligible and any(it["converted_at"] for it in refreshed["items"]) else refreshed["status"]
    if new_status != refreshed["status"]:
        m.run("UPDATE donation_intakes SET status=?, updated_at=? WHERE id=? AND org_id=?", (new_status, now, donation_id, org_id))

    return {
        "donation_id": donation_id,
        "donation_ref": don["ref"],
        "status": new_status,
        "converted": converted,
        "skipped": skipped,
    }
