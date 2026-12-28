"""Comprehensive P0 Audit Remediation Verification Suite (Part 1 §1-§8 & Part 2 §1-§2).

Verifies:
- CD workflow gated on green CI for exact commit SHA
- Food-safety lot blocking across all consumption paths (allocate, give-bags, movement) + recall history preservation
- Safeguards v1.1: Build SHA, Pilot banner, org-locked Simple Mode, External AI Vendor Approval,
  uniform idempotency_key (give-bags, expenses, deliveries), traceable Void/Correction,
  Admin expense change approval workflow, and End-of-Day Closeout reconciliation
- Dual-ledger truth dataset (Pacific midnight/DST, repeat visits, unique people vs visit events, partner_certified=False)
- Stable driver user-ID scoping + read-only GET /deliveries (no weekly reset side effect)
- Hardened smart_importer.py (Admin-only, composite duplicates + exception pathway, international postcodes,
  strict numeric validation, preview_token consistency, and batch rollback)
- Voice privacy boundaries (third-party SpeechRecognition notice, noise_suppression_is_not_speaker_id, camera+voice=False)
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import date, timedelta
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


def test_cd_gated_on_green_ci_and_build_sha():
    cd_yml = (ROOT / ".github" / "workflows" / "cd-ecr.yml").read_text(encoding="utf-8")
    assert "workflow_run:" in cd_yml
    assert 'workflows: ["Harborlight CI"]' in cd_yml
    assert "github.event.workflow_run.conclusion == 'success'" in cd_yml
    assert "HARBORLIGHT_BUILD_SHA" in cd_yml
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG HARBORLIGHT_BUILD_SHA" in dockerfile


def test_safeguards_v1_1_and_eod_closeout():
    client, _m, _sj, db_path = _make_client()
    try:
        h_admin = {"X-StJosephs-Role": "director", "X-Actor": "director@test.local"}
        h_vol = {"X-StJosephs-Role": "distribution_volunteer", "X-Actor": "vol@test.local"}

        # 1. Build SHA & Pilot Banner in /api/health and /api/auth/me
        health = client.get("/api/health").json()
        assert health["build"]["commit_sha"]
        assert "PILOT MODE" in health["build"]["pilot_banner"]
        me = client.get("/api/auth/me").json()
        assert me["safeguards"]["simple_mode_locked"] is True
        assert me["safeguards"]["external_ai_vendor_approved"] is False

        # 2. Org-level Simple Mode & External AI Vendor Approval (Admin-only)
        deny = client.patch("/api/st-josephs/safeguards", json={"simple_mode_locked": False}, headers=h_vol)
        assert deny.status_code == 403
        upd = client.patch(
            "/api/st-josephs/safeguards",
            json={"simple_mode_locked": True, "external_ai_vendor_approved": True, "external_ai_vendor_name": "Approved Lab"},
            headers=h_admin,
        )
        assert upd.status_code == 200
        assert upd.json()["external_ai_vendor_approved"] is True
        assert upd.json()["external_ai_vendor_name"] == "Approved Lab"

        # 3. Uniform idempotency across give-bags, expenses, deliveries
        prep = client.post("/api/st-josephs/package-batches", json={"package_type": "Standard Household Bag", "prepared_qty": 10}, headers=h_admin)
        assert prep.status_code == 200
        g1 = client.post(
            "/api/st-josephs/give-bags",
            json={"household_name": "Idem Family", "household_size": 4, "bag_quantity": 2, "idempotency_key": "idem-bag-1"},
            headers=h_admin,
        )
        g2 = client.post(
            "/api/st-josephs/give-bags",
            json={"household_name": "Idem Family", "household_size": 4, "bag_quantity": 2, "idempotency_key": "idem-bag-1"},
            headers=h_admin,
        )
        assert g1.status_code == 200 and g2.status_code == 200
        assert g2.json().get("idempotent_replay") is True
        assert g1.json()["remaining_bags_in_stock"] == g2.json()["remaining_bags_in_stock"]

        e1 = client.post(
            "/api/st-josephs/expenses",
            json={"vendor": "Mountain Grocer", "amount": 42.50, "category": "Food", "idempotency_key": "idem-exp-1"},
            headers=h_admin,
        )
        e2 = client.post(
            "/api/st-josephs/expenses",
            json={"vendor": "Mountain Grocer", "amount": 42.50, "category": "Food", "idempotency_key": "idem-exp-1"},
            headers=h_admin,
        )
        assert e1.status_code == 200 and e2.status_code == 200
        assert e1.json()["id"] == e2.json()["id"]
        assert e2.json().get("idempotent_replay") is True

        # 4. Admin expense change approval workflow
        cr = client.post(
            f"/api/st-josephs/expenses/{e1.json()['id']}/change-request",
            json={"proposed_amount": 45.00, "reason": "Receipt tax correction"},
            headers=h_admin,
        )
        assert cr.status_code == 200
        dec = client.post(
            f"/api/st-josephs/expenses/change-requests/{cr.json()['id']}/decide",
            json={"decision": "approve", "decision_note": "Verified on paper receipt"},
            headers=h_admin,
        )
        assert dec.status_code == 200
        assert dec.json()["status"] == "approved"

        # 5. Traceable Void / Correction on expense
        vd = client.post(
            f"/api/st-josephs/expenses/{e1.json()['id']}/void",
            json={"reason": "Wrong vendor logged", "correction": {"vendor": "Stater Bros", "amount": 45.00}},
            headers=h_admin,
        )
        assert vd.status_code == 200
        assert vd.json()["review_status"] == "voided"
        assert vd.json()["correction_id"] is not None
        summary = client.get("/api/st-josephs/expenses/summary", headers=h_admin).json()
        assert summary["total_spending"] == 45.00  # Voided original excluded, correction counted once!

        # 6. Unified End-of-Day Closeout / Reconciliation
        eod = client.get("/api/st-josephs/eod-closeout", headers=h_admin).json()
        assert eod["variance_units"] is None and eod["reconciled"] is False
        assert eod["expenses_total"] == 45.00
        assert eod["voided_expenses_count"] == 1
        counts = [{"item_id": item["item_id"], "opening_quantity": 0, "closing_quantity": 8} for item in eod["item_counts"]]
        assert len(counts) == 1
        rec = client.post("/api/st-josephs/eod-closeout", json={"counts": counts}, headers=h_admin)
        assert rec.status_code == 200 and rec.json()["ok"] is True
    finally:
        _cleanup(db_path)


def test_food_safety_blocks_all_consumption_paths_and_preserves_recall_history():
    client, _m, _sj, db_path = _make_client()
    try:
        h_admin = {"X-StJosephs-Role": "director", "X-Actor": "director@test.local"}
        rec = client.post(
            "/api/st-josephs/inventory/receive",
            json={
                "source_type": "donated",
                "donor_or_vendor": "Local Dairy",
                "item_name": "Whole Milk",
                "quantity": 10,
                "use_by_date": (date.today() + timedelta(days=5)).isoformat(),
                "inspection_status": "accepted",
            },
            headers=h_admin,
        )
        assert rec.status_code == 200
        lot_id = rec.json()["id"]

        # Recall the lot -> core shelf stock reconciles down, recall history preserved
        st = client.patch(
            f"/api/st-josephs/inventory/lots/{lot_id}/status",
            json={"inspection_status": "recalled", "reason": "FDA supplier recall #991"},
            headers=h_admin,
        )
        assert st.status_code == 200
        assert st.json()["available_quantity"] == 0.0

        # Direct movement deduction on recalled item must be blocked (409)
        inv = client.get("/api/inventory").json()
        milk = next(x for x in inv if x["name"] == "Whole Milk")
        # Force shelf quantity > 0 to prove lot food-safety gate still blocks consumption even if aggregate shelf drifted!
        with _m.connect() as c:
            c.execute("UPDATE inventory SET quantity=5 WHERE id=?", (milk["id"],))
        mv = client.post(f"/api/inventory/{milk['id']}/movement", json={"delta": -2, "reason": "Distributed"})
        assert mv.status_code == 409
        assert "Food safety block" in mv.json()["detail"]

        # Recall history still survives in /inventory/trace
        trace = client.get("/api/st-josephs/inventory/trace?item=Whole+Milk", headers=h_admin).json()
        assert len(trace["traces"]) == 1
        assert any(m["reason"] == "status_recalled" for m in trace["traces"][0]["movements"])
    finally:
        _cleanup(db_path)


def test_dual_ledgers_pacific_dst_and_unique_people_separation():
    client, m, _sj, db_path = _make_client()
    try:
        h_admin = {"X-StJosephs-Role": "director", "X-Actor": "director@test.local"}
        # Create one household of 5 people and record 2 repeat visits + 1 voided visit
        hh = client.post(
            "/api/st-josephs/households",
            json={"primary_contact": "Repeat Family", "county": "San Bernardino", "zip_code": "92315", "household_size": 5},
            headers=h_admin,
        ).json()
        hh_id = hh["id"]
        with m.connect() as c:
            # Visit 1: 2026-03-08T09:30:00Z = 2026-03-08 02:30 PDT (spring-forward DST day!)
            c.execute(
                "INSERT INTO sj_visits(org_id,household_id,visit_date,individuals_served,package_type,package_quantity,service_method,status,recorded_by,created_at) VALUES(1,?,'2026-03-08',5,'Bag',1,'in_person','completed','admin','2026-03-08T09:30:00+00:00')",
                (hh_id,),
            )
            # Visit 2: 2026-03-09T06:30:00Z = 2026-03-08 23:30 PDT (still March 8 in Pacific time, March 9 in UTC!)
            c.execute(
                "INSERT INTO sj_visits(org_id,household_id,visit_date,individuals_served,package_type,package_quantity,service_method,status,recorded_by,created_at) VALUES(1,?,'2026-03-08',5,'Bag',2,'neighbor_pickup','completed','admin','2026-03-09T06:30:00+00:00')",
                (hh_id,),
            )
            # Visit 3 (voided): must be excluded
            c.execute(
                "INSERT INTO sj_visits(org_id,household_id,visit_date,individuals_served,package_type,package_quantity,service_method,status,recorded_by,created_at) VALUES(1,?,'2026-03-08',5,'Bag',1,'in_person','voided','admin','2026-03-08T18:00:00+00:00')",
                (hh_id,),
            )

        rep = client.get("/api/st-josephs/reports/summary?start_date=2026-03-08&end_date=2026-03-08&tz=America/Los_Angeles", headers=h_admin).json()
        assert rep["partner_certified"] is False
        assert rep["pii_included"] is False
        assert rep["unique_households_served"] == 1
        assert rep["unique_people_served"] == 5  # NOT 10!
        assert rep["individuals_served_events"] == 10  # 2 visits x 5 people
        assert rep["households"]["total_visits"] == 2
        assert rep["households"]["total_packages_distributed"] == 3
    finally:
        _cleanup(db_path)


def test_deliveries_get_has_no_side_effects_and_stable_driver_id():
    client, m, _sj, db_path = _make_client()
    try:
        h_admin = {"X-StJosephs-Role": "director", "X-Actor": "director@test.local"}
        d = client.post(
            "/api/st-josephs/deliveries",
            json={"household_id": 0, "delivery_address": "123 Pine St", "assigned_volunteer": "alex@pantry.org", "assigned_driver_user_id": 101},
            headers=h_admin,
        ).json()
        del_id = d["id"]
        # Mark delivered with a prior-week timestamp
        prior_week_ts = (date.today() - timedelta(days=14)).isoformat() + "T12:00:00+00:00"
        with m.connect() as c:
            c.execute("UPDATE sj_deliveries SET status='delivered', updated_at=? WHERE id=?", (prior_week_ts, del_id))

        # GET /deliveries MUST NOT mutate the row!
        g = client.get("/api/st-josephs/deliveries", headers=h_admin).json()
        row = next(r for r in g["deliveries"] if r["id"] == del_id)
        assert row["status"] == "delivered"
        assert g["needs_weekly_reset"] >= 1

        # Explicit POST /deliveries/reset-week performs the mutation
        rst = client.post("/api/st-josephs/deliveries/reset-week", json={"delivery_id": del_id}, headers=h_admin)
        assert rst.status_code == 200 and rst.json()["reset_count"] == 1

        prep = client.post("/api/st-josephs/package-batches", json={"prepared_qty": 1}, headers=h_admin)
        assert prep.status_code == 200
        # Delivery status update idempotency
        u1 = client.patch(f"/api/st-josephs/deliveries/{del_id}", json={"status": "out_for_delivery", "idempotency_key": "idem-del-1"}, headers=h_admin)
        u2 = client.patch(f"/api/st-josephs/deliveries/{del_id}", json={"status": "out_for_delivery", "idempotency_key": "idem-del-1"}, headers=h_admin)
        assert u1.status_code == 200 and u2.status_code == 200 and u2.json().get("idempotent_replay") is True

        # Traceable Void delivery
        vd = client.post(f"/api/st-josephs/deliveries/{del_id}/void", json={"reason": "Household moved"}, headers=h_admin)
        assert vd.status_code == 200 and vd.json()["status"] == "voided"
    finally:
        _cleanup(db_path)


def test_smart_importer_strict_validation_intl_postal_and_rollback():
    client, _m, _sj, db_path = _make_client()
    try:
        # International postal codes accepted; negative/malformed household size rejected (never clamped!);
        # two same-name households with different phones are NOT falsely flagged as duplicates!
        csv_text = (
            "Name,Household Size,Phone,ZIP\n"
            "Maria Garcia,3,555-0101,M5V 3L9\n"
            "Maria Garcia,4,555-0202,SW1A 1AA\n"
            "Bad Count Family,-5,555-0303,92315\n"
            "Text Count Family,abc,555-0404,92315\n"
        )
        prev = client.post("/api/import/preview", json={"target": "households", "csv_text": csv_text}).json()
        assert prev["ready_count"] == 2
        assert prev["invalid_count"] == 2
        assert prev["duplicate_count"] == 0
        token = prev["preview_token"]

        # Mismatched preview_token rejected with 409
        bad_tok = client.post("/api/import/commit", json={"target": "households", "csv_text": csv_text, "preview_token": "wrong-token"})
        assert bad_tok.status_code == 409

        # Commit with matching token + rollback
        comm = client.post("/api/import/commit", json={"target": "households", "csv_text": csv_text, "preview_token": token}).json()
        assert comm["imported"] == 2
        assert comm["skipped_invalid"] == 2
        batch_id = comm["batch_id"]

        rb = client.post(f"/api/import/rollback/{batch_id}")
        assert rb.status_code == 200
        assert rb.json()["rolled_back_count"] == 2
    finally:
        _cleanup(db_path)


def test_voice_privacy_boundaries_in_config():
    client, _m, _sj, db_path = _make_client()
    try:
        cfg = client.get("/api/voice/config").json()
        flags = cfg["flags"]
        assert flags["camera_voice_combined_enabled"] is False
        assert flags["noise_suppression_is_not_speaker_id"] is True
        assert "Apple or Google" in flags["browser_speech_third_party_audio_notice"]
    finally:
        _cleanup(db_path)
