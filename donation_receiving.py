"""Harborlight PR 1.5 — 3.5 Donation receiving and inventory traceability.

Supports the full donation receiving lifecycle:
  Pledged -> Scheduled (optional) -> Received -> Inspected
  -> Accepted / Rejected / Partially Accepted
  -> Inventory Posted -> Acknowledged

Key invariants:
- Accepted in-kind donations create traceable inventory transactions exactly once.
- Rejected items never enter available stock.
- Partial acceptance posts only accepted quantities.
- Duplicate submissions are prevented via idempotency keys.
- Inventory posting runs inside a single DB transaction with rollback on error.
- Donor -> receipt -> lot -> inventory movement traceability is preserved.
- Monetary donations stay in a separate ledger/workflow (never touching inventory)
  and Harborlight is not presented as accounting or tax-preparation software.
"""
from __future__ import annotations

import html as html_lib
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/donation-receiving", tags=["donation-receiving"])

NON_ACCOUNTING_DISCLAIMER = (
    "Operational receipt only. Harborlight is not accounting or tax-preparation "
    "software and does not provide tax valuation or legal advice."
)

LIFECYCLE_STATES = (
    "Pledged",
    "Scheduled",
    "Received",
    "Inspected",
    "Accepted",
    "Rejected",
    "Partially Accepted",
    "Inventory Posted",
    "Acknowledged",
)

ALLOWED_TRANSITIONS: Dict[str, frozenset[str]] = {
    "Pledged": frozenset({"Scheduled", "Received", "Rejected"}),
    "Scheduled": frozenset({"Received", "Rejected"}),
    "Received": frozenset({"Inspected"}),
    "Inspected": frozenset({"Accepted", "Rejected", "Partially Accepted"}),
    "Accepted": frozenset({"Inventory Posted", "Acknowledged"}),
    "Partially Accepted": frozenset({"Inventory Posted", "Acknowledged"}),
    "Rejected": frozenset({"Acknowledged"}),
    "Inventory Posted": frozenset({"Acknowledged"}),
    "Acknowledged": frozenset(),
}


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
    return request.headers.get("X-Actor", "staff")


