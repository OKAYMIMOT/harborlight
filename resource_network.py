"""Harborlight Phase 5: Resource distribution and nonprofit network.

Covers:
- PR 26: Universal Resource Engine (lots & individual assets, reservations, reconciliation)
- PR 27: Resource Matching Engine (explainable recommendations + human approval gate)
- PR 28: Partner Organization Network (relationships, offers/requests, approvals, receipts)
- PR 29: Logistics and Delivery Operations (assignments, manifests, POD, failed/rescheduled)
- PR 30: Donation and Impact Reporting (reconciled market vs contribution vs financial values)
"""
from datetime import date
import json
from fastapi import APIRouter, HTTPException, Request

from main import DEFAULT_ORG_ID, _current_org_id, connect, one, query, stamp

router = APIRouter(prefix="/api/network", tags=["resource-network"])

STANDARD_CATEGORIES = {
    "food",
    "clothing",
    "furniture",
    "electronics",
    "household goods",
    "hygiene supplies",
}
VALID_CONDITIONS = {"New", "Good", "Fair", "Needs Repair"}
VALID_TRACKING_MODES = {"lot", "asset"}
VALID_PARTNER_STATUSES = {"Pending", "Active", "Suspended"}
VALID_DELIVERY_STATUSES = {"Scheduled", "In Transit", "Delivered", "Failed", "Rescheduled", "Cancelled"}


def _org_id() -> int:
    return _current_org_id.get() or DEFAULT_ORG_ID


def _actor(request: Request) -> str:
    return (getattr(request.state, "user", None) or {}).get("email", "local-development")


def _clean(payload: dict, key: str, limit: int, required: bool = False) -> str:
    value = str(payload.get(key, "") or "").strip()
    if required and not value:
        raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} is required.")
    if len(value) > limit:
        raise HTTPException(400, f"{key.replace('_', ' ').capitalize()} must be {limit} characters or fewer.")
    return value


def _non_negative_int(payload: dict, key: str, default: int = 0) -> int:
    raw = payload.get(key, default)
    try:
        val = int(raw)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{key} must be an integer.")
    if val < 0:
        raise HTTPException(400, f"{key} must be non-negative.")
    return val


def _non_negative_float(payload: dict, key: str, default: float = 0.0) -> float:
    raw = payload.get(key, default)
    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{key} must be a number.")
    if val < 0:
        raise HTTPException(400, f"{key} must be non-negative.")
    return round(val, 2)


# ---------------------------------------------------------------------------
# PR 26 — Universal Resource Engine
# ---------------------------------------------------------------------------

@router.get("/resources")
def list_resources(
    category: str = "",
    tracking_mode: str = "",
    status: str = "",
    location: str = "",
):
    clauses = ["org_id=?"]
    params: list = [_org_id()]
    if category.strip():
        clauses.append("LOWER(category)=LOWER(?)")
        params.append(category.strip())
    if tracking_mode.strip():
        clauses.append("tracking_mode=?")
        params.append(tracking_mode.strip())
    if status.strip():
        clauses.append("status=?")
        params.append(status.strip())
    if location.strip():
        clauses.append("LOWER(storage_location)=LOWER(?)")
        params.append(location.strip())
    sql = "SELECT * FROM resource_assets WHERE " + " AND ".join(clauses) + " ORDER BY id DESC"
    return query(sql, tuple(params))


