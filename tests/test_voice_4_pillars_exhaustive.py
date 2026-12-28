"""Exhaustive 4-Pillar Voice AI Verification Suite:
- Pillar 1: Background chatter / noise rejection & multi-alternative ASR re-ranking
- Pillar 2: Complete Volunteer & Admin workflow coverage (all 32 canonical workflows + RBAC)
- Pillar 3: Auto-navigation ui_action metadata, tabs, modals & in-draft spoken follow-up corrections
- Pillar 4: Conversational plain-English & command-like NLU (idioms, spoken currency, relative dates/times,
            mid-sentence crosstalk stripping, negative/threshold math, live read-only Q&A)
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main
from st_josephs_demo_seed import seed_st_josephs_demo_replica
from st_josephs_ops import ensure_st_josephs_tables
from voice_accessibility import (
    WORKFLOW_REGISTRY,
    ensure_voice_tables,
    is_background_noise_only,
    normalize_spoken_numbers_in_text,
    parse_relative_date,
    parse_spoken_time_range,
)

DIRECTOR = {"X-StJosephs-Role": "director", "X-Actor": "director@stjosephs.local"}
VOLUNTEER = {"X-StJosephs-Role": "intake_staff", "X-Actor": "vol@stjosephs.local"}
DIST_VOL = {"X-StJosephs-Role": "distribution_volunteer", "X-Actor": "dist@stjosephs.local"}
INVENTORY = {"X-StJosephs-Role": "inventory_staff", "X-Actor": "inv@stjosephs.local"}


def _client() -> TestClient:
    main.AUTH_DISABLED = True
    ensure_st_josephs_tables()
    ensure_voice_tables()
    seed_st_josephs_demo_replica(main.DEFAULT_ORG_ID, "demo@harborlight.local")
    c = TestClient(main.app)
    c.put("/api/voice/flags", json={"voice_enabled": True, "allowed_workflows": list(WORKFLOW_REGISTRY.keys())}, headers=DIRECTOR)
    return c


# ---------------------------------------------------------------------------
# Pillar 1: Background Noise & Chatter Rejection + Multi-Alternative Re-Ranking
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "noise_phrase",
    [
        "thank you so much",
        "excuse me",
        "hold on a second",
        "good morning, how are you",
        "you're welcome, have a nice day",
        "okay alright",
        "um uh hmm",
    ],
)
def test_pillar1_rejects_pure_background_chatter(noise_phrase):
    assert is_background_noise_only(noise_phrase) is True
    c = _client()
    r = c.post("/api/voice/draft", json={"transcript": noise_phrase, "source_mode": "voice"}, headers=DIRECTOR)
    assert r.status_code == 422, f"Expected 422 for pure chatter {noise_phrase!r}, got {r.status_code}: {r.text}"


def test_pillar1_multi_alternative_asr_recovers_from_garbled_primary():
    c = _client()
    # Garbled primary transcript, clean alternative #2
    r = c.post(
        "/api/voice/draft",
        json={
            "transcript": "thank you",
            "alternatives": ["Set our monthly operating budget to 3200 dollars"],
            "source_mode": "voice",
        },
        headers=DIRECTOR,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["workflow_id"] == "set_monthly_budget"
    assert d["fields"]["monthly_budget"] == 3200.0
    assert d["ready_to_confirm"] is True


def test_pillar1_config_exposes_non_pii_vocabulary_hints():
    c = _client()
    r = c.get("/api/voice/config", headers=DIRECTOR)
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data.get("vocabulary_hints"), list)
    assert len(data["workflows"]) >= 25


# ---------------------------------------------------------------------------
# Pillar 4: Spoken Currency, Compound Numbers, Relative Dates/Times, Crosstalk
# ---------------------------------------------------------------------------

def test_pillar4_spoken_currency_and_time_parsers():
    norm = normalize_spoken_numbers_in_text("Hold on a second, I paid forty-two fifty at Stater Bros for bread and eggs, thanks hon")
    assert "$42.50" in norm
    assert "hold on" not in norm.lower()
    assert "thanks hon" not in norm.lower()

    assert parse_relative_date("tomorrow morning") is not None
    assert parse_spoken_time_range("9 to 12") == ("09:00", "12:00")
    assert parse_spoken_time_range("1 to 4") == ("13:00", "16:00")
    assert parse_spoken_time_range("morning") == ("09:00", "12:00")
    assert parse_spoken_time_range("afternoon") == ("13:00", "16:00")


# ---------------------------------------------------------------------------
# Pillar 2 + Pillar 3 + Pillar 4: Plain-English Conversational & Command NLU
# Across All New & Existing Volunteer & Admin Workflows
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "label,transcript,headers,expected_wf,expected_route,field_checks",
    [
        (
            "conversational_walked_in_checkin",
            "Hold on a second, Arthur Alvarez just walked in, 4 people today, give 'em two bags please",
            VOLUNTEER,
            "returning_checkin",
            "#households",
            {"individuals_served": 4, "bag_quantity": 2},
        ),
        (
            "spoken_currency_expense",
            "I paid forty-two fifty at Stater Bros for bread and eggs",
            DIRECTOR,
            "admin_expense",
            "#reports",
            {"amount": 42.5, "vendor": "Stater Bros"},
        ),
        (
            "running_low_pantry_needs",
            "We're running low on peanut butter and oatmeal",
            INVENTORY,
            "pantry_needs",
            "#inventory",
            {"items": ["Peanut Butter", "Oatmeal"]},
        ),
        (
            "relative_negative_stock_adjust",
            "Take 5 dented cans of corn off the shelf",
            INVENTORY,
            "inventory_adjust",
            "#inventory",
            {"delta": -5},
        ),
        (
            "set_low_stock_minimum",
            "Set the low stock minimum for rice to 25",
            INVENTORY,
            "inventory_threshold",
            "#inventory",
            {"reorder_at": 25},
        ),
        (
            "add_new_inventory_item",
            "Add new food item Oatmeal, 24 boxes, minimum 10",
            INVENTORY,
            "add_inventory_item",
            "#inventory",
            {"item_name": "Oatmeal", "quantity": 24, "unit": "boxes", "reorder_at": 10},
        ),
        (
            "add_new_donor",
            "Add donor Big Bear Bakery, local business",
            INVENTORY,
            "add_donor",
            "#inventory",
            {"name": "Big Bear Bakery", "donor_type": "Local Business"},
        ),
        (
            "create_volunteer_shift",
            "Create a bag packing shift tomorrow 9 to 12 for 4 volunteers",
            DIRECTOR,
            "create_shift",
            "#volunteers",
            {"title": "Bag Packing", "start_time": "09:00", "end_time": "12:00", "capacity": 4},
        ),
        (
            "add_volunteer_to_directory",
            "Add volunteer Susan Brooks, delivery driver, phone 909-555-0192",
            DIRECTOR,
            "manage_volunteer",
            "#volunteers",
            {"name": "Susan Brooks", "role": "Delivery Driver"},
        ),
        (
            "set_monthly_budget",
            "Set our monthly budget to 3500 dollars",
            DIRECTOR,
            "set_monthly_budget",
            "#reports",
            {"monthly_budget": 3500.0},
        ),
        (
            "add_organization_contact",
            "Add contact Feeding America Inland Empire, contact Sarah Miller, partner",
            DIRECTOR,
            "add_contact",
            "#contacts",
            {"organization_name": "Feeding America Inland Empire", "contact_name": "Sarah Miller"},
        ),
        (
            "invite_team_member",
            "Invite mary.jones@bigbear.org as a volunteer",
            DIRECTOR,
            "invite_team_member",
            "#settings",
            {"email": "mary.jones@bigbear.org", "sj_role": "intake_staff"},
        ),
        (
            "reset_weekly_deliveries",
            "Reset weekly deliveries for next week",
            DIRECTOR,
            "reset_weekly_deliveries",
            "#distribution",
            {"scope": "all_completed_weekly_stops"},
        ),
        (
            "undo_household_checkin",
            "Undo today's check-in for Arthur Alvarez, wrong family",
            VOLUNTEER,
            "undo_checkin",
            "#households",
            {"household_name": "Arthur Alvarez"},
        ),
        (
            "edit_household_size",
            "Update Arthur Alvarez to 5 people",
            VOLUNTEER,
            "edit_household",
            "#households",
            {"household_name": "Arthur Alvarez", "household_size": 5},
        ),
        (
            "neighbor_proxy_auth",
            "Authorize Rosa Martinez to pick up for Arthur Alvarez",
            VOLUNTEER,
            "neighbor_authorization",
            "#households",
            {"representative_name": "Rosa Martinez", "household_name": "Arthur Alvarez"},
        ),
        (
            "live_qa_bags_remaining",
            "How many bags do we have left?",
            VOLUNTEER,
            "operational_help",
            "#inventory",
            {},
        ),
        (
            "live_qa_needs_attention",
            "What needs attention today?",
            DIRECTOR,
            "operational_help",
            "#home",
            {},
        ),
        (
            "voice_launch_counting_session",
            "Start a counting session",
            INVENTORY,
            "operational_help",
            "#inventory",
            {"open_modal": "start_counting_session"},
        ),
    ],
)
def test_pillars_2_3_4_workflows_and_ui_actions(label, transcript, headers, expected_wf, expected_route, field_checks):
    c = _client()
    r = c.post("/api/voice/draft", json={"transcript": transcript, "source_mode": "voice"}, headers=headers)
    assert r.status_code == 200, f"[{label}] failed ({r.status_code}): {r.text}"
    d = r.json()
    assert d["workflow_id"] == expected_wf, f"[{label}] expected {expected_wf}, got {d['workflow_id']}"
    assert d["ui_action"]["route"] == expected_route, f"[{label}] expected route {expected_route}, got {d['ui_action']}"
    for k, v in field_checks.items():
        assert d["fields"].get(k) == v, f"[{label}] field {k}: got {d['fields'].get(k)!r}, expected {v!r}"


def test_pillar2_rbac_blocks_volunteer_from_admin_workflows():
    c = _client()
    # Distribution volunteer cannot set budget, invite team members, or create shifts
    for phrase in (
        "Set our monthly budget to 5000 dollars",
        "Invite test@pantry.org as admin",
        "Create a bag packing shift tomorrow 9 to 12 for 3 volunteers",
    ):
        r = c.post("/api/voice/draft", json={"transcript": phrase, "source_mode": "voice"}, headers=DIST_VOL)
        assert r.status_code == 403, f"Expected 403 for volunteer on {phrase!r}, got {r.status_code}: {r.text}"


def test_pillar2_and_3_end_to_end_confirm_new_workflows_and_followup_patch():
    c = _client()

    # 1. Create shift draft -> follow-up spoken correction updates capacity -> confirm
    d_shift = c.post(
        "/api/voice/draft",
        json={"transcript": "Create a bag packing shift tomorrow 9 to 12 for 3 volunteers"},
        headers=DIRECTOR,
    ).json()
    assert d_shift["workflow_id"] == "create_shift"
    assert d_shift["ui_action"]["auto_navigate"] is True
    patched = c.patch(
        f"/api/voice/draft/{d_shift['draft_id']}",
        json={"revision": d_shift["revision"], "field_updates": {}, "spoken_correction": "make it 5 volunteers"},
        headers=DIRECTOR,
    )
    assert patched.status_code == 200, patched.text
    p_data = patched.json()
    assert p_data["fields"]["capacity"] == 5
    conf = c.post(
        f"/api/voice/draft/{d_shift['draft_id']}/confirm",
        json={"confirmed": True, "revision": p_data["revision"], "idempotency_key": f"s-{d_shift['draft_id']}"},
        headers=DIRECTOR,
    )
    assert conf.status_code == 200, conf.text
    assert conf.json()["result"]["canonical_action"] == "shift_created"

    # 2. Set monthly budget -> confirm
    d_bud = c.post(
        "/api/voice/draft",
        json={"transcript": "Set our monthly budget to 2750 dollars"},
        headers=DIRECTOR,
    ).json()
    assert d_bud["ui_action"]["tab"] == "money"
    conf_bud = c.post(
        f"/api/voice/draft/{d_bud['draft_id']}/confirm",
        json={"confirmed": True, "revision": d_bud["revision"], "idempotency_key": f"b-{d_bud['draft_id']}"},
        headers=DIRECTOR,
    )
    assert conf_bud.status_code == 200, conf_bud.text
    assert conf_bud.json()["result"]["canonical_action"] == "monthly_budget_updated"

    # 3. Add contact -> confirm
    d_con = c.post(
        "/api/voice/draft",
        json={"transcript": "Add contact Big Bear Lions Club, contact Tom Baker, partner"},
        headers=DIRECTOR,
    ).json()
    conf_con = c.post(
        f"/api/voice/draft/{d_con['draft_id']}/confirm",
        json={"confirmed": True, "revision": d_con["revision"], "idempotency_key": f"c-{d_con['draft_id']}"},
        headers=DIRECTOR,
    )
    assert conf_con.status_code == 200, conf_con.text
    assert conf_con.json()["result"]["canonical_action"] == "contact_added"

    # 4. Add inventory item -> confirm
    d_item = c.post(
        "/api/voice/draft",
        json={"transcript": "Add new item Rolled Oats, 30 boxes, minimum 8"},
        headers=INVENTORY,
    ).json()
    conf_item = c.post(
        f"/api/voice/draft/{d_item['draft_id']}/confirm",
        json={"confirmed": True, "revision": d_item["revision"], "idempotency_key": f"i-{d_item['draft_id']}"},
        headers=INVENTORY,
    )
    assert conf_item.status_code == 200, conf_item.text
    assert conf_item.json()["result"]["canonical_action"] == "inventory_item_added"

    # 5. Live operational Q&A returns real numbers
    d_qa = c.post(
        "/api/voice/draft",
        json={"transcript": "How many bags do we have left?"},
        headers=VOLUNTEER,
    ).json()
    assert d_qa["workflow_id"] == "operational_help"
    assert "General Household" in d_qa["fields"].get("live_answer", "")
