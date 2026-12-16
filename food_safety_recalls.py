"""Harborlight PR 1.4 — 3.4 Food safety and recalls.

Provides lot-level traceability, expiry/best-by tracking, deterministic FEFO
picking recommendations, hold/quarantine and recall controls that block
allocation of unsafe stock, disposal/return documentation, and optional
storage temperature/inspection logs.

Note: Harborlight does not invent regulatory rules. Thresholds (such as
near-expiry warning days) and optional inspection logs are configurable and
must be validated against local pantry operating practices before production use.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/food-safety", tags=["food-safety-recalls"])
ui_router = APIRouter(tags=["food-safety-recalls-ui"])

LOT_STATUSES = ("available", "quarantined", "recalled", "expired", "disposed", "returned")
NON_ALLOCATABLE_STATUSES = frozenset({"quarantined", "recalled", "expired", "disposed", "returned"})
DISPOSITION_METHODS = ("discarded", "composted", "returned_to_donor", "returned_to_vendor", "destroyed", "other")


def _m():
    import main as m

    return m


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_iso() -> str:
    return date.today().isoformat()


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


def _parse_iso_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid ISO date '{value}'. Expected YYYY-MM-DD.",
        ) from exc


def ensure_food_safety_tables() -> None:
    """Create food safety, lot traceability, recall, and inspection tables if absent."""
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS food_safety_lots (
                id INTEGER PRIMARY KEY,
                org_id BIGINT NOT NULL,
                item_id BIGINT NOT NULL,
                lot_number TEXT,
                lot_unknown INTEGER NOT NULL DEFAULT 0,
                expiry_date TEXT,
                expiry_unknown INTEGER NOT NULL DEFAULT 0,
                unknown_reason TEXT NOT NULL DEFAULT '',
                storage_location TEXT NOT NULL DEFAULT 'Pantry',
                source_reference TEXT NOT NULL DEFAULT '',
                quantity_on_hand INTEGER NOT NULL DEFAULT 0 CHECK(quantity_on_hand >= 0),
                quantity_reserved INTEGER NOT NULL DEFAULT 0 CHECK(quantity_reserved >= 0),
                status TEXT NOT NULL DEFAULT 'available'
                    CHECK(status IN ('available','quarantined','recalled','expired','disposed','returned')),
                hold_reason TEXT NOT NULL DEFAULT '',
                disposition_method TEXT NOT NULL DEFAULT '',
                disposition_note TEXT NOT NULL DEFAULT '',
                received_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                created_by TEXT NOT NULL DEFAULT ''
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS food_safety_lot_reservations (
                id INTEGER PRIMARY KEY,
                org_id BIGINT NOT NULL,
                lot_id BIGINT NOT NULL,
                request_id BIGINT,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                status TEXT NOT NULL DEFAULT 'reserved'
                    CHECK(status IN ('reserved','distributed','released','cancelled')),
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(lot_id) REFERENCES food_safety_lots(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS food_safety_lot_events (
                id INTEGER PRIMARY KEY,
                org_id BIGINT NOT NULL,
                lot_id BIGINT NOT NULL,
                event_type TEXT NOT NULL,
                previous_status TEXT NOT NULL DEFAULT '',
                new_status TEXT NOT NULL DEFAULT '',
                quantity_delta INTEGER NOT NULL DEFAULT 0,
                reason TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY(lot_id) REFERENCES food_safety_lots(id)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS food_safety_recalls (
                id INTEGER PRIMARY KEY,
                org_id BIGINT NOT NULL,
                recall_ref TEXT NOT NULL,
                title TEXT NOT NULL,
                reason TEXT NOT NULL,
                affected_lot_numbers_json TEXT NOT NULL DEFAULT '[]',
                affected_item_ids_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','resolved')),
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS food_safety_inspections (
                id INTEGER PRIMARY KEY,
                org_id BIGINT NOT NULL,
                storage_location TEXT NOT NULL,
                lot_id BIGINT,
                temperature_f REAL,
                condition TEXT NOT NULL DEFAULT 'acceptable',
                passed INTEGER NOT NULL DEFAULT 1,
                notes TEXT NOT NULL DEFAULT '',
                inspector TEXT NOT NULL DEFAULT '',
                inspected_at TEXT NOT NULL
            )
            """
        )


def _effective_status(lot: Dict[str, Any], as_of: date) -> str:
    """Compute effective lot status, treating past-expiry available lots as expired."""
    status = str(lot["status"])
    if status == "available" and lot.get("expiry_date") and not lot.get("expiry_unknown"):
        exp = _parse_iso_date(lot["expiry_date"])
        if exp is not None and exp < as_of:
            return "expired"
    return status


def _serialize_lot(row: Any, as_of: Optional[date] = None) -> Dict[str, Any]:
    ref_date = as_of or date.today()
    d = dict(row)
    d["lot_unknown"] = bool(d["lot_unknown"])
    d["expiry_unknown"] = bool(d["expiry_unknown"])
    d["quantity_available"] = max(0, int(d["quantity_on_hand"]) - int(d["quantity_reserved"]))
    eff = _effective_status(d, ref_date)
    d["effective_status"] = eff
    d["allocatable"] = eff == "available" and d["quantity_available"] > 0
    return d


