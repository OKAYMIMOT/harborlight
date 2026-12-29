"""3-Layer Automated Voice Assistant Simulation & Stress Matrix.

Layer 1: Real authenticated HTTP API variation matrix (ASR mishearings like 'out' for 'add',
         messy name phrasings for intake & add-volunteer, multi-turn hands-free follow-ups,
         view-aware ASR re-ranking, and raw GET verification of persisted records).
Layer 2: Real headless Chromium (Playwright) browser simulation of voice_accessibility.js
         (4-second no-instruction cutoff, ignored background chatter watchdog, NO auto-relisten
         after task completion/save, hands-free missing-field fill -> stop, and ASR re-ranking).
Layer 3: Deterministic randomized fuzz matrix (50 combinations of fillers, ASR typos,
         punctuation, and diverse names) to catch subtle parser flaws automatically.
"""
from __future__ import annotations

import os
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from st_josephs_demo_seed import seed_st_josephs_demo_replica
from st_josephs_ops import ensure_st_josephs_tables
from voice_accessibility import WORKFLOW_REGISTRY, ensure_voice_tables

DIRECTOR = {"X-StJosephs-Role": "director", "X-Actor": "director@stjosephs.local"}
VOLUNTEER = {"X-StJosephs-Role": "intake_staff", "X-Actor": "vol@stjosephs.local"}

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _client() -> TestClient:
    main.AUTH_DISABLED = True
    ensure_st_josephs_tables()
    ensure_voice_tables()
    seed_st_josephs_demo_replica(main.DEFAULT_ORG_ID, "demo@harborlight.local")
    c = TestClient(main.app)
    c.put(
        "/api/voice/flags",
        json={"voice_enabled": True, "allowed_workflows": list(WORKFLOW_REGISTRY.keys())},
        headers=DIRECTOR,
    )
    return c


# ===========================================================================
# LAYER 1: Real HTTP API Variation Matrix (ASR Mishearings + Name Extraction)
# ===========================================================================

