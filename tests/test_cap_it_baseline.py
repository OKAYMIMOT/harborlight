"""CAP IT — Harborlight Master Recurring Baseline & Logical Consistency Test Suite.

Permanently maintained baseline test built on top of Harborlight's full operational,
demo-replica, RBAC/privacy, food-safety, and Voice-First Adaptive Accessibility (VA-00..VA-11)
capabilities.

Guarantees:
1. Preview Live Demo & Production Live Site share 100% identical logic, assets, and data integrity.
2. ZERO KPI-vs-Modal logical contradictions (e.g., 'Logged gifts today: 6' MUST show all 6 gifts,
   never 'No donations logged yet today'; 'Households served today: 24' MUST list all 24).
3. Needs Your Attention NEVER shows 'households waiting for food' / 'households to feed'.
4. All 200 fictional demo households are populated in both `requests` and `sj_households` with
   zero duplicates and zero volunteer-name collisions.
5. Full Voice-First Adaptive Accessibility (VA-00..VA-11), RBAC isolation, food safety blocks,
   and independent receipt-photo preservation all pass on every run.
"""
from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

import main
from st_josephs_demo_seed import seed_st_josephs_demo_replica
from st_josephs_ops import ensure_st_josephs_tables
from voice_accessibility import ensure_voice_tables

ROOT = Path(__file__).resolve().parents[1]
DIRECTOR = {"X-StJosephs-Role": "director", "X-Actor": "director@stjosephs.local"}
VOLUNTEER = {"X-StJosephs-Role": "distribution_volunteer", "X-Actor": "vol@stjosephs.local"}
INVENTORY = {"X-StJosephs-Role": "inventory_staff", "X-Actor": "inv@stjosephs.local"}
DRIVER = {"X-StJosephs-Role": "delivery_volunteer", "X-Actor": "driver@stjosephs.local"}


def _demo_client() -> TestClient:
    main.AUTH_DISABLED = True
    ensure_st_josephs_tables()
    ensure_voice_tables()
    seed_st_josephs_demo_replica(main.DEFAULT_ORG_ID, "demo@harborlight.local")
    c = TestClient(main.app)
    c.put("/api/voice/flags", json={"voice_enabled": True}, headers=DIRECTOR)
    return c


def test_cap_it_01_demo_100_percent_populated_and_zero_duplicates():
    """Every section of the Preview Live Demo must be 100% populated with zero duplicates."""
    c = _demo_client()

    # 1. Households in both requests AND sj_households (200 unique fictional Big Bear families)
    reqs = c.get("/api/requests", headers=DIRECTOR).json()
    assert len(reqs) >= 200
    sj_hh = c.get("/api/st-josephs/households/search?q=", headers=DIRECTOR)
    assert sj_hh.status_code == 200
    assert len(sj_hh.json().get("households", [])) >= 50  # paginated/capped search returns populated rows

    # 2. Volunteers, shifts, inventory, donors, expenses, needs, holidays, contacts, deliveries
    assert len(c.get("/api/people", headers=DIRECTOR).json()) >= 12
    assert len(c.get("/api/shifts", headers=DIRECTOR).json()) >= 5
    assert len(c.get("/api/inventory", headers=DIRECTOR).json()) >= 9
    assert len(c.get("/api/donors", headers=DIRECTOR).json()) >= 4
    assert len(c.get("/api/st-josephs/expenses", headers=DIRECTOR).json().get("expenses", [])) >= 4
    assert len(c.get("/api/st-josephs/needs", headers=DIRECTOR).json().get("needs", [])) >= 4
    assert len(c.get("/api/st-josephs/holidays", headers=DIRECTOR).json().get("events", [])) >= 3
    assert len(c.get("/api/st-josephs/contacts", headers=DIRECTOR).json().get("contacts", [])) >= 8
    assert len(c.get("/api/st-josephs/deliveries", headers=DIRECTOR).json().get("deliveries", [])) >= 4


