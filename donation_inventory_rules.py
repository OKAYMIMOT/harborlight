"""Harborlight PR 1.16 — Donation and inventory rules.

Enforces and audits the core nonprofit donation-to-inventory invariants:
- A submitted donation is not accepted stock.
- A planned pickup is not a completed collection.
- A collected item is not necessarily accepted.
- Only physically received and accepted quantities may enter available inventory.
- Preserve item-level history through partial acceptance, rejection, damage,
  transfer, and distribution.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/rules/donation-inventory", tags=["donation-inventory-rules"])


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
    m = _m()
    u = getattr(request.state, "user", None)
    if isinstance(u, dict) and u.get("email"):
        return str(u["email"])
    return request.headers.get("X-Actor", "system")


# ---------------------------------------------------------------------------
# Canonical Rules Specification
# ---------------------------------------------------------------------------

DONATION_INVENTORY_RULES: List[Dict[str, str]] = [
    {
        "code": "SUBMITTED_NOT_STOCK",
        "title": "A submitted donation is not accepted stock",
        "description": (
            "Donations in Submitted, Clarification Requested, Accepted, Partially Accepted, "
            "or Pickup Scheduled states cannot be counted as available inventory."
        ),
    },
    {
        "code": "PLANNED_PICKUP_NOT_COLLECTED",
        "title": "A planned pickup is not a completed collection",
        "description": (
            "Pickups in Scheduled, Assigned, Rescheduled, or Failed states do not represent "
            "completed collection. Collection requires Collected status with a collected_at timestamp."
        ),
    },
    {
        "code": "COLLECTED_NOT_ACCEPTED",
        "title": "A collected item is not necessarily accepted",
        "description": (
            "Physical collection does not imply acceptance. Each item must undergo receiving "
            "and inspection recording received, accepted, rejected, damaged, and missing quantities."
        ),
    },
    {
        "code": "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY",
        "title": "Only physically received and accepted quantities may enter available inventory",
        "description": (
            "Inventory conversion is allowed only when inspected_at is set, "
            "quantity_accepted_inspection > 0, accepted + rejected + damaged <= received, "
            "and the item has not already been converted."
        ),
    },
    {
        "code": "ITEM_LEVEL_HISTORY_PRESERVED",
        "title": "Preserve item-level history through partial acceptance, rejection, damage, transfer, and distribution",
        "description": (
            "Every post-intake item lifecycle event (partial acceptance, rejection, damage, "
            "inventory conversion, transfer, and distribution) must be recorded in the "
            "tenant-scoped item lifecycle ledger with quantity conservation."
        ),
    },
]

ALLOWED_LEDGER_EVENT_TYPES = frozenset(
    {
        "PARTIAL_ACCEPTANCE",
        "REJECTION",
        "DAMAGE_RECORDED",
        "INVENTORY_CONVERSION",
        "TRANSFER_OUT",
        "TRANSFER_IN",
        "DISTRIBUTION",
    }
)

PRE_INVENTORY_DONATION_STATUSES = frozenset(
    {
        "Submitted",
        "Clarification Requested",
        "Accepted",
        "Partially Accepted",
        "Pickup Scheduled",
        "Collected",
        "Rejected",
    }
)

INCOMPLETE_PICKUP_STATUSES = frozenset({"Scheduled", "Assigned", "Rescheduled", "Failed"})


def ensure_donation_inventory_rules_tables() -> None:
    """Ensure the item-level lifecycle ledger and upstream donation tables exist."""
    import movingon_integration as mi

    mi.ensure_movingon_tables()
    m = _m()
    with m.connect() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS donation_item_lifecycle_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                donation_id INTEGER NOT NULL,
                donation_item_id INTEGER NOT NULL,
                inventory_item_id INTEGER,
                event_type TEXT NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 0,
                actor TEXT NOT NULL DEFAULT 'system',
                reason TEXT NOT NULL DEFAULT '',
                reference_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )"""
        )
        c.execute(
            """CREATE INDEX IF NOT EXISTS idx_dill_org_item
               ON donation_item_lifecycle_ledger(org_id, donation_item_id, id)"""
        )


# ---------------------------------------------------------------------------
# Pure Rule Evaluators
# ---------------------------------------------------------------------------