def _record_event(
    c: Any,
    *,
    org_id: int,
    lot_id: int,
    event_type: str,
    previous_status: str,
    new_status: str,
    quantity_delta: int,
    reason: str,
    actor: str,
) -> None:
    c.execute(
        """
        INSERT INTO food_safety_lot_events(
            org_id, lot_id, event_type, previous_status, new_status,
            quantity_delta, reason, actor, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id,
            lot_id,
            event_type,
            previous_status,
            new_status,
            quantity_delta,
            reason,
            actor,
            _now_iso(),
        ),
    )


# ---------------------------------------------------------------------------
# Request Models
# ---------------------------------------------------------------------------


class LotCreateRequest(BaseModel):
    item_id: int = Field(..., ge=1)
    lot_number: Optional[str] = None
    expiry_date: Optional[str] = None
    unknown_reason: str = ""
    storage_location: str = "Pantry"
    source_reference: str = ""
    quantity_on_hand: int = Field(..., ge=0)
    status: str = "available"
    hold_reason: str = ""


class LotStatusUpdateRequest(BaseModel):
    status: str
    reason: str = Field(..., min_length=1)
    disposition_method: str = ""
    disposition_note: str = ""


class LotReserveRequest(BaseModel):
    quantity: int = Field(..., ge=1)
    request_id: Optional[int] = None
    as_of_date: Optional[str] = None


class LotDistributeRequest(BaseModel):
    quantity: int = Field(..., ge=1)
    reservation_id: Optional[int] = None
    request_id: Optional[int] = None
    as_of_date: Optional[str] = None


class RecallCreateRequest(BaseModel):
    recall_ref: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    affected_lot_numbers: List[str] = Field(default_factory=list)
    affected_item_ids: List[int] = Field(default_factory=list)
    auto_quarantine: bool = True


class RecallSimulateRequest(BaseModel):
    affected_lot_numbers: List[str] = Field(default_factory=list)
    affected_item_ids: List[int] = Field(default_factory=list)


class InspectionCreateRequest(BaseModel):
    storage_location: str = Field(..., min_length=1)
    lot_id: Optional[int] = None
    temperature_f: Optional[float] = None
    condition: str = "acceptable"
    passed: bool = True
    notes: str = ""


# ---------------------------------------------------------------------------
# Lot Management & Traceability
# ---------------------------------------------------------------------------


@router.post("/lots")
def create_lot(payload: LotCreateRequest, request: Request) -> Dict[str, Any]:
    ensure_food_safety_tables()
    if payload.status not in LOT_STATUSES:
        raise HTTPException(status_code=422, detail=f"Invalid lot status '{payload.status}'.")

    lot_num = (payload.lot_number or "").strip() or None
    lot_unknown = 1 if lot_num is None else 0

    parsed_exp = _parse_iso_date(payload.expiry_date)
    exp_str = parsed_exp.isoformat() if parsed_exp is not None else None
    expiry_unknown = 1 if exp_str is None else 0

    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO food_safety_lots(
                org_id, item_id, lot_number, lot_unknown, expiry_date, expiry_unknown,
                unknown_reason, storage_location, source_reference, quantity_on_hand,
                quantity_reserved, status, hold_reason, received_at, updated_at, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                payload.item_id,
                lot_num,
                lot_unknown,
                exp_str,
                expiry_unknown,
                payload.unknown_reason.strip(),
                payload.storage_location.strip() or "Pantry",
                payload.source_reference.strip(),
                payload.quantity_on_hand,
                payload.status,
                payload.hold_reason.strip(),
                now,
                now,
                actor,
            ),
        )
        lot_id = cur.lastrowid
        _record_event(
            c,
            org_id=org_id,
            lot_id=lot_id,
            event_type="lot_created",
            previous_status="",
            new_status=payload.status,
            quantity_delta=payload.quantity_on_hand,
            reason=payload.hold_reason.strip() or "Initial lot intake",
            actor=actor,
        )
        row = c.execute("SELECT * FROM food_safety_lots WHERE id = ?", (lot_id,)).fetchone()
    return _serialize_lot(row)


@router.get("/lots")
def list_lots(
    request: Request,
    item_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    as_of_date: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    ensure_food_safety_tables()
    ref_date = _parse_iso_date(as_of_date) or date.today()
    org_id = _org_id(request)
    m = _m()

    sql = "SELECT * FROM food_safety_lots WHERE org_id = ?"
    params: List[Any] = [org_id]
    if item_id is not None:
        sql += " AND item_id = ?"
        params.append(item_id)
    sql += " ORDER BY id ASC"

    with m.connect() as c:
        rows = c.execute(sql, tuple(params)).fetchall()

    lots = [_serialize_lot(r, as_of=ref_date) for r in rows]
    if status:
        lots = [lot for lot in lots if lot["effective_status"] == status or lot["status"] == status]
    return {"as_of_date": ref_date.isoformat(), "count": len(lots), "lots": lots}


@router.get("/lots/{lot_id}")
def get_lot(lot_id: int, request: Request, as_of_date: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    ensure_food_safety_tables()
    ref_date = _parse_iso_date(as_of_date) or date.today()
    org_id = _org_id(request)
    m = _m()

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM food_safety_lots WHERE id = ? AND org_id = ?",
            (lot_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lot not found.")
        events = c.execute(
            "SELECT * FROM food_safety_lot_events WHERE lot_id = ? AND org_id = ? ORDER BY id ASC",
            (lot_id, org_id),
        ).fetchall()
    result = _serialize_lot(row, as_of=ref_date)
    result["events"] = [dict(e) for e in events]
    return result


@router.post("/lots/{lot_id}/status")
def update_lot_status(lot_id: int, payload: LotStatusUpdateRequest, request: Request) -> Dict[str, Any]:
    ensure_food_safety_tables()
    if payload.status not in LOT_STATUSES:
        raise HTTPException(status_code=422, detail=f"Invalid lot status '{payload.status}'.")
    if payload.status in ("disposed", "returned") and payload.disposition_method:
        if payload.disposition_method not in DISPOSITION_METHODS:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid disposition_method '{payload.disposition_method}'.",
            )

    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM food_safety_lots WHERE id = ? AND org_id = ?",
            (lot_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lot not found.")

        prev_status = str(row["status"])
        new_qty = int(row["quantity_on_hand"])
        new_reserved = int(row["quantity_reserved"])
        qty_delta = 0

        if payload.status in ("disposed", "returned"):
            qty_delta = -new_qty
            new_qty = 0
            new_reserved = 0
            c.execute(
                """
                UPDATE food_safety_lot_reservations
                SET status = 'cancelled', updated_at = ?
                WHERE lot_id = ? AND org_id = ? AND status = 'reserved'
                """,
                (now, lot_id, org_id),
            )

        c.execute(
            """
            UPDATE food_safety_lots
            SET status = ?, hold_reason = ?, disposition_method = ?, disposition_note = ?,
                quantity_on_hand = ?, quantity_reserved = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (
                payload.status,
                payload.reason.strip(),
                payload.disposition_method.strip(),
                payload.disposition_note.strip(),
                new_qty,
                new_reserved,
                now,
                lot_id,
                org_id,
            ),
        )
        _record_event(
            c,
            org_id=org_id,
            lot_id=lot_id,
            event_type=f"status_{payload.status}",
            previous_status=prev_status,
            new_status=payload.status,
            quantity_delta=qty_delta,
            reason=payload.reason.strip(),
            actor=actor,
        )
        updated = c.execute("SELECT * FROM food_safety_lots WHERE id = ?", (lot_id,)).fetchone()
    return _serialize_lot(updated)