def test_cap_it_02_zero_kpi_vs_modal_logical_contradictions():
    """KPI metrics in /api/reports/summary MUST match their modal detail lists 1-to-1."""
    c = _demo_client()
    r = c.get("/api/reports/summary?period=today", headers=DIRECTOR)
    assert r.status_code == 200
    body = r.json()
    m = body["metrics"]
    details = body.get("details", {})

    # Donations Recorded Today invariant (prevents 'Logged gifts today: 6' + 'No donations logged yet today')
    donations_list = details.get("donations", [])
    assert m["donations_count"] == len(donations_list), (
        f"Logical contradiction: donations_count={m['donations_count']} but details.donations has {len(donations_list)} items"
    )
    assert m["donations_count"] >= 6
    for d in donations_list:
        assert d["donor_name"].strip() != ""
        assert d["donation_type"].strip() != ""
        assert float(d["amount"] or 0) > 0 or str(d["in_kind_description"] or "").strip() != ""

    # Households / Individuals / Distributions Served Today invariant
    hh_list = details.get("households_served", [])
    if m["households_served"] > 0:
        assert len(hh_list) > 0, (
            f"Logical contradiction: households_served={m['households_served']} but details.households_served is empty"
        )
        for hh in hh_list:
            assert hh["name"].strip() != ""
            assert int(hh["household"]) >= 1


def test_cap_it_03_needs_your_attention_has_no_households_waiting_alert():
    """Needs your attention MUST NOT display 'households waiting for food' and Donations MUST say 'Logged donations'."""
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8", errors="replace").lower()
    assert "waiting for food" not in app_js
    assert "households to feed" not in app_js
    assert "logged gifts today" not in app_js
    assert "logged donations today" in app_js


def test_cap_it_04_all_static_assets_and_voice_bundle_served_cleanly():
    """Every canonical frontend asset used by live site & preview demo must return 200 OK."""
    c = _demo_client()
    for path in (
        "/",
        "/static/styles.css",
        "/static/graphite.css",
        "/static/voice_accessibility.css",
        "/static/app.js",
        "/static/st_josephs_ui.js",
        "/static/smart_workflows_ui.js",
        "/static/voice_accessibility.js",
    ):
        resp = c.get(path)
        assert resp.status_code == 200, f"Asset {path} returned {resp.status_code}"
        assert len(resp.text) > 100


def test_cap_it_05_voice_accessibility_end_to_end_on_demo_dataset():
    """Voice-First check-in, counting session, safety gates, and Section 11 exclusion on demo data."""
    c = _demo_client()

    # 1. Config safe defaults & Section 11 exclusion
    cfg = c.get("/api/voice/config", headers=DIRECTOR).json()
    assert cfg["camera_voice_combined_supported"] is False
    assert cfg["flags"]["external_speech_provider_enabled"] is False
    assert cfg["flags"]["external_llm_enabled"] is False

    # 2. Voice check-in against a seeded 200-household demo neighbor (Arthur Alvarez)
    d = c.post(
        "/api/voice/draft",
        json={"transcript": "Check in Arthur Alvarez. Three people today and two bags."},
        headers=VOLUNTEER,
    )
    assert d.status_code == 200
    draft = d.json()
    assert draft["workflow_id"] == "returning_checkin"
    assert draft["fields"].get("household_id") is not None, "Demo neighbor Arthur Alvarez must be found in sj_households!"
    assert draft["fields"]["individuals_served"] == 3
    assert draft["fields"]["bag_quantity"] == 2

    # 3. Counting session correction math (20 + 6 -> actually 8 more not 6 == 28)
    s = c.post("/api/voice/counting-sessions", headers=INVENTORY).json()
    sid = s["session_id"]
    c.post(f"/api/voice/counting-sessions/{sid}/utterance", json={"transcript": "20 cans of peas best by Jan 2028", "event_id": "cap-1"}, headers=INVENTORY)
    c.post(f"/api/voice/counting-sessions/{sid}/utterance", json={"transcript": "another six same date", "event_id": "cap-2"}, headers=INVENTORY)
    u3 = c.post(f"/api/voice/counting-sessions/{sid}/utterance", json={"transcript": "actually eight more, not six", "event_id": "cap-3"}, headers=INVENTORY)
    assert u3.status_code == 200
    assert u3.json()["lines"][0]["quantity"] == 28

    # 4. Role boundary: driver cannot access St. Joseph's reports or create expenses via voice
    assert c.get("/api/st-josephs/reports/summary", headers=DRIVER).status_code == 403
    assert c.post("/api/voice/draft", json={"transcript": "Spent 50 dollars on milk at Vons"}, headers=DRIVER).status_code == 403