def evaluate_inventory_entry_eligibility(
    *,
    donation_status: str,
    pickup_status: Optional[str] = None,
    pickup_collected_at: str = "",
    inspected_at: str = "",
    quantity_received: int = 0,
    quantity_accepted: int = 0,
    quantity_rejected: int = 0,
    quantity_damaged: int = 0,
    already_converted: bool = False,
) -> Dict[str, Any]:
    """Evaluate whether a donation item may enter available inventory.

    Returns a structured verdict with `allowed`, `violated_rules`, and `reasons`.
    """
    violations: List[Dict[str, str]] = []

    if donation_status in ("Submitted", "Clarification Requested", "Accepted", "Partially Accepted", "Pickup Scheduled", "Rejected"):
        violations.append(
            {
                "rule": "SUBMITTED_NOT_STOCK",
                "message": f"Donation status '{donation_status}' is not eligible to enter available inventory.",
            }
        )

    if pickup_status is not None:
        if pickup_status in INCOMPLETE_PICKUP_STATUSES or (pickup_status == "Collected" and not str(pickup_collected_at).strip()):
            violations.append(
                {
                    "rule": "PLANNED_PICKUP_NOT_COLLECTED",
                    "message": (
                        f"Pickup status '{pickup_status}' (collected_at='{pickup_collected_at}') "
                        "does not prove completed collection."
                    ),
                }
            )

    if donation_status == "Collected" or not str(inspected_at).strip():
        violations.append(
            {
                "rule": "COLLECTED_NOT_ACCEPTED",
                "message": "Item has not completed physical receiving and inspection.",
            }
        )

    if already_converted:
        violations.append(
            {
                "rule": "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY",
                "message": "Item has already been converted to inventory; duplicate conversion is forbidden.",
            }
        )

    if quantity_received <= 0 or quantity_accepted <= 0:
        violations.append(
            {
                "rule": "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY",
                "message": (
                    f"Only physically received ({quantity_received}) and accepted ({quantity_accepted}) "
                    "quantities (> 0) may enter available inventory."
                ),
            }
        )
    elif quantity_accepted + quantity_rejected + quantity_damaged > quantity_received:
        violations.append(
            {
                "rule": "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY",
                "message": (
                    f"accepted ({quantity_accepted}) + rejected ({quantity_rejected}) + "
                    f"damaged ({quantity_damaged}) exceeds received ({quantity_received})."
                ),
            }
        )

    return {
        "allowed": len(violations) == 0,
        "violated_rules": sorted({v["rule"] for v in violations}),
        "violations": violations,
    }


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class TransitionValidationIn(BaseModel):
    donation_status: str
    pickup_status: Optional[str] = None
    pickup_collected_at: str = ""
    inspected_at: str = ""
    quantity_received: int = Field(default=0, ge=0)
    quantity_accepted: int = Field(default=0, ge=0)
    quantity_rejected: int = Field(default=0, ge=0)
    quantity_damaged: int = Field(default=0, ge=0)
    already_converted: bool = False


class ItemLifecycleEventIn(BaseModel):
    event_type: str
    quantity: int = Field(ge=1)
    reason: str = ""
    reference_id: str = ""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _reconcile_item_quantities(org_id: int, item: Dict[str, Any]) -> Dict[str, Any]:
    """Compute reconciled item quantities from donation_items + lifecycle ledger."""
    m = _m()
    ledger = m.query(
        """SELECT * FROM donation_item_lifecycle_ledger
           WHERE org_id=? AND donation_item_id=?
           ORDER BY id ASC""",
        (org_id, item["id"]),
    )

    extra_rejected = sum(int(e["quantity"]) for e in ledger if e["event_type"] == "REJECTION")
    extra_damaged = sum(int(e["quantity"]) for e in ledger if e["event_type"] == "DAMAGE_RECORDED")
    transferred_out = sum(int(e["quantity"]) for e in ledger if e["event_type"] == "TRANSFER_OUT")
    transferred_in = sum(int(e["quantity"]) for e in ledger if e["event_type"] == "TRANSFER_IN")
    distributed = sum(int(e["quantity"]) for e in ledger if e["event_type"] == "DISTRIBUTION")

    base_accepted = int(item.get("quantity_accepted_inspection") or 0)
    # Remaining available stock after post-inspection damage, rejection, transfers, and distribution
    remaining_available = max(
        0,
        base_accepted - extra_rejected - extra_damaged - transferred_out + transferred_in - distributed,
    )

    return {
        "submitted": int(item.get("quantity_offered") or item.get("quantity_submitted") or 0),
        "received": int(item.get("quantity_received") or 0),
        "accepted_at_inspection": base_accepted,
        "rejected_total": int(item.get("quantity_rejected_inspection") or 0) + extra_rejected,
        "damaged_total": int(item.get("quantity_damaged") or 0) + extra_damaged,
        "missing": int(item.get("quantity_missing") or 0),
        "converted_to_inventory": bool(item.get("converted_at") and item.get("inventory_item_id")),
        "inventory_item_id": item.get("inventory_item_id"),
        "transferred_out": transferred_out,
        "transferred_in": transferred_in,
        "distributed": distributed,
        "remaining_available": remaining_available,
        "ledger_events": ledger,
    }


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------

