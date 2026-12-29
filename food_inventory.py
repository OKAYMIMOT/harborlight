"""Harborlight PR 1.3 — 3.3 Food inventory.

Provides a canonical, tenant-scoped food inventory ledger and operations API:
- Item metadata: name, category, description, unit of measure, storage location,
  low-stock threshold, donation/receipt source, and date received.
- Canonical quantity model: quantity_on_hand, reserved_quantity, available_quantity.
- Lot/batch tracking with expiration / best-by dates and deterministic FEFO
  picking recommendations (with explicit food-safety disclaimer).
- Traceable ledger transactions: receive, adjust (reason required), reserve,
  release, distribute (with partial fulfillment & substitution support), and
  write_off (reason required).
- Concurrency-safe stock mutations preventing negative stock, duplicate posting
  (idempotency keys), over-allocation, and double decrement.
- Search, filtering, low-stock alerts, ledger reconciliation, CSV/JSON export,
  and an accessible staff UI view at /food-inventory.
"""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

router = APIRouter(tags=["food-inventory"])

ALLOWED_ADJUSTMENT_REASONS = frozenset(
    {
        "CYCLE_COUNT",
        "CORRECTION",
        "DATA_ENTRY_ERROR",
        "AUDIT_CORRECTION",
        "DAMAGE",
        "SPOILAGE",
        "EXPIRED",
        "SHRINKAGE",
        "REPACKAGING",
        "TRANSFER",
        "OTHER",
    }
)

ALLOWED_CORRECTION_REASONS = frozenset(
    {
        "CORRECTION",
        "CYCLE_COUNT",
        "DATA_ENTRY_ERROR",
        "AUDIT_CORRECTION",
        "REPACKAGING",
        "OTHER",
    }
)

