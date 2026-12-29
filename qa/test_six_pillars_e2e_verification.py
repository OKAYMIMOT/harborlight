"""Independent End-to-End Acceptance & Security Audit Suite for Harborlight's 6 Core Pillars.

Verification principles:
1. Real authenticated HTTP API calls via FastAPI TestClient against an isolated temporary SQLite DB
   with AUTH_DISABLED=false, real login sessions, and CSRF tokens (ZERO header spoofing, ZERO SQL inserts).
2. Raw state assertions: independently compute expected totals from test inputs and assert directly
   against raw inventory, history, home, and report endpoints — never trust self-reported pass flags.
3. Mandatory cross-endpoint parity across:
   - /api/reports/summary
   - /api/st-josephs/reports/summary
   - /api/reports/grant-pack
   - /api/reports/grant-pack.csv
   - /api/report
   - /api/impact/grant-summary
   - /api/st-josephs/home
   - /api/inventory
"""
from __future__ import annotations

import base64
import csv
import io
import os
import re
import sys
import tempfile
import zlib
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ADMIN_EMAIL = "pantry.director@harborlight-audit.test"
BOOTSTRAP_ADMIN_EMAIL = "bootstrap.admin@harborlight-audit.test"
ADMIN_PASSWORD = "Director-Audit-Password-2026!"
VOL_DIST_EMAIL = "dist.vol@harborlight-audit.test"
VOL_DIST_PASSWORD = "DistVol-Audit-Password-2026!"
DRIVER_EMAIL = "driver.pat@harborlight-audit.test"
DRIVER_PASSWORD = "DriverPat-Audit-Password-2026!"
AUDITOR_EMAIL = "auditor@harborlight-audit.test"
AUDITOR_PASSWORD = "Auditor-Audit-Password-2026!"


