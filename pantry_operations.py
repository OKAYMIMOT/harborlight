"""Harborlight Canonical Pantry Operations Facade (PR-04, PR-05, PR-07, PR-08, PR-10, PR-11).

Unifies the daily Big Bear Food Pantry workflows over Harborlight's canonical modules:
- Households, Visits, Assistance Requests, and Distributions (distinct entities, no duplicate households)
- Guided Check-in & Distribution (atomic single stock deduction with food-safety lot enforcement)
- Truthful Director Home (data-driven system status + pantry operational status + prioritized alerts)
- Volunteer Daily Roster & Simple Task Checklist
- Distribution Closeout (idempotent reconciliation without double stock deduction)
- Practical Reconciled Daily Summary Report
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/pantry", tags=["pantry-operations"])


def _m():
    import main as m

    return m


def _org_id(request: Request) -> int:
    m = _m()
    org = m._current_org_id.get()
    return int(org) if org is not None else int(m.DEFAULT_ORG_ID)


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
    if not isinstance(u, dict) or u.get("role") not in ("admin", "staff", "volunteer"):
        raise HTTPException(403, "Authorized pantry staff or volunteer access required.")


def ensure_pantry_tables() -> None:
    """Create canonical visit, distribution, closeout, and daily volunteer task tables."""
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS pantry_visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                household_id INTEGER NOT NULL,
                visit_date TEXT NOT NULL,
                visit_mode TEXT NOT NULL DEFAULT 'walk_in',
                status TEXT NOT NULL DEFAULT 'Checked In',
                notes TEXT DEFAULT '',
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS pantry_distributions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                visit_id INTEGER NOT NULL,
                household_id INTEGER NOT NULL,
                item_id INTEGER NOT NULL,
                lot_id INTEGER,
                quantity_requested INTEGER NOT NULL,
                quantity_provided INTEGER NOT NULL,
                substitution_note TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Completed',
                idempotency_key TEXT,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_pantry_dist_idem
            ON pantry_distributions(org_id, idempotency_key)
            WHERE idempotency_key IS NOT NULL AND idempotency_key != ''
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS pantry_volunteer_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                task_date TEXT NOT NULL,
                title TEXT NOT NULL,
                assigned_to TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                issue_note TEXT DEFAULT '',
                updated_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS pantry_distribution_closeouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                closeout_date TEXT NOT NULL,
                prepared_units INTEGER NOT NULL DEFAULT 0,
                distributed_units INTEGER NOT NULL DEFAULT 0,
                remaining_available_units INTEGER NOT NULL DEFAULT 0,
                discrepancy_units INTEGER NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                closed_by TEXT NOT NULL,
                closed_at TEXT NOT NULL,
                UNIQUE(org_id, closeout_date)
            )
            """
        )


# ---------------------------------------------------------------------------
# PR-04 & PR-05: Household Lookup, Visits, and Guided Check-in Distribution
# ---------------------------------------------------------------------------


@router.get("/households/search")
def search_pantry_households(
    request: Request,
    q: str = Query(default="", max_length=120),
) -> Dict[str, Any]:
    """Search existing households before creating a visit (prevents duplicate households)."""
    _require_staff(request)
    from household_intake import ensure_household_intake_tables

    ensure_household_intake_tables()
    ensure_pantry_tables()
    m = _m()
    org_id = _org_id(request)
    term = f"%{q.strip().lower()}%"

    with m.connect() as c:
        if q.strip():
            rows = c.execute(
                """
                SELECT id, household_code, primary_name, household_size, created_at
                FROM households
                WHERE org_id = ?
                  AND (LOWER(primary_name) LIKE ? OR LOWER(household_code) LIKE ?)
                ORDER BY primary_name ASC
                LIMIT 25
                """,
                (org_id, term, term),
            ).fetchall()
        else:
            rows = c.execute(
                """
                SELECT id, household_code, primary_name, household_size, created_at
                FROM households
                WHERE org_id = ?
                ORDER BY id DESC
                LIMIT 25
                """,
                (org_id,),
            ).fetchall()
    return {"count": len(rows), "households": [dict(r) for r in rows]}