@router.post("/resources")
def create_resource(payload: dict):
    name = _clean(payload, "name", 160, required=True)
    category = _clean(payload, "category", 80, required=True)
    tracking_mode = _clean(payload, "tracking_mode", 16) or "lot"
    if tracking_mode not in VALID_TRACKING_MODES:
        raise HTTPException(400, "tracking_mode must be 'lot' or 'asset'.")
    condition = _clean(payload, "condition", 32) or "Good"
    if condition not in VALID_CONDITIONS:
        raise HTTPException(400, f"condition must be one of {sorted(VALID_CONDITIONS)}.")
    serial_number = _clean(payload, "serial_number", 120)
    if tracking_mode == "asset" and not serial_number:
        raise HTTPException(400, "Individually tracked assets require a serial_number.")
    expiration_date = _clean(payload, "expiration_date", 10)
    if expiration_date:
        try:
            date.fromisoformat(expiration_date)
        except ValueError:
            raise HTTPException(400, "expiration_date must use YYYY-MM-DD.")
    qty = 1 if tracking_mode == "asset" else _non_negative_int(payload, "quantity_available", 1)
    unit = _clean(payload, "unit", 40) or ("unit" if tracking_mode == "asset" else "items")
    storage_location = _clean(payload, "storage_location", 120) or "Warehouse"
    est_value = _non_negative_float(payload, "estimated_market_value", 0.0)
    contrib_value = _non_negative_float(payload, "contribution_value", 0.0)
    restrictions = _clean(payload, "restrictions", 500)
    now = stamp()
    with connect() as c:
        row = c.execute(
            """INSERT INTO resource_assets(
                   name,category,tracking_mode,unit,storage_location,condition,
                   expiration_date,serial_number,quantity_available,quantity_reserved,
                   estimated_market_value,contribution_value,restrictions,status,
                   created_at,updated_at,org_id
               ) VALUES(?,?,?,?,?,?,?,?,?,0,?,?,?,'Available',?,?,?) RETURNING id""",
            (
                name, category, tracking_mode, unit, storage_location, condition,
                expiration_date, serial_number, qty, est_value, contrib_value,
                restrictions, now, now, _org_id(),
            ),
        ).fetchone()
        asset_id = row["id"]
    return one("SELECT * FROM resource_assets WHERE id=? AND org_id=?", (asset_id, _org_id()))


@router.post("/resources/{asset_id}/reserve")
def reserve_resource(asset_id: int, payload: dict):
    qty = _non_negative_int(payload, "quantity", 1)
    if qty <= 0:
        raise HTTPException(400, "quantity must be greater than zero.")
    org_id = _org_id()
    with connect() as c:
        cur = c.execute(
            """UPDATE resource_assets
               SET quantity_available = quantity_available - ?,
                   quantity_reserved = quantity_reserved + ?,
                   status = CASE WHEN quantity_available - ? = 0 THEN 'Reserved' ELSE status END,
                   updated_at = ?
               WHERE id = ? AND org_id = ? AND quantity_available >= ?""",
            (qty, qty, qty, stamp(), asset_id, org_id, qty),
        )
        if cur.rowcount == 0:
            exists = c.execute(
                "SELECT id FROM resource_assets WHERE id=? AND org_id=?",
                (asset_id, org_id),
            ).fetchone()
            if not exists:
                raise HTTPException(404, "Resource asset not found.")
            raise HTTPException(409, "Insufficient available quantity for reservation.")
    return one("SELECT * FROM resource_assets WHERE id=? AND org_id=?", (asset_id, org_id))


@router.post("/resources/{asset_id}/reconcile")
def reconcile_resource(asset_id: int, payload: dict):
    counted = _non_negative_int(payload, "counted_quantity", 0)
    with connect() as c:
        asset = c.execute(
            "SELECT * FROM resource_assets WHERE id=? AND org_id=?",
            (asset_id, _org_id()),
        ).fetchone()
        if not asset:
            raise HTTPException(404, "Resource asset not found.")
        delta = counted - asset["quantity_available"]
        status = "Available" if counted > 0 else "Reconciled"
        c.execute(
            """UPDATE resource_assets
               SET quantity_available=?, status=?, updated_at=?
               WHERE id=? AND org_id=?""",
            (counted, status, stamp(), asset_id, _org_id()),
        )
    updated = one("SELECT * FROM resource_assets WHERE id=? AND org_id=?", (asset_id, _org_id()))
    return {"asset": updated, "reconciliation_delta": delta}


# ---------------------------------------------------------------------------
# PR 27 — Resource Matching Engine (with Human Approval Gate)
# ---------------------------------------------------------------------------