# ---------------------------------------------------------------------------
# Allocation & Distribution Guards (Blocks Quarantined / Recalled / Expired)
# ---------------------------------------------------------------------------


def _assert_lot_allocatable(lot: Dict[str, Any], as_of: date) -> None:
    eff = _effective_status(lot, as_of)
    if eff in NON_ALLOCATABLE_STATUSES:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "LOT_NOT_ALLOCATABLE",
                "lot_id": lot["id"],
                "effective_status": eff,
                "message": f"Lot {lot['id']} cannot be allocated or distributed because its status is '{eff}'.",
            },
        )


@router.post("/lots/{lot_id}/reserve")
def reserve_lot_stock(lot_id: int, payload: LotReserveRequest, request: Request) -> Dict[str, Any]:
    ensure_food_safety_tables()
    ref_date = _parse_iso_date(payload.as_of_date) or date.today()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM food_safety_lots WHERE id = ? AND org_id = ?",
            (lot_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lot not found.")

        lot = _serialize_lot(row, as_of=ref_date)
        _assert_lot_allocatable(lot, ref_date)

        if payload.quantity > lot["quantity_available"]:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "INSUFFICIENT_LOT_QUANTITY",
                    "available": lot["quantity_available"],
                    "requested": payload.quantity,
                },
            )

        c.execute(
            """
            UPDATE food_safety_lots
            SET quantity_reserved = quantity_reserved + ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (payload.quantity, now, lot_id, org_id),
        )
        cur = c.execute(
            """
            INSERT INTO food_safety_lot_reservations(
                org_id, lot_id, request_id, quantity, status, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'reserved', ?, ?, ?)
            """,
            (org_id, lot_id, payload.request_id, payload.quantity, actor, now, now),
        )
        res_id = cur.lastrowid
        _record_event(
            c,
            org_id=org_id,
            lot_id=lot_id,
            event_type="reserved",
            previous_status=lot["status"],
            new_status=lot["status"],
            quantity_delta=0,
            reason=f"Reserved {payload.quantity} units (reservation #{res_id})",
            actor=actor,
        )
        updated_lot = c.execute("SELECT * FROM food_safety_lots WHERE id = ?", (lot_id,)).fetchone()
        res_row = c.execute(
            "SELECT * FROM food_safety_lot_reservations WHERE id = ?", (res_id,)
        ).fetchone()
    return {"reservation": dict(res_row), "lot": _serialize_lot(updated_lot, as_of=ref_date)}


@router.post("/reservations/{reservation_id}/release")
def release_lot_reservation(reservation_id: int, request: Request) -> Dict[str, Any]:
    ensure_food_safety_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    with m.connect() as c:
        res_row = c.execute(
            "SELECT * FROM food_safety_lot_reservations WHERE id = ? AND org_id = ?",
            (reservation_id, org_id),
        ).fetchone()
        if not res_row:
            raise HTTPException(status_code=404, detail="Reservation not found.")
        if res_row["status"] != "reserved":
            raise HTTPException(status_code=409, detail=f"Reservation is already '{res_row['status']}'.")

        lot_id = int(res_row["lot_id"])
        qty = int(res_row["quantity"])
        c.execute(
            """
            UPDATE food_safety_lot_reservations
            SET status = 'released', updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (now, reservation_id, org_id),
        )
        c.execute(
            """
            UPDATE food_safety_lots
            SET quantity_reserved = CASE WHEN quantity_reserved >= ? THEN quantity_reserved - ? ELSE 0 END,
                updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (qty, qty, now, lot_id, org_id),
        )
        _record_event(
            c,
            org_id=org_id,
            lot_id=lot_id,
            event_type="reservation_released",
            previous_status="",
            new_status="",
            quantity_delta=0,
            reason=f"Released reservation #{reservation_id} ({qty} units)",
            actor=actor,
        )
        updated_res = c.execute(
            "SELECT * FROM food_safety_lot_reservations WHERE id = ?", (reservation_id,)
        ).fetchone()
    return dict(updated_res)


@router.post("/lots/{lot_id}/distribute")
def distribute_lot_stock(lot_id: int, payload: LotDistributeRequest, request: Request) -> Dict[str, Any]:
    ensure_food_safety_tables()
    ref_date = _parse_iso_date(payload.as_of_date) or date.today()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM food_safety_lots WHERE id = ? AND org_id = ?",
            (lot_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Lot not found.")

        lot = _serialize_lot(row, as_of=ref_date)
        _assert_lot_allocatable(lot, ref_date)

        if payload.reservation_id is not None:
            res_row = c.execute(
                "SELECT * FROM food_safety_lot_reservations WHERE id = ? AND lot_id = ? AND org_id = ?",
                (payload.reservation_id, lot_id, org_id),
            ).fetchone()
            if not res_row or res_row["status"] != "reserved":
                raise HTTPException(status_code=409, detail="Active reservation not found for this lot.")
            if payload.quantity > int(res_row["quantity"]):
                raise HTTPException(status_code=409, detail="Distribution quantity exceeds reservation.")
            c.execute(
                "UPDATE food_safety_lot_reservations SET status = 'distributed', updated_at = ? WHERE id = ?",
                (now, payload.reservation_id),
            )
            c.execute(
                """
                UPDATE food_safety_lots
                SET quantity_on_hand = quantity_on_hand - ?,
                    quantity_reserved = quantity_reserved - ?,
                    updated_at = ?
                WHERE id = ? AND org_id = ?
                """,
                (payload.quantity, int(res_row["quantity"]), now, lot_id, org_id),
            )
            res_id = payload.reservation_id
        else:
            if payload.quantity > lot["quantity_available"]:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "error": "INSUFFICIENT_LOT_QUANTITY",
                        "available": lot["quantity_available"],
                        "requested": payload.quantity,
                    },
                )
            cur = c.execute(
                """
                INSERT INTO food_safety_lot_reservations(
                    org_id, lot_id, request_id, quantity, status, created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'distributed', ?, ?, ?)
                """,
                (org_id, lot_id, payload.request_id, payload.quantity, actor, now, now),
            )
            res_id = cur.lastrowid
            c.execute(
                """
                UPDATE food_safety_lots
                SET quantity_on_hand = quantity_on_hand - ?, updated_at = ?
                WHERE id = ? AND org_id = ?
                """,
                (payload.quantity, now, lot_id, org_id),
            )

        _record_event(
            c,
            org_id=org_id,
            lot_id=lot_id,
            event_type="distributed",
            previous_status=lot["status"],
            new_status=lot["status"],
            quantity_delta=-payload.quantity,
            reason=f"Distributed {payload.quantity} units (record #{res_id})",
            actor=actor,
        )
        updated_lot = c.execute("SELECT * FROM food_safety_lots WHERE id = ?", (lot_id,)).fetchone()
    return {"distribution_id": res_id, "lot": _serialize_lot(updated_lot, as_of=ref_date)}


# ---------------------------------------------------------------------------
# Deterministic FEFO & Near-Expiry Alerts
# ---------------------------------------------------------------------------


@router.get("/fefo/{item_id}")
def get_fefo_picking_order(
    item_id: int,
    request: Request,
    as_of_date: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """Return deterministic First-Expiring-First-Out (FEFO) picking order for an item."""
    ensure_food_safety_tables()
    ref_date = _parse_iso_date(as_of_date) or date.today()
    org_id = _org_id(request)
    m = _m()

    with m.connect() as c:
        rows = c.execute(
            "SELECT * FROM food_safety_lots WHERE org_id = ? AND item_id = ?",
            (org_id, item_id),
        ).fetchall()

    all_lots = [_serialize_lot(r, as_of=ref_date) for r in rows]
    allocatable = [lot for lot in all_lots if lot["allocatable"]]
    excluded = [lot for lot in all_lots if not lot["allocatable"]]

    # Deterministic FEFO: dated lots first (earliest expiry_date, then received_at, then id),
    # followed by undated lots explicitly marked with expiry_unknown=True.
    allocatable.sort(
        key=lambda lot: (
            1 if lot["expiry_unknown"] or not lot["expiry_date"] else 0,
            lot["expiry_date"] or "9999-12-31",
            lot["received_at"],
            lot["id"],
        )
    )

    return {
        "item_id": item_id,
        "as_of_date": ref_date.isoformat(),
        "advisory_note": (
            "FEFO suggests picking order by earliest expiry date, but FEFO alone does not "
            "establish food safety. Visually inspect items per local pantry practices."
        ),
        "recommended_lots": allocatable,
        "excluded_lots": [
            {
                "id": lot["id"],
                "lot_number": lot["lot_number"],
                "effective_status": lot["effective_status"],
                "quantity_available": lot["quantity_available"],
            }
            for lot in excluded
        ],
    }


@router.get("/alerts")
def get_food_safety_alerts(
    request: Request,
    near_expiry_days: int = Query(default=7, ge=0, le=365),
    as_of_date: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """Return expired, near-expiry, quarantined/recalled, and unknown-metadata alerts."""
    ensure_food_safety_tables()
    ref_date = _parse_iso_date(as_of_date) or date.today()
    horizon = ref_date + timedelta(days=near_expiry_days)
    org_id = _org_id(request)
    m = _m()

    with m.connect() as c:
        rows = c.execute(
            "SELECT * FROM food_safety_lots WHERE org_id = ? ORDER BY id ASC",
            (org_id,),
        ).fetchall()

    expired: List[Dict[str, Any]] = []
    near_expiry: List[Dict[str, Any]] = []
    held_or_recalled: List[Dict[str, Any]] = []
    unknown_metadata: List[Dict[str, Any]] = []

    for r in rows:
        lot = _serialize_lot(r, as_of=ref_date)
        if lot["status"] in ("disposed", "returned"):
            continue
        eff = lot["effective_status"]
        if eff == "expired":
            expired.append(lot)
        elif eff in ("quarantined", "recalled"):
            held_or_recalled.append(lot)
        elif lot["expiry_date"] and not lot["expiry_unknown"]:
            exp = _parse_iso_date(lot["expiry_date"])
            if exp is not None and ref_date <= exp <= horizon and lot["quantity_on_hand"] > 0:
                near_expiry.append(lot)

        if (lot["lot_unknown"] or lot["expiry_unknown"]) and lot["quantity_on_hand"] > 0:
            unknown_metadata.append(lot)

    return {
        "as_of_date": ref_date.isoformat(),
        "near_expiry_days": near_expiry_days,
        "expired_lots": expired,
        "near_expiry_lots": near_expiry,
        "held_or_recalled_lots": held_or_recalled,
        "unknown_metadata_exceptions": unknown_metadata,
    }


# ---------------------------------------------------------------------------
# Recall Workflow & Simulation
# ---------------------------------------------------------------------------


def _evaluate_recall_impact(
    c: Any,
    *,
    org_id: int,
    affected_lot_numbers: List[str],
    affected_item_ids: List[int],
) -> Dict[str, Any]:
    lot_nums_norm = {s.strip().lower() for s in affected_lot_numbers if s and s.strip()}
    item_ids_set = {int(i) for i in affected_item_ids}

    rows = c.execute(
        "SELECT * FROM food_safety_lots WHERE org_id = ? ORDER BY id ASC",
        (org_id,),
    ).fetchall()

    matched_lots: List[Dict[str, Any]] = []
    unknown_lot_exceptions: List[Dict[str, Any]] = []

    for r in rows:
        lot = _serialize_lot(r)
        lot_num_lower = (lot["lot_number"] or "").strip().lower()
        lot_matches = bool(lot_num_lower and lot_num_lower in lot_nums_norm)
        item_matches = int(lot["item_id"]) in item_ids_set

        if lot_matches or (item_matches and not lot_nums_norm):
            matched_lots.append(lot)
        elif item_matches and lot["lot_unknown"]:
            # Uncertain lot data for an affected item: surface explicitly, never fabricate.
            unknown_lot_exceptions.append(
                {
                    "lot_id": lot["id"],
                    "item_id": lot["item_id"],
                    "storage_location": lot["storage_location"],
                    "quantity_on_hand": lot["quantity_on_hand"],
                    "unknown_reason": lot["unknown_reason"] or "Lot number not recorded at intake",
                    "action_required": "Manual physical inspection required to confirm recall scope.",
                }
            )

    matched_ids = [lot["id"] for lot in matched_lots]
    affected_reservations: List[Dict[str, Any]] = []
    affected_distributions: List[Dict[str, Any]] = []

    if matched_ids:
        placeholders = ",".join("?" for _ in matched_ids)
        res_rows = c.execute(
            f"""
            SELECT * FROM food_safety_lot_reservations
            WHERE org_id = ? AND lot_id IN ({placeholders})
            ORDER BY id ASC
            """,
            (org_id, *matched_ids),
        ).fetchall()
        for rr in res_rows:
            rd = dict(rr)
            if rd["status"] == "reserved":
                affected_reservations.append(rd)
            elif rd["status"] == "distributed":
                affected_distributions.append(rd)

    return {
        "affected_lots": matched_lots,
        "affected_reservations": affected_reservations,
        "affected_distributions": affected_distributions,
        "unknown_lot_exceptions": unknown_lot_exceptions,
    }


@router.post("/recalls/simulate")
def simulate_recall(payload: RecallSimulateRequest, request: Request) -> Dict[str, Any]:
    """Dry-run recall simulation identifying affected lots, reservations, and distributions."""
    ensure_food_safety_tables()
    if not payload.affected_lot_numbers and not payload.affected_item_ids:
        raise HTTPException(
            status_code=422,
            detail="Provide at least one affected_lot_numbers or affected_item_ids.",
        )
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        impact = _evaluate_recall_impact(
            c,
            org_id=org_id,
            affected_lot_numbers=payload.affected_lot_numbers,
            affected_item_ids=payload.affected_item_ids,
        )
    return {"simulation": True, **impact}


@router.post("/recalls")
def create_recall(payload: RecallCreateRequest, request: Request) -> Dict[str, Any]:
    """Record a recall event, optionally quarantine affected lots, and return full traceability."""
    ensure_food_safety_tables()
    if not payload.affected_lot_numbers and not payload.affected_item_ids:
        raise HTTPException(
            status_code=422,
            detail="Provide at least one affected_lot_numbers or affected_item_ids.",
        )
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO food_safety_recalls(
                org_id, recall_ref, title, reason, affected_lot_numbers_json,
                affected_item_ids_json, status, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
            """,
            (
                org_id,
                payload.recall_ref.strip(),
                payload.title.strip(),
                payload.reason.strip(),
                json.dumps(payload.affected_lot_numbers),
                json.dumps(payload.affected_item_ids),
                actor,
                now,
                now,
            ),
        )
        recall_id = cur.lastrowid

        impact = _evaluate_recall_impact(
            c,
            org_id=org_id,
            affected_lot_numbers=payload.affected_lot_numbers,
            affected_item_ids=payload.affected_item_ids,
        )

        if payload.auto_quarantine:
            for lot in impact["affected_lots"]:
                if lot["status"] not in ("disposed", "returned", "recalled"):
                    c.execute(
                        """
                        UPDATE food_safety_lots
                        SET status = 'recalled', hold_reason = ?, updated_at = ?
                        WHERE id = ? AND org_id = ?
                        """,
                        (f"Recall {payload.recall_ref}: {payload.reason}", now, lot["id"], org_id),
                    )
                    _record_event(
                        c,
                        org_id=org_id,
                        lot_id=lot["id"],
                        event_type="recalled",
                        previous_status=lot["status"],
                        new_status="recalled",
                        quantity_delta=0,
                        reason=f"Recall {payload.recall_ref}: {payload.reason}",
                        actor=actor,
                    )
            # Re-evaluate to return updated lot statuses
            impact = _evaluate_recall_impact(
                c,
                org_id=org_id,
                affected_lot_numbers=payload.affected_lot_numbers,
                affected_item_ids=payload.affected_item_ids,
            )

        recall_row = c.execute(
            "SELECT * FROM food_safety_recalls WHERE id = ?", (recall_id,)
        ).fetchone()

    recall_dict = dict(recall_row)
    recall_dict["affected_lot_numbers"] = json.loads(recall_dict.pop("affected_lot_numbers_json"))
    recall_dict["affected_item_ids"] = json.loads(recall_dict.pop("affected_item_ids_json"))
    return {"recall": recall_dict, **impact}