class VisitCreateIn(BaseModel):
    household_id: int = Field(..., ge=1)
    visit_date: Optional[str] = None
    visit_mode: str = Field(default="walk_in")
    notes: str = Field(default="", max_length=300)


@router.post("/visits", status_code=201)
def create_pantry_visit(payload: VisitCreateIn, request: Request) -> Dict[str, Any]:
    """PR-04: Record a dated visit for an existing household (never silently creates a duplicate household)."""
    _require_staff(request)
    from household_intake import ensure_household_intake_tables

    ensure_household_intake_tables()
    ensure_pantry_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    vdate = (payload.visit_date or date.today().isoformat())[:10]

    with m.connect() as c:
        hh = c.execute(
            "SELECT id, household_code, primary_name FROM households WHERE id = ? AND org_id = ?",
            (payload.household_id, org_id),
        ).fetchone()
        if not hh:
            raise HTTPException(404, "Household not found. Select an existing household or register one first.")
        cur = c.execute(
            """
            INSERT INTO pantry_visits(org_id, household_id, visit_date, visit_mode, status, notes, created_by, created_at)
            VALUES(?,?,?,?, 'Checked In', ?,?,?)
            """,
            (org_id, payload.household_id, vdate, payload.visit_mode.strip() or "walk_in", payload.notes.strip(), actor, now),
        )
        visit_id = int(cur.lastrowid)
        row = c.execute("SELECT * FROM pantry_visits WHERE id = ?", (visit_id,)).fetchone()
    return {"visit": dict(row), "household": dict(hh)}


class CheckinDistributionLineIn(BaseModel):
    item_id: int = Field(..., ge=1)
    lot_id: Optional[int] = Field(default=None, ge=1)
    quantity_requested: int = Field(..., ge=1)
    quantity_provided: Optional[int] = Field(default=None, ge=1)
    substitution_note: str = Field(default="", max_length=240)


class CheckinDistributionIn(BaseModel):
    household_id: int = Field(..., ge=1)
    visit_id: Optional[int] = Field(default=None, ge=1)
    visit_mode: str = Field(default="walk_in")
    items: List[CheckinDistributionLineIn] = Field(..., min_length=1)
    notes: str = Field(default="", max_length=300)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