@pytest.mark.parametrize(
    "label,transcript,view,expected_wf,expected_field,expected_value",
    [
        # --- "add" misheard as "out" / "at" / "ad" / "had" / "ed" ---
        ("out_volunteer_basic", "Out volunteer Susan Brooks", "volunteers", "manage_volunteer", "name", "Susan Brooks"),
        ("out_a_volunteer", "Out a volunteer named Carlos Ramirez, delivery driver", "volunteers", "manage_volunteer", "name", "Carlos Ramirez"),
        ("out_new_volunteer_comma", "Out a new volunteer, Miles Davis, phone 909-555-0144", "volunteers", "manage_volunteer", "name", "Miles Davis"),
        ("at_volunteer", "At volunteer Sarah Jenkins", "volunteers", "manage_volunteer", "name", "Sarah Jenkins"),
        ("had_a_volunteer", "Had a new volunteer Diana Prince", "volunteers", "manage_volunteer", "name", "Diana Prince"),
        ("out_as_volunteer", "Out Tom Brady as a volunteer", "volunteers", "manage_volunteer", "name", "Tom Brady"),
        ("out_new_household", "Out a new household Maria Lopez, 92314, 3 people", "households", "new_household", "primary_contact", "Maria Lopez"),
        ("at_household", "At household John Carter, 92315, 2 people", "households", "new_household", "primary_contact", "John Carter"),
        ("out_donor", "Out donor Big Bear Bakery", "inventory", "add_donor", "name", "Big Bear Bakery"),
        ("out_needs_list", "Out pasta and cereal to our needs list", "inventory", "pantry_needs", "items", ["pasta", "cereal"]),
        # --- Other common ASR verb/noun mishearings ---
        ("intake_as_in_tech", "In tech for Elena Vargas, 92314, 4 people", "households", "new_household", "primary_contact", "Elena Vargas"),
        ("intake_as_in_take", "New in take, Robert Morales, 92315, 5 people", "households", "new_household", "primary_contact", "Robert Morales"),
        ("household_as_house_hold", "New house hold Patricia Gomez, 92314, 2 people", "households", "new_household", "primary_contact", "Patricia Gomez"),
        ("volunteer_as_valenteer", "Add a valenteer named Kevin Patel", "volunteers", "manage_volunteer", "name", "Kevin Patel"),
        ("checkin_as_chicken", "Chicken Arthur Alvarez, 4 people, 2 bags", "households", "returning_checkin", "household_name", "Arthur Alvarez"),
        ("counted_as_accounted", "Accounted 36 cans of green beans, best by September 12, 2027", "inventory", "inventory_count", "quantity", 36),
        ("received_as_receipt", "Receipt 24 boxes of pasta", "inventory", "inventory_receive", "quantity", 24),
        # --- Messy intake name phrasings ---
        ("intake_comma_after_trigger", "New household, Mary Anderson, 92314, three people", "households", "new_household", "primary_contact", "Mary Anderson"),
        ("intake_period_after_trigger", "New household. Daniel O'Connor. ZIP 92315. Four people.", "households", "new_household", "primary_contact", "Daniel O'Connor"),
        ("intake_particle_name", "Household intake for Maria de la Cruz, 92314, 5 people", "households", "new_household", "primary_contact", "Maria de la Cruz"),
        ("intake_hyphenated_name", "Register Jean-Luc Picard as a new household, 92314, 2 people", "households", "new_household", "primary_contact", "Jean-Luc Picard"),
        ("intake_first_last", "New household, first name Rosa last name Alvarez, 92314, 3 people", "households", "new_household", "primary_contact", "Rosa Alvarez"),
        ("intake_last_first", "New household, last name Henderson first name Miles, 92314, 2 people", "households", "new_household", "primary_contact", "Miles Henderson"),
        ("intake_spelled_name", "New household, name is M A R I A Lopez, 92314, 3 people", "households", "new_household", "primary_contact", "Maria Lopez"),
        ("intake_polite_wrapper", "Can you please do an intake for Sandra Castillo, 92314, 4 people", "households", "new_household", "primary_contact", "Sandra Castillo"),
        ("intake_dropped_verb_slot_sig", "Heather Collins, 92314, 3 people", "households", "new_household", "primary_contact", "Heather Collins"),
        # --- Messy add-volunteer name phrasings ---
        ("vol_polite_wrapper", "Can you please add a new volunteer named Marcus Vance", "volunteers", "manage_volunteer", "name", "Marcus Vance"),
        ("vol_comma_role_phone", "Add volunteer, Angela Torres, warehouse, 909-555-0188", "volunteers", "manage_volunteer", "name", "Angela Torres"),
        ("vol_inverted_as", "Sign up Victor Hugo as a new volunteer", "volunteers", "manage_volunteer", "name", "Victor Hugo"),
        ("vol_her_name_is", "Add a volunteer, her name is Clara Barton, delivery driver", "volunteers", "manage_volunteer", "name", "Clara Barton"),
        ("vol_particle_name", "Add volunteer Ana del Rio, intake", "volunteers", "manage_volunteer", "name", "Ana del Rio"),
        ("vol_first_last", "Add volunteer first name David last name Kim", "volunteers", "manage_volunteer", "name", "David Kim"),
        ("vol_spelled", "Add volunteer S-A-R-A-H Jenkins", "volunteers", "manage_volunteer", "name", "Sarah Jenkins"),
        ("vol_intake_phrase", "Volunteer intake for Brenda Chavez", "volunteers", "manage_volunteer", "name", "Brenda Chavez"),
    ],
)
def test_layer1_asr_and_name_variation_matrix(label, transcript, view, expected_wf, expected_field, expected_value):
    c = _client()
    r = c.post(
        "/api/voice/draft",
        json={"transcript": transcript, "current_view": view, "source_mode": "voice"},
        headers=DIRECTOR,
    )
    assert r.status_code == 200, f"[{label}] HTTP {r.status_code}: {r.text}"
    d = r.json()
    assert d["workflow_id"] == expected_wf, f"[{label}] Expected workflow {expected_wf}, got {d['workflow_id']} (fields={d['fields']})"
    actual = d["fields"].get(expected_field)
    if isinstance(expected_value, list):
        assert [str(x).lower() for x in (actual or [])] == [x.lower() for x in expected_value], f"[{label}] Expected {expected_value}, got {actual}"
    else:
        assert actual == expected_value, f"[{label}] Expected {expected_field}={expected_value!r}, got {actual!r} (all fields={d['fields']})"