def ensure_donation_receiving_tables() -> None:
    """Create donation receiving, line item, lot traceability, and monetary ledger tables."""
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS donation_receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                receipt_number TEXT NOT NULL UNIQUE,
                idempotency_key TEXT,
                donor_id INTEGER,
                donor_name TEXT NOT NULL,
                donor_email TEXT DEFAULT '',
                donation_type TEXT NOT NULL CHECK(donation_type IN ('In-kind', 'Monetary')),
                status TEXT NOT NULL DEFAULT 'Pledged',
                scheduled_for TEXT,
                received_at TEXT,
                received_by TEXT DEFAULT '',
                inspected_at TEXT,
                inspected_by TEXT DEFAULT '',
                disposition TEXT DEFAULT '',
                disposition_notes TEXT DEFAULT '',
                restrictions TEXT DEFAULT '',
                inventory_posted_at TEXT,
                inventory_posted_by TEXT DEFAULT '',
                acknowledgement_status TEXT NOT NULL DEFAULT 'Pending',
                acknowledgement_method TEXT DEFAULT '',
                acknowledged_at TEXT,
                acknowledged_by TEXT DEFAULT '',
                acknowledgement_note TEXT DEFAULT '',
                created_by TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(org_id, idempotency_key)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS donation_receipt_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                receipt_id INTEGER NOT NULL,
                item_name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'General',
                unit TEXT NOT NULL DEFAULT 'items',
                location TEXT NOT NULL DEFAULT 'Pantry',
                quantity_pledged INTEGER NOT NULL DEFAULT 0,
                quantity_received INTEGER NOT NULL DEFAULT 0,
                quantity_accepted INTEGER NOT NULL DEFAULT 0,
                quantity_rejected INTEGER NOT NULL DEFAULT 0,
                condition TEXT DEFAULT 'Good',
                restrictions TEXT DEFAULT '',
                rejection_reason TEXT DEFAULT '',
                lot_code TEXT DEFAULT '',
                expiry_date TEXT DEFAULT '',
                inventory_item_id INTEGER,
                inventory_movement_id INTEGER,
                posted_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(receipt_id) REFERENCES donation_receipts(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS monetary_donation_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                receipt_id INTEGER NOT NULL UNIQUE,
                donor_id INTEGER,
                donor_name TEXT NOT NULL,
                amount REAL NOT NULL CHECK(amount > 0),
                currency TEXT NOT NULL DEFAULT 'USD',
                payment_method TEXT DEFAULT '',
                restrictions TEXT DEFAULT '',
                received_at TEXT NOT NULL,
                recorded_by TEXT DEFAULT '',
                disclaimer TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(receipt_id) REFERENCES donation_receipts(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS donation_receiving_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                receipt_id INTEGER NOT NULL,
                from_status TEXT DEFAULT '',
                to_status TEXT NOT NULL,
                actor TEXT NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(receipt_id) REFERENCES donation_receipts(id)
            )
            """
        )


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class ReceiptItemCreate(BaseModel):
    item_name: str = Field(..., min_length=1, max_length=200)
    category: str = Field(default="General", max_length=100)
    unit: str = Field(default="items", max_length=40)
    location: str = Field(default="Pantry", max_length=100)
    quantity_pledged: int = Field(..., gt=0)
    condition: str = Field(default="Good", max_length=80)
    restrictions: str = Field(default="", max_length=300)
    expiry_date: str = Field(default="", max_length=40)


class DonationReceiptCreate(BaseModel):
    donor_id: Optional[int] = None
    donor_name: str = Field(..., min_length=1, max_length=200)
    donor_email: str = Field(default="", max_length=200)
    donation_type: str = Field(default="In-kind", pattern="^(In-kind|Monetary)$")
    scheduled_for: Optional[str] = None
    restrictions: str = Field(default="", max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)
    items: List[ReceiptItemCreate] = Field(default_factory=list)
    # Monetary-only fields
    monetary_amount: Optional[float] = Field(default=None, gt=0)
    currency: str = Field(default="USD", max_length=10)
    payment_method: str = Field(default="", max_length=80)


class SchedulePayload(BaseModel):
    scheduled_for: str = Field(..., min_length=1, max_length=60)
    note: str = Field(default="", max_length=300)


class ReceiveItemPayload(BaseModel):
    item_id: int
    quantity_received: int = Field(..., ge=0)
    condition: Optional[str] = None


class ReceivePayload(BaseModel):
    received_by: Optional[str] = None
    received_at: Optional[str] = None
    items: List[ReceiveItemPayload] = Field(default_factory=list)
    note: str = Field(default="", max_length=300)


class InspectItemDecision(BaseModel):
    item_id: int
    quantity_accepted: int = Field(..., ge=0)
    quantity_rejected: int = Field(..., ge=0)
    condition: Optional[str] = None
    rejection_reason: str = Field(default="", max_length=300)
    restrictions: Optional[str] = None
    lot_code: Optional[str] = None
    expiry_date: Optional[str] = None


class InspectPayload(BaseModel):
    inspected_by: Optional[str] = None
    items: List[InspectItemDecision] = Field(..., min_length=1)
    disposition_notes: str = Field(default="", max_length=500)


class AcknowledgePayload(BaseModel):
    method: str = Field(default="email", pattern="^(email|print|letter|in_person)$")
    note: str = Field(default="", max_length=500)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _record_event(c, org_id: int, receipt_id: int, from_status: str, to_status: str, actor: str, note: str = "") -> None:
    m = _m()
    c.execute(
        """
        INSERT INTO donation_receiving_events (org_id, receipt_id, from_status, to_status, actor, note, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (org_id, receipt_id, from_status, to_status, actor, note, m.stamp()),
    )


def _fetch_receipt_detail(c, org_id: int, receipt_id: int) -> Dict[str, Any]:
    row = c.execute(
        "SELECT * FROM donation_receipts WHERE id = ? AND org_id = ?",
        (receipt_id, org_id),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Donation receipt not found.")
    receipt = dict(row)
    items = [
        dict(r)
        for r in c.execute(
            "SELECT * FROM donation_receipt_items WHERE receipt_id = ? AND org_id = ? ORDER BY id ASC",
            (receipt_id, org_id),
        ).fetchall()
    ]
    events = [
        dict(r)
        for r in c.execute(
            "SELECT * FROM donation_receiving_events WHERE receipt_id = ? AND org_id = ? ORDER BY id ASC",
            (receipt_id, org_id),
        ).fetchall()
    ]
    monetary = c.execute(
        "SELECT * FROM monetary_donation_ledger WHERE receipt_id = ? AND org_id = ?",
        (receipt_id, org_id),
    ).fetchone()
    receipt["items"] = items
    receipt["events"] = events
    receipt["monetary_ledger"] = dict(monetary) if monetary else None
    receipt["disclaimer"] = NON_ACCOUNTING_DISCLAIMER
    return receipt


def _assert_transition(current: str, target: str) -> None:
    if target not in ALLOWED_TRANSITIONS.get(current, frozenset()):
        raise HTTPException(
            409,
            f"Invalid lifecycle transition from '{current}' to '{target}'.",
        )


def _generate_receipt_number() -> str:
    return f"DR-{uuid.uuid4().hex[:10].upper()}"


def _generate_lot_code(receipt_id: int, item_id: int) -> str:
    return f"LOT-{receipt_id:04d}-{item_id:04d}"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/receipts")
def list_receipts(request: Request, status: Optional[str] = None, donation_type: Optional[str] = None) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    sql = "SELECT * FROM donation_receipts WHERE org_id = ?"
    params: List[Any] = [org_id]
    if status:
        sql += " AND status = ?"
        params.append(status)
    if donation_type:
        sql += " AND donation_type = ?"
        params.append(donation_type)
    sql += " ORDER BY id DESC"
    with m.connect() as c:
        rows = [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]
    return {"receipts": rows, "count": len(rows)}


@router.post("/receipts", status_code=201)
def create_receipt(payload: DonationReceiptCreate, request: Request) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    if payload.donation_type == "In-kind" and not payload.items:
        raise HTTPException(400, "In-kind donations must include at least one item.")
    if payload.donation_type == "Monetary":
        if payload.monetary_amount is None or payload.monetary_amount <= 0:
            raise HTTPException(400, "Monetary donations require a positive monetary_amount.")
        if payload.items:
            raise HTTPException(400, "Monetary donations cannot include in-kind inventory items.")

    with m.connect() as c:
        if payload.idempotency_key:
            existing = c.execute(
                "SELECT id FROM donation_receipts WHERE org_id = ? AND idempotency_key = ?",
                (org_id, payload.idempotency_key),
            ).fetchone()
            if existing:
                detail = _fetch_receipt_detail(c, org_id, int(existing["id"]))
                detail["idempotent_replay"] = True
                return detail

        initial_status = "Scheduled" if payload.scheduled_for else "Pledged"
        receipt_number = _generate_receipt_number()
        cur = c.execute(
            """
            INSERT INTO donation_receipts (
                org_id, receipt_number, idempotency_key, donor_id, donor_name, donor_email,
                donation_type, status, scheduled_for, restrictions, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                receipt_number,
                payload.idempotency_key,
                payload.donor_id,
                payload.donor_name.strip(),
                payload.donor_email.strip(),
                payload.donation_type,
                initial_status,
                payload.scheduled_for,
                payload.restrictions.strip(),
                actor,
                now,
                now,
            ),
        )
        receipt_id = int(cur.lastrowid)

        if payload.donation_type == "In-kind":
            for item in payload.items:
                c.execute(
                    """
                    INSERT INTO donation_receipt_items (
                        org_id, receipt_id, item_name, category, unit, location,
                        quantity_pledged, condition, restrictions, expiry_date, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        org_id,
                        receipt_id,
                        item.item_name.strip(),
                        item.category.strip(),
                        item.unit.strip(),
                        item.location.strip(),
                        item.quantity_pledged,
                        item.condition.strip(),
                        item.restrictions.strip(),
                        item.expiry_date.strip(),
                        now,
                        now,
                    ),
                )
        else:
            c.execute(
                """
                INSERT INTO monetary_donation_ledger (
                    org_id, receipt_id, donor_id, donor_name, amount, currency,
                    payment_method, restrictions, received_at, recorded_by, disclaimer, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    org_id,
                    receipt_id,
                    payload.donor_id,
                    payload.donor_name.strip(),
                    float(payload.monetary_amount),
                    payload.currency.strip().upper(),
                    payload.payment_method.strip(),
                    payload.restrictions.strip(),
                    now,
                    actor,
                    NON_ACCOUNTING_DISCLAIMER,
                    now,
                ),
            )

        _record_event(c, org_id, receipt_id, "", initial_status, actor, "Donation receipt created")
        detail = _fetch_receipt_detail(c, org_id, receipt_id)
        detail["idempotent_replay"] = False
        return detail


@router.get("/receipts/{receipt_id}")
def get_receipt(receipt_id: int, request: Request) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        return _fetch_receipt_detail(c, org_id, receipt_id)


@router.post("/receipts/{receipt_id}/schedule")
def schedule_receipt(receipt_id: int, payload: SchedulePayload, request: Request) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    with m.connect() as c:
        row = c.execute(
            "SELECT status FROM donation_receipts WHERE id = ? AND org_id = ?",
            (receipt_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Donation receipt not found.")
        _assert_transition(row["status"], "Scheduled")
        c.execute(
            "UPDATE donation_receipts SET status = 'Scheduled', scheduled_for = ?, updated_at = ? WHERE id = ? AND org_id = ?",
            (payload.scheduled_for, now, receipt_id, org_id),
        )
        _record_event(c, org_id, receipt_id, row["status"], "Scheduled", actor, payload.note or "Scheduled for receiving")
        return _fetch_receipt_detail(c, org_id, receipt_id)


@router.post("/receipts/{receipt_id}/receive")
def receive_donation(receipt_id: int, payload: ReceivePayload, request: Request) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    actor = payload.received_by or _actor(request)
    now = m.stamp()
    received_at = payload.received_at or now
    with m.connect() as c:
        row = c.execute(
            "SELECT status, donation_type FROM donation_receipts WHERE id = ? AND org_id = ?",
            (receipt_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Donation receipt not found.")
        _assert_transition(row["status"], "Received")

        if row["donation_type"] == "In-kind":
            if payload.items:
                for it in payload.items:
                    existing_item = c.execute(
                        "SELECT id FROM donation_receipt_items WHERE id = ? AND receipt_id = ? AND org_id = ?",
                        (it.item_id, receipt_id, org_id),
                    ).fetchone()
                    if not existing_item:
                        raise HTTPException(404, f"Receipt item {it.item_id} not found.")
                    if it.condition is not None:
                        c.execute(
                            "UPDATE donation_receipt_items SET quantity_received = ?, condition = ?, updated_at = ? WHERE id = ? AND org_id = ?",
                            (it.quantity_received, it.condition.strip(), now, it.item_id, org_id),
                        )
                    else:
                        c.execute(
                            "UPDATE donation_receipt_items SET quantity_received = ?, updated_at = ? WHERE id = ? AND org_id = ?",
                            (it.quantity_received, now, it.item_id, org_id),
                        )
            else:
                # Default received quantities to pledged quantities if not individually overridden
                c.execute(
                    "UPDATE donation_receipt_items SET quantity_received = quantity_pledged, updated_at = ? WHERE receipt_id = ? AND org_id = ?",
                    (now, receipt_id, org_id),
                )

        c.execute(
            """
            UPDATE donation_receipts
            SET status = 'Received', received_at = ?, received_by = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (received_at, actor, now, receipt_id, org_id),
        )
        _record_event(c, org_id, receipt_id, row["status"], "Received", actor, payload.note or "Physically received")
        return _fetch_receipt_detail(c, org_id, receipt_id)


@router.post("/receipts/{receipt_id}/inspect")
def inspect_donation(receipt_id: int, payload: InspectPayload, request: Request) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    actor = payload.inspected_by or _actor(request)
    now = m.stamp()

    with m.connect() as c:
        row = c.execute(
            "SELECT status, donation_type FROM donation_receipts WHERE id = ? AND org_id = ?",
            (receipt_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Donation receipt not found.")
        if row["donation_type"] != "In-kind":
            raise HTTPException(400, "Inspection applies only to in-kind donations.")
        _assert_transition(row["status"], "Inspected")

        total_accepted = 0
        total_rejected = 0

        for dec in payload.items:
            item_row = c.execute(
                "SELECT id, quantity_received, condition, restrictions, expiry_date FROM donation_receipt_items WHERE id = ? AND receipt_id = ? AND org_id = ?",
                (dec.item_id, receipt_id, org_id),
            ).fetchone()
            if not item_row:
                raise HTTPException(404, f"Receipt item {dec.item_id} not found.")
            if dec.quantity_accepted + dec.quantity_rejected > int(item_row["quantity_received"]):
                raise HTTPException(
                    400,
                    f"Accepted ({dec.quantity_accepted}) + rejected ({dec.quantity_rejected}) exceeds received ({item_row['quantity_received']}) for item {dec.item_id}.",
                )
            lot_code = (dec.lot_code or _generate_lot_code(receipt_id, dec.item_id)) if dec.quantity_accepted > 0 else ""
            c.execute(
                """
                UPDATE donation_receipt_items
                SET quantity_accepted = ?,
                    quantity_rejected = ?,
                    condition = ?,
                    rejection_reason = ?,
                    restrictions = ?,
                    lot_code = ?,
                    expiry_date = ?,
                    updated_at = ?
                WHERE id = ? AND org_id = ?
                """,
                (
                    dec.quantity_accepted,
                    dec.quantity_rejected,
                    dec.condition.strip() if dec.condition is not None else item_row["condition"],
                    dec.rejection_reason.strip(),
                    dec.restrictions.strip() if dec.restrictions is not None else item_row["restrictions"],
                    lot_code,
                    dec.expiry_date.strip() if dec.expiry_date is not None else item_row["expiry_date"],
                    now,
                    dec.item_id,
                    org_id,
                ),
            )
            total_accepted += dec.quantity_accepted
            total_rejected += dec.quantity_rejected

        if total_accepted > 0 and total_rejected == 0:
            disposition = "Accepted"
        elif total_accepted == 0:
            disposition = "Rejected"
        else:
            disposition = "Partially Accepted"

        _record_event(c, org_id, receipt_id, row["status"], "Inspected", actor, "Inspection completed")
        c.execute(
            """
            UPDATE donation_receipts
            SET status = ?, inspected_at = ?, inspected_by = ?, disposition = ?, disposition_notes = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (disposition, now, actor, disposition, payload.disposition_notes.strip(), now, receipt_id, org_id),
        )
        _record_event(c, org_id, receipt_id, "Inspected", disposition, actor, payload.disposition_notes.strip() or f"Disposition: {disposition}")
        return _fetch_receipt_detail(c, org_id, receipt_id)


def _post_accepted_items_in_tx(c, org_id: int, receipt_id: int, receipt_number: str, donor_name: str, actor: str, now: str) -> List[Dict[str, Any]]:
    """Post all accepted in-kind items to inventory inside the caller's transaction."""
    items = c.execute(
        "SELECT * FROM donation_receipt_items WHERE receipt_id = ? AND org_id = ? ORDER BY id ASC",
        (receipt_id, org_id),
    ).fetchall()
    posted_records: List[Dict[str, Any]] = []
    for item in items:
        qty_accepted = int(item["quantity_accepted"])
        if qty_accepted <= 0:
            continue
        if item["inventory_movement_id"] is not None:
            raise HTTPException(409, f"Item {item['id']} has already been posted to inventory.")

        inv = c.execute(
            "SELECT id, quantity FROM inventory WHERE org_id = ? AND name = ? AND category = ?",
            (org_id, item["item_name"], item["category"]),
        ).fetchone()
        if inv:
            inv_id = int(inv["id"])
            c.execute(
                "UPDATE inventory SET quantity = quantity + ?, updated_at = ? WHERE id = ? AND org_id = ?",
                (qty_accepted, now, inv_id, org_id),
            )
        else:
            cur = c.execute(
                """
                INSERT INTO inventory (name, category, quantity, unit, reorder_at, location, updated_at, org_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (item["item_name"], item["category"], qty_accepted, item["unit"], 10, item["location"], now, org_id),
            )
            inv_id = int(cur.lastrowid)

        lot_code = item["lot_code"] or _generate_lot_code(receipt_id, int(item["id"]))
        note = f"Donation receipt {receipt_number} | donor={donor_name} | lot={lot_code}"
        mov_cur = c.execute(
            """
            INSERT INTO movements (item_id, delta, reason, note, created_at, org_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (inv_id, qty_accepted, "Donation received", note, now, org_id),
        )
        mov_id = int(mov_cur.lastrowid)

        c.execute(
            """
            UPDATE donation_receipt_items
            SET lot_code = ?, inventory_item_id = ?, inventory_movement_id = ?, posted_at = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (lot_code, inv_id, mov_id, now, now, int(item["id"]), org_id),
        )

        # Also post accepted quantity into canonical food_inventory ledger & lots (PR-01/PR-02)
        fi_item = c.execute(
            "SELECT id, quantity_on_hand, reserved_quantity FROM food_inventory_items WHERE org_id = ? AND name = ? AND category = ?",
            (org_id, item["item_name"], item["category"]),
        ).fetchone()
        if fi_item:
            fi_item_id = int(fi_item["id"])
            new_on_hand = int(fi_item["quantity_on_hand"]) + qty_accepted
            c.execute(
                "UPDATE food_inventory_items SET quantity_on_hand = ?, updated_at = ? WHERE id = ? AND org_id = ?",
                (new_on_hand, now, fi_item_id, org_id),
            )
        else:
            fi_cur = c.execute(
                """
                INSERT INTO food_inventory_items(
                    org_id, name, category, description, unit, location,
                    quantity_on_hand, reserved_quantity, low_stock_threshold,
                    donation_source, received_at, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,0,10,?,?,?,?)
                """,
                (
                    org_id,
                    item["item_name"],
                    item["category"],
                    "",
                    item["unit"],
                    item["location"],
                    qty_accepted,
                    donor_name,
                    now[:10],
                    now,
                    now,
                ),
            )
            fi_item_id = int(fi_cur.lastrowid)

        lot_cur = c.execute(
            """
            INSERT INTO food_inventory_lots(
                org_id, item_id, lot_code, expires_at, quantity_remaining,
                donation_source, received_at, created_at, status, notes
            ) VALUES(?,?,?,?,?,?,?,?,'Available',?)
            """,
            (
                org_id,
                fi_item_id,
                lot_code,
                dict(item).get("expiration_date") or dict(item).get("expires_at") or None,
                qty_accepted,
                donor_name,
                now[:10],
                now,
                note,
            ),
        )
        fi_lot_id = int(lot_cur.lastrowid)
        idem_key = f"donation-receipt:{receipt_id}:item:{int(item['id'])}"
        c.execute(
            """
            INSERT INTO food_inventory_ledger(
                org_id, item_id, lot_id, tx_type, delta_on_hand, delta_reserved,
                reason_code, note, idempotency_key, actor, created_at
            ) VALUES(?,?,?,'RECEIVE',?,0,'DONATION_RECEIVED',?,?,?,?)
            """,
            (
                org_id,
                fi_item_id,
                fi_lot_id,
                qty_accepted,
                note,
                idem_key,
                actor,
                now,
            ),
        )

        posted_records.append(
            {
                "receipt_item_id": int(item["id"]),
                "item_name": item["item_name"],
                "quantity_posted": qty_accepted,
                "lot_code": lot_code,
                "inventory_item_id": inv_id,
                "inventory_movement_id": mov_id,
            }
        )
    return posted_records


@router.post("/receipts/{receipt_id}/post-inventory")
def post_inventory(receipt_id: int, request: Request) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    from food_inventory import ensure_food_inventory_tables

    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM donation_receipts WHERE id = ? AND org_id = ?",
            (receipt_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Donation receipt not found.")
        if row["donation_type"] != "In-kind":
            raise HTTPException(400, "Monetary donations cannot be posted to physical inventory.")
        if row["status"] == "Inventory Posted":
            raise HTTPException(409, "Donation receipt has already been posted to inventory.")
        if row["status"] == "Rejected":
            raise HTTPException(409, "Rejected donations cannot be posted to available inventory.")
        _assert_transition(row["status"], "Inventory Posted")

        posted = _post_accepted_items_in_tx(
            c, org_id, receipt_id, row["receipt_number"], row["donor_name"], actor, now
        )
        if not posted:
            raise HTTPException(409, "No accepted quantities available to post to inventory.")

        c.execute(
            """
            UPDATE donation_receipts
            SET status = 'Inventory Posted', inventory_posted_at = ?, inventory_posted_by = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (now, actor, now, receipt_id, org_id),
        )
        _record_event(
            c,
            org_id,
            receipt_id,
            row["status"],
            "Inventory Posted",
            actor,
            f"Posted {len(posted)} accepted item(s) to inventory",
        )
        detail = _fetch_receipt_detail(c, org_id, receipt_id)
        detail["posted_transactions"] = posted
        return detail


@router.post("/receipts/{receipt_id}/acknowledge")
def acknowledge_receipt(receipt_id: int, payload: AcknowledgePayload, request: Request) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        row = c.execute(
            "SELECT status, donation_type FROM donation_receipts WHERE id = ? AND org_id = ?",
            (receipt_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Donation receipt not found.")
        # Monetary donations can be acknowledged right after Received or Pledged
        if row["donation_type"] == "Monetary" and row["status"] in ("Pledged", "Received"):
            prev_status = row["status"]
        else:
            _assert_transition(row["status"], "Acknowledged")
            prev_status = row["status"]

        c.execute(
            """
            UPDATE donation_receipts
            SET status = 'Acknowledged',
                acknowledgement_status = 'Acknowledged',
                acknowledgement_method = ?,
                acknowledged_at = ?,
                acknowledged_by = ?,
                acknowledgement_note = ?,
                updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (payload.method, now, actor, payload.note.strip(), now, receipt_id, org_id),
        )
        _record_event(
            c,
            org_id,
            receipt_id,
            prev_status,
            "Acknowledged",
            actor,
            payload.note.strip() or f"Acknowledged via {payload.method}",
        )
        return _fetch_receipt_detail(c, org_id, receipt_id)


@router.get("/receipts/{receipt_id}/printable")
def get_printable_receipt(receipt_id: int, request: Request) -> Dict[str, Any]:
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        detail = _fetch_receipt_detail(c, org_id, receipt_id)

    lines = [
        f"HARBORLIGHT DONATION RECEIPT — {detail['receipt_number']}",
        f"Donor: {detail['donor_name']}",
        f"Type: {detail['donation_type']}",
        f"Status: {detail['status']}",
        f"Received At: {detail.get('received_at') or 'Pending'}",
        f"Received By: {detail.get('received_by') or 'Pending'}",
    ]
    item_rows_html: List[str] = []
    if detail["donation_type"] == "In-kind":
        lines.append("Items:")
        for it in detail["items"]:
            lines.append(
                f"  - {it['item_name']} ({it['category']}): "
                f"accepted={it['quantity_accepted']} {it['unit']}, "
                f"rejected={it['quantity_rejected']} {it['unit']}, "
                f"lot={it['lot_code'] or 'N/A'}"
            )
            item_rows_html.append(
                "<tr>"
                f"<td>{html_lib.escape(str(it['item_name']))}</td>"
                f"<td>{html_lib.escape(str(it['category']))}</td>"
                f"<td>{int(it['quantity_accepted'])} {html_lib.escape(str(it['unit']))}</td>"
                f"<td>{int(it['quantity_rejected'])} {html_lib.escape(str(it['unit']))}</td>"
                f"<td>{html_lib.escape(str(it['lot_code'] or 'N/A'))}</td>"
                "</tr>"
            )
    elif detail.get("monetary_ledger"):
        ml = detail["monetary_ledger"]
        lines.append(f"Amount: {ml['currency']} {ml['amount']:.2f} ({ml['payment_method'] or 'unspecified'})")
    lines.append("")
    lines.append(NON_ACCOUNTING_DISCLAIMER)

    plain_text = "\n".join(lines)
    email_subject = f"Harborlight Donation Receipt {detail['receipt_number']}"
    items_section_html = ""
    if detail["donation_type"] == "In-kind":
        items_section_html = (
            "<table><thead><tr><th>Item</th><th>Category</th><th>Accepted</th>"
            "<th>Rejected</th><th>Lot</th></tr></thead><tbody>"
            + "".join(item_rows_html)
            + "</tbody></table>"
        )
    elif detail.get("monetary_ledger"):
        ml = detail["monetary_ledger"]
        items_section_html = (
            f"<p><strong>Amount:</strong> {html_lib.escape(str(ml['currency']))} "
            f"{ml['amount']:.2f} ({html_lib.escape(str(ml['payment_method'] or 'unspecified'))})</p>"
        )

    receipt_html = (
        "<article class='donation-receipt'>"
        f"<h1>Harborlight Donation Receipt — {html_lib.escape(str(detail['receipt_number']))}</h1>"
        f"<p><strong>Donor:</strong> {html_lib.escape(str(detail['donor_name']))}</p>"
        f"<p><strong>Type:</strong> {html_lib.escape(str(detail['donation_type']))} | "
        f"<strong>Status:</strong> {html_lib.escape(str(detail['status']))}</p>"
        f"<p><strong>Received At:</strong> {html_lib.escape(str(detail.get('received_at') or 'Pending'))} | "
        f"<strong>Received By:</strong> {html_lib.escape(str(detail.get('received_by') or 'Pending'))}</p>"
        f"{items_section_html}"
        f"<p class='disclaimer'><em>{html_lib.escape(NON_ACCOUNTING_DISCLAIMER)}</em></p>"
        "</article>"
    )

    return {
        "receipt_number": detail["receipt_number"],
        "donor_name": detail["donor_name"],
        "donor_email": detail["donor_email"],
        "donation_type": detail["donation_type"],
        "status": detail["status"],
        "plain_text": plain_text,
        "html": receipt_html,
        "email_subject": email_subject,
        "email_ready": {
            "to": detail["donor_email"],
            "subject": email_subject,
            "body_text": plain_text,
            "body_html": receipt_html,
        },
        "disclaimer": NON_ACCOUNTING_DISCLAIMER,
    }


def _fetch_distribution_trace(c: Any, org_id: int, inv_item_id: int, posted_at: Optional[str]) -> Dict[str, Any]:
    """Collect outbound inventory movements and fulfillment distributions for an inventory item."""
    if posted_at:
        outbound_rows = c.execute(
            """
            SELECT id, item_id, delta, reason, note, created_at
            FROM movements
            WHERE org_id = ? AND item_id = ? AND delta < 0 AND created_at >= ?
            ORDER BY id ASC
            """,
            (org_id, inv_item_id, posted_at),
        ).fetchall()
    else:
        outbound_rows = c.execute(
            """
            SELECT id, item_id, delta, reason, note, created_at
            FROM movements
            WHERE org_id = ? AND item_id = ? AND delta < 0
            ORDER BY id ASC
            """,
            (org_id, inv_item_id),
        ).fetchall()
    outbound_movements = [dict(r) for r in outbound_rows]

    distributions: List[Dict[str, Any]] = []
    try:
        dist_rows = c.execute(
            """
            SELECT l.id AS package_line_id,
                   l.appointment_id,
                   a.household_id,
                   a.household_name,
                   a.status AS appointment_status,
                   l.distributed_qty,
                   l.unit,
                   comp.completion_number,
                   comp.completed_at
            FROM distribution_package_lines l
            JOIN distribution_appointments a ON a.id = l.appointment_id AND a.org_id = l.org_id
            LEFT JOIN distribution_completions comp ON comp.appointment_id = a.id AND comp.org_id = l.org_id
            WHERE l.org_id = ? AND l.inventory_item_id = ? AND l.distributed_qty > 0
            ORDER BY l.id ASC
            """,
            (org_id, inv_item_id),
        ).fetchall()
        distributions = [dict(r) for r in dist_rows]
    except Exception:
        # Distribution tables may not be initialized in isolated unit tests.
        distributions = []

    qty_from_dist = sum(float(d.get("distributed_qty") or 0) for d in distributions)
    qty_from_mov = sum(abs(int(mv.get("delta") or 0)) for mv in outbound_movements)
    return {
        "outbound_movements": outbound_movements,
        "distributions": distributions,
        "quantity_distributed_total": max(qty_from_dist, float(qty_from_mov)),
    }


@router.get("/receipts/{receipt_id}/traceability")
def get_traceability(receipt_id: int, request: Request) -> Dict[str, Any]:
    """Return donor -> receipt -> lot -> inventory item & movement -> distribution traceability."""
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        detail = _fetch_receipt_detail(c, org_id, receipt_id)
        trace_items = []
        for it in detail["items"]:
            mov = None
            inv = None
            dist_trace: Dict[str, Any] = {
                "outbound_movements": [],
                "distributions": [],
                "quantity_distributed_total": 0.0,
            }
            if it["inventory_movement_id"]:
                mov_row = c.execute(
                    "SELECT id, item_id, delta, reason, note, created_at FROM movements WHERE id = ? AND org_id = ?",
                    (it["inventory_movement_id"], org_id),
                ).fetchone()
                mov = dict(mov_row) if mov_row else None
            if it["inventory_item_id"]:
                inv_row = c.execute(
                    "SELECT id, name, category, quantity, unit, location FROM inventory WHERE id = ? AND org_id = ?",
                    (it["inventory_item_id"], org_id),
                ).fetchone()
                inv = dict(inv_row) if inv_row else None
                dist_trace = _fetch_distribution_trace(
                    c, org_id, int(it["inventory_item_id"]), it.get("posted_at")
                )
            trace_items.append(
                {
                    "receipt_item_id": it["id"],
                    "item_name": it["item_name"],
                    "lot_code": it["lot_code"],
                    "quantity_pledged": it["quantity_pledged"],
                    "quantity_received": it["quantity_received"],
                    "quantity_accepted": it["quantity_accepted"],
                    "quantity_rejected": it["quantity_rejected"],
                    "inventory_item": inv,
                    "inventory_movement": mov,
                    "outbound_movements": dist_trace["outbound_movements"],
                    "distributions": dist_trace["distributions"],
                    "quantity_distributed_total": dist_trace["quantity_distributed_total"],
                }
            )
    return {
        "receipt_id": receipt_id,
        "receipt_number": detail["receipt_number"],
        "donor_id": detail["donor_id"],
        "donor_name": detail["donor_name"],
        "status": detail["status"],
        "trace_items": trace_items,
    }


@router.get("/lots/{lot_code}/traceability")
def get_lot_traceability(lot_code: str, request: Request) -> Dict[str, Any]:
    """Trace a specific lot code from donor -> receipt -> lot -> inventory -> distribution."""
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        row = c.execute(
            """
            SELECT i.*, r.receipt_number, r.donor_id, r.donor_name, r.status AS receipt_status
            FROM donation_receipt_items i
            JOIN donation_receipts r ON r.id = i.receipt_id AND r.org_id = i.org_id
            WHERE i.org_id = ? AND i.lot_code = ?
            """,
            (org_id, lot_code),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Lot code not found.")
        it = dict(row)
        mov = None
        inv = None
        dist_trace: Dict[str, Any] = {
            "outbound_movements": [],
            "distributions": [],
            "quantity_distributed_total": 0.0,
        }
        if it["inventory_movement_id"]:
            mov_row = c.execute(
                "SELECT id, item_id, delta, reason, note, created_at FROM movements WHERE id = ? AND org_id = ?",
                (it["inventory_movement_id"], org_id),
            ).fetchone()
            mov = dict(mov_row) if mov_row else None
        if it["inventory_item_id"]:
            inv_row = c.execute(
                "SELECT id, name, category, quantity, unit, location FROM inventory WHERE id = ? AND org_id = ?",
                (it["inventory_item_id"], org_id),
            ).fetchone()
            inv = dict(inv_row) if inv_row else None
            dist_trace = _fetch_distribution_trace(
                c, org_id, int(it["inventory_item_id"]), it.get("posted_at")
            )
    return {
        "lot_code": lot_code,
        "donor_id": it["donor_id"],
        "donor_name": it["donor_name"],
        "receipt_id": it["receipt_id"],
        "receipt_number": it["receipt_number"],
        "receipt_status": it["receipt_status"],
        "receipt_item_id": it["id"],
        "item_name": it["item_name"],
        "quantity_accepted": it["quantity_accepted"],
        "quantity_rejected": it["quantity_rejected"],
        "inventory_item": inv,
        "inventory_movement": mov,
        "outbound_movements": dist_trace["outbound_movements"],
        "distributions": dist_trace["distributions"],
        "quantity_distributed_total": dist_trace["quantity_distributed_total"],
    }


@router.get("/reconcile")
def reconcile_donations_and_inventory(request: Request) -> Dict[str, Any]:
    """Reconcile posted in-kind donation quantities against inventory movements."""
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        rows = c.execute(
            """
            SELECT i.id AS receipt_item_id,
                   i.receipt_id,
                   r.receipt_number,
                   r.status AS receipt_status,
                   i.item_name,
                   i.quantity_accepted,
                   i.quantity_rejected,
                   i.inventory_movement_id,
                   m.delta AS movement_delta
            FROM donation_receipt_items i
            JOIN donation_receipts r ON r.id = i.receipt_id
            LEFT JOIN movements m ON m.id = i.inventory_movement_id AND m.org_id = i.org_id
            WHERE i.org_id = ?
            ORDER BY i.id ASC
            """,
            (org_id,),
        ).fetchall()

    discrepancies: List[Dict[str, Any]] = []
    total_accepted_posted = 0
    total_movement_delta = 0

    for row in rows:
        accepted = int(row["quantity_accepted"])
        mov_id = row["inventory_movement_id"]
        delta = int(row["movement_delta"]) if row["movement_delta"] is not None else 0
        if row["receipt_status"] in ("Inventory Posted", "Acknowledged") and accepted > 0:
            total_accepted_posted += accepted
            total_movement_delta += delta
            if mov_id is None or delta != accepted:
                discrepancies.append(
                    {
                        "receipt_item_id": row["receipt_item_id"],
                        "receipt_number": row["receipt_number"],
                        "expected_delta": accepted,
                        "actual_delta": delta,
                    }
                )
        elif accepted == 0 and mov_id is not None:
            discrepancies.append(
                {
                    "receipt_item_id": row["receipt_item_id"],
                    "receipt_number": row["receipt_number"],
                    "issue": "Rejected or zero-accepted item has an inventory movement",
                }
            )

    return {
        "reconciled": len(discrepancies) == 0,
        "total_accepted_posted": total_accepted_posted,
        "total_movement_delta": total_movement_delta,
        "discrepancies": discrepancies,
    }


@router.get("/monetary-ledger")
def list_monetary_ledger(request: Request) -> Dict[str, Any]:
    """List monetary donations separately from physical inventory."""
    ensure_donation_receiving_tables()
    m = _m()
    org_id = _org_id(request)
    with m.connect() as c:
        rows = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM monetary_donation_ledger WHERE org_id = ? ORDER BY id DESC",
                (org_id,),
            ).fetchall()
        ]
    return {
        "entries": rows,
        "count": len(rows),
        "disclaimer": NON_ACCOUNTING_DISCLAIMER,
    }
