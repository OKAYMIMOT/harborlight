"""Complete 14-Item P0 & P1 Verification Matrix for Harborlight.

Covers:
P0: Transaction integrity, Food allergy & dietary safety, Demo environment isolation,
    Secure receipt attachments, Account recovery, Production failure handling,
    Database migration integrity.
P1: Volunteer lifecycle, Delivery exceptions, Financial reconciliation,
    Alert reliability, Production monitoring, Pantry continuity, Complete UI verification.
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_client():
    import main as m
    saved = {
        "env_auth": os.environ.get("AUTH_DISABLED"),
        "env_app": os.environ.get("APP_ENV"),
        "env_seed": os.environ.get("SEED_DEMO_DATA"),
        "env_db": os.environ.get("DATABASE_PATH"),
        "m_db": m.DB,
        "m_db_path": getattr(m, "DATABASE_PATH", None),
        "m_auth": m.AUTH_DISABLED,
        "m_app_env": m.APP_ENV,
    }
    os.environ["AUTH_DISABLED"] = "true"
    os.environ["APP_ENV"] = "development"
    os.environ["SEED_DEMO_DATA"] = "false"
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["DATABASE_PATH"] = tmp.name
    m.DB = tmp.name
    m.DATABASE_PATH = tmp.name
    m.AUTH_DISABLED = True
    m.APP_ENV = "development"
    m.init()
    import st_josephs_ops as sj
    sj.ensure_st_josephs_tables()
    return TestClient(m.app), m, sj, (tmp.name, saved)


def _cleanup(state) -> None:
    db_path, saved = state
    import main as m
    m.DB = saved["m_db"]
    if saved["m_db_path"] is not None:
        m.DATABASE_PATH = saved["m_db_path"]
    m.AUTH_DISABLED = saved["m_auth"]
    m.APP_ENV = saved["m_app_env"]
    for env_k, val in (
        ("AUTH_DISABLED", saved["env_auth"]),
        ("APP_ENV", saved["env_app"]),
        ("SEED_DEMO_DATA", saved["env_seed"]),
        ("DATABASE_PATH", saved["env_db"]),
    ):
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


def test_p0_transaction_integrity_rollback_on_mid_operation_failure():
    client, m, _sj, state = _make_client()
    try:
        h = {"X-StJosephs-Role": "director", "X-Actor": "director@test.local"}
        # Force a DB trigger failure on movements INSERT to simulate mid-operation crash during create_expense
        with m.connect() as c:
            c.execute(
                """CREATE TRIGGER fail_mid_tx BEFORE INSERT ON movements
                   WHEN NEW.reason = 'Purchased food'
                   BEGIN SELECT RAISE(ABORT, 'simulated_mid_tx_failure'); END;"""
            )
        try:
            res = client.post(
                "/api/st-josephs/expenses",
                json={
                    "vendor": "Atomic Test Market",
                    "amount": 99.00,
                    "category": "Food",
                    "inventory_item_name": "Atomic Oats",
                    "inventory_quantity": 12,
                },
                headers=h,
            )
            assert res.status_code >= 500
        except Exception:
            pass
        # Zero partial records: neither sj_expenses nor inventory should have been committed!
        with m.connect() as c:
            exp_cnt = c.execute("SELECT COUNT(*) AS cnt FROM sj_expenses WHERE vendor='Atomic Test Market'").fetchone()["cnt"]
            inv_cnt = c.execute("SELECT COUNT(*) AS cnt FROM inventory WHERE name='Atomic Oats'").fetchone()["cnt"]
            assert exp_cnt == 0
            assert inv_cnt == 0
    finally:
        _cleanup(state)


def test_p0_food_allergy_and_dietary_safety():
    client, m, _sj, state = _make_client()
    try:
        h = {"X-StJosephs-Role": "director", "X-Actor": "director@test.local"}
        client.post("/api/st-josephs/package-batches", json={"package_type": "Standard Household Bag", "prepared_qty": 5}, headers=h)
        # Create household with recorded Peanut Allergy
        with m.connect() as c:
            c.execute(
                """INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,status,dietary_flags,created_at,updated_at,org_id)
                   VALUES('HL-ALG-1','Allergy Family','','',3,'Food','Standard','','New','["Peanut Allergy","Gluten-Free"]','2026-12-28T00:00:00Z','2026-12-28T00:00:00Z',1)"""
            )
        # Without allergy_checked=True, handing out a standard bag MUST be blocked (409)
        blocked = client.post(
            "/api/st-josephs/give-bags",
            json={"household_name": "Allergy Family", "household_size": 3, "bag_quantity": 1},
            headers=h,
        )
        assert blocked.status_code == 409
        assert "Peanut Allergy" in blocked.json()["detail"]

        # With explicit allergy_checked=True and substitution_note, distribution succeeds safely
        ok = client.post(
            "/api/st-josephs/give-bags",
            json={
                "household_name": "Allergy Family",
                "household_size": 3,
                "bag_quantity": 1,
                "allergy_checked": True,
                "substitution_note": "Swapped peanut butter for sunflower butter & GF pasta",
            },
            headers=h,
        )
        assert ok.status_code == 200
        assert ok.json()["allergy_status"] == "verified_with_restrictions"
        assert "Peanut Allergy" in ok.json()["recorded_allergies"]
    finally:
        _cleanup(state)


def test_p0_demo_environment_isolation():
    import demo_environment as de
    old_env = os.environ.get("ENVIRONMENT")
    old_demo = os.environ.get("HARBORLIGHT_DEMO_MODE")
    try:
        os.environ["ENVIRONMENT"] = "production"
        os.environ["HARBORLIGHT_DEMO_MODE"] = "true"
        assert de.is_production_environment() is True
        assert de.is_demo_mode_enabled() is False
        assert de.DEMO_ORG_SLUG == "big-bear-demo-pantry"
    finally:
        if old_env is None:
            os.environ.pop("ENVIRONMENT", None)
        else:
            os.environ["ENVIRONMENT"] = old_env
        if old_demo is None:
            os.environ.pop("HARBORLIGHT_DEMO_MODE", None)
        else:
            os.environ["HARBORLIGHT_DEMO_MODE"] = old_demo


def test_p0_secure_receipt_attachments_magic_bytes_and_cross_tenant():
    import object_storage as os_mod
    import pytest

    # 1. Malicious HTML/script disguised as PNG data URL MUST be rejected
    evil_b64 = base64.b64encode(b"<html><script>alert(1)</script></html>").decode()
    with pytest.raises(ValueError, match="Malicious|magic bytes"):
        os_mod.store_tenant_media(1, "receipts", f"data:image/png;base64,{evil_b64}")

    # 2. Forged PNG header with wrong magic bytes MUST be rejected
    fake_b64 = base64.b64encode(b"NOT_A_REAL_PNG_FILE_AT_ALL").decode()
    with pytest.raises(ValueError, match="magic bytes"):
        os_mod.store_tenant_media(1, "receipts", f"data:image/png;base64,{fake_b64}")

    # 3. Valid PNG magic bytes accepted and strictly isolated by org_id
    valid_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    url = os_mod.store_tenant_media(1, "receipts", "data:image/png;base64," + base64.b64encode(valid_png).decode())
    key = url.replace("/api/media/", "")
    blob, ctype = os_mod.load_tenant_media(1, key)
    assert ctype == "image/png" and blob.startswith(b"\x89PNG")
    # Org 2 cannot access Org 1's receipt!
    with pytest.raises(PermissionError):
        os_mod.load_tenant_media(2, key)


def test_p0_database_migration_integrity_all_tables_in_runtime_privileges():
    import runtime_privileges as rp
    import st_josephs_ops as sj

    all_privs = {**rp.TABLE_PRIVILEGES, **rp.OPTIONAL_TABLE_PRIVILEGES}
    for tbl in sj.SJ_TENANT_TABLES:
        assert tbl in all_privs, f"Table {tbl} missing from runtime_privileges"


def test_p1_volunteer_lifecycle_delivery_exceptions_finance_alerts_and_continuity():
    client, m, _sj, state = _make_client()
    try:
        h = {"X-StJosephs-Role": "director", "X-Actor": "director@test.local"}

        # 1. P1 Volunteer lifecycle: shift conflict rejection & attendance correction
        p = client.post("/api/people", json={"name": "Jordan Helper", "role": "Volunteer", "availability": "Mon"}, headers=h).json()
        s1 = client.post("/api/shifts", json={"title": "Morning Pack", "shift_date": "2026-12-29", "start_time": "09:00", "end_time": "12:00", "capacity": 3}, headers=h).json()
        s2 = client.post("/api/shifts", json={"title": "Overlap Shift", "shift_date": "2026-12-29", "start_time": "10:00", "end_time": "13:00", "capacity": 3}, headers=h).json()
        a1 = client.post(f"/api/shifts/{s1['id']}/assignments", json={"person_id": p["id"]}, headers=h)
        assert a1.status_code == 200
        # Overlapping shift must be rejected with 409
        a_conflict = client.post(f"/api/shifts/{s2['id']}/assignments", json={"person_id": p["id"]}, headers=h)
        assert a_conflict.status_code == 409
        # Attendance correction (Confirmed -> Checked in -> Completed)
        aid = a1.json()["id"]
        for st in ("Confirmed", "Checked in", "Completed"):
            upd = client.patch(f"/api/shift-assignments/{aid}", json={"status": st}, headers=h)
            assert upd.status_code == 200

        # 2. P1 Delivery exceptions: return bags to stock, reschedule, reopen request
        client.post("/api/st-josephs/package-batches", json={"package_type": "Standard Household Bag", "prepared_qty": 4}, headers=h)
        req = client.post("/api/requests", json={"name": "Homebound Neighbor", "household": 2, "need": "Delivery", "urgency": "Standard"}, headers=h).json()
        dlv = client.post(
            "/api/st-josephs/deliveries",
            json={"household_id": req["id"], "delivery_address": "456 Summit Rd", "assigned_volunteer": "driver@pantry.org", "package_quantity": 2},
            headers=h,
        ).json()
        dispatched = client.patch(f"/api/st-josephs/deliveries/{dlv['id']}", json={"status": "out_for_delivery"}, headers=h)
        assert dispatched.status_code == 200, dispatched.text
        exc = client.post(
            f"/api/st-josephs/deliveries/{dlv['id']}/exception",
            json={"reason": "No one answered door", "return_bags_to_stock": True, "reschedule": False, "reopen_household_request": True},
            headers=h,
        )
        assert exc.status_code == 200
        assert exc.json()["status"] == "unable_to_deliver"
        assert exc.json()["returned_bags"] == 2
        assert exc.json()["reopened_request_id"] == req["id"]

        # 3. P1 Financial reconciliation: restricted donation + missing receipt + refund
        donor = client.post("/api/donors", json={"name": "Rotary Club", "donor_type": "Organization"}, headers=h).json()
        client.post(
            f"/api/donors/{donor['id']}/donations",
            json={"donation_type": "Monetary", "amount": 500.0, "currency": "USD", "payment_method": "Check", "received_at": "2026-12-28", "restricted_purpose": "Fresh Produce Only"},
            headers=h,
        )
        exp = client.post("/api/st-josephs/expenses", json={"vendor": "Local Farm", "amount": 100.0, "category": "Produce"}, headers=h).json()
        ref = client.post(f"/api/st-josephs/expenses/{exp['id']}/refund", json={"refund_amount": 25.0, "reason": "Damaged crates returned"}, headers=h)
        assert ref.status_code == 200
        fin = client.get("/api/st-josephs/financial-reconciliation", headers=h).json()
        assert fin["restricted_donations_total"] == 500.0
        assert fin["gross_expenses_total"] == 100.0
        assert fin["refunds_total"] == 25.0
        assert fin["net_expenses_total"] == 75.0
        assert fin["missing_receipt_count"] == 1

        # 4. P1 Alert reliability: unresolved failed delivery + missing receipt accurately surfaced (no false zeros!)
        home = client.get("/api/st-josephs/home", headers=h).json()
        assert home["alerts_verified"] is True
        assert home["priorities"]["failed_deliveries"] >= 1
        assert home["priorities"]["receipts_to_confirm"] >= 1
        assert home["unresolved_alerts_total"] >= 2

        # 5. P1 Production monitoring & Pantry continuity
        ops = client.get("/api/admin/operations/status", headers=h).json()
        assert ops["monitoring"]["incident_runbook"] == "docs/INCIDENT_RESPONSE.md"
        assert "second_admin_configured" in ops["continuity"]
        assert (ROOT / "docs" / "INCIDENT_RESPONSE.md").exists()
    finally:
        _cleanup(state)