def _make_valid_jpeg_bytes() -> bytes:
    """Return a minimal valid 1x1 JPEG image (SOI ... EOI)."""
    try:
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (4, 4), color=(240, 240, 240)).save(buf, format="JPEG")
        return buf.getvalue()
    except Exception:
        # Standard valid 1x1 JPEG binary
        return base64.b64decode(
            "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////"
            "////////////////////////////////////////////wgALCAABAAEBAREA/8QAFAABAAAAAAAA"
            "AAAAAAAAAAAACf/aAAgBAQABPxA="
        )


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extract readable ASCII/UTF-8 text from uncompressed or FlateDecode PDF streams."""
    parts: list[str] = [pdf_bytes.decode("latin-1", errors="ignore")]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, flags=re.DOTALL):
        raw = match.group(1)
        try:
            parts.append(zlib.decompress(raw).decode("latin-1", errors="ignore"))
        except Exception:
            pass
    return "\n".join(parts)


class _AuthClient:
    """Thin wrapper around FastAPI TestClient that performs real login and attaches X-CSRF-Token."""

    def __init__(self, app) -> None:
        self.client = TestClient(app)
        self.csrf_token: str = ""
        self.email: str = ""
        self.user_id: Optional[int] = None

    def register_pantry(self, pantry_name: str, email: str, password: str) -> Dict[str, Any]:
        r = self.client.post(
            "/api/auth/register-pantry",
            json={
                "pantry_name": pantry_name,
                "city_region": "Big Bear Lake, CA",
                "email": email,
                "password": password,
            },
        )
        assert r.status_code in (200, 201), f"register-pantry failed for {email}: {r.status_code} {r.text}"
        body = r.json()
        self.csrf_token = body["csrf_token"]
        self.email = email
        me = self.client.get("/api/auth/me")
        assert me.status_code == 200, me.text
        self.user_id = me.json().get("user_id") or me.json().get("id")
        return body

    def login(self, email: str, password: str) -> Dict[str, Any]:
        r = self.client.post("/api/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, f"Login failed for {email}: {r.status_code} {r.text}"
        body = r.json()
        self.csrf_token = body["csrf_token"]
        self.email = email
        me = self.client.get("/api/auth/me")
        assert me.status_code == 200, me.text
        self.user_id = me.json().get("user_id") or me.json().get("id")
        return body

    def _headers(self, extra: Optional[Dict[str, str]] = None, is_mutation: bool = False) -> Dict[str, str]:
        h = dict(extra or {})
        if is_mutation and self.csrf_token and "X-CSRF-Token" not in h:
            h["X-CSRF-Token"] = self.csrf_token
        return h

    def get(self, url: str, **kwargs):
        return self.client.get(url, headers=self._headers(kwargs.pop("headers", None), False), **kwargs)

    def post(self, url: str, **kwargs):
        return self.client.post(url, headers=self._headers(kwargs.pop("headers", None), True), **kwargs)

    def patch(self, url: str, **kwargs):
        return self.client.patch(url, headers=self._headers(kwargs.pop("headers", None), True), **kwargs)

    def put(self, url: str, **kwargs):
        return self.client.put(url, headers=self._headers(kwargs.pop("headers", None), True), **kwargs)

    def delete(self, url: str, **kwargs):
        return self.client.delete(url, headers=self._headers(kwargs.pop("headers", None), True), **kwargs)


@pytest.fixture()
def audit_env():
    """Spin up an isolated SQLite DB with real auth enabled and 4 distinct role sessions."""
    tmp = tempfile.NamedTemporaryFile(prefix="hl-six-pillars-", suffix=".db", delete=False)
    tmp.close()
    db_path = tmp.name

    saved_env = {
        k: os.environ.get(k)
        for k in (
            "DATABASE_PATH",
            "DATABASE_URL",
            "APP_ENV",
            "AUTH_DISABLED",
            "COOKIE_SECURE",
            "MFA_REQUIRED_FOR_ADMINS",
            "SEED_DEMO_DATA",
            "ADMIN_EMAIL",
            "ADMIN_PASSWORD",
        )
    }
    os.environ["DATABASE_PATH"] = db_path
    os.environ.pop("DATABASE_URL", None)
    os.environ["APP_ENV"] = "development"
    os.environ["AUTH_DISABLED"] = "false"
    os.environ["COOKIE_SECURE"] = "false"
    os.environ["MFA_REQUIRED_FOR_ADMINS"] = "false"
    os.environ["SEED_DEMO_DATA"] = "false"
    os.environ["ADMIN_EMAIL"] = BOOTSTRAP_ADMIN_EMAIL
    os.environ["ADMIN_PASSWORD"] = ADMIN_PASSWORD

    import main as m
    import st_josephs_ops as sj

    saved_mod = {
        "DB": m.DB,
        "DATABASE_PATH": getattr(m, "DATABASE_PATH", None),
        "DATABASE_URL": getattr(m, "DATABASE_URL", ""),
        "AUTH_DISABLED": m.AUTH_DISABLED,
        "APP_ENV": m.APP_ENV,
        "COOKIE_SECURE": m.COOKIE_SECURE,
        "MFA_REQUIRED_FOR_ADMINS": m.MFA_REQUIRED_FOR_ADMINS,
        "SEED_DEMO_DATA": m.SEED_DEMO_DATA,
        "ADMIN_EMAIL": m.ADMIN_EMAIL,
        "ADMIN_PASSWORD": getattr(m, "ADMIN_PASSWORD", ""),
    }

    m.DB = db_path
    m.DATABASE_PATH = db_path
    m.DATABASE_URL = ""
    m.AUTH_DISABLED = False
    m.APP_ENV = "development"
    m.COOKIE_SECURE = False
    m.MFA_REQUIRED_FOR_ADMINS = False
    m.SEED_DEMO_DATA = False
    m.ADMIN_EMAIL = BOOTSTRAP_ADMIN_EMAIL
    m.ADMIN_PASSWORD = ADMIN_PASSWORD

    m.init()
    sj.ensure_st_josephs_tables()

    # Register isolated pantry + director admin via real HTTP API (zero SQL)
    director = _AuthClient(m.app)
    director.register_pantry("Harborlight Audit Pantry", ADMIN_EMAIL, ADMIN_PASSWORD)

    # Create real staff users via HTTP API & assign St. Joseph's pantry roles via HTTP API
    for email, pw, pantry_role in (
        (VOL_DIST_EMAIL, VOL_DIST_PASSWORD, "distribution_volunteer"),
        (DRIVER_EMAIL, DRIVER_PASSWORD, "delivery_volunteer"),
        (AUDITOR_EMAIL, AUDITOR_PASSWORD, "partner_auditor"),
    ):
        u_resp = director.post("/api/admin/users", json={"email": email, "password": pw, "role": "staff"})
        assert u_resp.status_code == 200, f"Failed creating user {email}: {u_resp.status_code} {u_resp.text}"
        r_resp = director.post("/api/st-josephs/rbac/assign", json={"user_email": email, "role": pantry_role})
        assert r_resp.status_code == 200, f"Failed assigning role {pantry_role}: {r_resp.status_code} {r_resp.text}"

    dist_vol = _AuthClient(m.app)
    dist_vol.login(VOL_DIST_EMAIL, VOL_DIST_PASSWORD)

    driver = _AuthClient(m.app)
    driver.login(DRIVER_EMAIL, DRIVER_PASSWORD)

    auditor = _AuthClient(m.app)
    auditor.login(AUDITOR_EMAIL, AUDITOR_PASSWORD)

    try:
        yield {
            "director": director,
            "dist_vol": dist_vol,
            "driver": driver,
            "auditor": auditor,
            "main": m,
            "sj": sj,
        }
    finally:
        for attr, val in saved_mod.items():
            if val is not None or attr in ("DATABASE_URL", "ADMIN_PASSWORD"):
                setattr(m, attr, val)
        for env_k, val in saved_env.items():
            if val is None:
                os.environ.pop(env_k, None)
            else:
                os.environ[env_k] = val
        for p in (db_path, db_path + "-wal", db_path + "-shm"):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass


def _inv_qty(client: _AuthClient, item_name: str) -> int:
    r = client.get("/api/inventory")
    assert r.status_code == 200, r.text
    for row in r.json():
        if str(row.get("name", "")).strip().lower() == item_name.strip().lower():
            return int(row["quantity"])
    return 0


def _inv_item(client: _AuthClient, item_name: str) -> Optional[Dict[str, Any]]:
    r = client.get("/api/inventory")
    assert r.status_code == 200, r.text
    for row in r.json():
        if str(row.get("name", "")).strip().lower() == item_name.strip().lower():
            return row
    return None


def _parse_grant_csv(csv_text: str) -> Dict[str, str]:
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    return {row["Metric"]: row["Value"] for row in rows}


def _assert_cross_endpoint_parity(
    client: _AuthClient,
    *,
    expected_households: int,
    expected_individuals: int,
    expected_visits: int,
    expected_bags_distributed: int,
    expected_remaining_bags: int,
) -> None:
    """Assert all 8 reporting/inventory/home endpoints agree to the exact unit."""
    # 1. /api/reports/summary
    rep_sum = client.get("/api/reports/summary?period=month")
    assert rep_sum.status_code == 200, rep_sum.text
    rsm = rep_sum.json()["metrics"]
    assert rsm["households_served"] == expected_households, f"/api/reports/summary households_served={rsm['households_served']} != {expected_households}"
    assert rsm["individuals_served"] == expected_individuals, f"/api/reports/summary individuals_served={rsm['individuals_served']} != {expected_individuals}"
    assert rsm["total_visits"] == expected_visits, f"/api/reports/summary total_visits={rsm['total_visits']} != {expected_visits}"
    assert rsm["packages_distributed"] == expected_bags_distributed, f"/api/reports/summary packages_distributed={rsm['packages_distributed']} != {expected_bags_distributed}"

    # 2. /api/st-josephs/reports/summary
    sj_sum = client.get("/api/st-josephs/reports/summary")
    assert sj_sum.status_code == 200, sj_sum.text
    sjs = sj_sum.json()
    assert sjs["unique_households_served"] == expected_households
    assert sjs["unique_people_served"] == expected_individuals
    assert sjs["individuals_served"] == expected_individuals
    assert sjs["households"]["total_visits"] == expected_visits
    assert sjs["households"]["total_packages_distributed"] == expected_bags_distributed

    # 3. /api/reports/grant-pack
    gp = client.get("/api/reports/grant-pack?template=us_tefap")
    assert gp.status_code == 200, gp.text
    gpm = gp.json()["metrics"]
    assert gpm["unique_households"] == expected_households
    assert gpm["total_individuals"] == expected_individuals
    assert gpm["units_distributed"] == expected_bags_distributed

    # 4. /api/reports/grant-pack.csv
    gp_csv = client.get("/api/reports/grant-pack.csv?template=us_tefap")
    assert gp_csv.status_code == 200, gp_csv.text
    csv_map = _parse_grant_csv(gp_csv.text)
    assert int(csv_map["Unique Households Served"]) == expected_households
    assert int(csv_map["Total Individuals Served"]) == expected_individuals
    assert int(csv_map["Food Bags / Units Distributed"]) == expected_bags_distributed

    # 5. /api/report
    core_rep = client.get("/api/report")
    assert core_rep.status_code == 200, core_rep.text
    cr = core_rep.json()
    bag_rows = [x for x in cr.get("inventory", []) if str(x.get("name", "")).lower() == "standard household bag"]
    assert bag_rows and int(bag_rows[0]["quantity"]) == expected_remaining_bags

    # 6. /api/impact/grant-summary
    imp = client.get("/api/impact/grant-summary")
    assert imp.status_code == 200, imp.text
    imp_j = imp.json()
    assert imp_j["unique_households_served"] == expected_households
    assert imp_j["unique_people_served"] == expected_individuals
    assert imp_j["households_served"] == expected_households

    # 7. /api/st-josephs/home
    home = client.get("/api/st-josephs/home")
    assert home.status_code == 200, home.text
    assert home.json()["priorities"]["todays_visits"] == expected_visits

    # 8. /api/inventory
    assert _inv_qty(client, "Standard Household Bag") == expected_remaining_bags


# =============================================================================
# PILLAR 1: Long Lines & Scattered Paperwork
# =============================================================================
def test_pillar_1_unified_flow_zero_double_counting_and_void_restores_stock(audit_env):
    director: _AuthClient = audit_env["director"]
    driver: _AuthClient = audit_env["driver"]

    # 1. Receive donation via HTTP API
    recv = director.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Valley Harvest Co-op",
            "item_name": "Black Beans",
            "category": "Canned Goods",
            "quantity": 50,
            "unit": "cans",
            "best_by_date": (date.today() + timedelta(days=180)).isoformat(),
            "inspection_status": "accepted",
        },
    )
    assert recv.status_code == 200, recv.text
    assert _inv_qty(director, "Black Beans") == 50

    # 2. Build 10 Standard Household Bags
    batch = director.post(
        "/api/st-josephs/package-batches",
        json={"package_type": "Standard Household Bag", "prepared_qty": 10},
    )
    assert batch.status_code == 200, batch.text
    assert _inv_qty(director, "Standard Household Bag") == 10

    # 3. Walk-in check-in via give-bags (Household A, size 4, 2 bags)
    walkin = director.post(
        "/api/st-josephs/give-bags",
        json={"household_name": "Alvarez Family", "household_size": 4, "bag_quantity": 2},
    )
    assert walkin.status_code == 200, walkin.text
    assert _inv_qty(director, "Standard Household Bag") == 8

    # 4. Proxy pickup (Household B, size 3, 1 bag)
    hh_b = director.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Benitez Household",
            "county": "San Bernardino",
            "zip_code": "92315",
            "household_size": 3,
        },
    )
    assert hh_b.status_code == 200, hh_b.text
    hh_b_id = hh_b.json()["id"]

    auth_b = director.post(
        "/api/st-josephs/neighbor-authorizations",
        json={"household_id": hh_b_id, "representative_name": "Neighbor Rosa"},
    )
    assert auth_b.status_code == 200, auth_b.text
    pickup_b = director.post(
        "/api/st-josephs/neighbor-pickups",
        json={
            "authorization_id": auth_b.json()["id"],
            "package_type": "Standard Household Bag",
            "package_quantity": 1,
        },
    )
    assert pickup_b.status_code == 200, pickup_b.text
    assert _inv_qty(director, "Standard Household Bag") == 7

    # Verify household history reflects proxy pickup
    hist_b = director.get(f"/api/st-josephs/households/{hh_b_id}/history")
    assert hist_b.status_code == 200, hist_b.text
    visits_b = hist_b.json()["visits"]
    assert len(visits_b) == 1
    assert visits_b[0]["service_method"] == "neighbor_pickup"
    assert int(visits_b[0]["individuals_served"]) == 3

    # 5. Home delivery (Household C, size 2, 2 bags) assigned to Driver Pat & delivered
    hh_c = director.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Carter Household",
            "county": "San Bernardino",
            "zip_code": "92314",
            "household_size": 2,
        },
    )
    assert hh_c.status_code == 200, hh_c.text
    hh_c_id = hh_c.json()["id"]

    deliv = director.post(
        "/api/st-josephs/deliveries",
        json={
            "household_id": hh_c_id,
            "delivery_address": "104 Pine Ridge Rd, Big Bear Lake, CA",
            "assigned_volunteer": DRIVER_EMAIL,
            "package_type": "Standard Household Bag",
            "package_quantity": 2,
        },
    )
    assert deliv.status_code == 200, deliv.text
    deliv_id = deliv.json()["id"]

    delivered = driver.patch(
        f"/api/st-josephs/deliveries/{deliv_id}",
        json={"status": "delivered"},
    )
    assert delivered.status_code == 200, delivered.text
    assert _inv_qty(director, "Standard Household Bag") == 5

    # 6. Mandatory cross-endpoint parity across ALL 8 endpoints (zero double-counting)
    # Expected: 3 households (4 + 3 + 2 = 9 individuals), 3 visits, 5 bags distributed, 5 remaining
    _assert_cross_endpoint_parity(
        director,
        expected_households=3,
        expected_individuals=9,
        expected_visits=3,
        expected_bags_distributed=5,
        expected_remaining_bags=5,
    )

    # 7. Voiding the completed delivery restores 2 bags to stock and updates all reports
    void_resp = director.post(
        f"/api/st-josephs/deliveries/{deliv_id}/void",
        json={"reason": "Duplicate delivery accidentally marked delivered"},
    )
    assert void_resp.status_code == 200, void_resp.text
    assert _inv_qty(director, "Standard Household Bag") == 7

    _assert_cross_endpoint_parity(
        director,
        expected_households=2,
        expected_individuals=7,
        expected_visits=2,
        expected_bags_distributed=3,
        expected_remaining_bags=7,
    )


# =============================================================================
# PILLAR 2: Not Knowing What Food Is Left or If It's Still Good
# =============================================================================
def test_pillar_2_food_safety_hard_blocks_fefo_and_low_stock(audit_env):
    director: _AuthClient = audit_env["director"]
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    soon_10d = (date.today() + timedelta(days=10)).isoformat()
    later_60d = (date.today() + timedelta(days=60)).isoformat()

    # 1. Receive expired, quarantined, and recalled lots + safe FEFO lots
    r_exp = director.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Local Dairy",
            "item_name": "Expired Milk",
            "category": "Dairy",
            "quantity": 10,
            "unit": "cartons",
            "use_by_date": yesterday,
            "inspection_status": "accepted",
        },
    )
    assert r_exp.status_code == 200, r_exp.text
    exp_lot_id = r_exp.json()["id"]

    r_quar = director.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Mystery Pallet",
            "item_name": "Quarantined Beans",
            "category": "Canned Goods",
            "quantity": 10,
            "unit": "cans",
            "best_by_date": later_60d,
            "inspection_status": "quarantined",
        },
    )
    assert r_quar.status_code == 200, r_quar.text
    quar_lot_id = r_quar.json()["id"]

    r_rec = director.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Valley Farms",
            "item_name": "Recalled Spinach",
            "category": "Produce",
            "quantity": 10,
            "unit": "bags",
            "use_by_date": later_60d,
            "inspection_status": "accepted",
        },
    )
    assert r_rec.status_code == 200, r_rec.text
    rec_lot_id = r_rec.json()["id"]
    mark_rec = director.patch(
        f"/api/st-josephs/inventory/lots/{rec_lot_id}/status",
        json={"inspection_status": "recalled", "reason": "FDA voluntary recall notice"},
    )
    assert mark_rec.status_code == 200, mark_rec.text

    # Receive an expired lot for Standard Household Bag to test give-bags 409 block
    r_bad_bag = director.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Old Stock",
            "item_name": "Standard Household Bag",
            "category": "Prepared Packages",
            "quantity": 5,
            "unit": "bags",
            "use_by_date": yesterday,
            "inspection_status": "accepted",
        },
    )
    assert r_bad_bag.status_code == 200, r_bad_bag.text

    # Add shelf rows via HTTP POST /api/inventory for expired/quarantined/expired-bag items
    # so quick-distribute and give-bags genuinely exercise the server-side 409 food-safety lot check
    for nm, cat, qty, unit in (
        ("Expired Milk", "Dairy", 10, "cartons"),
        ("Quarantined Beans", "Canned Goods", 10, "cans"),
        ("Standard Household Bag", "Prepared Packages", 5, "bags"),
    ):
        inv_r = director.post(
            "/api/inventory",
            json={"name": nm, "category": cat, "quantity": qty, "unit": unit, "reorder_at": 2},
        )
        assert inv_r.status_code == 200, inv_r.text

    # Safe FEFO stock: Lot 1 expires sooner (qty 3), Lot 2 expires later (qty 7)
    r_safe1 = director.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "donated",
            "donor_or_vendor": "Community Grocers",
            "item_name": "Chicken Soup",
            "category": "Canned Goods",
            "quantity": 3,
            "unit": "cans",
            "use_by_date": soon_10d,
            "inspection_status": "accepted",
        },
    )
    assert r_safe1.status_code == 200, r_safe1.text
    safe_lot1_id = r_safe1.json()["id"]

    r_safe2 = director.post(
        "/api/st-josephs/inventory/receive",
        json={
            "source_type": "purchased",
            "donor_or_vendor": "Wholesale Depot",
            "item_name": "Chicken Soup",
            "category": "Canned Goods",
            "quantity": 7,
            "unit": "cans",
            "use_by_date": later_60d,
            "inspection_status": "accepted",
        },
    )
    assert r_safe2.status_code == 200, r_safe2.text
    safe_lot2_id = r_safe2.json()["id"]
    assert _inv_qty(director, "Chicken Soup") == 10

    # 2. Hard HTTP 409 on /api/st-josephs/inventory/allocate for expired, quarantined, recalled lots
    for bad_lot_id, label in (
        (exp_lot_id, "expired"),
        (quar_lot_id, "quarantined"),
        (rec_lot_id, "recalled"),
    ):
        alloc = director.post(
            "/api/st-josephs/inventory/allocate",
            json={"lot_id": bad_lot_id, "quantity": 1, "destination": "general_household_bags"},
        )
        assert alloc.status_code == 409, f"Expected 409 allocating {label} lot, got {alloc.status_code}: {alloc.text}"

    # 3. Hard HTTP 409 on /api/st-josephs/give-bags when only expired bags exist
    bad_give = director.post(
        "/api/st-josephs/give-bags",
        json={"household_name": "Safety Check Family", "household_size": 2, "bag_quantity": 1},
    )
    assert bad_give.status_code == 409, f"Expected 409 on give-bags with expired bags, got {bad_give.status_code}: {bad_give.text}"

    # Create a household request to test quick-distribute & fulfill blocks
    req = director.post(
        "/api/requests",
        json={"name": "Safety Test Household", "need": "Food assistance", "household": 3},
    )
    assert req.status_code == 200, req.text
    rid = req.json()["id"]

    # 4. Hard HTTP 409 on /api/requests/{rid}/quick-distribute for expired, quarantined, recalled stock
    for bad_name in ("Expired Milk", "Quarantined Beans", "Recalled Spinach"):
        item = _inv_item(director, bad_name)
        assert item is not None, f"Missing inventory row for {bad_name}"
        before_qty = int(item["quantity"])
        qd = director.post(
            f"/api/requests/{rid}/quick-distribute",
            json={"item_id": item["id"], "quantity": 1},
        )
        assert qd.status_code == 409, f"Expected 409 on quick-distribute for {bad_name}, got {qd.status_code}: {qd.text}"
        assert _inv_qty(director, bad_name) == before_qty

    # 5. Hard HTTP 409 on /api/requests/{rid}/fulfill for expired/recalled stock
    # (Reserve Expired Milk while shelf row exists -> fulfill MUST block with 409 via consume_safe_lots_fefo)
    exp_item = _inv_item(director, "Expired Milk")
    assert exp_item is not None
    staff_person = director.post(
        "/api/people",
        json={"name": "Audit Staffer", "role": "Staff", "status": "Active"},
    )
    assert staff_person.status_code == 200, staff_person.text
    assert director.post(f"/api/requests/{rid}/assign", json={"person_id": staff_person.json()["id"]}).status_code == 200
    assert director.patch(f"/api/requests/{rid}", json={"status": "In review"}).status_code == 200
    assess = director.post(
        f"/api/requests/{rid}/assessment",
        json={"result": "Approved", "notes": "Approved for food safety test"},
    )
    assert assess.status_code == 200, assess.text
    assert assess.json()["request"]["status"] == "Ready"
    alloc_req = director.post(
        f"/api/requests/{rid}/allocations",
        json={"item_id": exp_item["id"], "quantity": 1},
    )
    assert alloc_req.status_code == 200, alloc_req.text
    fulfill_bad = director.post(
        f"/api/requests/{rid}/fulfill",
        json={"note": "Attempting fulfillment with expired milk"},
    )
    assert fulfill_bad.status_code == 409, f"Expected 409 on fulfill for expired stock, got {fulfill_bad.status_code}: {fulfill_bad.text}"

    # 6. Safe FEFO stock succeeds and decrements Lot 1 (earliest expiry) before Lot 2
    soup_item = _inv_item(director, "Chicken Soup")
    assert soup_item is not None
    req2 = director.post(
        "/api/requests",
        json={"name": "FEFO Family", "need": "Food assistance", "household": 2},
    )
    assert req2.status_code == 200, req2.text
    rid2 = req2.json()["id"]

    qd_safe = director.post(
        f"/api/requests/{rid2}/quick-distribute",
        json={"item_id": soup_item["id"], "quantity": 4},
    )
    assert qd_safe.status_code == 200, qd_safe.text
    assert _inv_qty(director, "Chicken Soup") == 6

    lots_resp = director.get("/api/st-josephs/inventory/lots")
    assert lots_resp.status_code == 200, lots_resp.text
    lots_by_id = {int(l["id"]): l for l in lots_resp.json()["lots"]}
    assert float(lots_by_id[safe_lot1_id]["available_quantity"]) == 0.0, "FEFO failed: earliest expiring lot was not consumed first"
    assert float(lots_by_id[safe_lot2_id]["available_quantity"]) == 6.0, "FEFO failed: second lot should have 6 remaining"

    # Safe packed bags succeed and decrement accurately
    prep = director.post(
        "/api/st-josephs/package-batches",
        json={"package_type": "Standard Household Bag", "prepared_qty": 4},
    )
    assert prep.status_code == 200, prep.text
    # Note: 5 expired + 4 fresh prepared = 9 total in inventory row, only 4 safe lots available
    give_ok = director.post(
        "/api/st-josephs/give-bags",
        json={"household_name": "Fresh Bag Family", "household_size": 3, "bag_quantity": 2},
    )
    assert give_ok.status_code == 200, give_ok.text
    assert _inv_qty(director, "Standard Household Bag") == 7

    # 7. Low-stock threshold detection
    thresh = director.patch(f"/api/inventory/{soup_item['id']}/threshold", json={"reorder_at": 8})
    assert thresh.status_code == 200, thresh.text
    home = director.get("/api/st-josephs/home").json()
    assert home["priorities"]["low_stock_items"] >= 1
    imp = director.get("/api/impact/grant-summary").json()
    low_names = {x["name"] for x in imp["low_stock_alerts"]}
    assert "Chicken Soup" in low_names


# =============================================================================
# PILLAR 3: Accidentally Sharing Families' Private Information
# =============================================================================
def test_pillar_3_rbac_privacy_and_pii_redaction(audit_env):
    director: _AuthClient = audit_env["director"]
    dist_vol: _AuthClient = audit_env["dist_vol"]
    driver: _AuthClient = audit_env["driver"]
    auditor: _AuthClient = audit_env["auditor"]

    # Seed PII-bearing household request and St. Joseph's household
    req = director.post(
        "/api/requests",
        json={
            "name": "Confidential Rivera",
            "need": "Emergency food",
            "household": 4,
            "phone": "555-867-5309",
            "email": "rivera.private@example.test",
            "notes": "Sensitive domestic shelter referral note",
        },
    )
    assert req.status_code == 200, req.text
    req_data = req.json()
    rid = req_data["id"]
    qr_token = req_data.get("qr_token") or req_data.get("ref") or "missing-token"

    hh = director.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Confidential Ortiz",
            "county": "San Bernardino",
            "zip_code": "92315",
            "contact_info": "555-222-3333 / ortiz@private.test",
            "household_size": 3,
            "notes": "Private medical diet details",
        },
    )
    assert hh.status_code == 200, hh.text
    hh_id = hh.json()["id"]

    # Create 2 deliveries: one for driver.pat, one for another driver
    d_mine = director.post(
        "/api/st-josephs/deliveries",
        json={
            "household_id": hh_id,
            "delivery_address": "200 Oak St, Big Bear, CA",
            "delivery_instructions": "Leave on porch",
            "assigned_volunteer": DRIVER_EMAIL,
            "package_type": "Standard Household Bag",
            "package_quantity": 1,
        },
    )
    assert d_mine.status_code == 200, d_mine.text
    d_mine_id = d_mine.json()["id"]

    d_other = director.post(
        "/api/st-josephs/deliveries",
        json={
            "household_id": hh_id,
            "delivery_address": "999 Secret Ln, Big Bear, CA",
            "assigned_volunteer": "other.driver@harborlight-audit.test",
            "package_type": "Standard Household Bag",
            "package_quantity": 1,
        },
    )
    assert d_other.status_code == 200, d_other.text
    d_other_id = d_other.json()["id"]

    # --- A. delivery_volunteer strict blocks ---
    driver_blocked = [
        ("GET", "/api/requests", None),
        ("GET", f"/api/requests/by-qr/{qr_token}", None),
        ("GET", f"/api/requests/{rid}/workflow", None),
        ("PATCH", f"/api/requests/{rid}", {"status": "Ready"}),
        ("GET", "/api/search?q=Confidential", None),
        ("GET", "/api/attention-queue", None),
        ("GET", "/api/reports/summary", None),
        ("GET", "/api/reports/grant-pack", None),
        ("POST", "/api/assistant/nl-draft", {"text": "add 5 cans of corn"}),
        ("POST", "/api/assist/undo/register", {"target_table": "requests", "target_id": str(rid)}),
        ("POST", "/api/assist/undo/register", {"target_table": "sj_households", "target_id": str(hh_id)}),
    ]
    for method, url, payload in driver_blocked:
        if method == "GET":
            resp = driver.get(url)
        elif method == "PATCH":
            resp = driver.patch(url, json=payload)
        else:
            resp = driver.post(url, json=payload)
        assert resp.status_code == 403, f"delivery_volunteer should get 403 on {method} {url}, got {resp.status_code}: {resp.text}"

    # delivery_volunteer sees ONLY their own assigned stop and ZERO household PII
    d_list = driver.get("/api/st-josephs/deliveries")
    assert d_list.status_code == 200, d_list.text
    stops = d_list.json()["deliveries"]
    stop_ids = [s["id"] for s in stops]
    assert d_mine_id in stop_ids, "Assigned driver missing their own delivery stop"
    assert d_other_id not in stop_ids, "Assigned driver saw another driver's delivery stop!"
    d_raw_text = d_list.text
    for secret in ("555-867-5309", "rivera.private@example.test", "555-222-3333", "ortiz@private.test", "Private medical diet"):
        assert secret not in d_raw_text, f"PII leaked to delivery_volunteer: {secret}"

    # --- B. distribution_volunteer PII redaction ---
    vol_reqs = dist_vol.get("/api/requests")
    assert vol_reqs.status_code == 200, vol_reqs.text
    row_v = next((r for r in vol_reqs.json() if r["id"] == rid), None)
    assert row_v is not None
    assert "555-867-5309" not in str(row_v.get("phone", ""))
    assert "rivera.private@example.test" not in str(row_v.get("email", ""))
    assert "Sensitive domestic shelter" not in str(row_v.get("notes", ""))

    vol_patch = dist_vol.patch(f"/api/requests/{rid}", json={"urgency": "Urgent"})
    assert vol_patch.status_code == 200, vol_patch.text
    vp = vol_patch.json()
    assert "555-867-5309" not in str(vp.get("phone", ""))
    assert "rivera.private@example.test" not in str(vp.get("email", ""))
    assert "Sensitive domestic shelter" not in str(vp.get("notes", ""))

    vol_hist = dist_vol.get(f"/api/st-josephs/households/{hh_id}/history")
    assert vol_hist.status_code == 200, vol_hist.text
    vh_hh = vol_hist.json()["household"]
    assert "555-222-3333" not in str(vh_hh.get("contact_info", ""))
    assert "ortiz@private.test" not in str(vh_hh.get("contact_info", ""))
    assert "Private medical diet" not in str(vh_hh.get("notes", ""))

    # --- C. partner_auditor strict blocks ---
    auditor_blocked = [
        ("GET", f"/api/requests/{rid}/workflow", None),
        ("PATCH", f"/api/requests/{rid}", {"status": "Ready"}),
        ("GET", "/api/attention-queue", None),
        ("POST", "/api/assist/undo/register", {"target_table": "requests", "target_id": str(rid)}),
    ]
    for method, url, payload in auditor_blocked:
        if method == "GET":
            resp = auditor.get(url)
        elif method == "PATCH":
            resp = auditor.patch(url, json=payload)
        else:
            resp = auditor.post(url, json=payload)
        assert resp.status_code == 403, f"partner_auditor should get 403 on {method} {url}, got {resp.status_code}: {resp.text}"

    # Auditor CAN read zero-PII aggregate reports
    aud_rep = auditor.get("/api/reports/grant-pack?template=us_tefap")
    assert aud_rep.status_code == 200, aud_rep.text
    assert aud_rep.json()["pii_included"] is False


# =============================================================================
# PILLAR 4: Getting Food to Neighbors Who Can't Leave Home
# =============================================================================
def test_pillar_4_homebound_proxy_delivery_exception_and_offline_assets(audit_env):
    director: _AuthClient = audit_env["director"]
    driver: _AuthClient = audit_env["driver"]

    # Prepare 10 Standard Household Bags
    assert director.post(
        "/api/st-josephs/package-batches",
        json={"package_type": "Standard Household Bag", "prepared_qty": 10},
    ).status_code == 200
    assert _inv_qty(director, "Standard Household Bag") == 10

    # 1. Proxy pickup for homebound household of 3 with helper "Neighbor Sam"
    hh_proxy = director.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Homebound Morales",
            "county": "San Bernardino",
            "zip_code": "92315",
            "household_size": 3,
        },
    )
    assert hh_proxy.status_code == 200, hh_proxy.text
    auth = director.post(
        "/api/st-josephs/neighbor-authorizations",
        json={"household_id": hh_proxy.json()["id"], "representative_name": "Neighbor Sam"},
    )
    assert auth.status_code == 200, auth.text
    pickup = director.post(
        "/api/st-josephs/neighbor-pickups",
        json={
            "authorization_id": auth.json()["id"],
            "package_type": "Standard Household Bag",
            "package_quantity": 2,
        },
    )
    assert pickup.status_code == 200, pickup.text

    # Helper "Neighbor Sam" must NEVER be counted as a recipient -> individuals_served == 3 (NOT 4)
    _assert_cross_endpoint_parity(
        director,
        expected_households=1,
        expected_individuals=3,
        expected_visits=1,
        expected_bags_distributed=2,
        expected_remaining_bags=8,
    )

    # 2. Home delivery for household of 2 with "Driver Pat" -> individuals_served == 5 (NOT 6)
    hh_del = director.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Homebound Nguyen",
            "county": "San Bernardino",
            "zip_code": "92314",
            "household_size": 2,
        },
    )
    assert hh_del.status_code == 200, hh_del.text
    del1 = director.post(
        "/api/st-josephs/deliveries",
        json={
            "household_id": hh_del.json()["id"],
            "delivery_address": "55 Cedar Way, Big Bear, CA",
            "assigned_volunteer": DRIVER_EMAIL,
            "package_type": "Standard Household Bag",
            "package_quantity": 2,
        },
    )
    assert del1.status_code == 200, del1.text
    assert driver.patch(f"/api/st-josephs/deliveries/{del1.json()['id']}", json={"status": "delivered"}).status_code == 200

    _assert_cross_endpoint_parity(
        director,
        expected_households=2,
        expected_individuals=5,
        expected_visits=2,
        expected_bags_distributed=4,
        expected_remaining_bags=6,
    )

    # 3. Delivery exception with return_bags_to_stock=true restores bags to stock
    hh_exc = director.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Homebound Patel",
            "county": "San Bernardino",
            "zip_code": "92315",
            "household_size": 4,
        },
    )
    assert hh_exc.status_code == 200, hh_exc.text
    del2 = director.post(
        "/api/st-josephs/deliveries",
        json={
            "household_id": hh_exc.json()["id"],
            "delivery_address": "88 Snow Summit Dr, Big Bear, CA",
            "assigned_volunteer": DRIVER_EMAIL,
            "package_type": "Standard Household Bag",
            "package_quantity": 3,
        },
    )
    assert del2.status_code == 200, del2.text
    del2_id = del2.json()["id"]

    # Transition to out_for_delivery (allocates 3 bags from stock -> 3 remaining)
    assert driver.patch(f"/api/st-josephs/deliveries/{del2_id}", json={"status": "out_for_delivery"}).status_code == 200
    qty_after_dispatch = _inv_qty(director, "Standard Household Bag")
    assert qty_after_dispatch in (3, 6)

    # Record exception returning bags to stock
    exc_resp = driver.post(
        f"/api/st-josephs/deliveries/{del2_id}/exception",
        json={
            "reason": "Driveway blocked by snow, no one answered phone",
            "return_bags_to_stock": True,
            "reschedule": False,
        },
    )
    assert exc_resp.status_code == 200, exc_resp.text
    assert exc_resp.json()["status"] == "unable_to_deliver"
    # Regardless of whether dispatch deducted on out_for_delivery or delivered, bags must be back at 6
    assert _inv_qty(director, "Standard Household Bag") == 6

    # Also verify exception after delivered restores stock & voids the visit cleanly
    del3 = director.post(
        "/api/st-josephs/deliveries",
        json={
            "household_id": hh_exc.json()["id"],
            "delivery_address": "88 Snow Summit Dr, Big Bear, CA",
            "assigned_volunteer": DRIVER_EMAIL,
            "package_type": "Standard Household Bag",
            "package_quantity": 2,
        },
    )
    assert del3.status_code == 200, del3.text
    del3_id = del3.json()["id"]
    assert driver.patch(f"/api/st-josephs/deliveries/{del3_id}", json={"status": "delivered"}).status_code == 200
    assert _inv_qty(director, "Standard Household Bag") == 4

    exc_resp3 = driver.post(
        f"/api/st-josephs/deliveries/{del3_id}/exception",
        json={"reason": "Wrong unit number, returned bags to pantry", "return_bags_to_stock": True},
    )
    assert exc_resp3.status_code == 200, exc_resp3.text
    assert _inv_qty(director, "Standard Household Bag") == 6

    # 4. Static offline assets verification
    sw_js = (ROOT / "static" / "sw.js").read_text(encoding="utf-8")
    offline_js = (ROOT / "static" / "offline_sync.js").read_text(encoding="utf-8")
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    sj_js = (ROOT / "static" / "st_josephs_ui.js").read_text(encoding="utf-8")

    # sw.js caches shell assets and never caches /api/
    assert "SHELL_ASSETS" in sw_js and 'url.pathname.startsWith("/api/")' in sw_js
    # offline_sync.js uses localStorage for offline read cache and queue
    assert "localStorage.setItem(readScope" in offline_js
    assert "localStorage.getItem(readScope)" in offline_js
    assert "function cacheRead(" in offline_js and "function getCachedRead(" in offline_js
    # app.js queues neighbor-pickups, deliveries, and give-bags offline
    assert "neighbor-pickups" in app_js and "deliveries" in app_js and "give-bags" in app_js
    assert "HarborlightOffline.enqueue(" in app_js
    # st_josephs_ui.js sjFetch has offline GET fallback and mutation enqueue
    assert "async function sjFetch(" in sj_js
    assert "HarborlightOffline?.getCachedRead" in sj_js
    assert "HarborlightOffline.enqueue(" in sj_js


# =============================================================================
# PILLAR 5: Tools Too Hard for Older Volunteers & Directors
# =============================================================================
def test_pillar_5_voice_workflows_touch_targets_and_accessible_dropdowns(audit_env):
    director: _AuthClient = audit_env["director"]

    # 1. Voice config endpoint
    vcfg = director.get("/api/voice/config")
    assert vcfg.status_code == 200, vcfg.text
    cfg_j = vcfg.json()
    flags = cfg_j.get("flags", {})
    assert "voice_enabled" in flags
    assert "allowed_workflows" in flags and len(flags["allowed_workflows"]) > 0

    # 2. Seed 2 give-bags visits + 1 sj_visits visit -> total 3 families served today
    assert director.post(
        "/api/st-josephs/package-batches",
        json={"package_type": "Standard Household Bag", "prepared_qty": 10},
    ).status_code == 200
    for name in ("Voice Family One", "Voice Family Two"):
        r = director.post(
            "/api/st-josephs/give-bags",
            json={"household_name": name, "household_size": 2, "bag_quantity": 1},
        )
        assert r.status_code == 200, r.text

    hh3 = director.post(
        "/api/st-josephs/households",
        json={"primary_contact": "Voice Family Three", "county": "San Bernardino", "zip_code": "92315", "household_size": 3},
    )
    assert hh3.status_code == 200, hh3.text
    vis3 = director.post(
        "/api/st-josephs/visits",
        json={"household_id": hh3.json()["id"], "package_type": "Standard Household Bag", "package_quantity": 1},
    )
    assert vis3.status_code == 200, vis3.text

    # 3. Voice Q&A: "how many families served today?" reflects give-bags + sj_visits (= 3)
    qa_draft = director.post(
        "/api/voice/draft",
        json={"transcript": "how many families served today?", "current_view": "home", "source_mode": "voice"},
    )
    assert qa_draft.status_code == 200, qa_draft.text
    qa_text = str(qa_draft.json())
    assert "3" in qa_text, f"Voice Q&A did not reflect 3 families served today: {qa_text}"

    # 4. Voice draft-and-confirm safety: draft alone MUST NOT mutate inventory; confirm MUST mutate it
    before_corn = _inv_qty(director, "Corn")
    inv_draft = director.post(
        "/api/voice/draft",
        json={"transcript": "add 20 cans of corn to the inventory", "current_view": "inventory", "source_mode": "voice"},
    )
    assert inv_draft.status_code == 200, inv_draft.text
    draft_body = inv_draft.json()
    draft_id = draft_body["draft_id"]
    assert _inv_qty(director, "Corn") == before_corn, "Voice draft mutated inventory before human confirmation!"

    # Unconfirmed attempt must be blocked (400), explicit confirmed=true commits
    unconf = director.post(
        f"/api/voice/draft/{draft_id}/confirm",
        json={"revision": draft_body["revision"], "confirmed": False},
    )
    assert unconf.status_code == 400, f"Expected 400 without explicit confirmation, got {unconf.status_code}: {unconf.text}"
    assert _inv_qty(director, "Corn") == before_corn

    confirm_resp = director.post(
        f"/api/voice/draft/{draft_id}/confirm",
        json={"revision": draft_body["revision"], "confirmed": True},
    )
    assert confirm_resp.status_code == 200, confirm_resp.text
    assert _inv_qty(director, "Corn") == before_corn + 20, "Voice draft confirmation did not commit inventory!"

    # 5. Static CSS touch targets (>= 44px on delivery buttons, .bento-look-btn, inputs, primary buttons)
    css = (ROOT / "static" / "graphite.css").read_text(encoding="utf-8")

    bento_look_match = re.search(r"\.bento-look-btn\{[^}]*min-height:\s*(\d+)px", css)
    assert bento_look_match and int(bento_look_match.group(1)) >= 44, "Missing >=44px min-height on .bento-look-btn"

    inputs_match = re.search(
        r"input:not\(\[type=checkbox\]\):not\(\[type=radio\]\):not\(\[type=hidden\]\),select,textarea\)\{[^}]*min-height:\s*(\d+)px",
        css,
    )
    assert inputs_match and int(inputs_match.group(1)) >= 44, "Missing >=44px min-height on form inputs"

    primary_btn_match = re.search(
        r"button:not\(\.hl-suggest-row\):not\(\.close\),\.btn\)\{[^}]*min-height:\s*(\d+)px",
        css,
    )
    assert primary_btn_match and int(primary_btn_match.group(1)) >= 44, "Missing >=44px min-height on primary buttons"

    row_actions_match = re.search(r"\.simple-row-actions\s*:is\(button,\.btn\)[^{]*\{[^}]*min-height:\s*(\d+)px", css)
    assert row_actions_match and int(row_actions_match.group(1)) >= 44, "Missing >=44px min-height on delivery/row action buttons"

    # 6. Neighbor Pickup uses household <select> dropdown instead of raw numeric ID input
    sj_js = (ROOT / "static" / "st_josephs_ui.js").read_text(encoding="utf-8")
    np_section_start = sj_js.index("async function openNeighborPickupForm()")
    np_section = sj_js[np_section_start : np_section_start + 1500]
    assert '<select name="household_id"' in np_section, "Neighbor Pickup must use a <select name='household_id'> dropdown"
    assert 'type="number" name="household_id"' not in np_section


# =============================================================================
# PILLAR 6: Lost Receipts & Hours of Counting for Reports
# =============================================================================
def test_pillar_6_receipts_ocr_pdfs_and_tefap_grant_pack(audit_env):
    director: _AuthClient = audit_env["director"]
    jpeg_bytes = _make_valid_jpeg_bytes()
    jpeg_b64 = base64.b64encode(jpeg_bytes).decode("ascii")
    jpeg_data_uri = f"data:image/jpeg;base64,{jpeg_b64}"

    # 1. Create expense with valid JPEG receipt photo
    exp1 = director.post(
        "/api/st-josephs/expenses",
        json={
            "vendor": "Mountain Fresh Market",
            "amount": 124.50,
            "category": "Food Purchase",
            "purpose": "Weekly produce restock",
            "receipt_ref": "RCPT-2026-101",
            "receipt_image_data": jpeg_data_uri,
            "review_status": "confirmed",
        },
    )
    assert exp1.status_code == 200, exp1.text
    exp1_id = exp1.json()["id"]

    # Create a second expense and void it
    exp2 = director.post(
        "/api/st-josephs/expenses",
        json={
            "vendor": "Voided Erroneous Mart",
            "amount": 999.99,
            "category": "Supplies",
            "purpose": "Entered in error",
            "receipt_ref": "RCPT-VOID-999",
        },
    )
    assert exp2.status_code == 200, exp2.text
    exp2_id = exp2.json()["id"]

    void_exp = director.post(
        f"/api/st-josephs/expenses/{exp2_id}/void",
        json={"reason": "Duplicate invoice entered by mistake"},
    )
    assert void_exp.status_code == 200, void_exp.text

    # Verify receipt photo is persisted on GET /api/st-josephs/expenses
    exp_list = director.get("/api/st-josephs/expenses")
    assert exp_list.status_code == 200, exp_list.text
    exp1_row = next((e for e in exp_list.json()["expenses"] if e["id"] == exp1_id), None)
    assert exp1_row is not None
    assert exp1_row.get("receipt_image_data") or exp1_row.get("receipt_ref") == "RCPT-2026-101"

    # 2. Receipt OCR upload returns structured draft fields with requires_human_confirmation=True
    ocr = director.post(
        "/api/st-josephs/ai/receipt-ocr-upload",
        json={
            "filename": "market_receipt.jpg",
            "mime_type": "image/jpeg",
            "image_base64": jpeg_data_uri,
            "hint": "Mountain Fresh Market",
        },
    )
    assert ocr.status_code == 200, ocr.text
    ocr_j = ocr.json()
    assert ocr_j["draft"] is True
    assert ocr_j["auto_approved"] is False
    assert ocr_j["requires_human_confirmation"] is True
    assert "category" in ocr_j and "vendor" in ocr_j and "image_ref" in ocr_j

    # 3. Expenses report PDF returns valid PDF bytes AND excludes the voided expense
    exp_pdf = director.get("/api/st-josephs/expenses/report.pdf")
    assert exp_pdf.status_code == 200, exp_pdf.text
    assert "application/pdf" in exp_pdf.headers.get("content-type", "")
    assert exp_pdf.content.startswith(b"%PDF-"), "Expense report is not valid PDF bytes"
    exp_pdf_text = _extract_pdf_text(exp_pdf.content)
    assert "Mountain Fresh Market" in exp_pdf_text or "124.50" in exp_pdf_text
    assert "Voided Erroneous Mart" not in exp_pdf_text, "Voided expense leaked into expenses/report.pdf!"
    assert "999.99" not in exp_pdf_text, "Voided expense amount leaked into expenses/report.pdf!"

    # 4. Board report PDF returns valid PDF bytes
    board_pdf = director.get("/api/reports/board.pdf")
    assert board_pdf.status_code == 200, board_pdf.text
    assert "application/pdf" in board_pdf.headers.get("content-type", "")
    assert board_pdf.content.startswith(b"%PDF-"), "Board report is not valid PDF bytes"

    # 5. Feeding America / US TEFAP grant pack JSON & CSV with exact parity & zero PII
    assert director.post(
        "/api/st-josephs/package-batches",
        json={"package_type": "Standard Household Bag", "prepared_qty": 10},
    ).status_code == 200

    hh1 = director.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Grant Family Alpha",
            "county": "San Bernardino",
            "zip_code": "92315",
            "contact_info": "555-111-2222",
            "household_size": 4,
        },
    )
    assert hh1.status_code == 200, hh1.text
    assert director.post(
        "/api/st-josephs/visits",
        json={"household_id": hh1.json()["id"], "package_type": "Standard Household Bag", "package_quantity": 2},
    ).status_code == 200

    hh2 = director.post(
        "/api/st-josephs/households",
        json={
            "primary_contact": "Grant Family Beta",
            "county": "Riverside",
            "zip_code": "92501",
            "contact_info": "555-333-4444",
            "household_size": 3,
        },
    )
    assert hh2.status_code == 200, hh2.text
    assert director.post(
        "/api/st-josephs/visits",
        json={"household_id": hh2.json()["id"], "package_type": "Standard Household Bag", "package_quantity": 1},
    ).status_code == 200

    # Independently calculated expectations:
    # 2 unique households, 7 individuals, 3 bags, 3 * 15.0 = 45.0 lbs, round(45.0 / 1.2) = 38 meal equivalents
    gp_json_resp = director.get("/api/reports/grant-pack?template=us_tefap")
    assert gp_json_resp.status_code == 200, gp_json_resp.text
    gp_j = gp_json_resp.json()
    assert gp_j["pii_included"] is False
    for pii in ("Grant Family Alpha", "Grant Family Beta", "555-111-2222", "555-333-4444"):
        assert pii not in gp_json_resp.text, f"PII leaked in grant-pack JSON: {pii}"

    m = gp_j["metrics"]
    assert m["unique_households"] == 2
    assert m["total_individuals"] == 7
    assert m["units_distributed"] == 3
    assert m["estimated_pounds_distributed"] == 45.0
    assert m["meal_equivalents"] == 38
    assert m["households_by_county"] == {"San Bernardino": 1, "Riverside": 1}
    assert m["households_by_zip"] == {"92315": 1, "92501": 1}

    gp_csv_resp = director.get("/api/reports/grant-pack.csv?template=us_tefap")
    assert gp_csv_resp.status_code == 200, gp_csv_resp.text
    for pii in ("Grant Family Alpha", "Grant Family Beta", "555-111-2222", "555-333-4444"):
        assert pii not in gp_csv_resp.text, f"PII leaked in grant-pack CSV: {pii}"

    csv_map = _parse_grant_csv(gp_csv_resp.text)
    assert int(csv_map["Unique Households Served"]) == 2
    assert int(csv_map["Total Individuals Served"]) == 7
    assert int(csv_map["Food Bags / Units Distributed"]) == 3
    assert float(csv_map["Estimated Pounds Distributed (lbs)"]) == 45.0
    assert int(csv_map["Feeding America Meal Equivalents"]) == 38
    assert int(csv_map["County: San Bernardino"]) == 1
    assert int(csv_map["County: Riverside"]) == 1
    assert int(csv_map["ZIP: 92315"]) == 1
    assert int(csv_map["ZIP: 92501"]) == 1
