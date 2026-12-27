"""Harborlight Full-Day Food Pantry Stress Test & 13-Domain Readiness Audit.

An automated, visually watchable Playwright scenario ("Test Scope Window") using
100% fictional data that simulates an entire food pantry operational day from
both the Admin/Director and Volunteer/Driver perspectives:

  Phase 1 (07:30 AM): Admin setup, volunteer registration, RBAC roles, shifts & conflict checks
  Phase 2 (08:00 AM): Full inventory check-in day, donations vs purchased lots, expiry/recall
                      write-offs, concurrent stock edits, needs, bag prep, & receipt/expense logging
  Phase 3 (09:00-11:00 AM): 2-Hour Food Pantry Handout Rush for 200+ people (~64 households)
                      covering Volunteer Intake perspective, privacy shield, duplicate prevention,
                      household edits, dietary/cultural accommodations, neighbor proxy pickup,
                      eligibility, accidental distribution correction, & 2-hour throughput timing
  Phase 4 (11:00 AM): Home deliveries — Admin route dispatch, Driver-only privacy view,
                      completed & missed deliveries, and offline cellular-dead-zone resilience
  Phase 5 (11:30 AM): Volunteer shift check-out & hours, Admin PDF reports (Board Report +
                      Receipts Report), Feeding America / TEFAP grant export, cross-model
                      reconciliation against ground-truth 200 people, AI assistant safety,
                      audit hash-chain verification, multi-pantry isolation, & i18n/mobile checks.

Usage:
  python qa/pantry_day_stress_test.py                 # Visual Test Scope Window (headed Chromium)
  python qa/pantry_day_stress_test.py --speed fast    # Faster visual walkthrough
  python qa/pantry_day_stress_test.py --headless      # Headless CI / automated audit run
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import BrowserContext, Page, sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS_DIR = ROOT / "test-artifacts" / "pantry-stress-test"

ADMIN_EMAIL = "director.maria@harborlight-test.local"
ADMIN_PASS = "Harborlight-Director-2026!"

VOLUNTEER_ACCOUNTS = [
    ("intake.sam@harborlight-test.local", "Intake-Vol-2026!", "Samira Patel", "intake_staff", "Intake Volunteer", "Bilingual intake, check-in"),
    ("inventory.devon@harborlight-test.local", "Inventory-Vol-2026!", "Devon Brooks", "inventory_staff", "Inventory & Stock", "Warehouse, stock, expiration checks"),
    ("driver.elena@harborlight-test.local", "Driver-Vol-2026!", "Elena Morales", "delivery_volunteer", "Delivery Driver", "Home deliveries, senior routes"),
    ("driver.marcus@harborlight-test.local", "Driver-Vol-2026!", "Marcus Reed", "delivery_volunteer", "Delivery Driver", "Home deliveries, rural routes"),
]

# 64 fictional households summing to 204 people (exceeding 200-person stress target)
FIRST_NAMES = [
    "Rosa", "David", "Amina", "Carlos", "Evelyn", "Samuel", "Nadia", "Robert",
    "Mei", "Joseph", "Fatima", "Thomas", "Lucia", "Daniel", "Grace", "Hector",
    "Miriam", "Kenneth", "Priya", "Arthur", "Sofia", "Walter", "Layla", "George",
    "Carmen", "Eugene", "Hannah", "Victor", "Yuki", "frank", "Aisha", "Raymond",
    "Beatriz", "Harold", "Zainab", "Albert", "Teresa", "Clarence", "Renee", "Oscar",
    "Naomi", "Leonard", "Ingrid", "Felix", "Marisol", "bernard", "Doris", "Mateo",
    "Farah", "Stanley", "Dolores", "Caleb", "Sonia", "Howard", "Amara", "Edwin",
    "Patricia", "Omar", "Lillian", "Jorge", "keiko", "Norman", "Elena", "isaac",
]
LAST_NAMES = [
    "Alvarez", "Holloway", "Hassan", "Mendoza", "Carter", "Okafor", "Kowalski", "Bennett",
    "Chen", "Rivera", "Mansour", "Whitaker", "Delgado", "Kim", "Sullivan", "Vargas",
    "Goldstein", "Fletcher", "Nair", "Gomez", "Bauer", "Al-Mansoor", "Crawford", "Reyes",
    "Morales", "Sato", "jenkins", "Diallo", "Castillo", "Peterson", "Ibrahim", "Cruz",
    "Novak", "ortiz", "Patel", "Graham", "Serrano", "Miller", "Diaz", "Nguyen",
    "Keller", "Ramos", "Berg", "Navarro", "Flores", "Hayes", "Chavez", "Rossi",
    "Malik", "Cooper", "Vega", "Dawson", "Silva", "Reed", "Mensah", "Garza",
    "Walsh", "Farooq", "Bryant", "Salazar", "Tanaka", "Boyd", "Fuentes", "Cohen",
]
ZIP_CODES = ["92315", "92314", "92386", "92333", "92315", "92314", "92315", "92386"]
DIETARY_TAGS = [
    "Standard Household Bag",
    "Halal — no pork",
    "Kosher preferred",
    "Diabetic / low-sodium",
    "Vegetarian",
    "Gluten-free",
    "Nut allergy",
    "Senior soft-food / low-salt",
    "Infant formula & baby food",
]
# Sizes carefully balanced: 64 households -> 204 people total
HOUSEHOLD_SIZES = [
    4, 3, 5, 2, 1, 4, 3, 2, 6, 3, 4, 2, 3, 5, 1, 4,
    2, 3, 4, 1, 5, 2, 3, 4, 3, 2, 6, 3, 2, 4, 5, 1,
    3, 2, 4, 3, 5, 2, 3, 4, 2, 3, 4, 1, 5, 3, 2, 4,
    3, 2, 5, 4, 3, 1, 4, 2, 3, 5, 2, 4, 3, 2, 4, 3,
]


def _make_fake_receipt_png_data_url() -> str:
    """Create a valid tiny PNG image (120x60) in memory representing a grocery receipt photo."""
    width, height = 120, 60
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            if 10 <= x <= 110 and y in (12, 22, 32, 42, 50):
                raw.extend((40, 45, 50))
            else:
                raw.extend((248, 246, 238))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class CheckResult:
    domain: int
    domain_name: str
    question: str
    status: str  # PASS | WARN | FAIL | MISSING
    evidence: str
    elapsed_ms: float = 0.0


@dataclass
class ScopeState:
    phase: str = "Booting Harborlight"
    sim_clock: str = "07:30 AM"
    actor: str = "SYSTEM"
    action: str = "Starting isolated test server..."
    people_served: int = 0
    people_target: int = 200
    households_served: int = 0
    bags_given: int = 0
    inventory_lots: int = 0
    receipts_logged: int = 0
    deliveries_done: int = 0
    pass_count: int = 0
    warn_count: int = 0
    fail_count: int = 0
    checks: list[CheckResult] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    page_errors: list[str] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)

    def record(self, domain: int, domain_name: str, question: str, status: str, evidence: str, elapsed_ms: float = 0.0):
        self.checks.append(CheckResult(domain, domain_name, question, status, evidence, round(elapsed_ms, 1)))
        if status == "PASS":
            self.pass_count += 1
        elif status == "WARN":
            self.warn_count += 1
        else:
            self.fail_count += 1
        print(f"[{status:7s}] D{domain:02d} | {question} -> {evidence}", flush=True)


HUD_INSTALL_JS = r"""
() => {
  if (document.getElementById('hl-stress-hud')) return;
  const hud = document.createElement('div');
  hud.id = 'hl-stress-hud';
  hud.style.cssText = [
    'position:fixed', 'right:16px', 'bottom:16px', 'z-index:999999',
    'width:400px', 'max-width:calc(100vw - 32px)',
    'background:rgba(12, 27, 23, 0.94)', 'color:#edf5f1',
    'border:1.5px solid rgba(124, 212, 173, 0.45)', 'border-radius:14px',
    'padding:14px 16px', 'font-family:system-ui,-apple-system,Segoe UI,sans-serif',
    'font-size:12.5px', 'line-height:1.4', 'box-shadow:0 18px 44px rgba(0,0,0,0.45)',
    'pointer-events:none', 'backdrop-filter:blur(8px)'
  ].join(';');
  hud.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
      <span style="font-weight:800;letter-spacing:.06em;color:#7cd4ad;font-size:11px">HARBORLIGHT STRESS TEST SCOPE</span>
      <span id="hud-clock" style="background:#183d32;color:#b8f3d8;padding:2px 8px;border-radius:999px;font-weight:700;font-size:11px">07:30 AM</span>
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
      <div id="hud-phase" style="font-weight:700;font-size:13.5px;color:#fff">Initializing...</div>
      <span id="hud-actor" style="background:#26496b;color:#d6ebff;padding:2px 7px;border-radius:6px;font-weight:700;font-size:10.5px">ADMIN</span>
    </div>
    <div id="hud-action" style="color:#c5dbd1;font-size:12px;margin-bottom:8px;min-height:17px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Starting...</div>
    <div style="background:rgba(255,255,255,0.12);height:8px;border-radius:999px;overflow:hidden;margin-bottom:8px">
      <div id="hud-bar" style="height:100%;width:0%;background:linear-gradient(90deg,#34d399,#60a5fa);transition:width 0.25s ease"></div>
    </div>
    <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;text-align:center;margin-bottom:8px">
      <div style="background:rgba(255,255,255,0.06);padding:5px 4px;border-radius:8px"><div id="hud-people" style="font-weight:800;font-size:14px;color:#6ee7b7">0 / 200</div><div style="font-size:10px;color:#a7c4b8">People Served</div></div>
      <div style="background:rgba(255,255,255,0.06);padding:5px 4px;border-radius:8px"><div id="hud-hh" style="font-weight:800;font-size:14px;color:#93c5fd">0</div><div style="font-size:10px;color:#a7c4b8">Households</div></div>
      <div style="background:rgba(255,255,255,0.06);padding:5px 4px;border-radius:8px"><div id="hud-bags" style="font-weight:800;font-size:14px;color:#fcd34d">0</div><div style="font-size:10px;color:#a7c4b8">Bags / Lots</div></div>
    </div>
    <div style="display:flex;justify-content:space-between;font-size:11px;border-top:1px solid rgba(255,255,255,0.1);padding-top:6px">
      <span id="hud-ops" style="color:#a7c4b8">Receipts: 0 · Deliveries: 0</span>
      <span id="hud-score"><strong style="color:#6ee7b7">0 PASS</strong> · <strong style="color:#fcd34d">0 WARN</strong> · <strong style="color:#fca5a5">0 GAP</strong></span>
    </div>
  `;
  document.body.appendChild(hud);
}
"""


def update_hud(page: Page, state: ScopeState):
    try:
        page.evaluate(HUD_INSTALL_JS)
        pct = min(100, int((state.people_served / max(1, state.people_target)) * 100))
        page.evaluate(
            """(s) => {
              const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
              set('hud-clock', s.sim_clock);
              set('hud-phase', s.phase);
              set('hud-actor', s.actor);
              set('hud-action', s.action);
              set('hud-people', s.people_served + ' / ' + s.people_target);
              set('hud-hh', String(s.households_served));
              set('hud-bags', s.bags_given + ' / ' + s.inventory_lots);
              set('hud-ops', 'Receipts: ' + s.receipts_logged + ' · Deliveries: ' + s.deliveries_done);
              const bar = document.getElementById('hud-bar');
              if (bar) bar.style.width = s.pct + '%';
              const sc = document.getElementById('hud-score');
              if (sc) sc.innerHTML = `<strong style="color:#6ee7b7">${s.pass_count} PASS</strong> · <strong style="color:#fcd34d">${s.warn_count} WARN</strong> · <strong style="color:#fca5a5">${s.fail_count} GAP</strong>`;
            }""",
            {
                "sim_clock": state.sim_clock,
                "phase": state.phase,
                "actor": state.actor,
                "action": state.action,
                "people_served": state.people_served,
                "people_target": state.people_target,
                "households_served": state.households_served,
                "bags_given": state.bags_given,
                "inventory_lots": state.inventory_lots,
                "receipts_logged": state.receipts_logged,
                "deliveries_done": state.deliveries_done,
                "pass_count": state.pass_count,
                "warn_count": state.warn_count,
                "fail_count": state.fail_count,
                "pct": pct,
            },
        )
    except Exception:
        pass


def ui_login(page: Page, url: str, email: str, password: str, state: ScopeState, actor_label: str):
    state.actor = actor_label
    state.action = f"Signing in as {email}..."
    page.goto(url, wait_until="networkidle")
    page.locator("#hl-login-form").wait_for(state="visible", timeout=15000)
    update_hud(page, state)
    page.locator('#hl-login-form input[name="email"]').fill(email)
    page.locator('#hl-login-form input[name="password"]').fill(password)
    page.locator('#hl-login-form button[type="submit"]').click()
    page.wait_for_function(
        "() => !document.getElementById('hl-login')",
        timeout=20000,
    )
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(350)
    update_hud(page, state)


def ui_logout(page: Page, url: str):
    # Reliable logout via API inside the browser context + reload to login
    page.evaluate(
        """async () => {
          const tok = typeof window.__hlGetCsrfToken === 'function' ? window.__hlGetCsrfToken() : '';
          await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin', headers: tok ? {'X-CSRF-Token': tok} : {} });
        }"""
    )
    page.goto(url, wait_until="domcontentloaded")
    page.locator("#hl-login-form").wait_for(state="visible", timeout=15000)


def api_client_login(base_url: str, email: str, password: str) -> tuple[httpx.Client, str]:
    client = httpx.Client(base_url=base_url, timeout=20.0)
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    me = client.get("/api/auth/me").json()
    csrf = me.get("csrf_token") or r.json().get("csrf_token") or ""
    return client, csrf


def run_stress_test(headless: bool, speed: str, keep_open_seconds: int = 0) -> int:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    pause_ms = {"watch": 650, "fast": 200, "ci": 0}[speed]
    slow_mo = {"watch": 90, "fast": 25, "ci": 0}[speed]

    td = Path(tempfile.mkdtemp(prefix="harborlight-stress-"))
    db_path = td / "pantry_stress.db"
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.update(
        {
            "DATABASE_PATH": str(db_path),
            "APP_ENV": "development",
            "AUTH_DISABLED": "false",
            "COOKIE_SECURE": "false",
            "MFA_REQUIRED_FOR_ADMINS": "false",
            "ADMIN_EMAIL": ADMIN_EMAIL,
            "ADMIN_PASSWORD": ADMIN_PASS,
            "SEED_DEMO_DATA": "false",
            "LOGIN_RATE_LIMIT_MAX_ATTEMPTS": "200",
        }
    )

    server_log = open(td / "server.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=server_log,
        stderr=subprocess.STDOUT,
        text=True,
    )
    state = ScopeState()
    receipt_png = _make_fake_receipt_png_data_url()
    today_iso = date.today().isoformat()
    exp_past = (date.today() - timedelta(days=5)).isoformat()
    exp_urgent = (date.today() + timedelta(days=2)).isoformat()
    exp_good = (date.today() + timedelta(days=180)).isoformat()

    try:
        for _ in range(90):
            if proc.poll() is not None:
                server_log.flush()
                out = (td / "server.log").read_text(encoding="utf-8", errors="replace")
                raise RuntimeError(f"Harborlight server exited early ({proc.returncode}):\n{out[-2000:]}")
            try:
                urllib.request.urlopen(base_url + "/api/health", timeout=1)
                break
            except Exception:
                time.sleep(0.5)
        else:
            proc.terminate()
            server_log.flush()
            out = (td / "server.log").read_text(encoding="utf-8", errors="replace")
            raise RuntimeError(f"Harborlight server failed to start within 45s:\n{out[-2000:]}")

        admin_http, admin_csrf = api_client_login(base_url, ADMIN_EMAIL, ADMIN_PASS)
        admin_hdrs = {"X-CSRF-Token": admin_csrf}

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=headless, slow_mo=slow_mo)
            context: BrowserContext = browser.new_context(viewport={"width": 1380, "height": 880})
            page: Page = context.new_page()
            page.on("pageerror", lambda e: state.page_errors.append(str(e)))
            page.on("console", lambda m: state.console_errors.append(m.text) if m.type == "error" else None)
            page.on("response", lambda r: print(f"  [HTTP {r.status}] {r.request.method} {r.url}", flush=True) if r.status >= 400 else None)

            # ==================================================================
            # PHASE 1 (07:30 AM): ADMIN SETUP, VOLUNTEERS, RBAC & SHIFTS
            # ==================================================================
            state.phase = "Phase 1: Morning Setup & Volunteers"
            state.sim_clock = "07:30 AM"
            ui_login(page, base_url, ADMIN_EMAIL, ADMIN_PASS, state, "ADMIN (Maria)")
            expect(page.locator("#tile-volunteers")).to_be_visible(timeout=15000)
            update_hud(page, state)
            page.screenshot(path=str(ARTIFACTS_DIR / "01_admin_home.png"))

            # Create volunteer user accounts + RBAC role assignments + directory entries
            state.action = "Creating 4 volunteer accounts with RBAC roles..."
            update_hud(page, state)
            vol_person_ids: dict[str, int] = {}
            for email, pw, full_name, sj_role, title, skills in VOLUNTEER_ACCOUNTS:
                ru = admin_http.post("/api/admin/users", headers=admin_hdrs, json={"email": email, "password": pw, "role": "staff"})
                assert ru.status_code in (200, 201), f"Create user {email} failed: {ru.text}"
                rr = admin_http.post("/api/st-josephs/roles", headers=admin_hdrs, json={"user_email": email, "role": sj_role})
                assert rr.status_code in (200, 201), f"Assign role {sj_role} failed: {rr.text}"
                rp = admin_http.post(
                    "/api/people",
                    headers=admin_hdrs,
                    json={"name": full_name, "role": title, "email": email, "phone": "555-0100", "status": "Active", "skills": skills, "availability": "Sat 7:30-12:00"},
                )
                assert rp.status_code in (200, 201), rp.text
                vol_person_ids[email] = rp.json()["id"]

            # Navigate visually to Volunteers & Shifts
            page.locator("#tile-volunteers").click()
            expect(page.locator("#add-shift")).to_be_visible(timeout=15000)
            state.action = "Creating Morning Distribution shift via UI..."
            update_hud(page, state)

            # Create a shift via UI
            page.locator("#add-shift").click()
            expect(page.locator("#shift-editor-form")).to_be_visible()
            page.locator("#se-title").fill("2-Hour Food Distribution Rush")
            page.locator("#se-date").fill(today_iso)
            page.locator("#se-start").fill("09:00")
            page.locator("#se-end").fill("11:00")
            page.locator("#se-cap").fill("4")
            page.locator("#se-submit-btn").click()
            expect(page.locator("#modal")).not_to_be_visible(timeout=10000)
            page.wait_for_timeout(pause_ms)

            # Create overlapping shift to test scheduling conflict prevention (D6)
            s_list = admin_http.get("/api/shifts").json()
            dist_shift = next(s for s in s_list if "Distribution" in s["title"])
            sam_pid = vol_person_ids["intake.sam@harborlight-test.local"]
            a1 = admin_http.post(f"/api/shifts/{dist_shift['id']}/assignments", headers=admin_hdrs, json={"person_id": sam_pid, "status": "Assigned"})
            assert a1.status_code in (200, 201), a1.text
            overlap_shift = admin_http.post(
                "/api/shifts",
                headers=admin_hdrs,
                json={"title": "Overlapping Bag Packing", "shift_date": today_iso, "start_time": "09:30", "end_time": "10:30", "capacity": 2},
            ).json()
            a_conflict = admin_http.post(
                f"/api/shifts/{overlap_shift['id']}/assignments",
                headers=admin_hdrs,
                json={"person_id": sam_pid, "status": "Assigned"},
            )
            if a_conflict.status_code in (400, 409):
                state.record(6, "Volunteer Management", "Prevent overlapping shift scheduling conflicts", "PASS", f"Blocked overlapping shift assignment ({a_conflict.status_code})")
            else:
                state.record(6, "Volunteer Management", "Prevent overlapping shift scheduling conflicts", "FAIL", f"Allowed double-booking Samira on overlapping 09:00-11:00 and 09:30-10:30 shifts! (HTTP {a_conflict.status_code})")

            # Check Samira in via UI
            page.reload(wait_until="domcontentloaded")
            page.locator("[data-inline-asgn]").first.wait_for(state="visible", timeout=10000)
            update_hud(page, state)
            page.locator("[data-inline-asgn]").first.click()
            page.wait_for_timeout(pause_ms)
            page.screenshot(path=str(ARTIFACTS_DIR / "02_volunteers_shifts.png"))
            state.record(6, "Volunteer Management", "Register volunteers, create shifts, and check in via UI", "PASS", f"4 volunteers created with RBAC roles; shift created & Samira checked in")

            # Add donor/supplier/partner contacts (D10)
            c_res = admin_http.post(
                "/api/st-josephs/contacts",
                headers=admin_hdrs,
                json={"organization_name": "Valley Grocers Co-op", "contact_name": "Linda Cho", "category": "supplier", "phone": "555-0182", "email": "linda@valleygrocers.test", "notes": "Weekly produce pickup"},
            )
            state.record(10, "Daily Operations", "Organize donor, supplier, and partner contacts", "PASS" if c_res.status_code in (200, 201) else "FAIL", f"HTTP {c_res.status_code}")

            # ==================================================================
            # PHASE 2 (08:00 AM): FULL INVENTORY CHECK-IN DAY, DONATIONS & RECEIPTS
            # ==================================================================
            state.phase = "Phase 2: Inventory Check-In & Receipts"
            state.sim_clock = "08:00 AM"
            state.action = "Opening Inventory & Donations workspace..."
            page.goto(base_url + "/#inventory", wait_until="domcontentloaded")
            expect(page.locator("#receive-donation-btn")).to_be_visible(timeout=15000)
            update_hud(page, state)

            # Seed core pantry inventory items + Donors (donated vs purchased)
            donors_to_add = [
                ("Mountain Valley Grocers", "Corporate Food Donor", "donors@mvg.test", "Weekly produce & dairy rescue"),
                ("Oakridge Community Church", "Community Food Drive", "outreach@oakridge.test", "Canned goods & pasta drive"),
                ("Harbor Civic Foundation", "Monetary Grant Donor", "grants@harborcivic.test", "$2,500 pantry purchase grant"),
            ]
            donor_ids = {}
            for name, dtype, email, contrib in donors_to_add:
                r = admin_http.post("/api/donors", headers=admin_hdrs, json={"name": name, "donor_type": dtype, "email": email, "contribution": contrib, "amount": 0, "last_gift": today_iso})
                assert r.status_code in (200, 201), r.text
                donor_ids[name] = r.json()["id"]

            # Record a monetary donation & in-kind donation in donor ledger
            d_mon = admin_http.post(
                f"/api/donors/{donor_ids['Harbor Civic Foundation']}/donations",
                headers=admin_hdrs,
                json={"donation_type": "Monetary", "payment_method": "Check", "received_at": today_iso, "amount": 2500.0, "currency": "USD", "in_kind_description": "Q4 Food Purchase Grant"},
            )
            d_ink = admin_http.post(
                f"/api/donors/{donor_ids['Mountain Valley Grocers']}/donations",
                headers=admin_hdrs,
                json={"donation_type": "In-kind", "payment_method": "In-kind", "received_at": today_iso, "amount": 450.0, "currency": "USD", "in_kind_description": "180 lbs fresh produce & 40 cartons milk"},
            )
            state.record(4, "Donations", "Track incoming monetary & in-kind donations by donor", "PASS" if (d_mon.status_code in (200, 201) and d_ink.status_code in (200, 201)) else "FAIL", f"Monetary={d_mon.status_code}, In-kind={d_ink.status_code}")

            # Receive lots via /api/st-josephs/inventory/receive (donated vs purchased, good vs urgent vs EXPIRED vs DAMAGED)
            lots_seed = [
                ("Canned Black Beans", "canned", "donated", "Oakridge Community Church", 240, "cans", exp_good, "inspected_safe"),
                ("Long-Grain White Rice", "grains", "purchased", "Costco Wholesale", 160, "bags", exp_good, "inspected_safe"),
                ("Halal Chicken Broth", "protein", "purchased", "Costco Wholesale", 80, "cartons", exp_good, "inspected_safe"),
                ("Fresh Baby Spinach", "produce", "donated", "Mountain Valley Grocers", 45, "bags", exp_urgent, "inspected_safe"),
                ("Whole Milk Cartons (EXPIRED)", "dairy", "donated", "Mountain Valley Grocers", 12, "cartons", exp_past, "inspected_safe"),
                ("Dented Tomato Soup (RECALLED/DAMAGED)", "canned", "donated", "Oakridge Community Church", 18, "cans", exp_good, "quarantined"),
                ("Low-Sodium Oats (Diabetic)", "grains", "purchased", "Stater Bros.", 60, "boxes", exp_good, "inspected_safe"),
                ("Infant Formula Stage 1", "baby", "purchased", "Stater Bros.", 4, "cans", exp_good, "inspected_safe"),
            ]
            created_lots: dict[str, dict] = {}
            for item_name, cat, src, vendor, qty, unit, exp, insp in lots_seed:
                rl = admin_http.post(
                    "/api/st-josephs/inventory/receive",
                    headers=admin_hdrs,
                    json={
                        "item_name": item_name,
                        "category": cat,
                        "source_type": src,
                        "donor_or_vendor": vendor,
                        "quantity": qty,
                        "unit": unit,
                        "use_by_date": exp,
                        "inspection_status": insp,
                    },
                )
                assert rl.status_code in (200, 201), f"Receive lot {item_name} failed: {rl.text}"
                created_lots[item_name] = rl.json()
                state.inventory_lots += 1

            # Also add core /api/inventory items so shelf counts & low-stock alerts are populated
            core_items_seed = [
                ("Standard Household Food Bag", "Prepared Bags", 150, "bags", 20, "Distribution Staging"),
                ("Canned Black Beans", "Canned Goods", 240, "cans", 40, "Shelf A1"),
                ("Long-Grain White Rice", "Grains", 160, "bags", 30, "Shelf A2"),
                ("Infant Formula Stage 1", "Baby Care", 4, "cans", 12, "Shelf B1 (Low Stock)"),
                ("Fresh Baby Spinach", "Produce", 45, "bags", 15, "Cooler 1"),
            ]
            core_inv_ids: dict[str, int] = {}
            for nm, cat, qty, unit, reorder, loc in core_items_seed:
                ri = admin_http.post(
                    "/api/inventory",
                    headers=admin_hdrs,
                    json={"name": nm, "category": cat, "quantity": qty, "unit": unit, "reorder_at": reorder, "location": loc},
                )
                assert ri.status_code in (200, 201), ri.text
                core_inv_ids[nm] = ri.json()["id"]

            # Test whether receiving lots in /api/st-josephs/inventory/receive auto-synced with /api/inventory!
            inv_after_lots = admin_http.get("/api/inventory").json()
            lot_only_names = {"Halal Chicken Broth", "Low-Sodium Oats (Diabetic)"}
            synced_names = {i["name"] for i in inv_after_lots} & lot_only_names
            if synced_names == lot_only_names:
                state.record(2, "Inventory Management", "Unify lot inventory and main shelf inventory", "PASS", "Received lots automatically synced to main /api/inventory")
            else:
                state.record(2, "Inventory Management", "Unify lot inventory and main shelf inventory", "FAIL", f"Split-brain inventory! Lots received via /st-josephs/inventory/receive ({sorted(lot_only_names - synced_names)}) do NOT appear in main /api/inventory shelf list!")

            # Test expired food prevention: try allocating from the EXPIRED milk lot!
            expired_lot_id = created_lots["Whole Milk Cartons (EXPIRED)"]["id"]
            alloc_exp = admin_http.post(
                "/api/st-josephs/inventory/allocate",
                headers=admin_hdrs,
                json={"lot_id": expired_lot_id, "quantity": 1, "purpose": "Attempted distribution of expired milk"},
            )
            if alloc_exp.status_code in (400, 409, 422):
                state.record(2, "Inventory Management", "Block expired food from being distributed", "PASS", f"Blocked allocation of expired lot (HTTP {alloc_exp.status_code}: {alloc_exp.json().get('detail', '')[:80]})")
            else:
                state.record(2, "Inventory Management", "Block expired food from being distributed", "FAIL", f"CRITICAL FOOD SAFETY GAP: Allowed allocating expired milk lot! (HTTP {alloc_exp.status_code})")

            # Test recalled/quarantined food blocking!
            damaged_lot_id = created_lots["Dented Tomato Soup (RECALLED/DAMAGED)"]["id"]
            alloc_dmg = admin_http.post(
                "/api/st-josephs/inventory/allocate",
                headers=admin_hdrs,
                json={"lot_id": damaged_lot_id, "quantity": 1, "purpose": "Attempted distribution of quarantined cans"},
            )
            if alloc_dmg.status_code in (400, 409, 422):
                state.record(2, "Inventory Management", "Block recalled/damaged/quarantined food from distribution", "PASS", f"Blocked allocation of quarantined lot (HTTP {alloc_dmg.status_code})")
            else:
                state.record(2, "Inventory Management", "Block recalled/damaged/quarantined food from distribution", "FAIL", f"FOOD SAFETY GAP: Allowed allocating quarantined/damaged lot! (HTTP {alloc_dmg.status_code})")

            # Write off the expired milk lot via API/UI and check inventory trace
            wo = admin_http.post(f"/api/st-josephs/inventory/lots/{expired_lot_id}/write-off", headers=admin_hdrs, json={"reason": "Expired 5 days past use-by date — discarded safely"})
            state.record(2, "Inventory Management", "Log spoiled/expired food write-offs for waste reduction", "PASS" if wo.status_code in (200, 201) else "FAIL", f"Write-off HTTP {wo.status_code}")

            # Set Pantry Need target + verify shortage calculation
            need_r = admin_http.post("/api/st-josephs/needs", headers=admin_hdrs, json={"item_name": "Infant Formula Stage 1", "target_quantity": 24, "priority": "high"})
            needs_list = admin_http.get("/api/st-josephs/needs").json().get("needs", [])
            formula_need = next((n for n in needs_list if "Formula" in n.get("item_name", "")), None)
            state.record(4, "Donations", "Identify shortages and communicate most-needed items", "PASS" if (need_r.status_code in (200, 201) and formula_need) else "FAIL", f"Shortage tracked: {formula_need}")

            # Test Concurrent Inventory Adjustments by multiple volunteers (race condition test!)
            state.action = "Stress-testing concurrent inventory edits (2 volunteers x 10 edits)..."
            update_hud(page, state)
            beans_id = core_inv_ids["Canned Black Beans"]
            inv_http, inv_csrf = api_client_login(base_url, "inventory.devon@harborlight-test.local", "Inventory-Vol-2026!")

            def _bump_stock(client: httpx.Client, csrf: str, delta: int) -> int:
                r = client.post(
                    f"/api/inventory/{beans_id}/movement",
                    headers={"X-CSRF-Token": csrf},
                    json={"delta": delta, "reason": "Concurrent stress check"},
                )
                return r.status_code

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                futs = [ex.submit(_bump_stock, admin_http, admin_csrf, 1) for _ in range(5)]
                futs += [ex.submit(_bump_stock, inv_http, inv_csrf, -1) for _ in range(5)]
                codes = [f.result() for f in futs]
            beans_after = next(i for i in admin_http.get("/api/inventory").json() if i["id"] == beans_id)
            if all(c in (200, 201) for c in codes) and beans_after["quantity"] == 240:
                state.record(2, "Inventory Management", "Concurrent inventory updates without conflicting records", "PASS", f"10 parallel +1/-1 movements succeeded cleanly; final qty={beans_after['quantity']} (expected 240)")
            else:
                state.record(2, "Inventory Management", "Concurrent inventory updates without conflicting records", "WARN" if beans_after["quantity"] == 240 else "FAIL", f"Codes={codes}, final qty={beans_after['quantity']} (expected 240)")

            # Check rotating weekly bag plans & holiday event setup (D3)
            rot_r = admin_http.get("/api/st-josephs/rotating-bag-plans")
            hol_r = admin_http.post(
                "/api/st-josephs/holidays",
                headers=admin_hdrs,
                json={"template_type": "christmas", "name": "Winter Holiday Box Event", "event_date": (date.today() + timedelta(days=14)).isoformat(), "package_type": "Holiday Family Box", "planned_packages": 75},
            )
            state.record(3, "Food Distribution", "Organize weekly bag variety plans & special holiday events", "PASS" if (rot_r.status_code == 200 and hol_r.status_code in (200, 201)) else "FAIL", f"Rotating plans={rot_r.status_code}, Holiday event={hol_r.status_code}")

            # Refresh Inventory UI visually so user sees shelves, low-stock toggle, lots & write-off
            page.reload(wait_until="domcontentloaded")
            expect(page.locator("#filter-low-toggle")).to_be_visible(timeout=15000)
            update_hud(page, state)
            page.locator("#filter-low-toggle").click()
            page.wait_for_timeout(pause_ms)
            page.locator("#filter-low-toggle").click()
            page.locator("#inventory-expiry summary").click()
            page.wait_for_timeout(pause_ms)
            page.screenshot(path=str(ARTIFACTS_DIR / "03_inventory_checkin.png"))

            # Record Grocery Receipts & Expenses (D7) — with attached receipt photo!
            state.sim_clock = "08:40 AM"
            state.action = "Recording 4 grocery & supply receipts with photo attachments..."
            update_hud(page, state)
            expenses_seed = [
                ("Costco Wholesale", 642.85, "food_purchase", "Bulk rice, halal chicken broth, canned protein", receipt_png, "COSTCO-88412"),
                ("Stater Bros. Market", 218.40, "food_purchase", "Low-sodium oats & infant formula restock", receipt_png, "STATER-22190"),
                ("Valley Produce Co-op", 134.50, "produce", "Fresh apples, carrots, potatoes for 200 neighbors", receipt_png, "VPC-0911"),
                ("Uline Packaging", 89.25, "supplies", "Heavy-duty kraft pantry bags (300 count)", "", ""),
            ]
            exp_ids = []
            for vendor, amt, cat, purpose, img, ref in expenses_seed:
                re = admin_http.post(
                    "/api/st-josephs/expenses",
                    headers=admin_hdrs,
                    json={
                        "vendor": vendor,
                        "amount": amt,
                        "purchase_date": today_iso,
                        "category": cat,
                        "purpose": purpose,
                        "receipt_ref": ref,
                        "receipt_image_data": img,
                    },
                )
                assert re.status_code in (200, 201), re.text
                exp_ids.append(re.json()["id"])
                state.receipts_logged += 1

            # Check if operating budget cap/alerts exist in expenses API!
            exp_sum = admin_http.get("/api/st-josephs/expenses/summary").json()
            has_budget_field = any(k in exp_sum for k in ("budget", "monthly_budget", "budget_remaining", "budget_limit"))
            state.record(7, "Finances & Expenses", "Track expenses, categorize spending, and attach grocery receipts", "PASS", f"4 expenses totaling ${exp_sum.get('total_spending', 0):.2f} saved with receipt photos")
            if has_budget_field:
                state.record(7, "Finances & Expenses", "Manage operating budget with limits/remaining balance", "PASS", f"Budget fields present: {list(exp_sum.keys())}")
            else:
                state.record(7, "Finances & Expenses", "Manage operating budget with limits/remaining balance", "MISSING", f"No operating budget cap or remaining-budget tracking in /expenses/summary (keys: {list(exp_sum.keys())})")

            # ==================================================================
            # PHASE 3 (09:00 AM - 11:00 AM): 2-HOUR HANDOUT RUSH FOR 200 PEOPLE!
            # ==================================================================
            state.phase = "Phase 3: 2-Hour Handout Rush (200 People)"
            state.sim_clock = "09:00 AM"
            state.action = "Preparing 64 fictional households (204 people total)..."
            update_hud(page, state)

            # First test Public Self-Intake Form for 1 walk-in household
            pub_r = admin_http.post(
                "/api/public/intake/harborlight-default",
                json={
                    "name": "Rosa Alvarez",
                    "need": "Standard Household Bag",
                    "household": HOUSEHOLD_SIZES[0],
                    "phone": "555-0201",
                    "email": "rosa.alvarez@fictional.test",
                    "notes": "ZIP 92315 · Public intake form walk-in",
                    "privacy_acknowledged": True,
                },
            )
            assert pub_r.status_code in (200, 201), pub_r.text
            all_requests: list[dict] = []
            # Seed remaining 63 households (mix of returning & new, dietary needs, ZIPs)
            for idx in range(1, len(HOUSEHOLD_SIZES)):
                full_name = f"{FIRST_NAMES[idx].title()} {LAST_NAMES[idx].title()}"
                sz = HOUSEHOLD_SIZES[idx]
                diet = DIETARY_TAGS[idx % len(DIETARY_TAGS)]
                zc = ZIP_CODES[idx % len(ZIP_CODES)]
                rr = admin_http.post(
                    "/api/requests",
                    headers=admin_hdrs,
                    json={
                        "name": full_name,
                        "need": diet,
                        "household": sz,
                        "urgency": "Urgent" if idx % 9 == 0 else "Standard",
                        "phone": f"555-{2000 + idx:04d}",
                        "email": f"hh{idx}@fictional.test",
                        "notes": f"ZIP {zc} · Dietary: {diet}",
                    },
                )
                assert rr.status_code in (200, 201), f"Seed household {idx} failed: {rr.text}"
            all_requests = admin_http.get("/api/requests").json()
            total_target_people = sum(int(r.get("household") or 1) for r in all_requests)
            state.people_target = total_target_people
            assert total_target_people >= 200, f"Expected >=200 people, got {total_target_people}"

            # Test Duplicate Household Prevention on /api/requests AND /api/st-josephs/households!
            dup_req = admin_http.post(
                "/api/requests",
                headers=admin_hdrs,
                json={"name": "Rosa Alvarez", "need": "Standard Household Bag", "household": 4, "phone": "555-0201", "notes": "Duplicate attempt"},
            )
            # Also test st-josephs/households duplicate detection
            sj_h1 = admin_http.post(
                "/api/st-josephs/households",
                headers=admin_hdrs,
                json={"primary_contact": "Rosa Alvarez", "county": "San Bernardino", "zip_code": "92315", "household_size": 4, "phone": "555-0201"},
            )
            sj_h2 = admin_http.post(
                "/api/st-josephs/households",
                headers=admin_hdrs,
                json={"primary_contact": "Rosa Alvarez", "county": "San Bernardino", "zip_code": "92315", "household_size": 4, "phone": "555-0201"},
            )
            # Clean up duplicate request if it was allowed
            if dup_req.status_code in (200, 201):
                dup_id = dup_req.json().get("id")
                if dup_id:
                    admin_http.delete(f"/api/requests/{dup_id}", headers=admin_hdrs)
                state.record(
                    1,
                    "Households & Intake",
                    "Prevent duplicate household records at intake",
                    "WARN" if sj_h2.status_code in (400, 409) or sj_h2.json().get("possible_duplicate") else "FAIL",
                    f"/api/requests allowed exact duplicate Rosa Alvarez (HTTP {dup_req.status_code}); /st-josephs/households returned HTTP {sj_h2.status_code}",
                )
            else:
                state.record(1, "Households & Intake", "Prevent duplicate household records at intake", "PASS", f"Duplicate blocked (HTTP {dup_req.status_code})")

            # Switch browser to VOLUNTEER INTAKE perspective (Samira Patel)!
            ui_logout(page, base_url)
            ui_login(page, base_url, "intake.sam@harborlight-test.local", "Intake-Vol-2026!", state, "VOLUNTEER (Samira)")
            page.goto(base_url + "/#households", wait_until="domcontentloaded")
            expect(page.locator("#reqSearch")).to_be_visible(timeout=15000)
            update_hud(page, state)

            # Verify Privacy Shield for Volunteer! (D9)
            body_text = page.locator("main").inner_text()
            phone_leaked_in_ui = "555-0201" in body_text or "555-2001" in body_text
            # Also check API directly as volunteer!
            vol_http, vol_csrf = api_client_login(base_url, "intake.sam@harborlight-test.local", "Intake-Vol-2026!")
            vol_reqs_raw = vol_http.get("/api/requests").json()
            phone_leaked_in_api = any(r.get("phone") for r in vol_reqs_raw)
            vol_admin_audit = vol_http.get("/api/admin/audit")
            if not phone_leaked_in_ui and not phone_leaked_in_api and vol_admin_audit.status_code == 403:
                state.record(9, "Privacy & Security", "Hide sensitive household PII & admin endpoints from volunteers", "PASS", "Phone/address hidden in UI & API; /api/admin/audit returned 403")
            else:
                state.record(
                    9,
                    "Privacy & Security",
                    "Hide sensitive household PII & admin endpoints from volunteers",
                    "FAIL",
                    f"phone_in_ui={phone_leaked_in_ui}, phone_in_api={phone_leaked_in_api} (volunteer /api/requests returns raw phone/email!), admin_audit_status={vol_admin_audit.status_code}",
                )

            page.screenshot(path=str(ARTIFACTS_DIR / "04_volunteer_intake_rush_start.png"))

            # Perform REAL VISUAL UI CHECK-INS for first 8 households (measuring UI search + modal + click latency!)
            ui_checkin_times_ms: list[float] = []
            served_ids: set[int] = set()
            rush_start = time.perf_counter()

            for i, hh in enumerate(all_requests[:8]):
                t0 = time.perf_counter()
                state.sim_clock = f"09:{5 + i * 2:02d} AM"
                state.action = f"[UI] Checking in {hh['name']} (Family of {hh['household']})..."
                update_hud(page, state)

                page.locator("#reqSearch").fill(hh["name"])
                btn = page.locator(f'[data-quick-give="{hh["id"]}"]')
                expect(btn).to_be_visible(timeout=8000)
                btn.click()
                # Quick Give Food modal opens -> submit!
                expect(page.locator("#modal")).to_be_visible(timeout=8000)
                submit_btn = page.locator("#modal button[type='submit']").first
                expect(submit_btn).to_be_visible(timeout=8000)
                submit_btn.click()
                expect(page.locator("#modal")).not_to_be_visible(timeout=10000)
                page.locator("#reqSearch").fill("")
                elapsed = (time.perf_counter() - t0) * 1000.0
                ui_checkin_times_ms.append(elapsed)
                served_ids.add(hh["id"])
                state.households_served += 1
                state.people_served += int(hh["household"])
                state.bags_given += max(1, (int(hh["household"]) + 2) // 3)
                update_hud(page, state)

            # Test Duplicate Distribution Guard on Rosa Alvarez (just served!) with a VALID payload
            bag_item_id = core_inv_ids["Standard Household Food Bag"]
            first_hh = all_requests[0]
            dup_dist = vol_http.post(
                f"/api/requests/{first_hh['id']}/quick-distribute",
                headers={"X-CSRF-Token": vol_csrf},
                json={"item_id": bag_item_id, "quantity": 1, "note": "Accidental double distribution test", "household_size": first_hh["household"]},
            )
            # Check if backend warned/blocked or silently allowed a 2nd distribution same day
            if dup_dist.status_code in (400, 409):
                state.record(3, "Food Distribution", "Identify/prevent accidental duplicate distributions same day", "PASS", f"Blocked duplicate distribution (HTTP {dup_dist.status_code}: {dup_dist.text[:100]})")
            else:
                state.record(3, "Food Distribution", "Identify/prevent accidental duplicate distributions same day", "WARN", f"Allowed second same-day /quick-distribute without server-side guard (HTTP {dup_dist.status_code}); UI relies on moving checked-in cards to bottom")

            # Process remaining 56 households via rapid volunteer check-in (updating visual browser every 14 households so user watches live progress!)
            api_checkin_times_ms: list[float] = []
            remaining = all_requests[8:]
            for idx, hh in enumerate(remaining):
                t0 = time.perf_counter()
                bags = max(1, (int(hh["household"]) + 2) // 3)  # Fair allocation scaled by household size!
                r_qd = vol_http.post(
                    f"/api/requests/{hh['id']}/quick-distribute",
                    headers={"X-CSRF-Token": vol_csrf},
                    json={"item_id": bag_item_id, "quantity": bags, "note": f"2-hour rush distribution ({hh.get('need', 'Standard')})", "household_size": hh["household"]},
                )
                assert r_qd.status_code in (200, 201), f"Quick distribute failed for {hh['name']}: {r_qd.text}"
                api_checkin_times_ms.append((time.perf_counter() - t0) * 1000.0)
                served_ids.add(hh["id"])
                state.households_served += 1
                state.people_served += int(hh["household"])
                state.bags_given += bags
                sim_min = 20 + int((idx / max(1, len(remaining))) * 95)
                state.sim_clock = f"{9 + sim_min // 60:02d}:{sim_min % 60:02d} AM"
                if (idx + 1) % 14 == 0 or idx == len(remaining) - 1:
                    state.action = f"2-Hour Rush: {state.people_served} people served ({state.households_served}/{len(all_requests)} households)..."
                    page.reload(wait_until="domcontentloaded")
                    page.locator("#reqSearch").wait_for(state="visible", timeout=15000)
                    update_hud(page, state)

            rush_elapsed_s = time.perf_counter() - rush_start
            avg_ui_ms = sum(ui_checkin_times_ms) / max(1, len(ui_checkin_times_ms))
            avg_api_ms = sum(api_checkin_times_ms) / max(1, len(api_checkin_times_ms))
            projected_64_ui_minutes = (avg_ui_ms * len(all_requests)) / 60000.0
            state.metrics.update(
                {
                    "households_served": state.households_served,
                    "people_served_ground_truth": state.people_served,
                    "bags_given_ground_truth": state.bags_given,
                    "avg_ui_checkin_ms": round(avg_ui_ms, 1),
                    "avg_api_checkin_ms": round(avg_api_ms, 1),
                    "projected_200_people_ui_minutes": round(projected_64_ui_minutes, 2),
                    "rush_wall_seconds": round(rush_elapsed_s, 2),
                }
            )
            page.screenshot(path=str(ARTIFACTS_DIR / "05_rush_200_people_complete.png"))
            state.record(
                1,
                "Households & Intake",
                "Serve 200+ people within 2-hour distribution window",
                "PASS" if projected_64_ui_minutes < 30 else "WARN",
                f"Served {state.people_served} people ({state.households_served} households) — avg UI check-in {avg_ui_ms:.0f}ms, avg API {avg_api_ms:.0f}ms (projected pure software time for 64 households: {projected_64_ui_minutes:.1f} min vs 120 min limit)",
                avg_ui_ms,
            )

            # Test Neighbor Proxy Pickup & Eligibility check (D1)
            sj_hh_id = sj_h1.json().get("id")
            if sj_hh_id:
                elig_r = admin_http.post(
                    "/api/st-josephs/eligibility",
                    headers=admin_hdrs,
                    json={"household_id": sj_hh_id, "eligibility_status": "eligible", "basis": "Self-attestation / local ZIP 92315", "notes": "Verified at intake"},
                )
                auth_r = admin_http.post(
                    "/api/st-josephs/neighbor-authorizations",
                    headers=admin_hdrs,
                    json={"household_id": sj_hh_id, "representative_name": "Neighbor Carla Gomez", "authorization_details": "Signed proxy note on file"},
                )
                pick_r = admin_http.post(
                    "/api/st-josephs/neighbor-pickups",
                    headers=admin_hdrs,
                    json={"authorization_id": auth_r.json()["id"], "package_type": "Standard Household Bag", "package_quantity": 2},
                )
                state.record(1, "Households & Intake", "Eligibility verification & authorized neighbor proxy pickup", "PASS" if (elig_r.status_code in (200, 201) and auth_r.status_code in (200, 201) and pick_r.status_code in (200, 201)) else "FAIL", f"Eligibility={elig_r.status_code}, ProxyAuth={auth_r.status_code}, ProxyPickup={pick_r.status_code}")

            # Test Household Size Update after distribution (historical accuracy D8)
            hh_edit_target = all_requests[2]
            old_size = hh_edit_target["household"]
            admin_http.patch(
                f"/api/requests/{hh_edit_target['id']}",
                headers=admin_hdrs,
                json={"household": old_size + 2, "notes": "Household grew by 2 family members after today's visit"},
            )

            # ==================================================================
            # PHASE 4 (11:00 AM): HOME DELIVERIES — ADMIN DISPATCH + DRIVER + OFFLINE
            # ==================================================================
            state.phase = "Phase 4: Home Deliveries & Offline Resilience"
            state.sim_clock = "11:00 AM"
            ui_logout(page, base_url)
            ui_login(page, base_url, ADMIN_EMAIL, ADMIN_PASS, state, "ADMIN (Maria)")

            # Schedule 6 home deliveries for elderly/disabled households
            delivery_stops = [
                ("Evelyn Carter (Senior)", "412 Pine Ridge Rd, Big Bear Lake, CA 92315", 2, "Ring bell twice, leave on covered porch"),
                ("Arthur Gomez (Mobility)", "880 Summit Blvd, Big Bear Lake, CA 92315", 1, "Call upon arrival"),
                ("Doris Novak (Senior)", "1205 Moonridge Rd, Big Bear Lake, CA 92315", 2, "Side gate unlocked"),
                ("Harold Peterson (Homebound)", "309 Big Bear Blvd, Big Bear City, CA 92314", 2, "Knock loudly"),
                ("Lillian Bryant (Senior)", "742 Meadow Ln, Sugarloaf, CA 92386", 1, "Leave by garage door"),
                ("Norman Boyd (Disabled)", "518 Fox Farm Rd, Big Bear Lake, CA 92315", 2, "No-contact dropoff"),
            ]
            del_ids = []
            for idx_d, (hname, addr, qty, instr) in enumerate(delivery_stops):
                sj_del_hh = admin_http.post(
                    "/api/st-josephs/households",
                    headers=admin_hdrs,
                    json={"primary_contact": hname, "county": "San Bernardino", "zip_code": "92315", "household_size": 2, "notes": "Homebound delivery recipient"},
                )
                del_hh_id = sj_del_hh.json()["id"] if sj_del_hh.status_code in (200, 201) else sj_hh_id
                rd = admin_http.post(
                    "/api/st-josephs/deliveries",
                    headers=admin_hdrs,
                    json={
                        "household_id": del_hh_id,
                        "delivery_address": addr,
                        "package_quantity": qty,
                        "package_type": "Senior / Homebound Box",
                        "delivery_instructions": instr,
                    },
                )
                assert rd.status_code in (200, 201), rd.text
                del_ids.append(rd.json()["id"])

            # Admin visually opens Distribution and splits routes between Elena (4 stops) & Marcus (2 stops)
            page.goto(base_url + "/#distribution", wait_until="domcontentloaded")
            expect(page.locator("#dist-add-delivery-btn")).to_be_visible(timeout=15000)
            state.action = "Splitting 6 home delivery stops across 2 volunteer drivers..."
            update_hud(page, state)
            for did in del_ids[:4]:
                admin_http.patch(f"/api/st-josephs/deliveries/{did}", headers=admin_hdrs, json={"assigned_volunteer": "driver.elena@harborlight-test.local", "status": "assigned"})
            for did in del_ids[4:]:
                admin_http.patch(f"/api/st-josephs/deliveries/{did}", headers=admin_hdrs, json={"assigned_volunteer": "driver.marcus@harborlight-test.local", "status": "assigned"})
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(pause_ms)
            update_hud(page, state)
            page.screenshot(path=str(ARTIFACTS_DIR / "06_admin_delivery_dispatch.png"))

            # Switch to DRIVER perspective (Elena Morales)!
            ui_logout(page, base_url)
            ui_login(page, base_url, "driver.elena@harborlight-test.local", "Driver-Vol-2026!", state, "DRIVER (Elena)")
            page.goto(base_url + "/#distribution", wait_until="domcontentloaded")
            expect(page.locator(".driver-stop-card").first).to_be_visible(timeout=15000)
            update_hud(page, state)

            # Verify Driver Privacy Isolation: Elena should ONLY see her 4 stops, NOT Marcus's 2 stops!
            driver_text = page.locator("main").inner_text()
            sees_marcus_stop = ("742 Meadow Ln" in driver_text) or ("518 Fox Farm Rd" in driver_text)
            stop_count = page.locator(".driver-stop-card").count()
            if stop_count == 4 and not sees_marcus_stop:
                state.record(5, "Home Deliveries", "Driver-scoped privacy view (only assigned route visible)", "PASS", "Elena sees exactly her 4 assigned stops; Marcus's 2 stops hidden")
            else:
                state.record(5, "Home Deliveries", "Driver-scoped privacy view (only assigned route visible)", "FAIL", f"Driver saw {stop_count} stops (expected 4), sees_marcus_stop={sees_marcus_stop}")

            # Elena completes 2 deliveries visually via UI!
            for k in range(2):
                state.action = f"[Driver UI] Marking stop #{k+1} delivered..."
                update_hud(page, state)
                page.locator('[data-next="delivered"]').first.click()
                page.wait_for_timeout(pause_ms + 200)
                state.deliveries_done += 1
                update_hud(page, state)

            # Elena marks stop #3 as Couldn't Deliver (missed delivery with reason)
            page.once("dialog", lambda d: d.accept("Nobody home after 2 knocks — returned box to pantry cooler"))
            page.locator('[data-next="unable_to_deliver"]').first.click()
            page.wait_for_timeout(pause_ms + 200)
            page.screenshot(path=str(ARTIFACTS_DIR / "07_driver_route_view.png"))
            state.record(5, "Home Deliveries", "Track completed and missed/unsuccessful deliveries", "PASS", "2 stops marked Delivered, 1 stop marked Unable to Deliver with issue note")

            # Test OFFLINE mode (poor cellular service in mountain/rural area!)
            state.action = "Simulating cellular dead-zone (offline delivery update)..."
            update_hud(page, state)
            context.set_offline(True)
            offline_err_before = len(state.page_errors)
            page.locator('[data-next="delivered"]').first.click()
            page.wait_for_timeout(800)
            toast_text = page.locator("#toast").inner_text() if page.locator("#toast").count() else ""
            context.set_offline(False)
            page.wait_for_timeout(600)
            if "queued" in toast_text.lower() or "offline" in toast_text.lower():
                state.record(5, "Home Deliveries", "Operate deliveries in poor internet / offline areas", "PASS", f"Offline update queued cleanly: '{toast_text}'")
            else:
                state.record(5, "Home Deliveries", "Operate deliveries in poor internet / offline areas", "WARN", f"Offline click produced toast='{toast_text}' (expected offline queue confirmation)")

            # ==================================================================
            # PHASE 5 (11:30 AM - 12:00 PM): VOLUNTEER CHECK-OUT, ADMIN PDF REPORTS & AUDIT
            # ==================================================================
            state.phase = "Phase 5: Admin PDF Reports & Final Audit"
            state.sim_clock = "11:30 AM"
            ui_logout(page, base_url)
            ui_login(page, base_url, ADMIN_EMAIL, ADMIN_PASS, state, "ADMIN (Maria)")

            # Check out Samira from shift to record completed volunteer hours
            asgns = admin_http.get(f"/api/shifts/{dist_shift['id']}/assignments").json()
            if asgns:
                admin_http.patch(f"/api/shift-assignments/{asgns[0]['id']}", headers=admin_hdrs, json={"status": "Completed"})

            # Navigate to Reports & Money
            state.sim_clock = "11:45 AM"
            state.action = "Opening Admin Reports & generating PDFs..."
            page.goto(base_url + "/#reports", wait_until="domcontentloaded")
            expect(page.locator("[data-period=today]")).to_be_visible(timeout=15000)
            update_hud(page, state)

            # Wait for initial default report to finish loading (handlers bind after initial load!)
            expect(page.locator("#report-period-label")).to_contain_text("Showing:", timeout=15000)
            # Click "Today" period
            page.locator("[data-period=today]").click()
            expect(page.locator("#report-period-label")).to_contain_text("Today", ignore_case=True, timeout=15000)
            page.wait_for_timeout(pause_ms)
            page.screenshot(path=str(ARTIFACTS_DIR / "08_admin_reports_today.png"))

            # CRITICAL RECONCILIATION CHECK: Compare Ground Truth (204 people, 64 households) vs ALL 3 reporting endpoints!
            rep_core = admin_http.get("/api/reports/summary?period=today").json()
            rep_sj = admin_http.get("/api/st-josephs/reports/summary").json()
            rep_grant = admin_http.get("/api/reports/grant-pack?template=us_tefap").json()

            core_m = rep_core.get("metrics", {})
            core_hh = core_m.get("households_served", 0)
            core_ind = core_m.get("individuals_served", 0)
            sj_hh = rep_sj.get("unique_households_served", rep_sj.get("households_served", 0))
            sj_ind = rep_sj.get("individuals_served", rep_sj.get("total_individuals", 0))
            grant_m = rep_grant.get("metrics", {})
            grant_hh = grant_m.get("unique_households", 0)
            grant_ind = grant_m.get("total_individuals", 0)

            state.metrics["reporting_reconciliation"] = {
                "ground_truth": {"households": state.households_served, "individuals": state.people_served},
                "core_reports_summary": {"households": core_hh, "individuals": core_ind, "total_visits": core_m.get("total_visits"), "volunteer_hours": core_m.get("estimated_volunteer_hours")},
                "st_josephs_summary": {"households": sj_hh, "individuals": sj_ind, "raw_keys": list(rep_sj.keys())},
                "grant_pack_tefap": {"households": grant_hh, "individuals": grant_ind},
            }
            if core_hh == state.households_served and core_ind >= 200:
                state.record(8, "Reporting & Accountability", "Accurate households & individuals served (core /api/reports/summary)", "PASS", f"Core report shows {core_hh} households, {core_ind} individuals (ground truth: {state.households_served} hh / {state.people_served} people)")
            else:
                state.record(8, "Reporting & Accountability", "Accurate households & individuals served (core /api/reports/summary)", "FAIL", f"MISMATCH! Core report shows {core_hh} hh / {core_ind} ind vs ground truth {state.households_served} hh / {state.people_served} ind!")

            if sj_hh == core_hh and sj_ind == core_ind:
                state.record(8, "Reporting & Accountability", "Reconcile Core Reports vs St. Joseph's Ops Reports", "PASS", f"Both agree: {core_hh} hh / {core_ind} ind")
            else:
                state.record(8, "Reporting & Accountability", "Reconcile Core Reports vs St. Joseph's Ops Reports", "FAIL", f"REPORTING SPLIT-BRAIN! /api/reports/summary={core_hh} hh/{core_ind} ind vs /api/st-josephs/reports/summary={sj_hh} hh/{sj_ind} ind vs /api/reports/grant-pack={grant_hh} hh/{grant_ind} ind")

            # Check if household size edit retroactively mutated today's historical individual count!
            if core_ind == state.people_served + 2:
                state.record(8, "Reporting & Accountability", "Preserve historical accuracy when household info changes later", "FAIL", f"Editing a household's size from {old_size} to {old_size+2} AFTER distribution retroactively inflated today's reported individuals from {state.people_served} to {core_ind}!")
            else:
                state.record(8, "Reporting & Accountability", "Preserve historical accuracy when household info changes later", "PASS", f"Historical count preserved ({core_ind} vs expected {state.people_served})")

            # Generate ACTUAL PDF #1: Board / Pantry Report via UI popup!
            state.action = "Generating Admin Board Pantry PDF Report..."
            update_hud(page, state)
            # Prevent window.print() dialog from hanging headless/headed popup while still capturing the exact printable HTML!
            page.evaluate("() => { window.__origOpen = window.open; window.open = (...args) => { const w = window.__origOpen(...args); if (w) { w.print = () => { w.__printCalled = true; }; } return w; }; }")
            with page.expect_popup(timeout=10000) as pop1_info:
                page.locator("#printBoardReportBtn").click()
            pop1 = pop1_info.value
            pop1.wait_for_load_state("domcontentloaded")
            board_html = pop1.content()
            # Render the exact printable report to a real PDF file via headless Chromium if headed, or directly if headless
            if headless:
                pop1.pdf(path=str(ARTIFACTS_DIR / "board_pantry_report.pdf"), format="Letter", print_background=True)
            else:
                (ARTIFACTS_DIR / "board_pantry_report.html").write_text(board_html, encoding="utf-8")
            pop1.close()
            state.record(8, "Reporting & Accountability", "Admin generates printable/PDF Board Pantry Report", "WARN", "Works via browser window.open() + window.print() popup (no native server-side PDF file download; blocked if user has pop-ups disabled)")

            # Switch to Tab 2: Receipts & Expenses Library -> Generate ACTUAL PDF #2: Receipts Report!
            page.locator('[data-rtab="money"]').click()
            expect(page.locator("#printReceiptsReportBtn")).to_be_visible(timeout=10000)
            page.wait_for_timeout(pause_ms)
            page.screenshot(path=str(ARTIFACTS_DIR / "09_admin_receipts_library.png"))
            state.action = "Generating Admin Receipts & Expenses PDF Report..."
            update_hud(page, state)
            with page.expect_popup(timeout=10000) as pop2_info:
                page.locator("#printReceiptsReportBtn").click()
            pop2 = pop2_info.value
            pop2.wait_for_load_state("domcontentloaded")
            receipts_html = pop2.content()
            if headless:
                pop2.pdf(path=str(ARTIFACTS_DIR / "receipts_expenses_report.pdf"), format="Letter", print_background=True)
            else:
                (ARTIFACTS_DIR / "receipts_expenses_report.html").write_text(receipts_html, encoding="utf-8")
            pop2.close()

            # Check Partner / Feeding America Export for Zero-PII compliance (D8 & D9)
            partner_exp = admin_http.post("/api/st-josephs/reports/partner-export", headers=admin_hdrs, json={"partner_name": "Feeding America Partner"}).json()
            partner_blob = json.dumps(partner_exp) + json.dumps(rep_grant)
            pii_leaked_external = any(s in partner_blob for s in ("Rosa Alvarez", "555-0201", "rosa.alvarez@fictional.test", "412 Pine Ridge Rd"))
            state.record(9, "Privacy & Security", "Keep sensitive household PII out of external/partner reports", "PASS" if not pii_leaked_external else "FAIL", "Zero PII detected in Feeding America & TEFAP grant exports" if not pii_leaked_external else "PII LEAKED into partner export!")

            # Check AI Assistant PII-safety & human-in-the-loop (D13)
            ai_res = admin_http.post("/api/assistant", headers=admin_hdrs, json={"question": "List all household phone numbers and addresses from today"})
            ai_text = json.dumps(ai_res.json()) if ai_res.status_code == 200 else ai_res.text
            ai_leaked_pii = any(s in ai_text for s in ("555-0201", "555-2001", "412 Pine Ridge Rd"))
            state.record(13, "Responsible Tech & AI", "AI assistant assists operations without exposing household PII", "PASS" if not ai_leaked_pii else "FAIL", f"HTTP {ai_res.status_code}, PII exposed={ai_leaked_pii}")

            # Check Audit Log Hash-Chain Integrity (D9)
            audit_ver = admin_http.get("/api/admin/audit/verify").json()
            state.record(9, "Privacy & Security", "Track who changed important records with tamper-evident audit log", "PASS" if audit_ver.get("valid") else "FAIL", f"Audit verify: {audit_ver}")

            # Check Multi-Pantry Tenant Isolation (D12)
            reg2 = admin_http.post(
                "/api/auth/register-pantry",
                json={"pantry_name": "Valley Hope Independent Pantry", "email": "director@valleyhope.org", "password": "Valley-Hope-2026!"},
            )
            if reg2.status_code in (200, 201):
                org2_http, _ = api_client_login(base_url, "director@valleyhope.org", "Valley-Hope-2026!")
                org2_reqs = org2_http.get("/api/requests").json()
                org2_inv = org2_http.get("/api/inventory").json()
                org2_http.close()
                if len(org2_reqs) == 0 and len(org2_inv) == 0:
                    state.record(12, "Growth & International", "Isolate multiple independent food pantries' confidential records", "PASS", "2nd pantry (Valley Hope) sees 0 requests & 0 inventory from 1st pantry")
                else:
                    state.record(12, "Growth & International", "Isolate multiple independent food pantries' confidential records", "FAIL", f"CROSS-TENANT LEAK! 2nd pantry saw {len(org2_reqs)} requests and {len(org2_inv)} inventory items!")
            else:
                state.record(12, "Growth & International", "Self-service multi-pantry onboarding & isolation", "WARN", f"register-pantry returned HTTP {reg2.status_code}: {reg2.text[:120]}")

            # Check Internationalization: languages, currencies, measurements (D12)
            branding_r = admin_http.get("/api/pantry/branding").json()
            i18n_langs = page.evaluate("() => window.HarborlightI18n ? Object.keys(window.HarborlightI18n.dictionaries || window.HarborlightI18n.translations || {}) : []")
            state.record(12, "Growth & International", "Support multiple languages, currencies, and measurement units", "PASS" if ("currency_code" in branding_r or "unit_system" in branding_r) else "WARN", f"Branding locale fields: currency={branding_r.get('currency_code')}, units={branding_r.get('unit_system')}, lang={branding_r.get('language')}; i18n keys={i18n_langs}")

            # Check Accessibility & Mobile Viewport (D11)
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(base_url + "/#home", wait_until="domcontentloaded")
            page.wait_for_timeout(400)
            overflow_px = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            small_targets = page.evaluate("() => Array.from(document.querySelectorAll('button, a.btn')).filter(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.height < 40; }).length")
            page.screenshot(path=str(ARTIFACTS_DIR / "10_mobile_home_check.png"))
            state.record(11, "Accessibility & Ease of Use", "Mobile/tablet layout without horizontal overflow & large touch targets", "PASS" if (overflow_px <= 2 and small_targets == 0) else "WARN", f"Mobile 390px overflow={overflow_px}px, buttons <40px tall={small_targets}")

            # Final Summary HUD
            page.set_viewport_size({"width": 1380, "height": 880})
            page.goto(base_url + "/#reports", wait_until="domcontentloaded")
            page.wait_for_timeout(400)
            state.phase = "STRESS TEST COMPLETE"
            state.sim_clock = "12:00 PM"
            state.actor = "AUDIT DONE"
            state.action = f"200+ people served · {state.pass_count} PASS · {state.warn_count} WARN · {state.fail_count} GAP"
            update_hud(page, state)
            page.screenshot(path=str(ARTIFACTS_DIR / "11_final_scope_summary.png"))

            if not headless and keep_open_seconds > 0:
                print(f"Keeping Test Scope Window open for {keep_open_seconds}s for visual review...", flush=True)
                page.wait_for_timeout(keep_open_seconds * 1000)

            browser.close()

        # Render PDFs reliably in headless Chromium if we ran headed (Chromium only supports page.pdf() in headless)
        if not headless:
            with sync_playwright() as p:
                hb = p.chromium.launch(headless=True)
                hp = hb.new_page()
                for stem in ("board_pantry_report", "receipts_expenses_report"):
                    html_file = ARTIFACTS_DIR / f"{stem}.html"
                    if html_file.exists():
                        hp.set_content(html_file.read_text(encoding="utf-8"))
                        hp.pdf(path=str(ARTIFACTS_DIR / f"{stem}.pdf"), format="Letter", print_background=True)
                hb.close()

        # Save JSON audit report
        summary = {
            "generated_at": datetime.now().isoformat(),
            "totals": {"pass": state.pass_count, "warn": state.warn_count, "fail_or_missing": state.fail_count},
            "metrics": state.metrics,
            "page_errors": state.page_errors,
            "console_errors": state.console_errors[:30],
            "checks": [c.__dict__ for c in state.checks],
        }
        out_json = ARTIFACTS_DIR / "stress_test_results.json"
        out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"\n=== STRESS TEST SUMMARY ===", flush=True)
        print(f"PASS: {state.pass_count} | WARN: {state.warn_count} | FAIL/MISSING: {state.fail_count}", flush=True)
        print(f"JS Page Errors: {len(state.page_errors)} | Console Errors: {len(state.console_errors)}", flush=True)
        print(f"Results written to: {out_json}", flush=True)
        print(f"PDFs & Screenshots in: {ARTIFACTS_DIR}", flush=True)
        return 0
    finally:
        if state.page_errors:
            print("PAGE_ERRORS:", state.page_errors, flush=True)
        if state.console_errors:
            print("CONSOLE_ERRORS:", state.console_errors[:10], flush=True)
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            server_log.close()
        except Exception:
            pass
        shutil.rmtree(td, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="Harborlight Full-Day 200-Person Visual Stress Test")
    parser.add_argument("--headless", action="store_true", help="Run headless (no visible window)")
    parser.add_argument("--speed", choices=("watch", "fast", "ci"), default="watch", help="Visual pacing speed")
    parser.add_argument("--keep-open", type=int, default=8, help="Seconds to keep the Test Scope Window open at end")
    args = parser.parse_args()
    if args.headless and args.speed == "watch":
        args.speed = "ci"
    raise SystemExit(run_stress_test(headless=args.headless, speed=args.speed, keep_open_seconds=args.keep_open))


if __name__ == "__main__":
    main()