FEFO_SAFETY_DISCLAIMER = (
    "FEFO (First-Expiring-First-Out) ordering is an operational picking recommendation only. "
    "FEFO alone does not establish food safety; staff must visually inspect packaging, "
    "temperature/storage condition, and recall notices before distribution."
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
    return request.headers.get("X-Actor", "staff")


def _require_staff(request: Request) -> None:
    m = _m()
    if m.AUTH_DISABLED:
        return
    u = getattr(request.state, "user", None)
    if not isinstance(u, dict) or u.get("role") not in ("admin", "staff"):
        raise HTTPException(403, "Authorized staff access required for food inventory operations.")


# ---------------------------------------------------------------------------
# Schema initialization
# ---------------------------------------------------------------------------


def ensure_food_inventory_tables() -> None:
    """Create tenant-scoped food inventory tables if they do not exist."""
    m = _m()
    with m.connect() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS food_inventory_items(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'General Food',
                description TEXT NOT NULL DEFAULT '',
                unit TEXT NOT NULL DEFAULT 'units',
                location TEXT NOT NULL DEFAULT 'Main Pantry',
                quantity_on_hand INTEGER NOT NULL DEFAULT 0 CHECK(quantity_on_hand >= 0),
                reserved_quantity INTEGER NOT NULL DEFAULT 0 CHECK(reserved_quantity >= 0),
                low_stock_threshold INTEGER NOT NULL DEFAULT 10 CHECK(low_stock_threshold >= 0),
                donation_source TEXT NOT NULL DEFAULT '',
                received_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS food_inventory_lots(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                item_id INTEGER NOT NULL,
                lot_code TEXT NOT NULL DEFAULT '',
                expires_at TEXT,
                quantity_remaining INTEGER NOT NULL DEFAULT 0 CHECK(quantity_remaining >= 0),
                donation_source TEXT NOT NULL DEFAULT '',
                received_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES food_inventory_items(id)
            );

            CREATE TABLE IF NOT EXISTS food_inventory_reservations(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                item_id INTEGER NOT NULL,
                lot_id INTEGER,
                request_ref TEXT NOT NULL DEFAULT '',
                quantity_reserved INTEGER NOT NULL CHECK(quantity_reserved > 0),
                quantity_fulfilled INTEGER NOT NULL DEFAULT 0 CHECK(quantity_fulfilled >= 0),
                status TEXT NOT NULL DEFAULT 'Reserved'
                    CHECK(status IN ('Reserved', 'Partially Fulfilled', 'Fulfilled', 'Released')),
                substitute_item_id INTEGER,
                substitute_quantity INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES food_inventory_items(id),
                FOREIGN KEY(lot_id) REFERENCES food_inventory_lots(id)
            );

            CREATE TABLE IF NOT EXISTS food_inventory_ledger(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                item_id INTEGER NOT NULL,
                lot_id INTEGER,
                reservation_id INTEGER,
                tx_type TEXT NOT NULL
                    CHECK(tx_type IN ('RECEIVE', 'ADJUST', 'RESERVE', 'RELEASE', 'DISTRIBUTE', 'WRITE_OFF', 'SUBSTITUTE', 'CORRECTION')),
                delta_on_hand INTEGER NOT NULL DEFAULT 0,
                delta_reserved INTEGER NOT NULL DEFAULT 0,
                reason_code TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                idempotency_key TEXT,
                actor TEXT NOT NULL DEFAULT 'system',
                created_at TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES food_inventory_items(id)
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_food_ledger_idem
                ON food_inventory_ledger(org_id, idempotency_key)
                WHERE idempotency_key IS NOT NULL AND idempotency_key != '';
            """
        )
        for col_ddl in (
            "ALTER TABLE food_inventory_lots ADD COLUMN status TEXT NOT NULL DEFAULT 'Available'",
            "ALTER TABLE food_inventory_lots ADD COLUMN notes TEXT NOT NULL DEFAULT ''",
        ):
            try:
                c.execute(col_ddl)
            except Exception:
                pass
        # Upgrade existing SQLite food_inventory_ledger table if 'CORRECTION' is missing from CHECK constraint
        if not m.DATABASE_URL:
            ddl_row = c.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='food_inventory_ledger'"
            ).fetchone()
            if ddl_row and ddl_row["sql"] and "'CORRECTION'" not in ddl_row["sql"]:
                c.executescript(
                    """
                    CREATE TABLE food_inventory_ledger_new(
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        org_id INTEGER NOT NULL,
                        item_id INTEGER NOT NULL,
                        lot_id INTEGER,
                        reservation_id INTEGER,
                        tx_type TEXT NOT NULL
                            CHECK(tx_type IN ('RECEIVE', 'ADJUST', 'RESERVE', 'RELEASE', 'DISTRIBUTE', 'WRITE_OFF', 'SUBSTITUTE', 'CORRECTION')),
                        delta_on_hand INTEGER NOT NULL DEFAULT 0,
                        delta_reserved INTEGER NOT NULL DEFAULT 0,
                        reason_code TEXT NOT NULL DEFAULT '',
                        note TEXT NOT NULL DEFAULT '',
                        idempotency_key TEXT,
                        actor TEXT NOT NULL DEFAULT 'system',
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(item_id) REFERENCES food_inventory_items(id)
                    );
                    INSERT INTO food_inventory_ledger_new SELECT * FROM food_inventory_ledger;
                    DROP TABLE food_inventory_ledger;
                    ALTER TABLE food_inventory_ledger_new RENAME TO food_inventory_ledger;
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_food_ledger_idem
                        ON food_inventory_ledger(org_id, idempotency_key)
                        WHERE idempotency_key IS NOT NULL AND idempotency_key != '';
                    """
                )
        c.commit()


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------


class CreateFoodItemIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    category: str = Field(default="General Food", max_length=100)
    description: str = Field(default="", max_length=1000)
    unit: str = Field(default="units", min_length=1, max_length=50)
    location: str = Field(default="Main Pantry", max_length=120)
    quantity_on_hand: int = Field(default=0, ge=0)
    low_stock_threshold: int = Field(default=10, ge=0)
    lot_code: str = Field(default="", max_length=100)
    expires_at: Optional[str] = Field(default=None, max_length=40)
    donation_source: str = Field(default="", max_length=200)
    received_at: Optional[str] = Field(default=None, max_length=40)


class ReceiveStockIn(BaseModel):
    quantity: int = Field(..., gt=0)
    lot_code: str = Field(default="", max_length=100)
    expires_at: Optional[str] = Field(default=None, max_length=40)
    donation_source: str = Field(default="", max_length=200)
    received_at: Optional[str] = Field(default=None, max_length=40)
    note: str = Field(default="", max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class AdjustStockIn(BaseModel):
    delta: int
    reason_code: str = Field(..., min_length=2, max_length=60)
    note: str = Field(default="", max_length=500)
    lot_id: Optional[int] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class ReserveStockIn(BaseModel):
    quantity: int = Field(..., gt=0)
    request_ref: str = Field(default="", max_length=120)
    lot_id: Optional[int] = None
    notes: str = Field(default="", max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class DistributeReservationIn(BaseModel):
    quantity: Optional[int] = Field(default=None, gt=0)
    substitute_item_id: Optional[int] = None
    substitute_quantity: int = Field(default=0, ge=0)
    note: str = Field(default="", max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class WriteOffStockIn(BaseModel):
    quantity: int = Field(..., gt=0)
    reason_code: str = Field(..., min_length=2, max_length=60)
    lot_id: Optional[int] = None
    note: str = Field(default="", max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class CorrectStockIn(BaseModel):
    delta_on_hand: int
    reason_code: str = Field(..., min_length=2, max_length=60)
    reference_ledger_id: Optional[int] = None
    lot_id: Optional[int] = None
    note: str = Field(default="", max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _serialize_item(row: Any) -> Dict[str, Any]:
    d = dict(row)
    on_hand = int(d["quantity_on_hand"])
    reserved = int(d["reserved_quantity"])
    available = max(0, on_hand - reserved)
    threshold = int(d["low_stock_threshold"])
    d["available_quantity"] = available
    d["is_low_stock"] = available <= threshold
    return d


def _lock_item(c: Any, org_id: int, item_id: int) -> Any:
    m = _m()
    sql = "SELECT * FROM food_inventory_items WHERE id=? AND org_id=?"
    if m.DATABASE_URL:
        sql += " FOR UPDATE"
    row = c.execute(sql, (item_id, org_id)).fetchone()
    if not row:
        raise HTTPException(404, "Food inventory item not found.")
    return row


def _check_idempotency(c: Any, org_id: int, idempotency_key: Optional[str]) -> Optional[Dict[str, Any]]:
    if not idempotency_key or not idempotency_key.strip():
        return None
    row = c.execute(
        "SELECT * FROM food_inventory_ledger WHERE org_id=? AND idempotency_key=?",
        (org_id, idempotency_key.strip()),
    ).fetchone()
    return dict(row) if row else None


def _begin_tx(c: Any) -> None:
    m = _m()
    if not m.DATABASE_URL:
        c.execute("BEGIN IMMEDIATE")


def _insert_ledger(
    c: Any,
    *,
    org_id: int,
    item_id: int,
    tx_type: str,
    delta_on_hand: int = 0,
    delta_reserved: int = 0,
    lot_id: Optional[int] = None,
    reservation_id: Optional[int] = None,
    reason_code: str = "",
    note: str = "",
    idempotency_key: Optional[str] = None,
    actor: str = "system",
    now: str,
) -> int:
    cur = c.execute(
        """
        INSERT INTO food_inventory_ledger(
            org_id, item_id, lot_id, reservation_id, tx_type,
            delta_on_hand, delta_reserved, reason_code, note,
            idempotency_key, actor, created_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            org_id,
            item_id,
            lot_id,
            reservation_id,
            tx_type,
            delta_on_hand,
            delta_reserved,
            reason_code,
            note,
            (idempotency_key.strip() if idempotency_key else None),
            actor,
            now,
        ),
    )
    return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------


@router.get("/api/food-inventory/items")
def list_food_items(
    request: Request,
    q: str = Query(default="", description="Search name, description, or donation source"),
    category: str = Query(default="", description="Filter by category"),
    location: str = Query(default="", description="Filter by storage location"),
    low_stock_only: bool = Query(default=False, description="Only items at or below threshold"),
    lot_code: str = Query(default="", description="Filter by lot/batch code"),
) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)

    sql = "SELECT * FROM food_inventory_items WHERE org_id=?"
    params: List[Any] = [org_id]

    if q.strip():
        like = f"%{q.strip().lower()}%"
        sql += " AND (LOWER(name) LIKE ? OR LOWER(description) LIKE ? OR LOWER(donation_source) LIKE ?)"
        params.extend([like, like, like])
    if category.strip():
        sql += " AND LOWER(category)=?"
        params.append(category.strip().lower())
    if location.strip():
        sql += " AND LOWER(location)=?"
        params.append(location.strip().lower())
    if lot_code.strip():
        sql += " AND id IN (SELECT item_id FROM food_inventory_lots WHERE org_id=? AND LOWER(lot_code)=?)"
        params.extend([org_id, lot_code.strip().lower()])

    sql += " ORDER BY name ASC, id ASC"
    with m.connect() as c:
        rows = c.execute(sql, tuple(params)).fetchall()

    items = [_serialize_item(r) for r in rows]
    if low_stock_only:
        items = [i for i in items if i["is_low_stock"]]

    return {"items": items, "count": len(items)}


@router.post("/api/food-inventory/items", status_code=201)
def create_food_item(payload: CreateFoodItemIn, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    received_at = (payload.received_at or "").strip() or now

    with m.connect() as c:
        _begin_tx(c)
        cur = c.execute(
            """
            INSERT INTO food_inventory_items(
                org_id, name, category, description, unit, location,
                quantity_on_hand, reserved_quantity, low_stock_threshold,
                donation_source, received_at, created_at, updated_at
            ) VALUES(?,?,?,?,?,?,?,0,?,?,?,?,?)
            """,
            (
                org_id,
                payload.name.strip(),
                payload.category.strip() or "General Food",
                payload.description.strip(),
                payload.unit.strip(),
                payload.location.strip() or "Main Pantry",
                payload.quantity_on_hand,
                payload.low_stock_threshold,
                payload.donation_source.strip(),
                received_at,
                now,
                now,
            ),
        )
        item_id = int(cur.lastrowid)

        lot_id: Optional[int] = None
        if payload.quantity_on_hand > 0 or payload.lot_code.strip() or payload.expires_at:
            lot_cur = c.execute(
                """
                INSERT INTO food_inventory_lots(
                    org_id, item_id, lot_code, expires_at, quantity_remaining,
                    donation_source, received_at, created_at
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (
                    org_id,
                    item_id,
                    payload.lot_code.strip(),
                    (payload.expires_at.strip() if payload.expires_at else None),
                    payload.quantity_on_hand,
                    payload.donation_source.strip(),
                    received_at,
                    now,
                ),
            )
            lot_id = int(lot_cur.lastrowid)

        if payload.quantity_on_hand > 0:
            _insert_ledger(
                c,
                org_id=org_id,
                item_id=item_id,
                lot_id=lot_id,
                tx_type="RECEIVE",
                delta_on_hand=payload.quantity_on_hand,
                reason_code="INITIAL_STOCK",
                note="Initial stock on item creation",
                actor=actor,
                now=now,
            )
        c.commit()
        row = c.execute("SELECT * FROM food_inventory_items WHERE id=?", (item_id,)).fetchone()
        lots = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM food_inventory_lots WHERE item_id=? AND org_id=? ORDER BY id ASC",
                (item_id, org_id),
            ).fetchall()
        ]

    item = _serialize_item(row)
    item["lots"] = lots
    return item


@router.get("/api/food-inventory/items/{item_id}")
def get_food_item(item_id: int, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM food_inventory_items WHERE id=? AND org_id=?",
            (item_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Food inventory item not found.")
        lots = [
            dict(r)
            for r in c.execute(
                """
                SELECT * FROM food_inventory_lots
                WHERE item_id=? AND org_id=?
                ORDER BY CASE WHEN expires_at IS NULL OR expires_at='' THEN 1 ELSE 0 END ASC,
                         expires_at ASC, received_at ASC, id ASC
                """,
                (item_id, org_id),
            ).fetchall()
        ]
        ledger = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM food_inventory_ledger WHERE item_id=? AND org_id=? ORDER BY id DESC LIMIT 50",
                (item_id, org_id),
            ).fetchall()
        ]
        reservations = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM food_inventory_reservations WHERE item_id=? AND org_id=? ORDER BY id DESC LIMIT 50",
                (item_id, org_id),
            ).fetchall()
        ]

    item = _serialize_item(row)
    item["lots"] = lots
    item["ledger"] = ledger
    item["reservations"] = reservations
    return item


@router.post("/api/food-inventory/items/{item_id}/receive")
def receive_stock(item_id: int, payload: ReceiveStockIn, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    received_at = (payload.received_at or "").strip() or now

    with m.connect() as c:
        _begin_tx(c)
        existing = _check_idempotency(c, org_id, payload.idempotency_key)
        if existing:
            row = _lock_item(c, org_id, item_id)
            return {"item": _serialize_item(row), "ledger_entry": existing, "idempotent_replay": True}

        _lock_item(c, org_id, item_id)
        lot_cur = c.execute(
            """
            INSERT INTO food_inventory_lots(
                org_id, item_id, lot_code, expires_at, quantity_remaining,
                donation_source, received_at, created_at
            ) VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                org_id,
                item_id,
                payload.lot_code.strip(),
                (payload.expires_at.strip() if payload.expires_at else None),
                payload.quantity,
                payload.donation_source.strip(),
                received_at,
                now,
            ),
        )
        lot_id = int(lot_cur.lastrowid)

        c.execute(
            """
            UPDATE food_inventory_items
            SET quantity_on_hand = quantity_on_hand + ?,
                donation_source = CASE WHEN ? != '' THEN ? ELSE donation_source END,
                received_at = ?,
                updated_at = ?
            WHERE id=? AND org_id=?
            """,
            (
                payload.quantity,
                payload.donation_source.strip(),
                payload.donation_source.strip(),
                received_at,
                now,
                item_id,
                org_id,
            ),
        )
        ledger_id = _insert_ledger(
            c,
            org_id=org_id,
            item_id=item_id,
            lot_id=lot_id,
            tx_type="RECEIVE",
            delta_on_hand=payload.quantity,
            reason_code="STOCK_RECEIVED",
            note=payload.note.strip(),
            idempotency_key=payload.idempotency_key,
            actor=actor,
            now=now,
        )
        c.commit()
        row = c.execute("SELECT * FROM food_inventory_items WHERE id=?", (item_id,)).fetchone()
        entry = dict(c.execute("SELECT * FROM food_inventory_ledger WHERE id=?", (ledger_id,)).fetchone())

    return {"item": _serialize_item(row), "lot_id": lot_id, "ledger_entry": entry, "idempotent_replay": False}


@router.post("/api/food-inventory/items/{item_id}/adjust")
def adjust_stock(item_id: int, payload: AdjustStockIn, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    if payload.delta == 0:
        raise HTTPException(400, "Adjustment delta must be non-zero.")
    reason = payload.reason_code.strip().upper()
    if reason not in ALLOWED_ADJUSTMENT_REASONS:
        raise HTTPException(
            400,
            f"Invalid reason_code '{payload.reason_code}'. Allowed: {', '.join(sorted(ALLOWED_ADJUSTMENT_REASONS))}",
        )

    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        _begin_tx(c)
        existing = _check_idempotency(c, org_id, payload.idempotency_key)
        if existing:
            row = _lock_item(c, org_id, item_id)
            return {"item": _serialize_item(row), "ledger_entry": existing, "idempotent_replay": True}

        item = _lock_item(c, org_id, item_id)
        new_on_hand = int(item["quantity_on_hand"]) + payload.delta
        reserved = int(item["reserved_quantity"])
        if new_on_hand < 0:
            raise HTTPException(409, "Adjustment would result in negative stock on hand.")
        if new_on_hand < reserved:
            raise HTTPException(
                409,
                "Adjustment would reduce on-hand stock below currently reserved quantity. Release reservations first.",
            )

        if payload.lot_id is not None:
            lot = c.execute(
                "SELECT * FROM food_inventory_lots WHERE id=? AND item_id=? AND org_id=?",
                (payload.lot_id, item_id, org_id),
            ).fetchone()
            if not lot:
                raise HTTPException(404, "Lot not found for this item.")
            new_lot_qty = int(lot["quantity_remaining"]) + payload.delta
            if new_lot_qty < 0:
                raise HTTPException(409, "Adjustment would result in negative lot quantity.")
            c.execute(
                "UPDATE food_inventory_lots SET quantity_remaining=? WHERE id=?",
                (new_lot_qty, payload.lot_id),
            )

        c.execute(
            "UPDATE food_inventory_items SET quantity_on_hand=?, updated_at=? WHERE id=? AND org_id=?",
            (new_on_hand, now, item_id, org_id),
        )
        ledger_id = _insert_ledger(
            c,
            org_id=org_id,
            item_id=item_id,
            lot_id=payload.lot_id,
            tx_type="ADJUST",
            delta_on_hand=payload.delta,
            reason_code=reason,
            note=payload.note.strip(),
            idempotency_key=payload.idempotency_key,
            actor=actor,
            now=now,
        )
        c.commit()
        row = c.execute("SELECT * FROM food_inventory_items WHERE id=?", (item_id,)).fetchone()
        entry = dict(c.execute("SELECT * FROM food_inventory_ledger WHERE id=?", (ledger_id,)).fetchone())

    return {"item": _serialize_item(row), "ledger_entry": entry, "idempotent_replay": False}


BLOCKED_LOT_STATUSES = frozenset({"Quarantined", "Recalled", "Expired", "Disposed", "Blocked"})


def _assert_lot_distributable(c, org_id: int, lot) -> None:
    """Server-side food-safety gate: block expired, quarantined, recalled, or disposed lots."""
    lot_dict = dict(lot)
    status = str(lot_dict.get("status") or "Available").strip()
    if status in BLOCKED_LOT_STATUSES:
        raise HTTPException(
            409,
            f"Lot '{lot_dict.get('lot_code', '')}' is blocked from allocation (status: {status}).",
        )
    exp = str(lot_dict.get("expires_at") or "").strip()
    if exp and len(exp) >= 10:
        today_iso = date.today().isoformat()
        if exp[:10] < today_iso:
            raise HTTPException(
                409,
                f"Lot '{lot_dict.get('lot_code', '')}' is expired ({exp[:10]}) and cannot be allocated or distributed.",
            )
    try:
        fs_lot = c.execute(
            "SELECT status FROM food_safety_lots WHERE org_id=? AND lot_number=?",
            (org_id, lot["lot_code"]),
        ).fetchone()
        if fs_lot and str(fs_lot["status"] or "").strip().lower() in {
            "quarantined",
            "recalled",
            "expired",
            "disposed",
            "blocked",
        }:
            raise HTTPException(
                409,
                f"Lot '{lot['lot_code']}' is blocked by food safety ({fs_lot['status']}).",
            )
    except HTTPException:
        raise
    except Exception:
        pass


@router.post("/api/food-inventory/items/{item_id}/reserve", status_code=201)
def reserve_stock(item_id: int, payload: ReserveStockIn, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        _begin_tx(c)
        existing = _check_idempotency(c, org_id, payload.idempotency_key)
        if existing:
            row = _lock_item(c, org_id, item_id)
            res = c.execute(
                "SELECT * FROM food_inventory_reservations WHERE id=?",
                (existing["reservation_id"],),
            ).fetchone()
            return {
                "item": _serialize_item(row),
                "reservation": dict(res) if res else None,
                "ledger_entry": existing,
                "idempotent_replay": True,
            }

        item = _lock_item(c, org_id, item_id)
        available = int(item["quantity_on_hand"]) - int(item["reserved_quantity"])
        if available < payload.quantity:
            raise HTTPException(
                409,
                f"Insufficient available stock to reserve {payload.quantity} (available: {available}).",
            )

        if payload.lot_id is not None:
            lot = c.execute(
                "SELECT * FROM food_inventory_lots WHERE id=? AND item_id=? AND org_id=?",
                (payload.lot_id, item_id, org_id),
            ).fetchone()
            if not lot:
                raise HTTPException(404, "Lot not found for this item.")
            _assert_lot_distributable(c, org_id, lot)
            if int(lot["quantity_remaining"]) < payload.quantity:
                raise HTTPException(409, "Insufficient quantity remaining in selected lot.")

        cur = c.execute(
            """
            INSERT INTO food_inventory_reservations(
                org_id, item_id, lot_id, request_ref, quantity_reserved,
                quantity_fulfilled, status, notes, created_by, created_at, updated_at
            ) VALUES(?,?,?,?,?,0,'Reserved',?,?,?,?)
            """,
            (
                org_id,
                item_id,
                payload.lot_id,
                payload.request_ref.strip(),
                payload.quantity,
                payload.notes.strip(),
                actor,
                now,
                now,
            ),
        )
        res_id = int(cur.lastrowid)

        c.execute(
            """
            UPDATE food_inventory_items
            SET reserved_quantity = reserved_quantity + ?, updated_at = ?
            WHERE id=? AND org_id=?
            """,
            (payload.quantity, now, item_id, org_id),
        )
        ledger_id = _insert_ledger(
            c,
            org_id=org_id,
            item_id=item_id,
            lot_id=payload.lot_id,
            reservation_id=res_id,
            tx_type="RESERVE",
            delta_reserved=payload.quantity,
            reason_code="RESERVATION_CREATED",
            note=payload.notes.strip(),
            idempotency_key=payload.idempotency_key,
            actor=actor,
            now=now,
        )
        c.commit()
        row = c.execute("SELECT * FROM food_inventory_items WHERE id=?", (item_id,)).fetchone()
        res = dict(c.execute("SELECT * FROM food_inventory_reservations WHERE id=?", (res_id,)).fetchone())
        entry = dict(c.execute("SELECT * FROM food_inventory_ledger WHERE id=?", (ledger_id,)).fetchone())

    return {"item": _serialize_item(row), "reservation": res, "ledger_entry": entry, "idempotent_replay": False}


@router.post("/api/food-inventory/reservations/{reservation_id}/release")
def release_reservation(reservation_id: int, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        _begin_tx(c)
        res = c.execute(
            "SELECT * FROM food_inventory_reservations WHERE id=? AND org_id=?",
            (reservation_id, org_id),
        ).fetchone()
        if not res:
            raise HTTPException(404, "Reservation not found.")
        if res["status"] not in ("Reserved", "Partially Fulfilled"):
            raise HTTPException(409, f"Reservation cannot be released from status '{res['status']}'.")

        remaining_reserved = int(res["quantity_reserved"]) - int(res["quantity_fulfilled"])
        if remaining_reserved <= 0:
            raise HTTPException(409, "No remaining reserved quantity to release.")

        item_id = int(res["item_id"])
        item = _lock_item(c, org_id, item_id)
        if int(item["reserved_quantity"]) < remaining_reserved:
            raise HTTPException(409, "Reserved quantity mismatch; review inventory ledger.")

        c.execute(
            """
            UPDATE food_inventory_items
            SET reserved_quantity = reserved_quantity - ?, updated_at = ?
            WHERE id=? AND org_id=?
            """,
            (remaining_reserved, now, item_id, org_id),
        )
        c.execute(
            "UPDATE food_inventory_reservations SET status='Released', updated_at=? WHERE id=?",
            (now, reservation_id),
        )
        ledger_id = _insert_ledger(
            c,
            org_id=org_id,
            item_id=item_id,
            lot_id=res["lot_id"],
            reservation_id=reservation_id,
            tx_type="RELEASE",
            delta_reserved=-remaining_reserved,
            reason_code="RESERVATION_RELEASED",
            note=f"Released {remaining_reserved} units from reservation #{reservation_id}",
            actor=actor,
            now=now,
        )
        c.commit()
        row = c.execute("SELECT * FROM food_inventory_items WHERE id=?", (item_id,)).fetchone()
        updated_res = dict(c.execute("SELECT * FROM food_inventory_reservations WHERE id=?", (reservation_id,)).fetchone())
        entry = dict(c.execute("SELECT * FROM food_inventory_ledger WHERE id=?", (ledger_id,)).fetchone())

    return {"item": _serialize_item(row), "reservation": updated_res, "ledger_entry": entry}


@router.post("/api/food-inventory/reservations/{reservation_id}/distribute")
def distribute_reservation(
    reservation_id: int,
    payload: DistributeReservationIn,
    request: Request,
) -> Dict[str, Any]:
    """Distribute a reservation with support for partial fulfillment and substitutions."""
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        _begin_tx(c)
        existing = _check_idempotency(c, org_id, payload.idempotency_key)
        if existing:
            res = c.execute(
                "SELECT * FROM food_inventory_reservations WHERE id=? AND org_id=?",
                (reservation_id, org_id),
            ).fetchone()
            row = _lock_item(c, org_id, int(res["item_id"]))
            return {
                "item": _serialize_item(row),
                "reservation": dict(res),
                "ledger_entry": existing,
                "idempotent_replay": True,
            }

        res = c.execute(
            "SELECT * FROM food_inventory_reservations WHERE id=? AND org_id=?",
            (reservation_id, org_id),
        ).fetchone()
        if not res:
            raise HTTPException(404, "Reservation not found.")
        if res["status"] not in ("Reserved", "Partially Fulfilled"):
            raise HTTPException(409, f"Reservation already closed with status '{res['status']}'.")

        remaining = int(res["quantity_reserved"]) - int(res["quantity_fulfilled"])
        qty_to_distribute = payload.quantity if payload.quantity is not None else remaining
        if qty_to_distribute > remaining:
            raise HTTPException(
                409,
                f"Cannot distribute {qty_to_distribute}; only {remaining} remaining on reservation.",
            )

        item_id = int(res["item_id"])
        item = _lock_item(c, org_id, item_id)
        if int(item["quantity_on_hand"]) < qty_to_distribute:
            raise HTTPException(409, "Insufficient on-hand stock for distribution.")

        # Decrement primary item on_hand and reserved
        c.execute(
            """
            UPDATE food_inventory_items
            SET quantity_on_hand = quantity_on_hand - ?,
                reserved_quantity = reserved_quantity - ?,
                updated_at = ?
            WHERE id=? AND org_id=?
            """,
            (qty_to_distribute, qty_to_distribute, now, item_id, org_id),
        )

        # Decrement lot if specified
        if res["lot_id"] is not None:
            c.execute(
                """
                UPDATE food_inventory_lots
                SET quantity_remaining = CASE
                    WHEN quantity_remaining >= ? THEN quantity_remaining - ?
                    ELSE 0 END
                WHERE id=? AND org_id=?
                """,
                (qty_to_distribute, qty_to_distribute, res["lot_id"], org_id),
            )

        new_fulfilled = int(res["quantity_fulfilled"]) + qty_to_distribute
        new_status = "Fulfilled" if new_fulfilled >= int(res["quantity_reserved"]) else "Partially Fulfilled"

        # Optional substitution item
        sub_item_serialized: Optional[Dict[str, Any]] = None
        if payload.substitute_item_id is not None and payload.substitute_quantity > 0:
            sub_item = _lock_item(c, org_id, payload.substitute_item_id)
            sub_avail = int(sub_item["quantity_on_hand"]) - int(sub_item["reserved_quantity"])
            if sub_avail < payload.substitute_quantity:
                raise HTTPException(
                    409,
                    f"Insufficient available stock for substitute item #{payload.substitute_item_id} (available: {sub_avail}).",
                )
            c.execute(
                """
                UPDATE food_inventory_items
                SET quantity_on_hand = quantity_on_hand - ?, updated_at = ?
                WHERE id=? AND org_id=?
                """,
                (payload.substitute_quantity, now, payload.substitute_item_id, org_id),
            )
            _insert_ledger(
                c,
                org_id=org_id,
                item_id=payload.substitute_item_id,
                reservation_id=reservation_id,
                tx_type="SUBSTITUTE",
                delta_on_hand=-payload.substitute_quantity,
                reason_code="SUBSTITUTION",
                note=payload.note.strip() or f"Substitute for reservation #{reservation_id}",
                actor=actor,
                now=now,
            )
            sub_row = c.execute(
                "SELECT * FROM food_inventory_items WHERE id=?",
                (payload.substitute_item_id,),
            ).fetchone()
            sub_item_serialized = _serialize_item(sub_row)

        c.execute(
            """
            UPDATE food_inventory_reservations
            SET quantity_fulfilled=?, status=?, substitute_item_id=?,
                substitute_quantity=?, updated_at=?
            WHERE id=?
            """,
            (
                new_fulfilled,
                new_status,
                payload.substitute_item_id,
                payload.substitute_quantity,
                now,
                reservation_id,
            ),
        )
        ledger_id = _insert_ledger(
            c,
            org_id=org_id,
            item_id=item_id,
            lot_id=res["lot_id"],
            reservation_id=reservation_id,
            tx_type="DISTRIBUTE",
            delta_on_hand=-qty_to_distribute,
            delta_reserved=-qty_to_distribute,
            reason_code="FULFILLMENT",
            note=payload.note.strip(),
            idempotency_key=payload.idempotency_key,
            actor=actor,
            now=now,
        )
        c.commit()
        row = c.execute("SELECT * FROM food_inventory_items WHERE id=?", (item_id,)).fetchone()
        updated_res = dict(c.execute("SELECT * FROM food_inventory_reservations WHERE id=?", (reservation_id,)).fetchone())
        entry = dict(c.execute("SELECT * FROM food_inventory_ledger WHERE id=?", (ledger_id,)).fetchone())

    return {
        "item": _serialize_item(row),
        "reservation": updated_res,
        "substitute_item": sub_item_serialized,
        "ledger_entry": entry,
        "idempotent_replay": False,
    }


@router.post("/api/food-inventory/items/{item_id}/write-off")
def write_off_stock(item_id: int, payload: WriteOffStockIn, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    reason = payload.reason_code.strip().upper()
    if reason not in ALLOWED_ADJUSTMENT_REASONS:
        raise HTTPException(
            400,
            f"Invalid reason_code '{payload.reason_code}'. Allowed: {', '.join(sorted(ALLOWED_ADJUSTMENT_REASONS))}",
        )

    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        _begin_tx(c)
        existing = _check_idempotency(c, org_id, payload.idempotency_key)
        if existing:
            row = _lock_item(c, org_id, item_id)
            return {"item": _serialize_item(row), "ledger_entry": existing, "idempotent_replay": True}

        item = _lock_item(c, org_id, item_id)
        available = int(item["quantity_on_hand"]) - int(item["reserved_quantity"])
        if payload.quantity > available:
            raise HTTPException(
                409,
                f"Cannot write off {payload.quantity}; only {available} unreserved units available.",
            )

        if payload.lot_id is not None:
            lot = c.execute(
                "SELECT * FROM food_inventory_lots WHERE id=? AND item_id=? AND org_id=?",
                (payload.lot_id, item_id, org_id),
            ).fetchone()
            if not lot:
                raise HTTPException(404, "Lot not found for this item.")
            if int(lot["quantity_remaining"]) < payload.quantity:
                raise HTTPException(409, "Write-off exceeds remaining lot quantity.")
            c.execute(
                "UPDATE food_inventory_lots SET quantity_remaining = quantity_remaining - ? WHERE id=?",
                (payload.quantity, payload.lot_id),
            )

        c.execute(
            """
            UPDATE food_inventory_items
            SET quantity_on_hand = quantity_on_hand - ?, updated_at = ?
            WHERE id=? AND org_id=?
            """,
            (payload.quantity, now, item_id, org_id),
        )
        ledger_id = _insert_ledger(
            c,
            org_id=org_id,
            item_id=item_id,
            lot_id=payload.lot_id,
            tx_type="WRITE_OFF",
            delta_on_hand=-payload.quantity,
            reason_code=reason,
            note=payload.note.strip(),
            idempotency_key=payload.idempotency_key,
            actor=actor,
            now=now,
        )
        c.commit()
        row = c.execute("SELECT * FROM food_inventory_items WHERE id=?", (item_id,)).fetchone()
        entry = dict(c.execute("SELECT * FROM food_inventory_ledger WHERE id=?", (ledger_id,)).fetchone())

    return {"item": _serialize_item(row), "ledger_entry": entry, "idempotent_replay": False}


@router.post("/api/food-inventory/items/{item_id}/correct")
def correct_stock(item_id: int, payload: CorrectStockIn, request: Request) -> Dict[str, Any]:
    """Post an auditable CORRECTION transaction to fix a prior posting or count discrepancy."""
    _require_staff(request)
    ensure_food_inventory_tables()
    if payload.delta_on_hand == 0:
        raise HTTPException(400, "Correction delta_on_hand must be non-zero.")
    reason = payload.reason_code.strip().upper()
    if reason not in ALLOWED_CORRECTION_REASONS:
        raise HTTPException(
            400,
            f"Invalid reason_code '{payload.reason_code}'. Allowed: {sorted(ALLOWED_CORRECTION_REASONS)}",
        )
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        _begin_tx(c)
        existing = _check_idempotency(c, org_id, payload.idempotency_key)
        if existing:
            item_row = _lock_item(c, org_id, item_id)
            c.commit()
            return {"item": _serialize_item(item_row), "ledger_entry": existing, "idempotent_replay": True}

        item = _lock_item(c, org_id, item_id)
        if payload.reference_ledger_id is not None:
            ref = c.execute(
                "SELECT id FROM food_inventory_ledger WHERE id=? AND item_id=? AND org_id=?",
                (payload.reference_ledger_id, item_id, org_id),
            ).fetchone()
            if not ref:
                raise HTTPException(404, "Referenced ledger entry not found for this item.")

        new_on_hand = int(item["quantity_on_hand"]) + payload.delta_on_hand
        reserved = int(item["reserved_quantity"])
        if new_on_hand < 0:
            raise HTTPException(409, "Correction would result in negative stock.")
        if new_on_hand < reserved:
            raise HTTPException(409, "Correction cannot reduce on-hand stock below currently reserved quantity.")

        if payload.lot_id is not None:
            lot = c.execute(
                "SELECT * FROM food_inventory_lots WHERE id=? AND item_id=? AND org_id=?",
                (payload.lot_id, item_id, org_id),
            ).fetchone()
            if not lot:
                raise HTTPException(404, "Lot not found for this item.")
            new_lot_qty = int(lot["quantity_remaining"]) + payload.delta_on_hand
            if new_lot_qty < 0:
                raise HTTPException(409, "Correction would result in negative lot quantity.")
            c.execute(
                "UPDATE food_inventory_lots SET quantity_remaining=? WHERE id=?",
                (new_lot_qty, payload.lot_id),
            )

        c.execute(
            "UPDATE food_inventory_items SET quantity_on_hand=?, updated_at=? WHERE id=?",
            (new_on_hand, now, item_id),
        )
        note_text = payload.note.strip()
        if payload.reference_ledger_id is not None:
            ref_tag = f"[ref_ledger_id={payload.reference_ledger_id}]"
            note_text = f"{ref_tag} {note_text}".strip()

        ledger_id = _insert_ledger(
            c,
            org_id=org_id,
            item_id=item_id,
            lot_id=payload.lot_id,
            tx_type="CORRECTION",
            delta_on_hand=payload.delta_on_hand,
            delta_reserved=0,
            reason_code=reason,
            note=note_text,
            idempotency_key=payload.idempotency_key,
            actor=actor,
            now=now,
        )
        c.commit()
        row = c.execute("SELECT * FROM food_inventory_items WHERE id=?", (item_id,)).fetchone()
        entry = dict(c.execute("SELECT * FROM food_inventory_ledger WHERE id=?", (ledger_id,)).fetchone())

    return {"item": _serialize_item(row), "ledger_entry": entry, "idempotent_replay": False}


@router.get("/api/food-inventory/ledger")
def list_inventory_ledger(
    request: Request,
    item_id: Optional[int] = Query(default=None),
    tx_type: str = Query(default=""),
    reason_code: str = Query(default=""),
    actor: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=500),
) -> Dict[str, Any]:
    """Return tenant-scoped inventory transaction history across all items."""
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)

    sql = """
        SELECT l.*, i.name AS item_name, i.category AS item_category, i.unit AS item_unit
        FROM food_inventory_ledger l
        JOIN food_inventory_items i ON i.id = l.item_id
        WHERE l.org_id=?
    """
    params: List[Any] = [org_id]
    if item_id is not None:
        sql += " AND l.item_id=?"
        params.append(item_id)
    if tx_type.strip():
        sql += " AND UPPER(l.tx_type)=?"
        params.append(tx_type.strip().upper())
    if reason_code.strip():
        sql += " AND UPPER(l.reason_code)=?"
        params.append(reason_code.strip().upper())
    if actor.strip():
        sql += " AND LOWER(l.actor)=?"
        params.append(actor.strip().lower())

    sql += " ORDER BY l.id DESC LIMIT ?"
    params.append(limit)

    with m.connect() as c:
        entries = [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]

    return {"entries": entries, "count": len(entries)}


@router.get("/api/food-inventory/items/{item_id}/ledger")
def get_item_ledger(item_id: int, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)

    with m.connect() as c:
        row = c.execute(
            "SELECT id, name FROM food_inventory_items WHERE id=? AND org_id=?",
            (item_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Food inventory item not found.")
        entries = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM food_inventory_ledger WHERE item_id=? AND org_id=? ORDER BY id DESC",
                (item_id, org_id),
            ).fetchall()
        ]

    return {"item_id": item_id, "item_name": row["name"], "entries": entries, "count": len(entries)}


@router.get("/api/food-inventory/fefo")
def fefo_recommendations(
    request: Request,
    item_id: Optional[int] = Query(default=None),
    category: str = Query(default=""),
) -> Dict[str, Any]:
    """Return deterministic FEFO (First-Expiring-First-Out) picking order for dated stock."""
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)

    sql = """
        SELECT l.id AS lot_id, l.item_id, i.name AS item_name, i.category, i.unit, i.location,
               l.lot_code, l.expires_at, l.quantity_remaining, l.donation_source, l.received_at
        FROM food_inventory_lots l
        JOIN food_inventory_items i ON i.id = l.item_id
        WHERE l.org_id=? AND l.quantity_remaining > 0
    """
    params: List[Any] = [org_id]
    if item_id is not None:
        sql += " AND l.item_id=?"
        params.append(item_id)
    if category.strip():
        sql += " AND LOWER(i.category)=?"
        params.append(category.strip().lower())

    sql += """
        ORDER BY CASE WHEN l.expires_at IS NULL OR l.expires_at='' THEN 1 ELSE 0 END ASC,
                 l.expires_at ASC,
                 l.received_at ASC,
                 l.id ASC
    """
    with m.connect() as c:
        lots = [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]

    return {
        "strategy": "FEFO",
        "safety_disclaimer": FEFO_SAFETY_DISCLAIMER,
        "requires_staff_inspection": True,
        "recommendations": lots,
        "count": len(lots),
    }


@router.get("/api/food-inventory/alerts/low-stock")
def low_stock_alerts(request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)

    with m.connect() as c:
        rows = c.execute(
            """
            SELECT * FROM food_inventory_items
            WHERE org_id=? AND (quantity_on_hand - reserved_quantity) <= low_stock_threshold
            ORDER BY (quantity_on_hand - reserved_quantity) ASC, name ASC
            """,
            (org_id,),
        ).fetchall()

    alerts = [_serialize_item(r) for r in rows]
    return {"alerts": alerts, "count": len(alerts)}


@router.get("/api/food-inventory/reconcile")
def reconcile_food_inventory(request: Request) -> Dict[str, Any]:
    """Prove that summed ledger deltas and active reservations match displayed balances."""
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)

    with m.connect() as c:
        items = c.execute(
            "SELECT * FROM food_inventory_items WHERE org_id=? ORDER BY id ASC",
            (org_id,),
        ).fetchall()
        total_ledger_row = c.execute(
            "SELECT COUNT(*) AS cnt FROM food_inventory_ledger WHERE org_id=?",
            (org_id,),
        ).fetchone()
        total_ledger_entries = int(total_ledger_row["cnt"]) if total_ledger_row else 0

        discrepancies: List[Dict[str, Any]] = []
        checked = 0
        total_on_hand = 0
        total_reserved = 0
        total_available = 0

        for item in items:
            checked += 1
            disp_on_hand = int(item["quantity_on_hand"])
            disp_reserved = int(item["reserved_quantity"])
            disp_available = disp_on_hand - disp_reserved
            total_on_hand += disp_on_hand
            total_reserved += disp_reserved
            total_available += max(0, disp_available)

            sums = c.execute(
                """
                SELECT COALESCE(SUM(delta_on_hand), 0) AS ledger_on_hand,
                       COALESCE(SUM(delta_reserved), 0) AS ledger_reserved
                FROM food_inventory_ledger
                WHERE org_id=? AND item_id=?
                """,
                (org_id, item["id"]),
            ).fetchone()
            ledger_on_hand = int(sums["ledger_on_hand"])
            ledger_reserved = int(sums["ledger_reserved"])

            res_sum_row = c.execute(
                """
                SELECT COALESCE(SUM(quantity_reserved - quantity_fulfilled), 0) AS open_reserved
                FROM food_inventory_reservations
                WHERE org_id=? AND item_id=? AND status IN ('Reserved', 'Partially Fulfilled')
                """,
                (org_id, item["id"]),
            ).fetchone()
            open_reserved = int(res_sum_row["open_reserved"])

            if (
                ledger_on_hand != disp_on_hand
                or ledger_reserved != disp_reserved
                or open_reserved != disp_reserved
                or disp_available < 0
            ):
                discrepancies.append(
                    {
                        "item_id": item["id"],
                        "name": item["name"],
                        "displayed_on_hand": disp_on_hand,
                        "ledger_on_hand": ledger_on_hand,
                        "displayed_reserved": disp_reserved,
                        "ledger_reserved": ledger_reserved,
                        "open_reservations_reserved": open_reserved,
                        "displayed_available": disp_available,
                    }
                )

    return {
        "reconciled": len(discrepancies) == 0,
        "items_checked": checked,
        "total_on_hand": total_on_hand,
        "total_reserved": total_reserved,
        "total_available": total_available,
        "total_ledger_entries": total_ledger_entries,
        "discrepancies": discrepancies,
    }


@router.get("/api/food-inventory/export")
def export_food_inventory(
    request: Request,
    fmt: str = Query(default="csv", pattern="^(csv|json)$"),
):
    _require_staff(request)
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)

    with m.connect() as c:
        rows = c.execute(
            "SELECT * FROM food_inventory_items WHERE org_id=? ORDER BY name ASC, id ASC",
            (org_id,),
        ).fetchall()
    items = [_serialize_item(r) for r in rows]

    if fmt == "json":
        return {"items": items, "count": len(items)}

    buf = io.StringIO()
    fieldnames = [
        "id",
        "name",
        "category",
        "unit",
        "location",
        "quantity_on_hand",
        "reserved_quantity",
        "available_quantity",
        "low_stock_threshold",
        "is_low_stock",
        "donation_source",
        "received_at",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for item in items:
        writer.writerow({k: item.get(k, "") for k in fieldnames})

    return PlainTextResponse(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="harborlight-food-inventory.csv"'},
    )


@router.get("/food-inventory", response_class=HTMLResponse)
def food_inventory_ui(request: Request) -> HTMLResponse:
    """Accessible staff UI for Food Inventory & FEFO Picking."""
    ensure_food_inventory_tables()
    html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight — Food Inventory</title>
  <style>
    :root { --navy: #0F2942; --amber: #D97706; --green: #15803D; --paper: #F8FAFC; --border: #E2E8F0; }
    body { font-family: Inter, -apple-system, Segoe UI, sans-serif; background: var(--paper); color: #0F172A; margin: 0; }
    header { background: var(--navy); color: #fff; padding: 1rem 1.5rem; display: flex; justify-content: space-between; align-items: center; }
    main { max-width: 1120px; margin: 1.5rem auto; padding: 0 1rem; }
    .banner { background: #FEF3C7; border: 1px solid var(--amber); border-radius: 8px; padding: 0.75rem 1rem; margin-bottom: 1rem; font-size: 0.9rem; }
    .card { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 1rem; margin-bottom: 1rem; }
    table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
    th, td { text-align: left; padding: 0.6rem; border-bottom: 1px solid var(--border); }
    .badge-low { background: #FEF3C7; color: #92400E; padding: 0.15rem 0.5rem; border-radius: 999px; font-size: 0.8rem; font-weight: 600; }
    .badge-ok { background: #DCFCE7; color: var(--green); padding: 0.15rem 0.5rem; border-radius: 999px; font-size: 0.8rem; font-weight: 600; }
    a { color: #fff; text-decoration: underline; }
    .skip-link { position: absolute; left: -9999px; top: 0; background: var(--navy); color: #fff; padding: 10px 14px; z-index: 1000; }
    .skip-link:focus { left: 12px; top: 12px; outline: 3px solid var(--amber); }
    :focus-visible { outline: 3px solid var(--amber); outline-offset: 2px; }
  </style>
</head>
<body>
  <a class="skip-link" href="#food-inventory-main">Skip to inventory</a>
  <header role="banner">
    <strong>Harborlight Food Inventory</strong>
    <nav aria-label="Inventory links">
      <a href="/api/food-inventory/export?fmt=csv">Export CSV</a> &middot;
      <a href="/api/food-inventory/fefo">FEFO JSON</a> &middot;
      <a href="/">Back to Workspace</a>
    </nav>
  </header>
  <main id="food-inventory-main" role="main" tabindex="-1">
    <div class="banner" role="note">
      <strong>Food Safety Notice:</strong> FEFO (First-Expiring-First-Out) ordering is a picking recommendation only and does not establish food safety. Staff must inspect condition before distribution.
    </div>
    <section class="card" aria-labelledby="inv-heading">
      <h1 id="inv-heading" style="margin-top:0;font-size:1.25rem;color:var(--navy);">Stock Balances (On-Hand / Reserved / Available)</h1>
      <div id="status" aria-live="polite" style="margin-bottom:0.5rem;font-size:0.9rem;color:#475569;">Loading inventory...</div>
      <table>
        <thead>
          <tr><th>Item</th><th>Category</th><th>Location</th><th>On Hand</th><th>Reserved</th><th>Available</th><th>Status</th></tr>
        </thead>
        <tbody id="rows"></tbody>
      </table>
    </section>
    <section class="card" aria-labelledby="reconcile-heading">
      <h2 id="reconcile-heading" style="margin-top:0;font-size:1.1rem;color:var(--navy);">Ledger Reconciliation &amp; Stock Integrity</h2>
      <div id="reconcile-status" aria-live="polite" style="font-size:0.9rem;color:#475569;">Checking ledger reconciliation...</div>
    </section>
    <section class="card" aria-labelledby="ledger-heading">
      <h2 id="ledger-heading" style="margin-top:0;font-size:1.1rem;color:var(--navy);">Recent Transaction History</h2>
      <table>
        <thead>
          <tr><th>Time</th><th>Type</th><th>Item</th><th>On-Hand &Delta;</th><th>Reserved &Delta;</th><th>Reason</th><th>Actor</th></tr>
        </thead>
        <tbody id="ledger-rows"></tbody>
      </table>
    </section>
  </main>
  <script>
    fetch('/api/food-inventory/items').then(r => r.json()).then(d => {
      const tbody = document.getElementById('rows');
      document.getElementById('status').textContent = d.count + ' items loaded.';
      tbody.innerHTML = (d.items || []).map(i => `
        <tr>
          <td><strong>${i.name}</strong></td>
          <td>${i.category}</td>
          <td>${i.location}</td>
          <td>${i.quantity_on_hand} ${i.unit}</td>
          <td>${i.reserved_quantity} ${i.unit}</td>
          <td>${i.available_quantity} ${i.unit}</td>
          <td>${i.is_low_stock ? '<span class="badge-low">Low Stock</span>' : '<span class="badge-ok">OK</span>'}</td>
        </tr>`).join('');
    }).catch(() => { document.getElementById('status').textContent = 'Unable to load inventory.'; });
    fetch('/api/food-inventory/reconcile').then(r => r.json()).then(r => {
      const el = document.getElementById('reconcile-status');
      el.innerHTML = r.reconciled
        ? `<span class="badge-ok">Reconciled</span> ${r.items_checked} items checked &middot; ${r.total_ledger_entries} ledger entries &middot; On-hand: ${r.total_on_hand}, Reserved: ${r.total_reserved}, Available: ${r.total_available}`
        : `<span class="badge-low">Discrepancy Detected</span> ${(r.discrepancies || []).length} item(s) out of sync.`;
    }).catch(() => { document.getElementById('reconcile-status').textContent = 'Unable to load reconciliation status.'; });
    fetch('/api/food-inventory/ledger?limit=25').then(r => r.json()).then(d => {
      const tbody = document.getElementById('ledger-rows');
      tbody.innerHTML = (d.entries || []).map(e => `
        <tr>
          <td>${e.created_at}</td>
          <td><strong>${e.tx_type}</strong></td>
          <td>${e.item_name || ('#' + e.item_id)}</td>
          <td>${e.delta_on_hand >= 0 ? '+' : ''}${e.delta_on_hand}</td>
          <td>${e.delta_reserved >= 0 ? '+' : ''}${e.delta_reserved}</td>
          <td>${e.reason_code || '-'}</td>
          <td>${e.actor}</td>
        </tr>`).join('');
    }).catch(() => {});
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)


class LotSafetyStatusIn(BaseModel):
    status: str = Field(..., description="Available | Quarantined | Recalled | Expired | Disposed")
    reason: str = Field(..., min_length=2, max_length=240)


@router.post("/api/food-inventory/lots/{lot_id}/safety-status")
def update_lot_safety_status(
    lot_id: int, payload: LotSafetyStatusIn, request: Request
) -> Dict[str, Any]:
    """PR-03: Update a lot's food-safety status with auditable ledger record."""
    _require_staff(request)
    ensure_food_inventory_tables()
    allowed = {"Available", "Quarantined", "Recalled", "Expired", "Disposed"}
    target = payload.status.strip()
    if target not in allowed:
        raise HTTPException(422, f"Status must be one of: {', '.join(sorted(allowed))}")
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        _begin_tx(c)
        lot = c.execute(
            "SELECT * FROM food_inventory_lots WHERE id=? AND org_id=?",
            (lot_id, org_id),
        ).fetchone()
        if not lot:
            raise HTTPException(404, "Lot not found.")
        prev_status = str(dict(lot).get("status") or "Available")
        c.execute(
            "UPDATE food_inventory_lots SET status=?, notes=? WHERE id=? AND org_id=?",
            (target, payload.reason.strip(), lot_id, org_id),
        )
        c.execute(
            """
            INSERT INTO food_inventory_ledger(
                org_id, item_id, lot_id, tx_type, delta_on_hand, delta_reserved,
                reason_code, note, actor, created_at
            ) VALUES(?,?,?,'CORRECTION',0,0,'SAFETY_STATUS',?,?,?)
            """,
            (
                org_id,
                int(lot["item_id"]),
                lot_id,
                f"{prev_status} -> {target}: {payload.reason.strip()}",
                actor,
                now,
            ),
        )
        updated = c.execute(
            "SELECT * FROM food_inventory_lots WHERE id=? AND org_id=?",
            (lot_id, org_id),
        ).fetchone()
        return {"lot": dict(updated), "previous_status": prev_status, "status": target}


@router.get("/api/food-inventory/needs-attention")
def get_inventory_needs_attention(
    request: Request,
    near_expiry_days: int = Query(default=7, ge=1, le=90),
) -> Dict[str, Any]:
    """PR-03: Structured date/status Needs Attention list (expired, near-expiry, quarantined, recalled, low-stock)."""
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)
    today_iso = date.today().isoformat()
    soon_iso = (date.today() + timedelta(days=near_expiry_days)).isoformat()

    with m.connect() as c:
        lots = c.execute(
            """
            SELECT l.*, i.name AS item_name, i.category AS item_category, i.unit AS unit
            FROM food_inventory_lots l
            JOIN food_inventory_items i ON i.id = l.item_id
            WHERE l.org_id = ? AND l.quantity_remaining > 0
            ORDER BY l.expires_at ASC, l.id ASC
            """,
            (org_id,),
        ).fetchall()
        items = c.execute(
            "SELECT * FROM food_inventory_items WHERE org_id = ? ORDER BY name ASC",
            (org_id,),
        ).fetchall()

    expired, near_expiry, quarantined, recalled = [], [], [], []
    for r in lots:
        d = dict(r)
        st = str(d.get("status") or "Available")
        exp = str(d.get("expires_at") or "").strip()[:10]
        if st == "Recalled":
            recalled.append(d)
        elif st == "Quarantined":
            quarantined.append(d)
        elif st == "Expired" or (exp and exp < today_iso):
            expired.append(d)
        elif exp and today_iso <= exp <= soon_iso:
            near_expiry.append(d)

    low_stock = []
    for r in items:
        d = dict(r)
        avail = int(d["quantity_on_hand"]) - int(d["reserved_quantity"])
        if avail <= int(d["low_stock_threshold"]):
            d["available_quantity"] = avail
            low_stock.append(d)

    return {
        "as_of": today_iso,
        "near_expiry_days": near_expiry_days,
        "expired": expired,
        "near_expiry": near_expiry,
        "quarantined": quarantined,
        "recalled": recalled,
        "low_stock": low_stock,
        "total_attention_items": len(expired) + len(near_expiry) + len(quarantined) + len(recalled) + len(low_stock),
    }


@router.get("/api/food-inventory/restock-watch")
def get_restock_watch(request: Request) -> Dict[str, Any]:
    """PR-09: Restock watch & printable Most Needed Items list based on available stock."""
    ensure_food_inventory_tables()
    m = _m()
    org_id = _org_id(request)
    today_iso = date.today().isoformat()

    with m.connect() as c:
        items = c.execute(
            "SELECT * FROM food_inventory_items WHERE org_id = ? ORDER BY name ASC",
            (org_id,),
        ).fetchall()
        blocked_rows = c.execute(
            """
            SELECT item_id, COALESCE(SUM(quantity_remaining), 0) AS blocked_qty
            FROM food_inventory_lots
            WHERE org_id = ? AND (status IN ('Quarantined','Recalled','Expired','Disposed','Blocked')
              OR (expires_at IS NOT NULL AND expires_at != '' AND substr(expires_at,1,10) < ?))
            GROUP BY item_id
            """,
            (org_id, today_iso),
        ).fetchall()
    blocked_by_item = {int(r["item_id"]): int(r["blocked_qty"]) for r in blocked_rows}

    watch = []
    for r in items:
        d = dict(r)
        item_id = int(d["id"])
        on_hand = int(d["quantity_on_hand"])
        reserved = int(d["reserved_quantity"])
        blocked = blocked_by_item.get(item_id, 0)
        usable_available = max(0, on_hand - reserved - blocked)
        target = int(d["low_stock_threshold"])
        if target > 0 and usable_available <= target:
            watch.append(
                {
                    "item_id": item_id,
                    "name": d["name"],
                    "category": d["category"],
                    "unit": d["unit"],
                    "available_quantity": usable_available,
                    "minimum_target": target,
                    "suggested_quantity": max(1, (target * 2) - usable_available),
                    "last_received_date": d.get("received_at") or "",
                    "donation_source": d.get("donation_source") or "",
                }
            )
    return {
        "generated_at": m.stamp(),
        "as_of": today_iso,
        "count": len(watch),
        "items": watch,
    }