@router.get("/match/{request_id}")
def match_resources_for_request(request_id: int):
    case = one(
        "SELECT id, need, household, urgency, status FROM requests WHERE id=? AND org_id=?",
        (request_id, _org_id()),
    )
    if not case:
        raise HTTPException(404, "Assistance request not found.")
    need_terms = {
        tok
        for tok in case["need"].lower().replace("/", " ").replace("-", " ").split()
        if len(tok) > 2
    }
    assets = query(
        "SELECT * FROM resource_assets WHERE org_id=? AND quantity_available > 0 AND status='Available' ORDER BY id DESC",
        (_org_id(),),
    )
    today_iso = date.today().isoformat()
    recommendations = []
    for asset in assets:
        if asset["expiration_date"] and asset["expiration_date"] < today_iso:
            continue
        asset_terms = {
            tok
            for tok in f"{asset['name']} {asset['category']}".lower().replace("/", " ").replace("-", " ").split()
            if len(tok) > 2
        }
        overlap = sorted(need_terms & asset_terms)
        if not overlap:
            continue
        score = len(overlap) * 10
        reasons = [f"Matched terms: {', '.join(overlap)}"]
        if asset["condition"] in ("New", "Good"):
            score += 5
            reasons.append(f"Condition is {asset['condition']}")
        if asset["quantity_available"] >= max(1, int(case["household"] or 1)):
            score += 3
            reasons.append("Available quantity meets household size")
        recommendations.append(
            {
                "asset_id": asset["id"],
                "name": asset["name"],
                "category": asset["category"],
                "tracking_mode": asset["tracking_mode"],
                "quantity_available": asset["quantity_available"],
                "condition": asset["condition"],
                "score": score,
                "explanation": "; ".join(reasons),
                "requires_human_approval": True,
            }
        )
    recommendations.sort(key=lambda r: (-r["score"], r["name"].lower()))
    return {
        "request_id": request_id,
        "need": case["need"],
        "requires_human_approval": True,
        "recommendations": recommendations,
    }