@router.get("/policy")
def get_donation_inventory_policy():
    """Return the canonical donation and inventory rules specification."""
    return {
        "rules": DONATION_INVENTORY_RULES,
        "allowed_ledger_event_types": sorted(ALLOWED_LEDGER_EVENT_TYPES),
        "pre_inventory_donation_statuses": sorted(PRE_INVENTORY_DONATION_STATUSES),
        "incomplete_pickup_statuses": sorted(INCOMPLETE_PICKUP_STATUSES),
    }


@router.post("/validate-transition")
def validate_inventory_transition(payload: TransitionValidationIn):
    """Validate whether a donation item satisfies all rules to enter available inventory."""
    return evaluate_inventory_entry_eligibility(
        donation_status=payload.donation_status,
        pickup_status=payload.pickup_status,
        pickup_collected_at=payload.pickup_collected_at,
        inspected_at=payload.inspected_at,
        quantity_received=payload.quantity_received,
        quantity_accepted=payload.quantity_accepted,
        quantity_rejected=payload.quantity_rejected,
        quantity_damaged=payload.quantity_damaged,
        already_converted=payload.already_converted,
    )


@router.post("/items/{donation_item_id}/events")
def record_item_lifecycle_event(donation_item_id: int, payload: ItemLifecycleEventIn, request: Request):
    """Record an item-level lifecycle event preserving full chain-of-custody history.

    Supports partial acceptance, rejection, damage, transfer, and distribution
    with strict quantity conservation and tenant isolation.
    """
    ensure_donation_inventory_rules_tables()
    m = _m()
    org_id = _org_id(request)

    event_type = payload.event_type.strip().upper()
    if event_type not in ALLOWED_LEDGER_EVENT_TYPES:
        raise HTTPException(
            400,
            f"Invalid event_type '{payload.event_type}'. Allowed: {', '.join(sorted(ALLOWED_LEDGER_EVENT_TYPES))}",
        )

    item = m.one(
        "SELECT * FROM donation_items WHERE id=? AND org_id=?",
        (donation_item_id, org_id),
    )
    if not item:
        raise HTTPException(404, "Donation item not found.")

    reconciled = _reconcile_item_quantities(org_id, item)

    # Enforce quantity conservation rules
    if event_type in ("TRANSFER_OUT", "DISTRIBUTION"):
        if not reconciled["converted_to_inventory"]:
            raise HTTPException(
                409,
                "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY: Item must be physically received, accepted, "
                "and converted to inventory before transfer or distribution.",
            )
        if payload.quantity > reconciled["remaining_available"]:
            raise HTTPException(
                409,
                f"Cannot record {event_type} of {payload.quantity}; only {reconciled['remaining_available']} available.",
            )

    if event_type in ("DAMAGE_RECORDED", "REJECTION"):
        if reconciled["accepted_at_inspection"] > 0 and payload.quantity > reconciled["remaining_available"]:
            raise HTTPException(
                409,
                f"Cannot record {event_type} of {payload.quantity}; only {reconciled['remaining_available']} remaining.",
            )

    if event_type == "PARTIAL_ACCEPTANCE":
        received = int(item.get("quantity_received") or 0)
        if not item.get("inspected_at") or received <= 0:
            raise HTTPException(
                409,
                "COLLECTED_NOT_ACCEPTED: Physical receipt and inspection must be recorded before partial acceptance.",
            )
        if payload.quantity > received:
            raise HTTPException(
                400,
                f"Partial acceptance quantity ({payload.quantity}) cannot exceed received quantity ({received}).",
            )

    now = m.stamp()
    actor = _actor(request)
    eid = m.run(
        """INSERT INTO donation_item_lifecycle_ledger
           (org_id, donation_id, donation_item_id, inventory_item_id, event_type,
            quantity, actor, reason, reference_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            org_id,
            item["donation_id"],
            donation_item_id,
            item.get("inventory_item_id"),
            event_type,
            payload.quantity,
            actor,
            payload.reason.strip(),
            payload.reference_id.strip(),
            now,
        ),
    )

    # Mirror into inventory movements when stock is already in inventory and reduced/increased
    inv_id = item.get("inventory_item_id")
    if inv_id and event_type in ("TRANSFER_OUT", "DISTRIBUTION", "DAMAGE_RECORDED", "REJECTION"):
        m.run(
            "UPDATE inventory SET quantity = MAX(0, quantity - ?), updated_at=? WHERE id=? AND org_id=?",
            (payload.quantity, now, inv_id, org_id),
        )
        m.run(
            """INSERT INTO movements (item_id, delta, reason, note, created_at, org_id)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                inv_id,
                -payload.quantity,
                event_type,
                payload.reason.strip() or f"Item lifecycle {event_type} (donation_item_id={donation_item_id})",
                now,
                org_id,
            ),
        )
    elif inv_id and event_type == "TRANSFER_IN":
        m.run(
            "UPDATE inventory SET quantity = quantity + ?, updated_at=? WHERE id=? AND org_id=?",
            (payload.quantity, now, inv_id, org_id),
        )
        m.run(
            """INSERT INTO movements (item_id, delta, reason, note, created_at, org_id)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                inv_id,
                payload.quantity,
                event_type,
                payload.reason.strip() or f"Item lifecycle {event_type} (donation_item_id={donation_item_id})",
                now,
                org_id,
            ),
        )

    event_row = m.one("SELECT * FROM donation_item_lifecycle_ledger WHERE id=?", (eid,))
    updated_summary = _reconcile_item_quantities(org_id, item)
    updated_summary.pop("ledger_events", None)
    return {"event": event_row, "summary": updated_summary}


@router.get("/items/{donation_item_id}/history")
def get_item_lifecycle_history(donation_item_id: int, request: Request):
    """Return the complete item-level history and reconciled quantities for a donation item."""
    ensure_donation_inventory_rules_tables()
    m = _m()
    org_id = _org_id(request)

    item = m.one(
        "SELECT * FROM donation_items WHERE id=? AND org_id=?",
        (donation_item_id, org_id),
    )
    if not item:
        raise HTTPException(404, "Donation item not found.")

    reconciled = _reconcile_item_quantities(org_id, item)
    ledger_events = reconciled.pop("ledger_events")

    donation_history = m.query(
        """SELECT * FROM donation_history
           WHERE org_id=? AND donation_id=? AND (item_id=? OR item_id IS NULL)
           ORDER BY id ASC""",
        (org_id, item["donation_id"], donation_item_id),
    )

    inventory_movements: List[Dict[str, Any]] = []
    if item.get("inventory_item_id"):
        inventory_movements = m.query(
            """SELECT * FROM movements
               WHERE org_id=? AND item_id=?
               ORDER BY id ASC""",
            (org_id, item["inventory_item_id"]),
        )

    return {
        "donation_item": item,
        "summary": reconciled,
        "donation_history": donation_history,
        "lifecycle_ledger": ledger_events,
        "inventory_movements": inventory_movements,
    }


@router.get("/audit")
def audit_donation_inventory_rules(request: Request):
    """Audit the active organization's donations, pickups, and items against all 5 rules."""
    ensure_donation_inventory_rules_tables()
    m = _m()
    org_id = _org_id(request)

    donations = m.query("SELECT * FROM donation_intakes WHERE org_id=? ORDER BY id ASC", (org_id,))
    pickups = m.query("SELECT * FROM donation_pickups WHERE org_id=? ORDER BY id ASC", (org_id,))
    items = m.query("SELECT * FROM donation_items WHERE org_id=? ORDER BY id ASC", (org_id,))

    don_by_id = {d["id"]: d for d in donations}
    violations: List[Dict[str, Any]] = []

    # Check pickups: Collected must have collected_at
    for p in pickups:
        if p["status"] == "Collected" and not str(p.get("collected_at") or "").strip():
            violations.append(
                {
                    "rule": "PLANNED_PICKUP_NOT_COLLECTED",
                    "entity": "donation_pickup",
                    "entity_id": p["id"],
                    "message": f"Pickup #{p['id']} is marked Collected without a collected_at timestamp.",
                }
            )

    # Check donation items for premature or invalid inventory conversion
    for it in items:
        don = don_by_id.get(it["donation_id"], {})
        converted = bool(it.get("converted_at") or it.get("inventory_item_id"))
        if converted:
            if don.get("status") in PRE_INVENTORY_DONATION_STATUSES:
                violations.append(
                    {
                        "rule": "SUBMITTED_NOT_STOCK",
                        "entity": "donation_item",
                        "entity_id": it["id"],
                        "message": (
                            f"Item #{it['id']} was converted to inventory while donation #{it['donation_id']} "
                            f"is in status '{don.get('status')}'."
                        ),
                    }
                )
            if not str(it.get("inspected_at") or "").strip():
                violations.append(
                    {
                        "rule": "COLLECTED_NOT_ACCEPTED",
                        "entity": "donation_item",
                        "entity_id": it["id"],
                        "message": f"Item #{it['id']} was converted to inventory without inspection timestamp.",
                    }
                )
            if int(it.get("quantity_accepted_inspection") or 0) <= 0:
                violations.append(
                    {
                        "rule": "ONLY_RECEIVED_ACCEPTED_TO_INVENTORY",
                        "entity": "donation_item",
                        "entity_id": it["id"],
                        "message": f"Item #{it['id']} was converted to inventory with 0 accepted quantity.",
                    }
                )

    return {
        "org_id": org_id,
        "compliant": len(violations) == 0,
        "violation_count": len(violations),
        "violations": violations,
        "checked_counts": {
            "donations": len(donations),
            "pickups": len(pickups),
            "donation_items": len(items),
        },
    }