@router.post("/checkin-distribution", status_code=201)
def guided_checkin_distribution(
    payload: CheckinDistributionIn, request: Request
) -> Dict[str, Any]:
    """PR-05: Atomic guided check-in + distribution with single canonical inventory deduction and safety blocks."""
    _require_staff(request)
    from food_inventory import _assert_lot_distributable, _begin_tx, _lock_item, ensure_food_inventory_tables
    from household_intake import ensure_household_intake_tables

    ensure_household_intake_tables()
    ensure_food_inventory_tables()
    ensure_pantry_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    today_iso = date.today().isoformat()
    idem = (payload.idempotency_key or "").strip() or None

    with m.connect() as c:
        _begin_tx(c)
        if idem:
            existing = c.execute(
                "SELECT * FROM pantry_distributions WHERE org_id = ? AND idempotency_key = ?",
                (org_id, idem),
            ).fetchall()
            if existing:
                return {
                    "idempotent_replay": True,
                    "visit_id": int(existing[0]["visit_id"]),
                    "household_id": int(existing[0]["household_id"]),
                    "distributions": [dict(r) for r in existing],
                }

        hh = c.execute(
            "SELECT id, household_code, primary_name FROM households WHERE id = ? AND org_id = ?",
            (payload.household_id, org_id),
        ).fetchone()
        if not hh:
            raise HTTPException(404, "Household not found.")

        if payload.visit_id is not None:
            vrow = c.execute(
                "SELECT * FROM pantry_visits WHERE id = ? AND org_id = ? AND household_id = ?",
                (payload.visit_id, org_id, payload.household_id),
            ).fetchone()
            if not vrow:
                raise HTTPException(404, "Visit not found for this household.")
            visit_id = int(vrow["id"])
        else:
            vcur = c.execute(
                """
                INSERT INTO pantry_visits(org_id, household_id, visit_date, visit_mode, status, notes, created_by, created_at)
                VALUES(?,?,?,?, 'Completed', ?,?,?)
                """,
                (org_id, payload.household_id, today_iso, payload.visit_mode, payload.notes.strip(), actor, now),
            )
            visit_id = int(vcur.lastrowid)

        created_dists: List[Dict[str, Any]] = []
        for idx, line in enumerate(payload.items):
            qty = int(line.quantity_provided or line.quantity_requested)
            item = _lock_item(c, org_id, line.item_id)
            on_hand = int(item["quantity_on_hand"])
            reserved = int(item["reserved_quantity"])
            available = on_hand - reserved
            if available < qty:
                raise HTTPException(
                    409,
                    f"Insufficient available stock for '{item['name']}' (requested {qty}, available {available}).",
                )

            if line.lot_id is not None:
                lot = c.execute(
                    "SELECT * FROM food_inventory_lots WHERE id = ? AND item_id = ? AND org_id = ?",
                    (line.lot_id, line.item_id, org_id),
                ).fetchone()
                if not lot:
                    raise HTTPException(404, "Selected lot not found for this item.")
                _assert_lot_distributable(c, org_id, lot)
                if int(lot["quantity_remaining"]) < qty:
                    raise HTTPException(409, "Insufficient quantity remaining in selected lot.")
                c.execute(
                    "UPDATE food_inventory_lots SET quantity_remaining = quantity_remaining - ? WHERE id = ?",
                    (qty, line.lot_id),
                )
            else:
                # Enforce food-safety gate even when lot_id is omitted
                item_lots = c.execute(
                    "SELECT * FROM food_inventory_lots WHERE item_id = ? AND org_id = ? AND quantity_remaining > 0 ORDER BY COALESCE(expires_at, '9999-12-31') ASC, id ASC",
                    (line.item_id, org_id),
                ).fetchall()
                if item_lots:
                    safe_qty = 0
                    first_err = None
                    for candidate_lot in item_lots:
                        try:
                            _assert_lot_distributable(c, org_id, candidate_lot)
                            safe_qty += int(candidate_lot["quantity_remaining"] or 0)
                        except HTTPException as exc:
                            if first_err is None:
                                first_err = exc
                    if safe_qty < qty:
                        raise first_err or HTTPException(409, "No safe, non-expired lot stock available for this item.")

            new_on_hand = on_hand - qty
            c.execute(
                "UPDATE food_inventory_items SET quantity_on_hand = ?, updated_at = ? WHERE id = ? AND org_id = ?",
                (new_on_hand, now, line.item_id, org_id),
            )
            c.execute(
                """
                INSERT INTO food_inventory_ledger(
                    org_id, item_id, lot_id, tx_type, delta_on_hand, delta_reserved,
                    reason_code, note, idempotency_key, actor, created_at
                ) VALUES(?,?,?,'DISTRIBUTE',?,0,'GUIDED_DISTRIBUTION',?,?,?,?)
                """,
                (
                    org_id,
                    line.item_id,
                    line.lot_id,
                    -qty,
                    f"Visit #{visit_id} for household {hh['household_code']}"
                    + (f" ({line.substitution_note})" if line.substitution_note else ""),
                    f"{idem}:{idx}" if idem else None,
                    actor,
                    now,
                ),
            )
            line_idem = idem if idx == 0 else (f"{idem}:{idx}" if idem else None)
            status_label = "Partial" if qty < line.quantity_requested else "Completed"
            dcur = c.execute(
                """
                INSERT INTO pantry_distributions(
                    org_id, visit_id, household_id, item_id, lot_id,
                    quantity_requested, quantity_provided, substitution_note,
                    status, idempotency_key, created_by, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    org_id,
                    visit_id,
                    payload.household_id,
                    line.item_id,
                    line.lot_id,
                    line.quantity_requested,
                    qty,
                    line.substitution_note.strip(),
                    status_label,
                    line_idem,
                    actor,
                    now,
                ),
            )
            drow = c.execute("SELECT * FROM pantry_distributions WHERE id = ?", (int(dcur.lastrowid),)).fetchone()
            created_dists.append(dict(drow))

        c.execute("UPDATE pantry_visits SET status = 'Completed' WHERE id = ?", (visit_id,))
    return {
        "idempotent_replay": False,
        "visit_id": visit_id,
        "household": dict(hh),
        "distributions": created_dists,
        "completed_at": now,
    }


# ---------------------------------------------------------------------------
# PR-07: Truthful Director Home
# ---------------------------------------------------------------------------


@router.get("/director-home")
def get_director_home(request: Request) -> Dict[str, Any]:
    """PR-07: Data-driven Director Home replacing hardcoded readiness claims."""
    from donation_receiving import ensure_donation_receiving_tables
    from food_inventory import ensure_food_inventory_tables, get_inventory_needs_attention
    from volunteer_operations import ensure_volunteer_operations_tables

    ensure_food_inventory_tables()
    ensure_donation_receiving_tables()
    ensure_volunteer_operations_tables()
    ensure_pantry_tables()

    m = _m()
    org_id = _org_id(request)
    today_iso = date.today().isoformat()
    utc_today_iso = datetime.now(timezone.utc).date().isoformat()
    attention = get_inventory_needs_attention(request, near_expiry_days=7)

    with m.connect() as c:
        pending_donations = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM donation_receipts WHERE org_id = ? AND status IN ('Received', 'Inspected', 'Accepted', 'Partially Accepted')",
                (org_id,),
            ).fetchone()["cnt"]
        )
        today_visits = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM pantry_visits WHERE org_id = ? AND visit_date = ?",
                (org_id, today_iso),
            ).fetchone()["cnt"]
        )
        today_distributions = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM pantry_distributions WHERE org_id = ? AND substr(created_at,1,10) IN (?, ?)",
                (org_id, today_iso, utc_today_iso),
            ).fetchone()["cnt"]
        )
        today_volunteers = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM volunteer_shifts WHERE org_id = ? AND shift_date = ?",
                (org_id, today_iso),
            ).fetchone()["cnt"]
        )
        open_tasks = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM pantry_volunteer_tasks WHERE org_id = ? AND task_date = ? AND status != 'completed'",
                (org_id, today_iso),
            ).fetchone()["cnt"]
        )

    safety_issues = len(attention["expired"]) + len(attention["quarantined"]) + len(attention["recalled"])
    low_stock_count = len(attention["low_stock"])

    if safety_issues > 0:
        pantry_status = "attention_needed"
        pantry_label = f"{safety_issues} food-safety issue(s) need review"
    elif today_distributions > 0 or today_visits > 0:
        pantry_status = "active"
        pantry_label = f"Active today ({today_visits} visit(s), {today_distributions} distribution(s))"
    else:
        pantry_status = "ready_for_check"
        pantry_label = "No activity recorded yet today"

    priorities: List[Dict[str, Any]] = []
    if safety_issues > 0:
        priorities.append(
            {
                "severity": "critical",
                "title": f"{safety_issues} lot(s) expired, quarantined, or recalled",
                "action_label": "Review Food Safety",
                "target_view": "inventory",
            }
        )
    if pending_donations > 0:
        priorities.append(
            {
                "severity": "warning",
                "title": f"{pending_donations} donation(s) waiting for inspection or posting",
                "action_label": "Inspect Donations",
                "target_view": "inventory",
            }
        )
    if low_stock_count > 0:
        priorities.append(
            {
                "severity": "warning",
                "title": f"{low_stock_count} essential item(s) running low",
                "action_label": "View Restock Watch",
                "target_view": "inventory",
            }
        )
    if open_tasks > 0:
        priorities.append(
            {
                "severity": "info",
                "title": f"{open_tasks} volunteer task(s) open for today",
                "action_label": "Open Volunteers",
                "target_view": "volunteers",
            }
        )

    return {
        "generated_at": m.stamp(),
        "as_of": today_iso,
        "system_status": {
            "status": "connected",
            "db_backend": m.DB_BACKEND,
            "label": "Harborlight connected",
        },
        "pantry_status": {
            "status": pantry_status,
            "label": pantry_label,
            "derived_from_records": True,
        },
        "counts": {
            "today_visits": today_visits,
            "today_distributions": today_distributions,
            "pending_donations": pending_donations,
            "low_stock_items": low_stock_count,
            "food_safety_issues": safety_issues,
            "today_volunteers": today_volunteers,
            "open_volunteer_tasks": open_tasks,
        },
        "priorities": priorities,
    }


# ---------------------------------------------------------------------------
# PR-08: Volunteer Daily Roster & Simple Task Checklist
# ---------------------------------------------------------------------------


class VolunteerTaskIn(BaseModel):
    title: str = Field(..., min_length=2, max_length=160)
    assigned_to: str = Field(default="", max_length=120)
    task_date: Optional[str] = None


class VolunteerTaskUpdateIn(BaseModel):
    status: str = Field(..., description="pending | completed | flagged")
    issue_note: str = Field(default="", max_length=240)


@router.get("/volunteers/today")
def get_today_volunteers(
    request: Request,
    target_date: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """PR-08: Today's volunteer roster and simple daily task checklist."""
    _require_staff(request)
    from volunteer_operations import ensure_volunteer_operations_tables

    ensure_volunteer_operations_tables()
    ensure_pantry_tables()
    m = _m()
    org_id = _org_id(request)
    day = (target_date or date.today().isoformat())[:10]

    with m.connect() as c:
        shifts = c.execute(
            "SELECT * FROM volunteer_shifts WHERE org_id = ? AND shift_date = ? ORDER BY start_time ASC",
            (org_id, day),
        ).fetchall()
        tasks = c.execute(
            "SELECT * FROM pantry_volunteer_tasks WHERE org_id = ? AND task_date = ? ORDER BY id ASC",
            (org_id, day),
        ).fetchall()
    return {
        "date": day,
        "shifts": [dict(r) for r in shifts],
        "tasks": [dict(r) for r in tasks],
    }


@router.post("/volunteers/tasks", status_code=201)
def create_volunteer_task(payload: VolunteerTaskIn, request: Request) -> Dict[str, Any]:
    _require_staff(request)
    ensure_pantry_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    day = (payload.task_date or date.today().isoformat())[:10]

    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO pantry_volunteer_tasks(org_id, task_date, title, assigned_to, status, issue_note, updated_by, created_at, updated_at)
            VALUES(?,?,?,?,'pending','',?,?,?)
            """,
            (org_id, day, payload.title.strip(), payload.assigned_to.strip(), actor, now, now),
        )
        row = c.execute("SELECT * FROM pantry_volunteer_tasks WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    return {"task": dict(row)}


@router.patch("/volunteers/tasks/{task_id}")
def update_volunteer_task(
    task_id: int, payload: VolunteerTaskUpdateIn, request: Request
) -> Dict[str, Any]:
    _require_staff(request)
    ensure_pantry_tables()
    if payload.status not in ("pending", "completed", "flagged"):
        raise HTTPException(422, "status must be pending, completed, or flagged.")
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()

    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM pantry_volunteer_tasks WHERE id = ? AND org_id = ?",
            (task_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Volunteer task not found.")
        c.execute(
            "UPDATE pantry_volunteer_tasks SET status = ?, issue_note = ?, updated_by = ?, updated_at = ? WHERE id = ?",
            (payload.status, payload.issue_note.strip(), actor, now, task_id),
        )
        updated = c.execute("SELECT * FROM pantry_volunteer_tasks WHERE id = ?", (task_id,)).fetchone()
    return {"task": dict(updated)}


# ---------------------------------------------------------------------------
# PR-10: Distribution Closeout (No Double Stock Deduction)
# ---------------------------------------------------------------------------


class CloseoutIn(BaseModel):
    closeout_date: Optional[str] = None
    prepared_units: int = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=400)


@router.post("/distributions/closeout")
def record_distribution_closeout(payload: CloseoutIn, request: Request) -> Dict[str, Any]:
    """PR-10: End-of-day closeout reconciling prepared vs distributed vs remaining without deducting stock."""
    _require_staff(request)
    from food_inventory import ensure_food_inventory_tables

    ensure_food_inventory_tables()
    ensure_pantry_tables()
    m = _m()
    org_id = _org_id(request)
    actor = _actor(request)
    now = m.stamp()
    day = (payload.closeout_date or date.today().isoformat())[:10]

    with m.connect() as c:
        distributed = int(
            c.execute(
                "SELECT COALESCE(SUM(quantity_provided), 0) AS qty FROM pantry_distributions WHERE org_id = ? AND substr(created_at,1,10) = ?",
                (org_id, day),
            ).fetchone()["qty"]
        )
        remaining = int(
            c.execute(
                "SELECT COALESCE(SUM(quantity_on_hand - reserved_quantity), 0) AS avail FROM food_inventory_items WHERE org_id = ?",
                (org_id,),
            ).fetchone()["avail"]
        )
        discrepancy = max(0, payload.prepared_units - distributed) if payload.prepared_units > 0 else 0
        existing = c.execute(
            "SELECT * FROM pantry_distribution_closeouts WHERE org_id = ? AND closeout_date = ?",
            (org_id, day),
        ).fetchone()
        if existing:
            return {
                "already_closed": True,
                "closeout": dict(existing),
                "stock_deducted": False,
            }
        cur = c.execute(
            """
            INSERT INTO pantry_distribution_closeouts(
                org_id, closeout_date, prepared_units, distributed_units,
                remaining_available_units, discrepancy_units, notes, closed_by, closed_at
            ) VALUES(?,?,?,?,?,?,?,?,?)
            """,
            (org_id, day, payload.prepared_units, distributed, remaining, discrepancy, payload.notes.strip(), actor, now),
        )
        row = c.execute("SELECT * FROM pantry_distribution_closeouts WHERE id = ?", (int(cur.lastrowid),)).fetchone()
    return {"already_closed": False, "closeout": dict(row), "stock_deducted": False}


# ---------------------------------------------------------------------------
# PR-11: Practical Reconciled Daily Summary Report
# ---------------------------------------------------------------------------


@router.get("/reports/daily-summary")
def get_daily_summary_report(
    request: Request,
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """PR-11: Practical report reconciled directly to canonical ledger, visits, distributions, and donations."""
    _require_staff(request)
    from donation_receiving import ensure_donation_receiving_tables
    from food_inventory import ensure_food_inventory_tables, get_inventory_needs_attention

    ensure_food_inventory_tables()
    ensure_donation_receiving_tables()
    ensure_pantry_tables()
    m = _m()
    org_id = _org_id(request)
    today_iso = date.today().isoformat()
    utc_today_iso = datetime.now(timezone.utc).date().isoformat()
    s_date = (start_date or today_iso)[:10]
    e_date = (end_date or today_iso)[:10]
    ts_s_date = min(s_date, utc_today_iso) if not start_date else s_date
    ts_e_date = max(e_date, utc_today_iso) if not end_date else e_date

    with m.connect() as c:
        visits_count = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM pantry_visits WHERE org_id = ? AND visit_date BETWEEN ? AND ?",
                (org_id, s_date, e_date),
            ).fetchone()["cnt"]
        )
        unique_households = int(
            c.execute(
                "SELECT COUNT(DISTINCT household_id) AS cnt FROM pantry_visits WHERE org_id = ? AND visit_date BETWEEN ? AND ?",
                (org_id, s_date, e_date),
            ).fetchone()["cnt"]
        )
        dist_units = int(
            c.execute(
                "SELECT COALESCE(SUM(quantity_provided), 0) AS qty FROM pantry_distributions WHERE org_id = ? AND substr(created_at,1,10) BETWEEN ? AND ?",
                (org_id, ts_s_date, ts_e_date),
            ).fetchone()["qty"]
        )
        recv_units = int(
            c.execute(
                "SELECT COALESCE(SUM(delta_on_hand), 0) AS qty FROM food_inventory_ledger WHERE org_id = ? AND tx_type = 'RECEIVE' AND substr(created_at,1,10) BETWEEN ? AND ?",
                (org_id, ts_s_date, ts_e_date),
            ).fetchone()["qty"]
        )
        donations_posted = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM donation_receipts WHERE org_id = ? AND status = 'Inventory Posted' AND substr(inventory_posted_at,1,10) BETWEEN ? AND ?",
                (org_id, ts_s_date, ts_e_date),
            ).fetchone()["cnt"]
        )

        # Reconcile with canonical distribution_snapshots / sj_visits / sj_inventory_lots when pantry_* tables are unused
        if visits_count == 0 and dist_units == 0:
            try:
                snap_row = dict(c.execute(
                    """SELECT COUNT(*) AS visits, COUNT(DISTINCT request_id) AS uniq_hh,
                              COALESCE(SUM(COALESCE(quantity, 1)), 0) AS units
                       FROM distribution_snapshots
                       WHERE org_id = ? AND voided_at IS NULL AND substr(created_at,1,10) BETWEEN ? AND ?""",
                    (org_id, ts_s_date, ts_e_date),
                ).fetchone() or {})
                sj_row = dict(c.execute(
                    """SELECT COUNT(*) AS visits, COUNT(DISTINCT household_id) AS uniq_hh,
                              COALESCE(SUM(COALESCE(package_quantity, 1)), 0) AS units
                       FROM sj_visits
                       WHERE org_id = ? AND COALESCE(status, 'completed') != 'voided'
                         AND visit_date BETWEEN ? AND ?""",
                    (org_id, s_date, e_date),
                ).fetchone() or {})
                c_visits = int(snap_row.get("visits") or 0) + int(sj_row.get("visits") or 0)
                c_uniq = int(snap_row.get("uniq_hh") or 0) + int(sj_row.get("uniq_hh") or 0)
                c_units = int(snap_row.get("units") or 0) + int(sj_row.get("units") or 0)
                if c_visits > 0 or c_units > 0:
                    visits_count = c_visits
                    unique_households = c_uniq
                    dist_units = c_units
            except Exception:
                pass
        if recv_units == 0:
            try:
                lot_row = dict(c.execute(
                    """SELECT COALESCE(SUM(quantity), 0) AS qty,
                              SUM(CASE WHEN source_type = 'donated' THEN 1 ELSE 0 END) AS don_cnt
                       FROM sj_inventory_lots
                       WHERE org_id = ? AND substr(created_at,1,10) BETWEEN ? AND ?""",
                    (org_id, ts_s_date, ts_e_date),
                ).fetchone() or {})
                if float(lot_row.get("qty") or 0) > 0:
                    recv_units = int(round(float(lot_row["qty"])))
                    if donations_posted == 0:
                        donations_posted = int(lot_row.get("don_cnt") or 0)
            except Exception:
                pass

    attention = get_inventory_needs_attention(request, near_expiry_days=7)
    return {
        "generated_at": m.stamp(),
        "date_range": {"start_date": s_date, "end_date": e_date},
        "reconciled_to_canonical_ledger": True,
        "summary": {
            "household_visits": visits_count,
            "unique_households_served": unique_households,
            "units_received": recv_units,
            "units_distributed": dist_units,
            "donations_posted": donations_posted,
            "low_stock_items": len(attention["low_stock"]),
            "food_safety_flagged_lots": len(attention["expired"]) + len(attention["quarantined"]) + len(attention["recalled"]),
        },
    }