@router.post("/match/{request_id}/approve")
def approve_resource_match(request_id: int, payload: dict, request: Request):
    case = one("SELECT id FROM requests WHERE id=? AND org_id=?", (request_id, _org_id()))
    if not case:
        raise HTTPException(404, "Assistance request not found.")
    try:
        asset_id = int(payload.get("asset_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "A valid asset_id is required.")
    qty = _non_negative_int(payload, "quantity", 1)
    if qty <= 0:
        raise HTTPException(400, "quantity must be greater than zero.")
    if not payload.get("human_approved"):
        raise HTTPException(400, "Authorized human approval (human_approved=true) is required before allocation.")
    actor = _actor(request)
    with connect() as c:
        asset = c.execute(
            "SELECT * FROM resource_assets WHERE id=? AND org_id=?",
            (asset_id, _org_id()),
        ).fetchone()
        if not asset:
            raise HTTPException(404, "Resource asset not found.")
        if asset["quantity_available"] < qty:
            raise HTTPException(409, "Insufficient available quantity for allocation.")
        new_avail = asset["quantity_available"] - qty
        new_res = asset["quantity_reserved"] + qty
        new_status = "Reserved" if new_avail == 0 else asset["status"]
        now = stamp()
        c.execute(
            """UPDATE resource_assets
               SET quantity_available=?, quantity_reserved=?, status=?, updated_at=?
               WHERE id=? AND org_id=?""",
            (new_avail, new_res, new_status, now, asset_id, _org_id()),
        )
    return {
        "request_id": request_id,
        "asset_id": asset_id,
        "allocated_quantity": qty,
        "approved_by": actor,
        "approved_at": now,
        "status": "Allocated",
    }


# ---------------------------------------------------------------------------
# PR 28 — Partner Organization Network
# ---------------------------------------------------------------------------

@router.get("/partners")
def list_partners():
    return query(
        "SELECT * FROM partner_organizations WHERE org_id=? ORDER BY name",
        (_org_id(),),
    )


@router.post("/partners")
def create_partner(payload: dict):
    name = _clean(payload, "name", 160, required=True)
    slug = _clean(payload, "partner_org_slug", 80, required=True).lower()
    rel_status = _clean(payload, "relationship_status", 24) or "Pending"
    if rel_status not in VALID_PARTNER_STATUSES:
        raise HTTPException(400, f"relationship_status must be one of {sorted(VALID_PARTNER_STATUSES)}.")
    share_offers = int(bool(payload.get("share_inventory_offers", False)))
    share_requests = int(bool(payload.get("share_requests", False)))
    contact_email = _clean(payload, "contact_email", 254)
    service_area = _clean(payload, "service_area", 200)
    now = stamp()
    with connect() as c:
        row = c.execute(
            """INSERT INTO partner_organizations(
                   name,partner_org_slug,relationship_status,share_inventory_offers,
                   share_requests,contact_email,service_area,created_at,updated_at,org_id
               ) VALUES(?,?,?,?,?,?,?,?,?,?) RETURNING id""",
            (
                name, slug, rel_status, share_offers, share_requests,
                contact_email, service_area, now, now, _org_id(),
            ),
        ).fetchone()
        partner_id = row["id"]
    return one("SELECT * FROM partner_organizations WHERE id=? AND org_id=?", (partner_id, _org_id()))


@router.patch("/partners/{partner_id}")
def update_partner(partner_id: int, payload: dict):
    partner = one("SELECT * FROM partner_organizations WHERE id=? AND org_id=?", (partner_id, _org_id()))
    if not partner:
        raise HTTPException(404, "Partner organization not found.")
    changes: dict = {}
    if "relationship_status" in payload:
        rel_status = _clean(payload, "relationship_status", 24, required=True)
        if rel_status not in VALID_PARTNER_STATUSES:
            raise HTTPException(400, f"relationship_status must be one of {sorted(VALID_PARTNER_STATUSES)}.")
        changes["relationship_status"] = rel_status
    if "share_inventory_offers" in payload:
        changes["share_inventory_offers"] = int(bool(payload["share_inventory_offers"]))
    if "share_requests" in payload:
        changes["share_requests"] = int(bool(payload["share_requests"]))
    if not changes:
        raise HTTPException(400, "No partner fields supplied.")
    changes["updated_at"] = stamp()
    with connect() as c:
        c.execute(
            "UPDATE partner_organizations SET " + ",".join(f"{k}=?" for k in changes) + " WHERE id=? AND org_id=?",
            (*changes.values(), partner_id, _org_id()),
        )
    return one("SELECT * FROM partner_organizations WHERE id=? AND org_id=?", (partner_id, _org_id()))


@router.get("/transfers")
def list_transfers():
    return query(
        """SELECT t.*, p.name AS partner_name, a.name AS asset_name
           FROM partner_transfers t
           JOIN partner_organizations p ON p.id=t.partner_id
           JOIN resource_assets a ON a.id=t.asset_id
           WHERE t.org_id=? ORDER BY t.id DESC""",
        (_org_id(),),
    )


@router.post("/transfers")
def create_transfer(payload: dict, request: Request):
    try:
        partner_id = int(payload.get("partner_id"))
        asset_id = int(payload.get("asset_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "Valid partner_id and asset_id are required.")
    direction = _clean(payload, "direction", 16, required=True)
    if direction not in ("Offer", "Request"):
        raise HTTPException(400, "direction must be 'Offer' or 'Request'.")
    qty = _non_negative_int(payload, "quantity", 1)
    if qty <= 0:
        raise HTTPException(400, "quantity must be greater than zero.")
    partner = one("SELECT * FROM partner_organizations WHERE id=? AND org_id=?", (partner_id, _org_id()))
    if not partner:
        raise HTTPException(404, "Partner organization not found.")
    if partner["relationship_status"] != "Active":
        raise HTTPException(403, "Partner relationship must be Active before proposing transfers.")
    if direction == "Offer" and not partner["share_inventory_offers"]:
        raise HTTPException(403, "Partner is not authorized for inventory offers.")
    if direction == "Request" and not partner["share_requests"]:
        raise HTTPException(403, "Partner is not authorized for resource requests.")
    asset = one("SELECT * FROM resource_assets WHERE id=? AND org_id=?", (asset_id, _org_id()))
    if not asset:
        raise HTTPException(404, "Resource asset not found.")
    if direction == "Offer" and asset["quantity_available"] < qty:
        raise HTTPException(409, "Insufficient available quantity to offer.")
    now = stamp()
    with connect() as c:
        row = c.execute(
            """INSERT INTO partner_transfers(
                   partner_id,asset_id,direction,quantity,status,notes,
                   created_by,created_at,updated_at,org_id
               ) VALUES(?,?,?,?,'Proposed',?,?,?,?,?) RETURNING id""",
            (
                partner_id, asset_id, direction, qty,
                _clean(payload, "notes", 500), _actor(request), now, now, _org_id(),
            ),
        ).fetchone()
        transfer_id = row["id"]
    return one("SELECT * FROM partner_transfers WHERE id=? AND org_id=?", (transfer_id, _org_id()))


@router.post("/transfers/{transfer_id}/approve")
def approve_transfer(transfer_id: int, request: Request):
    with connect() as c:
        transfer = c.execute(
            "SELECT * FROM partner_transfers WHERE id=? AND org_id=?",
            (transfer_id, _org_id()),
        ).fetchone()
        if not transfer:
            raise HTTPException(404, "Transfer proposal not found.")
        if transfer["status"] != "Proposed":
            raise HTTPException(409, f"Cannot approve transfer in status '{transfer['status']}'.")
        now = stamp()
        c.execute(
            """UPDATE partner_transfers
               SET status='Approved', approved_by=?, approved_at=?, updated_at=?
               WHERE id=? AND org_id=?""",
            (_actor(request), now, now, transfer_id, _org_id()),
        )
    return one("SELECT * FROM partner_transfers WHERE id=? AND org_id=?", (transfer_id, _org_id()))


@router.post("/transfers/{transfer_id}/receive")
def confirm_transfer_receipt(transfer_id: int, payload: dict):
    receipt_note = _clean(payload, "receipt_note", 500)
    with connect() as c:
        transfer = c.execute(
            "SELECT * FROM partner_transfers WHERE id=? AND org_id=?",
            (transfer_id, _org_id()),
        ).fetchone()
        if not transfer:
            raise HTTPException(404, "Transfer not found.")
        if transfer["status"] not in ("Approved", "In Transit"):
            raise HTTPException(409, f"Cannot confirm receipt for transfer in status '{transfer['status']}'.")
        asset = c.execute(
            "SELECT * FROM resource_assets WHERE id=? AND org_id=?",
            (transfer["asset_id"], _org_id()),
        ).fetchone()
        now = stamp()
        if transfer["direction"] == "Offer":
            if asset["quantity_available"] < transfer["quantity"]:
                raise HTTPException(409, "Insufficient available quantity to complete transfer.")
            new_avail = asset["quantity_available"] - transfer["quantity"]
            new_status = "Distributed" if new_avail == 0 else asset["status"]
            c.execute(
                "UPDATE resource_assets SET quantity_available=?, status=?, updated_at=? WHERE id=? AND org_id=?",
                (new_avail, new_status, now, asset["id"], _org_id()),
            )
        else:
            new_avail = asset["quantity_available"] + transfer["quantity"]
            c.execute(
                "UPDATE resource_assets SET quantity_available=?, status='Available', updated_at=? WHERE id=? AND org_id=?",
                (new_avail, now, asset["id"], _org_id()),
            )
        c.execute(
            """UPDATE partner_transfers
               SET status='Received', received_at=?, receipt_note=?, updated_at=?
               WHERE id=? AND org_id=?""",
            (now, receipt_note, now, transfer_id, _org_id()),
        )
    return one("SELECT * FROM partner_transfers WHERE id=? AND org_id=?", (transfer_id, _org_id()))


# ---------------------------------------------------------------------------
# PR 29 — Logistics and Delivery Operations
# ---------------------------------------------------------------------------

@router.get("/logistics")
def list_logistics():
    rows = query(
        "SELECT * FROM logistics_deliveries WHERE org_id=? ORDER BY id DESC",
        (_org_id(),),
    )
    for row in rows:
        try:
            row["manifest"] = json.loads(row.get("manifest_json") or "[]")
        except Exception:
            row["manifest"] = []
    return rows


@router.post("/logistics")
def schedule_logistics(payload: dict, request: Request):
    op_type = _clean(payload, "operation_type", 16, required=True)
    if op_type not in ("Pickup", "Delivery"):
        raise HTTPException(400, "operation_type must be 'Pickup' or 'Delivery'.")
    scheduled_date = _clean(payload, "scheduled_date", 10, required=True)
    try:
        date.fromisoformat(scheduled_date)
    except ValueError:
        raise HTTPException(400, "scheduled_date must use YYYY-MM-DD.")
    address = _clean(payload, "address", 300, required=True)
    manifest = payload.get("manifest", [])
    if not isinstance(manifest, list):
        raise HTTPException(400, "manifest must be a list of items.")
    transfer_id = payload.get("transfer_id")
    request_id = payload.get("request_id")
    now = stamp()
    with connect() as c:
        row = c.execute(
            """INSERT INTO logistics_deliveries(
                   transfer_id,request_id,operation_type,assigned_to,scheduled_date,
                   time_window,address,manifest_json,status,created_by,created_at,updated_at,org_id
               ) VALUES(?,?,?,?,?,?,?,?,'Scheduled',?,?,?,?) RETURNING id""",
            (
                transfer_id,
                request_id,
                op_type,
                _clean(payload, "assigned_to", 120),
                scheduled_date,
                _clean(payload, "time_window", 60),
                address,
                json.dumps(manifest),
                _actor(request),
                now,
                now,
                _org_id(),
            ),
        ).fetchone()
        delivery_id = row["id"]
    created = one("SELECT * FROM logistics_deliveries WHERE id=? AND org_id=?", (delivery_id, _org_id()))
    created["manifest"] = manifest
    return created


@router.post("/logistics/{delivery_id}/status")
def update_logistics_status(delivery_id: int, payload: dict):
    new_status = _clean(payload, "status", 24, required=True)
    if new_status not in VALID_DELIVERY_STATUSES:
        raise HTTPException(400, f"status must be one of {sorted(VALID_DELIVERY_STATUSES)}.")
    delivery = one("SELECT * FROM logistics_deliveries WHERE id=? AND org_id=?", (delivery_id, _org_id()))
    if not delivery:
        raise HTTPException(404, "Logistics record not found.")
    pod = _clean(payload, "proof_of_delivery", 500)
    collection_evidence = _clean(payload, "collection_evidence", 500)
    failure_reason = _clean(payload, "failure_reason", 500)
    scheduled_date = delivery["scheduled_date"]
    if new_status == "Delivered" and not pod:
        raise HTTPException(400, "proof_of_delivery is required when marking Delivered.")
    if new_status == "Failed" and not failure_reason:
        raise HTTPException(400, "failure_reason is required when marking Failed.")
    if new_status == "Rescheduled":
        rescheduled = _clean(payload, "scheduled_date", 10, required=True)
        try:
            date.fromisoformat(rescheduled)
        except ValueError:
            raise HTTPException(400, "scheduled_date must use YYYY-MM-DD.")
        scheduled_date = rescheduled
    with connect() as c:
        c.execute(
            """UPDATE logistics_deliveries
               SET status=?, scheduled_date=?, collection_evidence=?,
                   proof_of_delivery=?, failure_reason=?, updated_at=?
               WHERE id=? AND org_id=?""",
            (
                new_status,
                scheduled_date,
                collection_evidence or delivery["collection_evidence"],
                pod or delivery["proof_of_delivery"],
                failure_reason or delivery["failure_reason"],
                stamp(),
                delivery_id,
                _org_id(),
            ),
        )
    updated = one("SELECT * FROM logistics_deliveries WHERE id=? AND org_id=?", (delivery_id, _org_id()))
    updated["manifest"] = json.loads(updated.get("manifest_json") or "[]")
    return updated


# ---------------------------------------------------------------------------
# PR 30 — Donation and Impact Reporting (Reconciled & Tenant-Scoped)
# ---------------------------------------------------------------------------

@router.get("/impact-report")
def get_network_impact_report():
    org_id = _org_id()
    monetary_row = one(
        "SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0) AS total FROM donations WHERE org_id=? AND donation_type='Monetary'",
        (org_id,),
    ) or {"cnt": 0, "total": 0}
    inkind_row = one(
        "SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0) AS total FROM donations WHERE org_id=? AND donation_type='In-kind'",
        (org_id,),
    ) or {"cnt": 0, "total": 0}
    assets_row = one(
        """SELECT
               COUNT(*) AS asset_records,
               COALESCE(SUM(quantity_available), 0) AS units_remaining,
               COALESCE(SUM(quantity_reserved), 0) AS units_reserved,
               COALESCE(SUM(estimated_market_value), 0) AS estimated_market_value_total,
               COALESCE(SUM(contribution_value), 0) AS recorded_contribution_value_total
           FROM resource_assets WHERE org_id=?""",
        (org_id,),
    ) or {}
    transfers_row = one(
        """SELECT
               COUNT(*) AS completed_transfers,
               COALESCE(SUM(quantity), 0) AS units_distributed_to_partners,
               COUNT(DISTINCT partner_id) AS organizations_supported
           FROM partner_transfers WHERE org_id=? AND status='Received'""",
        (org_id,),
    ) or {}
    deliveries_total = (one("SELECT COUNT(*) AS cnt FROM logistics_deliveries WHERE org_id=?", (org_id,)) or {"cnt": 0})["cnt"]
    deliveries_done = (
        one("SELECT COUNT(*) AS cnt FROM logistics_deliveries WHERE org_id=? AND status='Delivered'", (org_id,))
        or {"cnt": 0}
    )["cnt"]
    hh_served = (
        one("SELECT COALESCE(SUM(household), 0) AS total FROM requests WHERE org_id=? AND status IN ('Fulfilled','Completed')", (org_id,))
        or {"total": 0}
    )["total"]

    collection_efficiency_pct = round((deliveries_done / deliveries_total) * 100, 1) if deliveries_total else 0.0

    return {
        "generated_at": stamp(),
        "org_id": org_id,
        "valuation_distinction": {
            "estimated_market_value": round(float(assets_row.get("estimated_market_value_total") or 0), 2),
            "recorded_contribution_value": round(float(assets_row.get("recorded_contribution_value_total") or 0), 2),
            "actual_financial_transactions": round(float(monetary_row.get("total") or 0), 2),
        },
        "donations": {
            "monetary_count": int(monetary_row.get("cnt") or 0),
            "in_kind_count": int(inkind_row.get("cnt") or 0),
        },
        "resources": {
            "asset_records": int(assets_row.get("asset_records") or 0),
            "units_remaining": int(assets_row.get("units_remaining") or 0),
            "units_reserved": int(assets_row.get("units_reserved") or 0),
        },
        "network_distribution": {
            "completed_transfers": int(transfers_row.get("completed_transfers") or 0),
            "units_distributed_to_partners": int(transfers_row.get("units_distributed_to_partners") or 0),
            "organizations_supported": int(transfers_row.get("organizations_supported") or 0),
            "households_served": int(hh_served or 0),
        },
        "logistics": {
            "total_scheduled": int(deliveries_total),
            "delivered_count": int(deliveries_done),
            "collection_efficiency_pct": collection_efficiency_pct,
        },
    }
