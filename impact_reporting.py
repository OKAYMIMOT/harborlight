"""Harborlight Phase 4: Grant-ready impact reporting and funder exports."""
import csv
import io
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api/impact", tags=["impact"])


def _get_db_helpers():
    import main as m
    return m


@router.get("/grant-summary")
def get_grant_summary(request: Request):
    """Return a tenant-scoped, zero-PII grant-ready impact summary using immutable distribution snapshots."""
    m = _get_db_helpers()
    m._require_pantry_roles(
        request,
        {"director", "director_admin", "finance_staff", "partner_auditor", "intake_staff"},
        "Your role does not have access to grant impact reports.",
    )
    query, one, stamp = m.query, m.one, m.stamp
    org_id = m._current_org_id.get() or m.DEFAULT_ORG_ID

    total_req = (
        one("SELECT COUNT(*) AS cnt FROM requests WHERE org_id=? AND COALESCE(status,'')!='Archived'", (org_id,))
        or {"cnt": 0}
    )["cnt"]
    fulfilled_req = (
        one("SELECT COUNT(*) AS cnt FROM requests WHERE org_id=? AND status IN ('Fulfilled','Completed')", (org_id,))
        or {"cnt": 0}
    )["cnt"]

    # Compute canonical unique households & unique individuals from immutable distribution_snapshots + sj_visits
    unique_hh = 0
    unique_people = 0
    try:
        snaps = query(
            "SELECT request_id, household_size_at_distribution FROM distribution_snapshots WHERE org_id=? AND voided_at IS NULL ORDER BY id ASC",
            (org_id,),
        )
        req_sizes: dict[int, int] = {}
        for s in snaps:
            rid = int(s["request_id"])
            if rid not in req_sizes:
                req_sizes[rid] = int(s["household_size_at_distribution"] or 1)
        unique_hh += len(req_sizes)
        unique_people += sum(req_sizes.values())
    except Exception:
        pass
    try:
        sj_rows = query(
            """SELECT v.household_id, COALESCE(h.household_size, 1) AS hh_size
               FROM sj_visits v LEFT JOIN sj_households h ON h.id=v.household_id AND h.org_id=v.org_id
               WHERE v.org_id=? AND COALESCE(v.status,'completed')!='voided' ORDER BY v.id ASC""",
            (org_id,),
        )
        sj_sizes: dict[int, int] = {}
        for r in sj_rows:
            hid = int(r["household_id"])
            if hid not in sj_sizes:
                sj_sizes[hid] = int(r["hh_size"] or 1)
        unique_hh += len(sj_sizes)
        unique_people += sum(sj_sizes.values())
    except Exception:
        pass

    if unique_hh == 0 and fulfilled_req > 0:
        unique_hh = fulfilled_req
        unique_people = (
            one(
                "SELECT COALESCE(SUM(household), 0) AS total FROM requests WHERE org_id=? AND status IN ('Fulfilled','Completed')",
                (org_id,),
            )
            or {"total": 0}
        )["total"]

    try:
        low_stock = query(
            "SELECT name, quantity, unit, reorder_at FROM inventory WHERE org_id=? AND quantity <= reorder_at ORDER BY quantity ASC",
            (org_id,),
        )
    except Exception:
        low_stock = query(
            "SELECT name, quantity, unit FROM inventory WHERE org_id=? AND quantity <= 5 ORDER BY quantity ASC",
            (org_id,),
        )
    in_stock_count = (
        one("SELECT COUNT(*) AS cnt FROM inventory WHERE org_id=? AND quantity > 0", (org_id,))
        or {"cnt": 0}
    )["cnt"]

    warm_confirmed = 0
    try:
        warm_confirmed = (
            one("SELECT COUNT(*) AS cnt FROM warm_handoffs WHERE org_id=? AND status='Confirmed'", (org_id,))
            or {"cnt": 0}
        )["cnt"]
    except Exception:
        warm_confirmed = 0

    fulfillment_rate = round((fulfilled_req / total_req) * 100, 1) if total_req else 0.0

    return {
        "generated_at": stamp(),
        "pii_included": False,
        "total_requests": total_req,
        "fulfilled_requests": fulfilled_req,
        "fulfillment_rate_pct": fulfillment_rate,
        "unique_households_served": unique_hh,
        "unique_people_served": unique_people,
        "households_served": unique_hh,
        "warm_handoffs_confirmed": warm_confirmed,
        "inventory_items_in_stock": in_stock_count,
        "low_stock_alerts": low_stock,
    }


@router.get("/grant-summary.csv")
def export_grant_summary_csv(request: Request):
    """Export the grant-ready impact summary as a downloadable CSV."""
    summary = get_grant_summary(request)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Metric", "Value"])
    for key in (
        "generated_at",
        "total_requests",
        "fulfilled_requests",
        "fulfillment_rate_pct",
        "unique_households_served",
        "unique_people_served",
        "households_served",
        "warm_handoffs_confirmed",
        "inventory_items_in_stock",
    ):
        writer.writerow([key, summary[key]])
    writer.writerow(["low_stock_alert_count", len(summary["low_stock_alerts"])])

    return StreamingResponse(
        iter([out.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=harborlight-grant-impact.csv"},
    )