def test_layer1_view_aware_asr_alternative_selection():
    c = _client()
    r = c.post(
        "/api/voice/draft",
        json={
            "transcript": "out volunteer Jordan Blake",
            "alternatives": ["add volunteer Jordan Blake"],
            "current_view": "volunteers",
            "source_mode": "voice",
        },
        headers=DIRECTOR,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["workflow_id"] == "manage_volunteer"
    assert d["fields"]["name"] == "Jordan Blake"
    assert d["ready_to_confirm"] is True


def test_layer1_local_only_zero_cloud_guardrails():
    import local_voice_engine as lve

    assert lve._is_loopback_url("http://127.0.0.1:11434") is True
    assert lve._is_loopback_url("http://localhost:11434") is True
    assert lve._is_loopback_url("https://api.openai.com/v1/chat") is False
    assert lve._is_loopback_url("https://generativelanguage.googleapis.com") is False

    c = _client()
    cfg = c.get("/api/voice/config", headers=DIRECTOR).json()
    le = cfg.get("local_engine") or {}
    assert le.get("cloud_calls_blocked") is True
    assert le.get("offline_capable") is True
    assert cfg["flags"]["external_llm_enabled"] is False
    assert cfg["flags"]["external_speech_provider_enabled"] is False


def test_layer1_e2e_hands_free_add_volunteer_persists_in_raw_api():
    """Start with misheard 'Out a volunteer' -> spoken follow-up name -> confirm -> assert raw GET /api/people."""
    c = _client()
    r1 = c.post(
        "/api/voice/draft",
        json={"transcript": "Out a volunteer", "current_view": "volunteers", "source_mode": "voice"},
        headers=DIRECTOR,
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["workflow_id"] == "manage_volunteer"
    assert d1["ready_to_confirm"] is False
    assert d1["clarifications"][0]["field"] == "name"

    suffix = "".join(random.choices("abcdefghjkmnpqrstuvwxyz", k=4)).capitalize()
    unique_name = f"Miles {suffix}"
    r2 = c.patch(
        f"/api/voice/draft/{d1['draft_id']}",
        json={"revision": d1["revision"], "field_updates": {}, "spoken_correction": f"His name is {unique_name}, delivery driver"},
        headers=DIRECTOR,
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["fields"]["name"] == unique_name
    assert d2["fields"]["role"] == "Delivery Driver"
    assert d2["ready_to_confirm"] is True

    r3 = c.post(
        f"/api/voice/draft/{d2['draft_id']}/confirm",
        json={"confirmed": True, "revision": d2["revision"], "idempotency_key": f"sim_vol_{suffix}"},
        headers=DIRECTOR,
    )
    assert r3.status_code == 200, r3.text

    # Honest Testing Rule 1: assert raw GET /api/people, not just confirm's ok flag
    people = c.get("/api/people", headers=DIRECTOR).json()
    rows = people.get("people", people) if isinstance(people, dict) else people
    match = [p for p in rows if str(p.get("name", "")).lower() == unique_name.lower()]
    assert len(match) >= 1, f"Expected {unique_name} in raw GET /api/people, got {rows}"


def test_layer1_e2e_hands_free_new_household_persists_in_raw_api():
    """Start with misheard 'In tech' -> spoken follow-ups for name, ZIP, size -> confirm -> assert raw GET /api/households."""
    c = _client()
    r1 = c.post(
        "/api/voice/draft",
        json={"transcript": "New in tech", "current_view": "households", "source_mode": "voice"},
        headers=DIRECTOR,
    )
    assert r1.status_code == 200, r1.text
    d = r1.json()
    assert d["workflow_id"] == "new_household"
    assert d["ready_to_confirm"] is False

    suffix = "".join(random.choices("abcdefghjkmnpqrstuvwxyz", k=4)).capitalize()
    unique_hh = f"Teresa de la {suffix}"
    for spoken in [unique_hh, "92314", "4"]:
        rp = c.patch(
            f"/api/voice/draft/{d['draft_id']}",
            json={"revision": d["revision"], "field_updates": {}, "spoken_correction": spoken},
            headers=DIRECTOR,
        )
        assert rp.status_code == 200, rp.text
        d = rp.json()

    assert d["fields"]["primary_contact"] == unique_hh
    assert d["fields"]["zip_code"] == "92314"
    assert d["fields"]["county"] == "San Bernardino"
    assert d["fields"]["household_size"] == 4
    assert d["ready_to_confirm"] is True

    rc = c.post(
        f"/api/voice/draft/{d['draft_id']}/confirm",
        json={"confirmed": True, "revision": d["revision"], "idempotency_key": f"sim_hh_{suffix}"},
        headers=DIRECTOR,
    )
    assert rc.status_code == 200, rc.text

    # Honest Testing Rules 1 & 3: assert cross-endpoint parity in BOTH raw GET /api/st-josephs/households/search AND GET /api/requests (what #households renders!)
    hh_res = c.get("/api/st-josephs/households/search", params={"q": unique_hh}, headers=DIRECTOR)
    assert hh_res.status_code == 200, hh_res.text
    hh_body = hh_res.json()
    hh_rows = hh_body.get("households", hh_body) if isinstance(hh_body, dict) else hh_body
    match = [h for h in hh_rows if str(h.get("primary_contact", "")).lower() == unique_hh.lower()]
    assert len(match) >= 1, f"Expected {unique_hh} in raw GET /api/st-josephs/households/search, got {hh_rows[:5]}"
    assert str(match[0]["zip_code"]) == "92314"
    assert int(match[0]["household_size"]) == 4

    req_res = c.get("/api/requests", headers=DIRECTOR)
    assert req_res.status_code == 200, req_res.text
    req_rows = req_res.json()
    req_match = [r for r in req_rows if str(r.get("name", "")).lower() == unique_hh.lower()]
    assert len(req_match) >= 1, f"Expected {unique_hh} to appear in #households list (GET /api/requests)!"
    assert int(req_match[0]["household"]) == 4


@pytest.mark.parametrize(
    "zip_spoken,expected_zip",
    [
        ("92314", "92314"),
        ("zip code 92314", "92314"),
        ("9 2 3 1 4", "92314"),
        ("92 314", "92314"),
        ("nine two three one four", "92314"),
        ("zip code nine two three one five", "92315"),
        ("ninety two three fourteen", "92314"),
        ("add zip code 92315", "92315"),
    ],
)
def test_layer1_speak_to_update_zip_preserves_name_and_size(zip_spoken, expected_zip):
    """Initial speech captures name + size only; Speak to update adds ZIP without losing name/size."""
    c = _client()
    r1 = c.post(
        "/api/voice/draft",
        json={"transcript": "New household Elena Vance, 3 people", "current_view": "households", "source_mode": "voice"},
        headers=DIRECTOR,
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["workflow_id"] == "new_household"
    assert d1["fields"]["primary_contact"] == "Elena Vance"
    assert d1["fields"]["household_size"] == 3
    assert not d1["fields"].get("zip_code")

    r2 = c.patch(
        f"/api/voice/draft/{d1['draft_id']}",
        json={"revision": d1["revision"], "field_updates": {}, "spoken_correction": zip_spoken},
        headers=DIRECTOR,
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["fields"]["zip_code"] == expected_zip, f"Failed for {zip_spoken!r}: {d2['fields']}"
    assert d2["fields"]["county"] == "San Bernardino"
    assert d2["fields"]["primary_contact"] == "Elena Vance", "ZIP update clobbered primary_contact!"
    assert d2["fields"]["household_size"] == 3, "ZIP update clobbered household_size!"
    assert d2["ready_to_confirm"] is True


# ===========================================================================
# LAYER 2: Real Browser (Playwright/Chromium) Timing & State-Machine Tests
# ===========================================================================

_BROWSER_MARKUP = """<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body><main id="content"><h1 class="graphite-heading">Volunteers</h1><section class="bento-home"><div class="bento-grid">
<a class="bento-tile">Households</a>
</div></section></main><dialog id="modal"><div id="modal-content"></div></dialog></body></html>"""


def _build_browser_mock():
    return """() => {
      window.srStartCount = 0;
      window.srStopCount = 0;
      window.srAbortCount = 0;
      window.apiCalls = [];
      window.mockDraftMode = 'complete';
      let draftSeq = 0;
      let curDraft = null;

      window.fetch = async (url, opts = {}) => {
        const method = opts.method || 'GET';
        const data = opts.body ? JSON.parse(opts.body) : {};
        window.apiCalls.push({ url, method, data });
        let body = {};
        if (url.endsWith('/config')) {
          body = { flags: { voice_enabled: true }, preferences: { voice_enabled: true, pause_tolerance_ms: 4000, spoken_readback_enabled: false } };
        } else if (url.endsWith('/draft')) {
          draftSeq++;
          if (window.mockDraftMode === 'incomplete_volunteer') {
            curDraft = {
              draft_id: 'd' + draftSeq, revision: 1, workflow_id: 'manage_volunteer',
              workflow_title: 'Add Volunteer to Directory',
              fields: { role: 'Food Distribution Volunteer' },
              field_status: { name: 'missing', role: 'provided' },
              ready_to_confirm: false,
              clarifications: [{ field: 'name', question: "What is the volunteer's full name?", options: [] }],
              candidates: [], warnings: [],
            };
          } else {
            curDraft = {
              draft_id: 'd' + draftSeq, revision: 1, workflow_id: 'manage_volunteer',
              workflow_title: 'Add Volunteer to Directory',
              fields: { name: 'Susan Brooks', role: 'Delivery Driver' },
              field_status: { name: 'provided', role: 'provided' },
              ready_to_confirm: true, clarifications: [], candidates: [], warnings: [],
            };
          }
          body = curDraft;
        } else if (method === 'PATCH') {
          const spoken = data.spoken_correction || '';
          curDraft = {
            ...curDraft,
            revision: curDraft.revision + 1,
            fields: { ...curDraft.fields, name: spoken || curDraft.fields.name },
            field_status: { ...curDraft.field_status, name: 'provided' },
            ready_to_confirm: true,
            clarifications: [],
          };
          body = curDraft;
        } else if (url.endsWith('/confirm')) {
          body = { ok: true };
        }
        return { ok: true, status: 200, json: async () => body };
      };

      window.SpeechRecognition = class {
        start() {
          window.srStartCount++;
          window.activeRec = this;
          this._running = true;
          this.onaudiostart?.();
        }
        stop() {
          if (!this._running) return;
          this._running = false;
          window.srStopCount++;
          this.onend?.();
        }
        abort() {
          if (!this._running) return;
          this._running = false;
          window.srAbortCount++;
          this.onend?.();
        }
      };

      window.emitResult = (alts, isFinal = true) => {
        const rec = window.activeRec;
        if (!rec || !rec.onresult) return;
        const item = alts.map(a => (typeof a === 'string' ? { transcript: a, confidence: 0.9 } : a));
        item.isFinal = isFinal;
        rec.onresult({ resultIndex: 0, results: [item] });
      };
    }"""


def test_layer2_browser_4s_cutoff_and_no_relisten_after_task():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        opts = {"headless": True, "args": ["--no-sandbox"]}
        if os.environ.get("CHROMIUM_PATH"):
            opts["executable_path"] = os.environ["CHROMIUM_PATH"]
        browser = p.chromium.launch(**opts)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("http://harborlight.test/**", lambda route: route.fulfill(body=_BROWSER_MARKUP, content_type="text/html"))
            page.goto("http://harborlight.test/#volunteers")
            page.evaluate(_build_browser_mock())
            page.add_script_tag(path=str(STATIC_DIR / "voice_accessibility.js"))
            page.evaluate("document.dispatchEvent(new Event('DOMContentLoaded'))")
            page.locator("[data-va-mic-btn]").wait_for()

            # 1) Patient 5.5-second initial wait before speaking starts (still listening at 2.5s, stops cleanly by 5.8s)
            page.locator("[data-va-mic-btn]").click()
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "true"
            page.wait_for_timeout(2500)
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "true", "Mic closed too early before 5.5s initial wait!"
            page.wait_for_timeout(3400)
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "false", "Mic did not stop after 5.5s silence!"
            assert not page.locator("[data-va-panel]").is_visible(), "Dropdown must stay closed after silence timeout!"
            assert page.locator("[data-va-mic-label]").inner_text() == "Harborlight Assistant"

            # 2) Patient 5.5-second cutoff MUST still fire even when ignored background chatter arrives
            page.locator("[data-va-mic-btn]").click()
            page.wait_for_timeout(350)
            page.evaluate("window.emitResult(['um', 'uh'], true)")
            page.wait_for_timeout(5600)
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "false", "Mic hung open after ignored background chatter!"

            # 3) Frontend ASR re-ranking prefers 'add volunteer' over 'out volunteer' + NO auto-relisten when task finishes
            starts_before = page.evaluate("window.srStartCount")
            page.locator("[data-va-mic-btn]").click()
            page.evaluate("""window.emitResult([
                { transcript: 'out volunteer Susan Brooks', confidence: 0.90 },
                { transcript: 'add volunteer Susan Brooks', confidence: 0.86 }
            ], true)""")
            page.locator("[data-va-mic-btn]").click()  # finish speaking
            page.locator("[data-va-confirm-btn]").wait_for()
            draft_call = page.evaluate("window.apiCalls.find(c => c.url.endsWith('/draft'))")
            assert draft_call["data"]["transcript"] == "add volunteer Susan Brooks", f"Expected re-ranked 'add volunteer', got {draft_call}"
            assert draft_call["data"]["current_view"] == "volunteers"
            # Wait 1.2s and confirm it did NOT instantly re-listen after filling the draft!
            page.wait_for_timeout(1200)
            assert page.evaluate("window.srStartCount") == starts_before + 1, "Voice assistant auto-relistened after completing draft!"
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "false"

            # Save the draft and confirm it STILL does not auto-relisten after saving!
            page.locator("[data-va-confirm-btn]").click()
            page.wait_for_function("window.apiCalls.some(c => c.url.endsWith('/confirm'))")
            page.wait_for_timeout(1200)
            assert page.evaluate("window.srStartCount") == starts_before + 1, "Voice assistant auto-relistened after saving!"
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "false"

            # 4) Incomplete draft auto-listens ONCE for missing name, fills it, then STOPS listening!
            page.evaluate("window.mockDraftMode = 'incomplete_volunteer'")
            starts_inc = page.evaluate("window.srStartCount")
            page.locator("[data-va-mic-btn]").click()
            page.evaluate("window.emitResult(['add volunteer'], true)")
            page.locator("[data-va-mic-btn]").click()
            # Wait for auto-follow-up to open mic for the missing name (allows 2.5s end-of-command silence + follow-up delay)
            page.wait_for_function(f"window.srStartCount === {starts_inc + 2}", timeout=4500)
            page.evaluate("window.emitResult(['Susan Brooks'], true)")
            page.evaluate("window.activeRec.stop()")
            page.wait_for_function("document.querySelector('[data-va-edit-field=\"name\"]')?.value === 'Susan Brooks'")
            # Once the name is filled and draft is ready, it must NOT start listening a 3rd time!
            page.wait_for_timeout(1200)
            assert page.evaluate("window.srStartCount") == starts_inc + 2, "Voice assistant re-listened after finishing missing field!"
            assert page.locator("[data-va-mic-btn]").get_attribute("aria-pressed") == "false"

            assert errors == [], f"Browser page errors: {errors}"
        finally:
            browser.close()


def test_layer2_recommended_search_dropdown_computed_styles():
    """Verify #reqSearchSuggest rows are frosted white (NOT overridden by graphite.css dark-green button rules)."""
    from playwright.sync_api import sync_playwright

    markup = """<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
    <body class="graphite-subpage has-scenic-bg" data-view="households">
      <main id="content">
        <div class="intake-search">
          <div id="reqSearchSuggest" class="hl-suggest-box" role="listbox">
            <div class="hl-suggest-head">Recommended Matches (2) — Click or press Enter</div>
            <button type="button" role="option" class="hl-suggest-row" data-suggest-idx="0" aria-selected="true">
              <span class="hl-suggest-main"><span class="hl-suggest-name"><mark class="hl-suggest-mark">Ami</mark>na Bauer</span><span class="hl-suggest-meta">Family of 2</span></span>
              <span class="hl-suggest-pill">Check In</span>
            </button>
            <button type="button" role="option" class="hl-suggest-row" data-suggest-idx="1" aria-selected="false">
              <span class="hl-suggest-main"><span class="hl-suggest-name"><mark class="hl-suggest-mark">Ami</mark>na Cruz</span><span class="hl-suggest-meta">Family of 2</span></span>
              <span class="hl-suggest-pill">Check In</span>
            </button>
          </div>
        </div>
      </main>
    </body></html>"""

    with sync_playwright() as p:
        opts = {"headless": True, "args": ["--no-sandbox"]}
        if os.environ.get("CHROMIUM_PATH"):
            opts["executable_path"] = os.environ["CHROMIUM_PATH"]
        browser = p.chromium.launch(**opts)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.route("http://harborlight.test/**", lambda route: route.fulfill(body=markup, content_type="text/html"))
            page.goto("http://harborlight.test/#households")
            page.add_style_tag(path=str(STATIC_DIR / "styles.css"))
            page.add_style_tag(path=str(STATIC_DIR / "graphite.css"))
            page.wait_for_timeout(250)  # allow 0.12s CSS background transition to settle
            styles = page.evaluate("""() => {
                const r0 = document.querySelector('[data-suggest-idx="0"]');
                const r1 = document.querySelector('[data-suggest-idx="1"]');
                const p0 = r0.querySelector('.hl-suggest-pill');
                const p1 = r1.querySelector('.hl-suggest-pill');
                const s0 = getComputedStyle(r0), s1 = getComputedStyle(r1);
                const sp0 = getComputedStyle(p0), sp1 = getComputedStyle(p1);
                return {
                    r0Bg: s0.backgroundColor, r0Color: s0.color, r0Radius: s0.borderRadius,
                    r1Bg: s1.backgroundColor, r1Color: s1.color, r1Radius: s1.borderRadius,
                    p0Bg: sp0.backgroundColor, p0Color: sp0.color,
                    p1Bg: sp1.backgroundColor, p1Color: sp1.color,
                };
            }""")
            assert styles["r0Bg"] == "rgb(244, 244, 245)", f"Selected row must be soft neutral grey, got {styles}"
            assert styles["r1Bg"] == "rgb(255, 255, 255)", f"Unselected row must be crisp white (NOT dark green!), got {styles}"
            assert styles["r0Color"] == "rgb(24, 24, 27)" and styles["r1Color"] in ("rgb(17, 34, 29)", "rgb(24, 24, 27)")
            assert styles["r0Radius"] == "0px" and styles["r1Radius"] == "0px"
            assert styles["p0Bg"] == "rgb(39, 39, 42)" and styles["p0Color"] == "rgb(255, 255, 255)"
            assert styles["p1Bg"] == "rgb(244, 244, 245)" and styles["p1Color"] == "rgb(39, 39, 42)"
        finally:
            browser.close()


# ===========================================================================
# LAYER 3: Deterministic Randomized Fuzz Matrix (50 messy variations)
# ===========================================================================

def test_layer3_randomized_fuzz_intake_and_volunteer_names():
    rng = random.Random(20261228)
    c = _client()
    prefixes = ["", "Um, ", "Can you please ", "Okay so ", "Please ", "Hold on a second, "]
    add_verbs = ["add", "out", "at", "had", "register", "new"]
    puncts = [" ", ", ", ". ", ": "]
    names = [
        "Maria Lopez", "John Carter", "Maria de la Cruz", "Daniel O'Connor",
        "Jean-Luc Picard", "Ana del Rio", "Susan Brooks", "Miles Henderson",
        "Carlos Ramirez", "Brenda Chavez",
    ]
    roles = ["", ", delivery driver", ", warehouse", ", intake"]

    failures = []
    # 25 randomized add-volunteer utterances
    for i in range(25):
        pref = rng.choice(prefixes)
        verb = rng.choice(add_verbs)
        p = rng.choice(puncts)
        nm = rng.choice(names)
        role = rng.choice(roles)
        if i % 3 == 0:
            utterance = f"{pref}{verb} a volunteer{p}{nm}{role}"
        elif i % 3 == 1:
            utterance = f"{pref}{verb} volunteer named {nm}{role}"
        else:
            utterance = f"{pref}add {nm} as a volunteer{role}"
        r = c.post("/api/voice/draft", json={"transcript": utterance, "current_view": "volunteers", "source_mode": "voice"}, headers=DIRECTOR)
        if r.status_code != 200 or r.json()["workflow_id"] != "manage_volunteer" or r.json()["fields"].get("name") != nm:
            failures.append((utterance, r.status_code, r.json().get("workflow_id"), r.json().get("fields")))

    # 25 randomized new-household intake utterances
    for i in range(25):
        pref = rng.choice(prefixes)
        verb = rng.choice(["new household", "household intake", "out a new household", "at a household", "in tech for"])
        p = rng.choice(puncts)
        nm = rng.choice(names)
        z = rng.choice(["92314", "92315"])
        sz = rng.choice([2, 3, 4, 5])
        if i % 2 == 0:
            utterance = f"{pref}{verb}{p}{nm}, {z}, {sz} people"
        else:
            utterance = f"{pref}{verb}{p}name is {nm}, ZIP {z}, family of {sz}"
        r = c.post("/api/voice/draft", json={"transcript": utterance, "current_view": "households", "source_mode": "voice"}, headers=DIRECTOR)
        if r.status_code != 200 or r.json()["workflow_id"] != "new_household" or r.json()["fields"].get("primary_contact") != nm:
            failures.append((utterance, r.status_code, r.json().get("workflow_id"), r.json().get("fields")))

    assert failures == [], f"Fuzz failures ({len(failures)}/50):\n" + "\n".join(str(f) for f in failures[:10])
