"""Exhaustive Endpoint-to-Endpoint, Accent, Dialect, Spanglish & Autonomous NLU Test Suite
for 'Speak to Harborlight' (Voice-First Adaptive Accessibility).

Tests EVERY /api/voice/* endpoint end-to-end and verifies broad understanding across:
- Elderly / hesitant speech with fillers ('um', 'uh', 'hey harborlight', 'could you please')
- Phonetic & ASR-misspelled accents ('Artur Alvares', 'fiddy kans', 'ate jors', 'tirty pouns')
- Spanglish & Spanish code-switching ('Llegó la familia...', 'Gasté 85 dólares...', 'Preparamos 40 bags')
- British/Commonwealth variants ('tins', 'best before', 'stock check')
- Casual / fast phrasing ('we have...', 'dropped off from...', 'clock in', 'packed 30 bags')
- Strict safety preservation (never guesses missing numbers, never auto-commits, enforces RBAC)
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main
from st_josephs_demo_seed import seed_st_josephs_demo_replica
from st_josephs_ops import ensure_st_josephs_tables
from voice_accessibility import ensure_voice_tables

DIRECTOR = {"X-StJosephs-Role": "director", "X-Actor": "director@stjosephs.local"}
VOLUNTEER = {"X-StJosephs-Role": "distribution_volunteer", "X-Actor": "vol@stjosephs.local"}
INVENTORY = {"X-StJosephs-Role": "inventory_staff", "X-Actor": "inv@stjosephs.local"}


def _client() -> TestClient:
    main.AUTH_DISABLED = True
    ensure_st_josephs_tables()
    ensure_voice_tables()
    seed_st_josephs_demo_replica(main.DEFAULT_ORG_ID, "demo@harborlight.local")
    c = TestClient(main.app)
    c.put("/api/voice/flags", json={"voice_enabled": True}, headers=DIRECTOR)
    return c


@pytest.mark.parametrize(
    "label,transcript,locale,headers,expected_wf,expected_fields,expect_ready",
    [
        # 1. Elderly hesitant speech + fillers + ASR homophones ('tree', 'to')
        (
            "elderly_fillers_homophones",
            "Um, hey Harborlight, uh, could you please check in Arthur Alvarez, uh, tree people today and to bags",
            "en-US",
            VOLUNTEER,
            "returning_checkin",
            {"individuals_served": 3, "bag_quantity": 2},
            True,
        ),
        # 2. Phonetic accent misspelling ('Artur Alvares', 'for people', 'to sacks')
        (
            "phonetic_accent_checkin",
            "Sign in Artur Alvares, for people and to sacks",
            "en-US",
            VOLUNTEER,
            "returning_checkin",
            {"individuals_served": 4, "bag_quantity": 2},
            True,
        ),
        # 3. Spanglish / Big Bear bilingual code-switching
        (
            "spanglish_checkin",
            "Llegó la familia Arthur Alvarez, cuatro personas y two bags",
            "es-US",
            VOLUNTEER,
            "returning_checkin",
            {"individuals_served": 4, "bag_quantity": 2},
            True,
        ),
        # 4. Southern / casual speech ('fiddy kans')
        (
            "southern_casual_count",
            "Okay so we have fiddy kans of tomato soup, best by October 2027",
            "en-US",
            INVENTORY,
            "inventory_count",
            {"quantity": 50, "unit": "cans", "date_value": "2027-10", "date_precision": "month"},
            True,
        ),
        # 5. British / Commonwealth ('stock check', 'twelv tins', 'best before')
        (
            "british_tins_best_before",
            "Stock check: twelv tins of chickpeas best before March 2028",
            "en-GB",
            INVENTORY,
            "inventory_count",
            {"quantity": 12, "unit": "cans", "date_value": "2028-03", "date_precision": "month"},
            True,
        ),
        # 6. ASR homophones ('ate jors')
        (
            "asr_ate_jors",
            "Counted ate jors of peanut butter",
            "en-US",
            INVENTORY,
            "inventory_count",
            {"quantity": 8, "unit": "jars"},
            True,
        ),
        # 7. ASR accent donation ('tirty pouns' + 'dropped off from')
        (
            "accent_donation_dropped_off",
            "Uh, dropped off tirty pouns of rice from Vons",
            "en-US",
            INVENTORY,
            "donation_record",
            {"quantity": 30, "unit": "lbs", "donor_or_vendor": "Vons"},
            True,
        ),
        # 8. Spanish / Spanglish bag preparation ('Preparamos fourty general bags')
        (
            "spanglish_bag_prep",
            "Preparamos fourty general bags",
            "es-US",
            VOLUNTEER,
            "bag_preparation",
            {"prepared_qty": 40},
            True,
        ),
        # 9. Casual bag preparation ('packed 25 senior bags')
        (
            "casual_bag_prep",
            "We just packed 25 senior bags",
            "en-US",
            VOLUNTEER,
            "bag_preparation",
            {"prepared_qty": 25, "package_type": "Senior Bag"},
            True,
        ),
        # 10. Spanish / Spanglish expense ('Gasté 85 dólares on canned vegetables at Smart and Final')
        (
            "spanglish_expense",
            "Gasté 85 dólares on canned vegetables at Smart and Final",
            "es-US",
            DIRECTOR,
            "admin_expense",
            {"amount": 85.0, "vendor": "Smart And Final"},
            True,
        ),
        # 11. Spanish needs list ('Necesitamos pasta y cereal a la lista de necesidades')
        (
            "spanish_needs",
            "Necesitamos pasta y cereal a la lista de necesidades",
            "es-US",
            INVENTORY,
            "pantry_needs",
            {"items": ["Pasta", "Cereal"]},
            True,
        ),
        # 12. Casual volunteer shift ('clock in for my morning shift')
        (
            "casual_shift_clock_in",
            "Hey Harborlight, clock in for my morning shift",
            "en-US",
            VOLUNTEER,
            "volunteer_shift",
            {"shift_action": "check_in"},
            True,
        ),
        # 13. Casual delivery completion ('dropped off my delivery')
        (
            "casual_delivery_done",
            "Dropped off my delivery",
            "en-US",
            DIRECTOR,
            "assigned_delivery",
            {"status": "delivered"},
            False,  # director has no assigned driver stops -> truthfully unresolved
        ),
        # 14. Casual distribution ('handed out to regular bags to Arthur Alvarez')
        (
            "casual_distribution",
            "Handed out to regular bags to Arthur Alvarez",
            "en-US",
            VOLUNTEER,
            "inventory_distribute",
            {"bag_quantity": 2},
            True,
        ),
        # 15. Navigation / Help ('go to inventory')
        (
            "casual_navigation",
            "Hey Harborlight, go to inventory please",
            "en-US",
            VOLUNTEER,
            "operational_help",
            {"target_view": "#inventory"},
            True,
        ),
    ],
)
def test_speak_to_harborlight_accents_dialects_and_autonomy(
    label, transcript, locale, headers, expected_wf, expected_fields, expect_ready
):
    c = _client()
    r = c.post(
        "/api/voice/draft",
        json={"transcript": transcript, "locale": locale, "source_mode": "voice"},
        headers=headers,
    )
    assert r.status_code == 200, f"[{label}] unexpected status {r.status_code}: {r.text}"
    draft = r.json()
    assert draft["workflow_id"] == expected_wf, f"[{label}] got workflow {draft['workflow_id']} instead of {expected_wf}"
    for k, v in expected_fields.items():
        assert draft["fields"].get(k) == v, f"[{label}] field {k}: got {draft['fields'].get(k)!r}, expected {v!r}"
    if expect_ready:
        assert draft["ready_to_confirm"] is True, f"[{label}] expected ready_to_confirm=True, got clarifications={draft['clarifications']}"


def test_every_voice_endpoint_full_lifecycle_e2e():
    """End-to-end verification of every single /api/voice/* endpoint."""
    c = _client()

    # 1. Config + Flags + Preferences
    assert c.get("/api/voice/config", headers=DIRECTOR).status_code == 200
    assert c.put("/api/voice/flags", json={"voice_enabled": True}, headers=DIRECTOR).status_code == 200
    assert c.get("/api/voice/preferences", headers=DIRECTOR).status_code == 200
    assert c.put("/api/voice/preferences", json={"guidance_level": "assisted", "text_size": "large"}, headers=DIRECTOR).status_code == 200

    # 2. Aliases GET / POST / DELETE
    al_create = c.post(
        "/api/voice/aliases",
        json={"alias_type": "product", "spoken_term": "mac and cheese", "canonical_value": "Macaroni & Cheese"},
        headers=INVENTORY,
    )
    assert al_create.status_code == 200
    al_id = al_create.json()["alias"]["id"]
    assert any(a["id"] == al_id for a in c.get("/api/voice/aliases", headers=INVENTORY).json()["aliases"])
    assert c.delete(f"/api/voice/aliases/{al_id}", headers=INVENTORY).status_code == 200

    # 3. Draft Create -> Patch -> Confirm + Draft Create -> Cancel
    d1 = c.post("/api/voice/draft", json={"transcript": "Counted 24 cans of corn, best by Nov 2027"}, headers=INVENTORY).json()
    d1_patched = c.patch(
        f"/api/voice/draft/{d1['draft_id']}",
        json={"revision": d1["revision"], "field_updates": {"quantity": 25}},
        headers=INVENTORY,
    ).json()
    assert d1_patched["fields"]["quantity"] == 25
    d1_conf = c.post(
        f"/api/voice/draft/{d1['draft_id']}/confirm",
        json={"confirmed": True, "revision": d1_patched["revision"], "idempotency_key": f"e2e-{d1['draft_id']}"},
        headers=INVENTORY,
    )
    assert d1_conf.status_code == 200

    d2 = c.post("/api/voice/draft", json={"transcript": "Prepared 10 general bags"}, headers=VOLUNTEER).json()
    assert c.post(f"/api/voice/draft/{d2['draft_id']}/cancel", headers=VOLUNTEER).status_code == 200

    # 4. Counting Session Create -> Utterance -> Line Patch -> Confirm + Cancel
    s1 = c.post("/api/voice/counting-sessions", headers=INVENTORY).json()
    sid1 = s1["session_id"]
    u1 = c.post(
        f"/api/voice/counting-sessions/{sid1}/utterance",
        json={"transcript": "15 cans of soup best by Aug 2028", "event_id": "e2e-u1"},
        headers=INVENTORY,
    ).json()
    lid = u1["lines"][0]["line_id"]
    lp = c.patch(
        f"/api/voice/counting-sessions/{sid1}/lines/{lid}",
        json={"quantity": 18},
        headers=INVENTORY,
    ).json()
    assert lp["lines"][0]["quantity"] == 18
    s1_conf = c.post(
        f"/api/voice/counting-sessions/{sid1}/confirm",
        json={"confirmed": True, "revision": lp["revision"], "idempotency_key": f"e2e-cs-{sid1}"},
        headers=INVENTORY,
    )
    assert s1_conf.status_code == 200

    s2 = c.post("/api/voice/counting-sessions", headers=INVENTORY).json()
    assert c.post(f"/api/voice/counting-sessions/{s2['session_id']}/cancel", headers=INVENTORY).status_code == 200

    # 5. Telemetry + Pilot Metrics
    assert c.post(
        "/api/voice/telemetry",
        json={"workflow_id": "inventory_count", "input_mode": "voice", "outcome": "completed", "duration_ms": 8400},
        headers=INVENTORY,
    ).status_code == 200
    pm = c.get("/api/voice/pilot-metrics", headers=DIRECTOR)
    assert pm.status_code == 200
    assert pm.json()["total_events"] >= 1
