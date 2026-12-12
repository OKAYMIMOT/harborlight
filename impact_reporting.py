"""Harborlight Phase 4: Grant-ready impact reporting and funder exports."""
import csv
import io
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api/impact", tags=["impact"])


def _get_db_helpers():
    import main as m
    return m.query, m.one, m.stamp


@router.get("/grant-summary")
def get_grant_summary():
    """Return a grant-ready impact summary for nonprofit funders and boards."""
    query, one, stamp = _get_db_helpers()

    total_req = (one("SELECT COUNT(*) AS cnt FROM requests") or {"cnt": 0})["cnt"]
    fulfilled_req = (
        one("SELECT COUNT(*) AS cnt FROM requests WHERE status IN ('Fulfilled','Completed')")
        or {"cnt": 0}
    )["cnt"]
    hh_served = (
        one(
            "SELECT COALESCE(SUM(household), 0) AS total FROM requests WHERE status IN ('Fulfilled','Completed')"
        )
        or {"total": 0}
    )["total"]
    try:
        low_stock = query(
            "SELECT name, quantity, unit, reorder_level FROM inventory WHERE quantity <= reorder_level ORDER BY quantity ASC"
        )
    except Exception:
        low_stock = query(
            "SELECT name, quantity, unit FROM inventory WHERE quantity <= 5 ORDER BY quantity ASC"
        )
    in_stock_count = (one("SELECT COUNT(*) AS cnt FROM inventory WHERE quantity > 0") or {"cnt": 0})["cnt"]

    warm_confirmed = 0
    try:
        warm_confirmed = (
            one("SELECT COUNT(*) AS cnt FROM warm_handoffs WHERE status='Confirmed'") or {"cnt": 0}
        )["cnt"]
    except Exception:
        warm_confirmed = 0

    fulfillment_rate = round((fulfilled_req / total_req) * 100, 1) if total_req else 0.0

    return {
        "generated_at": stamp(),
        "total_requests": total_req,
        "fulfilled_requests": fulfilled_req,
        "fulfillment_rate_pct": fulfillment_rate,
        "households_served": hh_served,
        "warm_handoffs_confirmed": warm_confirmed,
        "inventory_items_in_stock": in_stock_count,
        "low_stock_alerts": low_stock,
    }


@router.get("/grant-summary.csv")
def export_grant_summary_csv():
    """Export the grant-ready impact summary as a downloadable CSV."""
    summary = get_grant_summary()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Metric", "Value"])
    for key in (
        "generated_at",
        "total_requests",
        "fulfilled_requests",
        "fulfillment_rate_pct",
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