@router.get("/recalls")
def list_recalls(request: Request) -> Dict[str, Any]:
    ensure_food_safety_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = c.execute(
            "SELECT * FROM food_safety_recalls WHERE org_id = ? ORDER BY id DESC",
            (org_id,),
        ).fetchall()
    recalls = []
    for r in rows:
        d = dict(r)
        d["affected_lot_numbers"] = json.loads(d.pop("affected_lot_numbers_json"))
        d["affected_item_ids"] = json.loads(d.pop("affected_item_ids_json"))
        recalls.append(d)
    return {"count": len(recalls), "recalls": recalls}


# ---------------------------------------------------------------------------
# Optional Temperature & Inspection Logs
# ---------------------------------------------------------------------------


@router.post("/inspections")
def create_inspection_log(payload: InspectionCreateRequest, request: Request) -> Dict[str, Any]:
    """Record an optional storage temperature or condition inspection log."""
    ensure_food_safety_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO food_safety_inspections(
                org_id, storage_location, lot_id, temperature_f,
                condition, passed, notes, inspector, inspected_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                payload.storage_location.strip(),
                payload.lot_id,
                payload.temperature_f,
                payload.condition.strip(),
                1 if payload.passed else 0,
                payload.notes.strip(),
                actor,
                now,
            ),
        )
        row = c.execute(
            "SELECT * FROM food_safety_inspections WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    d = dict(row)
    d["passed"] = bool(d["passed"])
    return d


@router.get("/inspections")
def list_inspection_logs(
    request: Request,
    storage_location: Optional[str] = Query(default=None),
    lot_id: Optional[int] = Query(default=None),
) -> Dict[str, Any]:
    ensure_food_safety_tables()
    org_id = _org_id(request)
    m = _m()
    sql = "SELECT * FROM food_safety_inspections WHERE org_id = ?"
    params: List[Any] = [org_id]
    if storage_location:
        sql += " AND storage_location = ?"
        params.append(storage_location)
    if lot_id is not None:
        sql += " AND lot_id = ?"
        params.append(lot_id)
    sql += " ORDER BY id DESC"
    with m.connect() as c:
        rows = c.execute(sql, tuple(params)).fetchall()
    logs = []
    for r in rows:
        d = dict(r)
        d["passed"] = bool(d["passed"])
        logs.append(d)
    return {"count": len(logs), "inspections": logs}


# ---------------------------------------------------------------------------
# PR 1.19 (PR B4) — Expiry Sweep, Recall Resolution & Staff UI
# ---------------------------------------------------------------------------


class SweepExpiredRequest(BaseModel):
    as_of_date: Optional[str] = None
    reason: str = Field(default="Automated expiry sweep: lot past expiry/best-by date")


class RecallResolveRequest(BaseModel):
    resolution_notes: str = Field(default="Recall actions completed and verified by staff.")


@router.post("/lots/sweep-expired")
def sweep_expired_lots(payload: SweepExpiredRequest, request: Request) -> Dict[str, Any]:
    """Transition available lots whose expiry_date is before as_of_date to 'expired'.

    Lots with unknown or missing expiry dates are never fabricated or auto-expired;
    they are reported separately for staff inspection.
    """
    ensure_food_safety_tables()
    ref_date = _parse_iso_date(payload.as_of_date) or date.today()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    transitioned: List[Dict[str, Any]] = []
    skipped_unknown_expiry: List[int] = []

    with m.connect() as c:
        rows = c.execute(
            "SELECT * FROM food_safety_lots WHERE org_id = ? AND status = 'available' ORDER BY id ASC",
            (org_id,),
        ).fetchall()
        for r in rows:
            lot = _serialize_lot(r, as_of=ref_date)
            if lot["expiry_unknown"] or not lot["expiry_date"]:
                skipped_unknown_expiry.append(lot["id"])
                continue
            exp_dt = _parse_iso_date(lot["expiry_date"])
            if exp_dt is not None and exp_dt < ref_date:
                c.execute(
                    """
                    UPDATE food_safety_lots
                    SET status = 'expired', hold_reason = ?, updated_at = ?
                    WHERE id = ? AND org_id = ?
                    """,
                    (payload.reason.strip(), now, lot["id"], org_id),
                )
                _record_event(
                    c,
                    org_id=org_id,
                    lot_id=lot["id"],
                    event_type="expired_sweep",
                    previous_status="available",
                    new_status="expired",
                    quantity_delta=0,
                    reason=payload.reason.strip(),
                    actor=actor,
                )
                updated = c.execute("SELECT * FROM food_safety_lots WHERE id = ?", (lot["id"],)).fetchone()
                transitioned.append(_serialize_lot(updated, as_of=ref_date))

    return {
        "as_of_date": ref_date.isoformat(),
        "transitioned_count": len(transitioned),
        "transitioned_lots": transitioned,
        "skipped_unknown_expiry_lot_ids": skipped_unknown_expiry,
    }


@router.post("/recalls/{recall_id}/resolve")
def resolve_recall(recall_id: int, payload: RecallResolveRequest, request: Request) -> Dict[str, Any]:
    """Mark an active recall as resolved after staff verification."""
    ensure_food_safety_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM food_safety_recalls WHERE id = ? AND org_id = ?",
            (recall_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Recall not found.")
        if row["status"] != "active":
            raise HTTPException(
                status_code=409,
                detail=f"Recall #{recall_id} is already '{row['status']}'.",
            )
        updated_reason = f"{row['reason']} | Resolved by {actor}: {payload.resolution_notes.strip()}"
        c.execute(
            """
            UPDATE food_safety_recalls
            SET status = 'resolved', reason = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (updated_reason, now, recall_id, org_id),
        )
        updated = c.execute(
            "SELECT * FROM food_safety_recalls WHERE id = ?", (recall_id,)
        ).fetchone()

    d = dict(updated)
    d["affected_lot_numbers"] = json.loads(d.pop("affected_lot_numbers_json"))
    d["affected_item_ids"] = json.loads(d.pop("affected_item_ids_json"))
    return d


@ui_router.get("/food-safety", response_class=HTMLResponse)
def food_safety_ui(request: Request) -> HTMLResponse:
    """Accessible staff UI for Expiry, Food Safety, FEFO, and Recall Controls."""
    ensure_food_safety_tables()
    html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harborlight — Expiry, Food Safety &amp; Recall Controls</title>
  <style>
    body { font-family: Inter, -apple-system, Segoe UI, sans-serif; background: #F8FAFC; color: #0F2942; margin: 0; }
    header { background: #0F2942; color: #FFFFFF; padding: 16px 24px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }
    header a { color: #FFFFFF; text-decoration: underline; margin-left: 12px; }
    header a:focus, button:focus { outline: 3px solid #D97706; outline-offset: 2px; }
    main { max-width: 1120px; margin: 24px auto; padding: 0 16px; }
    .banner { background: #FEF3C7; border-left: 4px solid #D97706; padding: 12px 16px; border-radius: 6px; margin-bottom: 16px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; margin-bottom: 20px; }
    .card { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 16px; margin-bottom: 20px; }
    .kpi { font-size: 1.75rem; font-weight: 700; font-variant-numeric: tabular-nums; margin-top: 4px; }
    table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
    th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid #E2E8F0; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.85rem; font-weight: 600; }
    .badge-ok { background: #DCFCE7; color: #15803D; }
    .badge-warn { background: #FEF3C7; color: #92400E; }
    .badge-danger { background: #FEE2E2; color: #991B1B; }
    .sr-only { position: absolute; left: -9999px; }
  </style>
</head>
<body>
  <a href="#main-content" class="sr-only">Skip to main content</a>
  <header role="banner">
    <strong>Harborlight &middot; Expiry, Food Safety &amp; Recall Controls</strong>
    <nav aria-label="Food Safety Navigation">
      <a href="/api/food-safety/alerts">Alerts JSON</a>
      <a href="/api/food-safety/recalls">Recalls JSON</a>
      <a href="/food-inventory">Food Inventory</a>
      <a href="/">Workspace</a>
    </nav>
  </header>
  <main id="main-content" role="main">
    <div class="banner" role="note">
      <strong>Food Safety &amp; FEFO Control:</strong> Quarantined, recalled, and expired lots are blocked from reservation and distribution across all API paths. Unknown lot numbers or expiry dates are flagged explicitly for physical staff inspection and are never fabricated.
    </div>
    <div id="status" aria-live="polite" style="margin-bottom: 12px; font-weight: 600;">Loading food safety telemetry...</div>
    <section class="grid" aria-label="Food Safety Summary">
      <div class="card"><div>Expired Lots</div><div id="kpi-expired" class="kpi">0</div></div>
      <div class="card"><div>Near-Expiry Alerts</div><div id="kpi-near" class="kpi">0</div></div>
      <div class="card"><div>Active Recalls</div><div id="kpi-recalls" class="kpi">0</div></div>
      <div class="card"><div>Unknown Metadata</div><div id="kpi-unknown" class="kpi">0</div></div>
    </section>
    <section class="card" aria-label="Tracked Lots">
      <h2 style="margin-top:0;">Lot Traceability &amp; Status</h2>
      <table>
        <thead>
          <tr><th>Lot #</th><th>Item ID</th><th>Expiry</th><th>On Hand</th><th>Reserved</th><th>Status</th><th>Storage</th></tr>
        </thead>
        <tbody id="lot-rows"></tbody>
      </table>
    </section>
  </main>
  <script>
    Promise.all([
      fetch('/api/food-safety/alerts').then(r => r.json()),
      fetch('/api/food-safety/lots').then(r => r.json()),
      fetch('/api/food-safety/recalls').then(r => r.json())
    ]).then(([alerts, lotsData, recallsData]) => {
      document.getElementById('kpi-expired').textContent = (alerts.expired || []).length;
      document.getElementById('kpi-near').textContent = (alerts.near_expiry || []).length;
      document.getElementById('kpi-recalls').textContent = (recallsData.recalls || []).filter(r => r.status === 'active').length;
      const lots = lotsData.lots || [];
      document.getElementById('kpi-unknown').textContent = lots.filter(l => l.lot_unknown || l.expiry_unknown).length;
      document.getElementById('status').textContent = lots.length + ' lots loaded.';
      document.getElementById('lot-rows').innerHTML = lots.map(l => {
        const cls = l.status === 'available' ? 'badge-ok' : (l.status === 'quarantined' ? 'badge-warn' : 'badge-danger');
        return `<tr>
          <td>${l.lot_unknown ? 'Unknown' : (l.lot_number || '—')}</td>
          <td>${l.item_id}</td>
          <td>${l.expiry_unknown ? 'Unknown' : (l.expiry_date || '—')}</td>
          <td>${l.quantity_on_hand}</td>
          <td>${l.quantity_reserved}</td>
          <td><span class="badge ${cls}">${l.status}</span></td>
          <td>${l.storage_location}</td>
        </tr>`;
      }).join('');
    }).catch(() => {
      document.getElementById('status').textContent = 'Sign in as staff to view food safety lots.';
    });
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)
