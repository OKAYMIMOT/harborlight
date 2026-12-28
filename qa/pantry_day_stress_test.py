"""Harborlight Full-Day 200-HOUSEHOLD (~640+ People) Visual Stress Test & 13-Domain Readiness Audit.

An automated, visually watchable Playwright scenario ("Test Scope Window") using
100% fictional data that simulates a full high-volume food pantry day from both
the Admin/Director and Volunteer/Driver perspectives:

  Phase 1 (07:30 AM): Admin setup, volunteer registration, RBAC roles, shifts & conflict checks
  Phase 2 (08:00 AM): Full inventory check-in day, unified lot-to-shelf sync, donations vs
                      purchased lots, expiry/recall hard-blocking, concurrent stock edits,
                      needs, bag prep, operating budget cap, & receipt/expense logging
  Phase 3 (09:00-11:00 AM): 2-Hour Food Pantry Handout Rush for **200 HOUSEHOLDS (~640+ people)**
                      covering Volunteer Intake perspective, privacy shield, duplicate household
                      blocking (exact + whitespace/case + phone-only hole probe), same-day duplicate
                      distribution blocking, 1-click Undo/Void distribution, Enter-key instant check-in,
                      stock exhaustion guard, 200-card DOM/search latency, dietary/cultural needs,
                      neighbor proxy pickup, eligibility, & 2-hour throughput math (36s/hh budget)
  Phase 4 (11:00 AM): Home deliveries — Admin route dispatch, Driver-only privacy view,
                      completed & missed deliveries, and offline cellular-dead-zone resilience
  Phase 5 (11:30 AM): Volunteer shift check-out & accurate duration hours, Admin native PDF
                      downloads (Board Report PDF + Receipts PDF — zero pop-up blocker dependency),
                      unhidden US TEFAP / Feeding America grant pack, direct Partner Preview,
                      3-way reporting reconciliation against ground-truth 200 households, immutable
                      historical snapshot verification, AI safety, audit hash-chain, multi-pantry
                      isolation, & mobile accessibility.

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
TARGET_HOUSEHOLDS = 200

VOLUNTEER_ACCOUNTS = [
    ("intake.sam@harborlight-test.local", "Intake-Vol-2026!", "Samira Patel", "intake_staff", "Intake Volunteer", "Bilingual intake, check-in"),
    ("inventory.devon@harborlight-test.local", "Inventory-Vol-2026!", "Devon Brooks", "inventory_staff", "Inventory & Stock", "Warehouse, stock, expiration checks"),
    ("driver.elena@harborlight-test.local", "Driver-Vol-2026!", "Elena Morales", "delivery_volunteer", "Delivery Driver", "Home deliveries, senior routes"),
    ("driver.marcus@harborlight-test.local", "Driver-Vol-2026!", "Marcus Reed", "delivery_volunteer", "Delivery Driver", "Home deliveries, rural routes"),
]

FIRST_NAMES = [
    "Rosa", "David", "Amina", "Carlos", "Evelyn", "Samuel", "Nadia", "Robert",
    "Mei", "Joseph", "Fatima", "Thomas", "Lucia", "Daniel", "Grace", "Hector",
    "Miriam", "Kenneth", "Priya", "Arthur", "Sofia", "Walter", "Layla", "George",
    "Carmen", "Eugene", "Hannah", "Victor", "Yuki", "Frank", "Aisha", "Raymond",
    "Beatriz", "Harold", "Zainab", "Albert", "Teresa", "Clarence", "Renee", "Oscar",
    "Naomi", "Leonard", "Ingrid", "Felix", "Marisol", "Bernard", "Doris", "Mateo",
    "Farah", "Stanley", "Dolores", "Caleb", "Sonia", "Howard", "Amara", "Edwin",
    "Patricia", "Omar", "Lillian", "Jorge", "Keiko", "Norman", "Elena", "Isaac",
]
LAST_NAMES = [
    "Alvarez", "Holloway", "Hassan", "Mendoza", "Carter", "Okafor", "Kowalski", "Bennett",
    "Chen", "Rivera", "Mansour", "Whitaker", "Delgado", "Kim", "Sullivan", "Vargas",
    "Goldstein", "Fletcher", "Nair", "Gomez", "Bauer", "Al-Mansoor", "Crawford", "Reyes",
    "Morales", "Sato", "Jenkins", "Diallo", "Castillo", "Peterson", "Ibrahim", "Cruz",
    "Novak", "Ortiz", "Patel", "Graham", "Serrano", "Miller", "Diaz", "Nguyen",
    "Keller", "Ramos", "Berg", "Navarro", "Flores", "Hayes", "Chavez", "Rossi",
    "Malik", "Cooper", "Vega", "Dawson", "Silva", "Reed", "Mensah", "Garza",
    "Walsh", "Farooq", "Bryant", "Salazar", "Tanaka", "Boyd", "Fuentes", "Cohen",
]
MIDDLE_TAGS = ["A.", "B.", "C.", "D."]
ZIP_CODES = ["92315", "92314", "92386", "92333", "92315", "92314", "92315", "92386"]
DIETARY_TAGS = ["General Household Bag"]
SIZE_PATTERN = [4, 3, 5, 2, 1, 4, 3, 2, 6, 3, 4, 2, 3, 5, 1, 4]


def _generate_200_households() -> list[dict[str, Any]]:
    """Generate 200 unique fictional households (~640+ individuals)."""
    items: list[dict[str, Any]] = []
    for idx in range(TARGET_HOUSEHOLDS):
        fn = FIRST_NAMES[idx % len(FIRST_NAMES)]
        ln = LAST_NAMES[(idx + (idx // len(FIRST_NAMES)) * 7) % len(LAST_NAMES)]
        cycle = idx // len(FIRST_NAMES)
        name = f"{fn} {ln}" if cycle == 0 else f"{fn} {MIDDLE_TAGS[cycle]} {ln}"
        sz = SIZE_PATTERN[idx % len(SIZE_PATTERN)]
        diet = DIETARY_TAGS[idx % len(DIETARY_TAGS)]
        zc = ZIP_CODES[idx % len(ZIP_CODES)]
        items.append(
            {
                "name": name,
                "household": sz,
                "need": diet,
                "zip_code": zc,
                "phone": f"555-{3000 + idx:04d}",
                "email": f"hh{idx + 1}@fictional.test",
                "urgency": "Urgent" if idx % 15 == 0 else "Standard",
                "notes": f"ZIP {zc} · General Household Bag",
            }
        )
    return items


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
    households_served: int = 0
    households_target: int = TARGET_HOUSEHOLDS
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
    'width:420px', 'max-width:calc(100vw - 32px)',
    'background:rgba(12, 27, 23, 0.94)', 'color:#edf5f1',
    'border:1.5px solid rgba(124, 212, 173, 0.45)', 'border-radius:14px',
    'padding:14px 16px', 'font-family:system-ui,-apple-system,Segoe UI,sans-serif',
    'font-size:12.5px', 'line-height:1.4', 'box-shadow:0 18px 44px rgba(0,0,0,0.45)',
    'pointer-events:none', 'backdrop-filter:blur(8px)'
  ].join(';');
  hud.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
      <span style="font-weight:800;letter-spacing:.06em;color:#7cd4ad;font-size:11px">HARBORLIGHT 200-HOUSEHOLD TEST SCOPE</span>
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
      <div style="background:rgba(255,255,255,0.06);padding:5px 4px;border-radius:8px"><div id="hud-hh" style="font-weight:800;font-size:14px;color:#6ee7b7">0 / 200</div><div style="font-size:10px;color:#a7c4b8">Households</div></div>
      <div style="background:rgba(255,255,255,0.06);padding:5px 4px;border-radius:8px"><div id="hud-people" style="font-weight:800;font-size:14px;color:#93c5fd">0</div><div style="font-size:10px;color:#a7c4b8">People Fed</div></div>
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
        pct = min(100, int((state.households_served / max(1, state.households_target)) * 100))
        page.evaluate(
            """(s) => {
              const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
              set('hud-clock', s.sim_clock);
              set('hud-phase', s.phase);
              set('hud-actor', s.actor);
              set('hud-action', s.action);
              set('hud-hh', s.households_served + ' / ' + s.households_target);
              set('hud-people', String(s.people_served));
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
                "households_served": state.households_served,
                "households_target": state.households_target,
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
    page.wait_for_function("() => !document.getElementById('hl-login')", timeout=20000)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)
    update_hud(page, state)


def ui_logout(page: Page, url: str):
    page.evaluate(
        """async () => {
          const tok = typeof window.__hlGetCsrfToken === 'function' ? window.__hlGetCsrfToken() : '';
          await fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin', headers: tok ? {'X-CSRF-Token': tok} : {} });
        }"""
    )
    page.goto(url, wait_until="domcontentloaded")
    page.locator("#hl-login-form").wait_for(state="visible", timeout=15000)


def api_client_login(base_url: str, email: str, password: str) -> tuple[httpx.Client, str]:
    client = httpx.Client(base_url=base_url, timeout=25.0)
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    me = client.get("/api/auth/me").json()
    csrf = me.get("csrf_token") or r.json().get("csrf_token") or ""
    return client, csrf


def run_stress_test(headless: bool, speed: str, keep_open_seconds: int = 0) -> int:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    pause_ms = {"watch": 550, "fast": 180, "ci": 0}[speed]
    slow_mo = {"watch": 75, "fast": 20, "ci": 0}[speed]

    td = Path(tempfile.mkdtemp(prefix="harborlight-200hh-"))
    db_path = td / "pantry_200hh.db"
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

            # ==================================================================
            # PHASE 1 (07:30 AM): ADMIN SETUP, VOLUNTEERS, RBAC & SHIFTS
            # ==================================================================
            state.phase = "Phase 1: Morning Setup & Volunteers"
            state.sim_clock = "07:30 AM"
            ui_login(page, base_url, ADMIN_EMAIL, ADMIN_PASS, state, "ADMIN (Maria)")
            expect(page.locator("#tile-volunteers")).to_be_visible(timeout=15000)
            update_hud(page, state)
            page.screenshot(path=str(ARTIFACTS_DIR / "01_admin_home.png"))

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

            page.locator("#tile-volunteers").click()
            expect(page.locator("#add-shift")).to_be_visible(timeout=15000)
            state.action = "Creating 2-Hour Food Distribution shift (09:00-11:00)..."
            update_hud(page, state)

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
            state.record(6, "Volunteer Management", "Prevent overlapping shift scheduling conflicts", "PASS" if a_conflict.status_code in (400, 409) else "FAIL", f"HTTP {a_conflict.status_code}")

            page.reload(wait_until="domcontentloaded")
            page.locator("[data-inline-asgn]").first.wait_for(state="visible", timeout=10000)
            update_hud(page, state)
            page.locator("[data-inline-asgn]").first.click()
            page.wait_for_timeout(pause_ms)
            page.screenshot(path=str(ARTIFACTS_DIR / "02_volunteers_shifts.png"))
            state.record(6, "Volunteer Management", "Register volunteers, create shifts, and check in via UI", "PASS", "4 volunteers created with RBAC roles; 2h shift created & Samira checked in")

            c_res = admin_http.post(
                "/api/st-josephs/contacts",
                headers=admin_hdrs,
                json={"organization_name": "Valley Grocers Co-op", "contact_name": "Linda Cho", "category": "supplier", "phone": "555-0182", "email": "linda@valleygrocers.test", "notes": "Weekly produce pickup"},
            )
            state.record(10, "Daily Operations", "Organize donor, supplier, and partner contacts", "PASS" if c_res.status_code in (200, 201) else "FAIL", f"HTTP {c_res.status_code}")

            # ==================================================================
            # PHASE 2 (08:00 AM): FULL INVENTORY CHECK-IN, BUDGET & RECEIPTS
            # ==================================================================
            state.phase = "Phase 2: Inventory Check-In & Receipts"
            state.sim_clock = "08:00 AM"
            state.action = "Opening Inventory & Donations workspace..."
            page.goto(base_url + "/#inventory", wait_until="domcontentloaded")
            expect(page.locator("#receive-donation-btn")).to_be_visible(timeout=15000)
            update_hud(page, state)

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

            d_mon = admin_http.post(
                f"/api/donors/{donor_ids['Harbor Civic Foundation']}/donations",
                headers=admin_hdrs,
                json={"donation_type": "Monetary", "payment_method": "Check", "received_at": today_iso, "amount": 2500.0, "currency": "USD", "in_kind_description": "Q4 Food Purchase Grant"},
            )
            d_ink = admin_http.post(
                f"/api/donors/{donor_ids['Mountain Valley Grocers']}/donations",
                headers=admin_hdrs,
                json={"donation_type": "In-kind", "payment_method": "In-kind", "received_at": today_iso, "amount": 450.0, "currency": "USD", "in_kind_description": "400 lbs fresh produce & dairy"},
            )
            state.record(4, "Donations", "Track incoming monetary & in-kind donations by donor", "PASS" if (d_mon.status_code in (200, 201) and d_ink.status_code in (200, 201)) else "FAIL", f"Monetary={d_mon.status_code}, In-kind={d_ink.status_code}")

            # Receive lots via /api/st-josephs/inventory/receive (testing unified sync + expired exclusion!)
            lots_seed = [
                ("Canned Black Beans", "canned", "donated", "Oakridge Community Church", 900, "cans", exp_good, "inspected_safe"),
                ("Long-Grain White Rice", "grains", "purchased", "Costco Wholesale", 800, "bags", exp_good, "inspected_safe"),
                ("Peanut Butter", "protein", "purchased", "Costco Wholesale", 200, "jars", exp_good, "inspected_safe"),
                ("Oatmeal", "grains", "purchased", "Stater Bros.", 200, "boxes", exp_good, "inspected_safe"),
                ("Pasta", "grains", "donated", "Oakridge Community Church", 200, "boxes", exp_good, "inspected_safe"),
                ("Canned Peaches", "canned", "donated", "Mountain Valley Grocers", 200, "cans", exp_urgent, "inspected_safe"),
                ("Whole Milk Cartons (EXPIRED)", "dairy", "donated", "Mountain Valley Grocers", 12, "cartons", exp_past, "inspected_safe"),
                ("Dented Tomato Soup (RECALLED/DAMAGED)", "canned", "donated", "Oakridge Community Church", 18, "cans", exp_good, "quarantined"),
                ("Canned Soup (Low Stock)", "canned", "purchased", "Stater Bros.", 4, "cans", exp_good, "inspected_safe"),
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

            # Verify unified inventory sync: accepted non-expired lots MUST appear in /api/inventory,
            # while EXPIRED milk and QUARANTINED soup MUST NOT appear on main shelves!
            inv_after_lots = admin_http.get("/api/inventory").json()
            inv_names = {i["name"] for i in inv_after_lots}
            synced_ok = {"Peanut Butter", "Oatmeal", "Pasta", "Canned Peaches"}.issubset(inv_names)
            expired_kept_off_shelf = "Whole Milk Cartons (EXPIRED)" not in inv_names and "Dented Tomato Soup (RECALLED/DAMAGED)" not in inv_names
            state.record(
                2,
                "Inventory Management",
                "Unify lot inventory and main shelf inventory (excluding expired/quarantined)",
                "PASS" if (synced_ok and expired_kept_off_shelf) else "FAIL",
                f"synced_accepted={synced_ok}, expired_and_quarantined_excluded_from_shelves={expired_kept_off_shelf}",
            )

            # Verify checking in a household with 0 General Household Bags is BLOCKED (409)!
            zero_bag_check = admin_http.post(
                "/api/st-josephs/give-bags",
                headers=admin_hdrs,
                json={"household_name": "Zero Stock Probe", "household_size": 2, "bag_quantity": 1},
            )
            state.record(
                2,
                "Inventory Management",
                "Block household check-in when 0 General Household Bags are built",
                "PASS" if zero_bag_check.status_code == 409 else "FAIL",
                f"HTTP {zero_bag_check.status_code}: {zero_bag_check.text[:90]}",
            )

            # VOLUNTEER creates 4 DIFFERENT General Household Bag recipes (same core staples + slight variation)
            # and builds 100 bags of each (400 total), verifying every ingredient is deducted from inventory!
            vol_prep_http, vol_prep_csrf = api_client_login(base_url, "intake.sam@harborlight-test.local", "Intake-Vol-2026!")
            vol_prep_hdrs = {"X-CSRF-Token": vol_prep_csrf}
            inv_before_build = {i["name"]: int(i["quantity"]) for i in admin_http.get("/api/inventory").json()}
            four_bag_recipes = [
                (1, [{"item_name": "Canned Black Beans", "quantity": 1}, {"item_name": "Long-Grain White Rice", "quantity": 1}], [{"item_name": "Peanut Butter", "quantity": 1}]),
                (2, [{"item_name": "Canned Black Beans", "quantity": 1}, {"item_name": "Long-Grain White Rice", "quantity": 1}], [{"item_name": "Oatmeal", "quantity": 1}]),
                (3, [{"item_name": "Canned Black Beans", "quantity": 1}, {"item_name": "Long-Grain White Rice", "quantity": 1}], [{"item_name": "Pasta", "quantity": 1}]),
                (4, [{"item_name": "Canned Black Beans", "quantity": 1}, {"item_name": "Long-Grain White Rice", "quantity": 1}], [{"item_name": "Canned Peaches", "quantity": 1}]),
            ]
            for wk, core_its, rot_its in four_bag_recipes:
                r_plan = vol_prep_http.put(
                    f"/api/st-josephs/rotating-bag-plans/{wk}",
                    headers=vol_prep_hdrs,
                    json={"core_items": core_its, "rotating_items": rot_its, "notes": f"General Bag Recipe #{wk}"},
                )
                assert r_plan.status_code == 200, f"Save Week {wk} plan failed: {r_plan.text}"
                r_build = vol_prep_http.post(
                    f"/api/st-josephs/rotating-bag-plans/{wk}/build-bags",
                    headers=vol_prep_hdrs,
                    json={"bag_count": 100},
                )
                assert r_build.status_code == 200, f"Build Week {wk} bags failed: {r_build.text}"

            inv_after_build = {i["name"]: int(i["quantity"]) for i in admin_http.get("/api/inventory").json()}
            beans_deducted = inv_before_build["Canned Black Beans"] - inv_after_build["Canned Black Beans"]
            rice_deducted = inv_before_build["Long-Grain White Rice"] - inv_after_build["Long-Grain White Rice"]
            rot_deducted = all(
                (inv_before_build[nm] - inv_after_build[nm]) == 100
                for nm in ("Peanut Butter", "Oatmeal", "Pasta", "Canned Peaches")
            )
            bags_built_qty = inv_after_build.get("Standard Household Bag", 0)
            state.record(
                3,
                "Food Distribution",
                "Volunteers build 4 General Bag recipes (400 bags) & deduct every ingredient from inventory",
                "PASS" if (beans_deducted == 400 and rice_deducted == 400 and rot_deducted and bags_built_qty == 400) else "FAIL",
                f"bags_ready={bags_built_qty}, beans=-{beans_deducted}, rice=-{rice_deducted}, all_4_rotating=-100_each={rot_deducted}",
            )
            vol_prep_http.close()

            bag_item = next(i for i in admin_http.get("/api/inventory").json() if i["name"] == "Standard Household Bag")
            bag_item_id = bag_item["id"]
            bags_initial_before_rush = int(bag_item["quantity"])
            beans_item = next(i for i in admin_http.get("/api/inventory").json() if i["name"] == "Canned Black Beans")
            beans_id = beans_item["id"]
            beans_initial = beans_item["quantity"]

            # Test expired food prevention & quarantined food blocking
            expired_lot_id = created_lots["Whole Milk Cartons (EXPIRED)"]["id"]
            alloc_exp = admin_http.post("/api/st-josephs/inventory/allocate", headers=admin_hdrs, json={"lot_id": expired_lot_id, "quantity": 1, "purpose": "Expired check"})
            state.record(2, "Inventory Management", "Block expired food from being distributed", "PASS" if alloc_exp.status_code in (400, 409, 422) else "FAIL", f"HTTP {alloc_exp.status_code}")

            damaged_lot_id = created_lots["Dented Tomato Soup (RECALLED/DAMAGED)"]["id"]
            alloc_dmg = admin_http.post("/api/st-josephs/inventory/allocate", headers=admin_hdrs, json={"lot_id": damaged_lot_id, "quantity": 1, "purpose": "Quarantined check"})
            state.record(2, "Inventory Management", "Block recalled/damaged/quarantined food from distribution", "PASS" if alloc_dmg.status_code in (400, 409, 422) else "FAIL", f"HTTP {alloc_dmg.status_code}")

            wo = admin_http.post(f"/api/st-josephs/inventory/lots/{expired_lot_id}/write-off", headers=admin_hdrs, json={"reason": "Expired 5 days past use-by date — discarded safely"})
            state.record(2, "Inventory Management", "Log spoiled/expired food write-offs for waste reduction", "PASS" if wo.status_code in (200, 201) else "FAIL", f"Write-off HTTP {wo.status_code}")

            need_r = admin_http.post("/api/st-josephs/needs", headers=admin_hdrs, json={"item_name": "Infant Formula Stage 1", "target_quantity": 24, "priority": "high"})
            needs_list = admin_http.get("/api/st-josephs/needs").json().get("needs", [])
            formula_need = next((n for n in needs_list if "Formula" in n.get("item_name", "")), None)
            state.record(4, "Donations", "Identify shortages and communicate most-needed items", "PASS" if (need_r.status_code in (200, 201) and formula_need) else "FAIL", f"Shortage={formula_need.get('shortage') if formula_need else None}")

            # Concurrent inventory adjustments by 2 users simultaneously
            state.action = "Stress-testing concurrent inventory edits (2 volunteers x 10 parallel edits)..."
            update_hud(page, state)
            inv_http, inv_csrf = api_client_login(base_url, "inventory.devon@harborlight-test.local", "Inventory-Vol-2026!")

            def _bump_stock(client: httpx.Client, csrf: str, delta: int) -> int:
                return client.post(f"/api/inventory/{beans_id}/movement", headers={"X-CSRF-Token": csrf}, json={"delta": delta, "reason": "Concurrent stress check"}).status_code

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                futs = [ex.submit(_bump_stock, admin_http, admin_csrf, 1) for _ in range(5)]
                futs += [ex.submit(_bump_stock, inv_http, inv_csrf, -1) for _ in range(5)]
                codes = [f.result() for f in futs]
            beans_after = next(i for i in admin_http.get("/api/inventory").json() if i["id"] == beans_id)
            state.record(2, "Inventory Management", "Concurrent inventory updates without conflicting records", "PASS" if (all(c in (200, 201) for c in codes) and beans_after["quantity"] == beans_initial) else "FAIL", f"10 parallel edits; qty={beans_after['quantity']} (expected {beans_initial})")

            rot_r = admin_http.get("/api/st-josephs/rotating-bag-plans")
            hol_r = admin_http.post("/api/st-josephs/holidays", headers=admin_hdrs, json={"template_type": "christmas", "name": "Winter Holiday Box Event", "event_date": (date.today() + timedelta(days=14)).isoformat(), "package_type": "Holiday Family Box", "planned_packages": 200})
            state.record(3, "Food Distribution", "Organize weekly bag variety plans & special holiday events", "PASS" if (rot_r.status_code == 200 and hol_r.status_code in (200, 201)) else "FAIL", f"Rotating={rot_r.status_code}, Holiday={hol_r.status_code}")

            page.reload(wait_until="domcontentloaded")
            expect(page.locator("#inventory-general-bags-card")).to_be_visible(timeout=15000)
            expect(page.locator("#inventory-expiry")).to_be_visible(timeout=15000)
            # Verify General Household Bags card sits ABOVE all other inventory items!
            bags_above_others = page.evaluate("""() => {
                const topCard = document.getElementById('inventory-general-bags-card');
                const firstItem = document.querySelector('.subpage-shell .simple-card-list .simple-row-card');
                if (!topCard || !firstItem) return false;
                return topCard.getBoundingClientRect().bottom <= firstItem.getBoundingClientRect().top + 2;
            }""")
            state.record(2, "Inventory Management", "Pin General Household Bags count ABOVE all other inventory items", "PASS" if bags_above_others else "FAIL", f"general_bags_above_items={bags_above_others}")
            update_hud(page, state)
            page.locator("#inventory-expiry summary").click()
            page.wait_for_timeout(pause_ms)
            page.screenshot(path=str(ARTIFACTS_DIR / "03_inventory_checkin.png"))

            # Set Operating Budget ($2,500/mo) + Record 4 Grocery Receipts & Expenses (D7)
            state.sim_clock = "08:40 AM"
            state.action = "Setting $2,500 monthly budget & recording 4 grocery receipts..."
            update_hud(page, state)
            bud_r = admin_http.put("/api/st-josephs/expenses/budget", headers=admin_hdrs, json={"monthly_budget": 2500.0})
            assert bud_r.status_code == 200, bud_r.text

            expenses_seed = [
                ("Costco Wholesale", 642.85, "food_purchase", "Bulk rice, halal chicken broth, canned protein", receipt_png, "COSTCO-88412"),
                ("Stater Bros. Market", 218.40, "food_purchase", "Low-sodium oats & infant formula restock", receipt_png, "STATER-22190"),
                ("Valley Produce Co-op", 134.50, "produce", "Fresh apples, carrots, potatoes for 200 families", receipt_png, "VPC-0911"),
                ("Uline Packaging", 89.25, "supplies", "Heavy-duty kraft pantry bags (500 count)", "", ""),
            ]
            for vendor, amt, cat, purpose, img, ref in expenses_seed:
                re = admin_http.post(
                    "/api/st-josephs/expenses",
                    headers=admin_hdrs,
                    json={"vendor": vendor, "amount": amt, "purchase_date": today_iso, "category": cat, "purpose": purpose, "receipt_ref": ref, "receipt_image_data": img},
                )
                assert re.status_code in (200, 201), re.text
                state.receipts_logged += 1

            exp_sum = admin_http.get("/api/st-josephs/expenses/summary").json()
            state.record(7, "Finances & Expenses", "Track expenses, categorize spending, and attach grocery receipts", "PASS", f"4 expenses totaling ${exp_sum.get('total_spending', 0):.2f} saved with receipt photos")
            budget_ok = (
                exp_sum.get("monthly_budget") == 2500.0
                and abs(float(exp_sum.get("remaining_budget") or 0) - 1415.0) < 0.01
                and exp_sum.get("over_budget") is False
            )
            state.record(7, "Finances & Expenses", "Manage operating budget with limits & remaining balance", "PASS" if budget_ok else "FAIL", f"Budget=${exp_sum.get('monthly_budget')}, Spent=${exp_sum.get('total_spending')}, Remaining=${exp_sum.get('remaining_budget')} ({exp_sum.get('percent_used')}% used)")

            # ==================================================================
            # PHASE 3 (09:00 AM - 11:00 AM): 200-HOUSEHOLD (~640 PEOPLE) 2-HOUR RUSH!
            # ==================================================================
            state.phase = "Phase 3: 2-Hour Rush (200 Households!)"
            state.sim_clock = "09:00 AM"
            state.action = "Registering 200 unique fictional households (~640 individuals)..."
            update_hud(page, state)

            hh_specs = _generate_200_households()
            # Public intake form for household #1
            pub_r = admin_http.post(
                "/api/public/intake/harborlight-default",
                json={
                    "name": hh_specs[0]["name"],
                    "need": hh_specs[0]["need"],
                    "household": hh_specs[0]["household"],
                    "phone": hh_specs[0]["phone"],
                    "email": hh_specs[0]["email"],
                    "notes": hh_specs[0]["notes"],
                    "privacy_acknowledged": True,
                },
            )
            assert pub_r.status_code in (200, 201), pub_r.text

            # Register remaining 199 households
            for idx, spec in enumerate(hh_specs[1:], start=2):
                rr = admin_http.post(
                    "/api/requests",
                    headers=admin_hdrs,
                    json={
                        "name": spec["name"],
                        "need": spec["need"],
                        "household": spec["household"],
                        "urgency": spec["urgency"],
                        "phone": spec["phone"],
                        "email": spec["email"],
                        "notes": spec["notes"],
                    },
                )
                assert rr.status_code in (200, 201), f"Seed household #{idx} ({spec['name']}) failed: {rr.text}"

            all_requests = admin_http.get("/api/requests").json()
            state.households_target = len(all_requests)
            ground_truth_total_people = sum(int(r.get("household") or 1) for r in all_requests)
            assert len(all_requests) >= TARGET_HOUSEHOLDS, f"Expected >=200 households, got {len(all_requests)}"

            # Test Duplicate Household Blocking (exact + whitespace/case normalization!)
            dup_req = admin_http.post(
                "/api/requests",
                headers=admin_hdrs,
                json={"name": "  rosa alvarez  ", "need": "Standard Household Bag", "household": 4, "phone": hh_specs[0]["phone"], "notes": "Duplicate attempt"},
            )
            sj_h1 = admin_http.post(
                "/api/st-josephs/households",
                headers=admin_hdrs,
                json={"primary_contact": "Rosa Alvarez", "county": "San Bernardino", "zip_code": "92315", "household_size": 4},
            )
            sj_h2 = admin_http.post(
                "/api/st-josephs/households",
                headers=admin_hdrs,
                json={"primary_contact": "rosa alvarez", "county": "San Bernardino", "zip_code": "92315", "household_size": 4},
            )
            state.record(
                1,
                "Households & Intake",
                "Prevent duplicate household records at intake (case & whitespace safe)",
                "PASS" if (dup_req.status_code == 409 and sj_h2.status_code == 409) else "FAIL",
                f"/api/requests={dup_req.status_code}, /st-josephs/households={sj_h2.status_code}",
            )

            # HOLE PROBE: Different name with SAME phone number (e.g. spouse registering same household!)
            dup_phone_diff_name = admin_http.post(
                "/api/requests",
                headers=admin_hdrs,
                json={"name": "Miguel Alvarez", "need": "Standard Household Bag", "household": 4, "phone": hh_specs[0]["phone"], "notes": "Spouse phone-collision probe"},
            )
            if dup_phone_diff_name.status_code in (200, 201):
                admin_http.delete(f"/api/requests/{dup_phone_diff_name.json()['id']}", headers=admin_hdrs)
                state.record(1, "Households & Intake", "[Hole Probe] Warn/detect same-phone household member duplicate", "WARN", "Allowed different name ('Miguel Alvarez') with identical phone number — consider a soft duplicate warning on phone match")
            else:
                state.record(1, "Households & Intake", "[Hole Probe] Warn/detect same-phone household member duplicate", "PASS", f"Flagged same-phone duplicate ({dup_phone_diff_name.status_code})")

            # Switch to VOLUNTEER INTAKE perspective (Samira Patel)
            ui_logout(page, base_url)
            ui_login(page, base_url, "intake.sam@harborlight-test.local", "Intake-Vol-2026!", state, "VOLUNTEER (Samira)")

            # Measure 200-HOUSEHOLD DOM render latency!
            t_dom0 = time.perf_counter()
            page.goto(base_url + "/#households", wait_until="domcontentloaded")
            expect(page.locator("#reqSearch")).to_be_visible(timeout=15000)
            page.wait_for_function("() => document.querySelectorAll('[data-req-row]').length >= 200", timeout=15000)
            dom_200_ms = (time.perf_counter() - t_dom0) * 1000.0
            update_hud(page, state)

            # Measure instant search filter latency across 200 DOM cards!
            t_search0 = time.perf_counter()
            page.locator("#reqSearch").fill(all_requests[-1]["name"])
            visible_after_search = page.evaluate("() => Array.from(document.querySelectorAll('[data-req-row]')).filter(el => el.style.display !== 'none').length")
            search_200_ms = (time.perf_counter() - t_search0) * 1000.0
            page.locator("#reqSearch").fill("")
            state.record(
                11,
                "Accessibility & Ease of Use",
                "[Hole Probe] 200-household list render & live search speed",
                "PASS" if (dom_200_ms < 2500 and search_200_ms < 250) else "WARN",
                f"200 cards rendered in {dom_200_ms:.0f}ms; live search filtered to {visible_after_search} match in {search_200_ms:.0f}ms",
                dom_200_ms,
            )

            # Verify Volunteer Privacy Shield (UI + API)
            body_text = page.locator("main").inner_text()
            phone_leaked_in_ui = hh_specs[0]["phone"] in body_text or hh_specs[1]["phone"] in body_text
            vol_http, vol_csrf = api_client_login(base_url, "intake.sam@harborlight-test.local", "Intake-Vol-2026!")
            vol_reqs_raw = vol_http.get("/api/requests").json()
            phone_leaked_in_api = any(r.get("phone") for r in vol_reqs_raw)
            vol_admin_audit = vol_http.get("/api/admin/audit")
            state.record(
                9,
                "Privacy & Security",
                "Hide sensitive household PII & admin endpoints from volunteers",
                "PASS" if (not phone_leaked_in_ui and not phone_leaked_in_api and vol_admin_audit.status_code == 403) else "FAIL",
                f"phone_ui={phone_leaked_in_ui}, phone_api={phone_leaked_in_api}, admin_audit={vol_admin_audit.status_code}",
            )

            page.screenshot(path=str(ARTIFACTS_DIR / "04_volunteer_200hh_rush_start.png"))

            # REAL VISUAL UI CHECK-INS for first 8 households (including Enter-key instant check-in on #1!)
            ui_checkin_times_ms: list[float] = []
            rush_start = time.perf_counter()
            for i, hh in enumerate(all_requests[:8]):
                t0 = time.perf_counter()
                state.sim_clock = f"09:{2 + i:02d} AM"
                state.action = f"[UI] Checking in #{i+1}/200: {hh['name']} (Family of {hh['household']})..."
                update_hud(page, state)

                page.locator("#reqSearch").fill(hh["name"])
                if i == 0:
                    # Test Enter-key 1-tap check-in shortcut!
                    page.locator("#reqSearch").press("Enter")
                else:
                    btn = page.locator(f'[data-quick-give="{hh["id"]}"]')
                    expect(btn).to_be_visible(timeout=8000)
                    btn.click()
                expect(page.locator("#modal")).to_be_visible(timeout=8000)
                page.locator("#modal button[type='submit']").first.click()
                expect(page.locator("#modal")).not_to_be_visible(timeout=10000)
                page.locator("#reqSearch").fill("")
                ui_checkin_times_ms.append((time.perf_counter() - t0) * 1000.0)
                state.households_served += 1
                state.people_served += int(hh["household"])
                state.bags_given += 2 if int(hh["household"]) >= 4 else 1
                update_hud(page, state)

            # Test Same-Day Duplicate Distribution Guard (should return 409!)
            first_hh = all_requests[0]
            dup_dist = vol_http.post(
                f"/api/requests/{first_hh['id']}/quick-distribute",
                headers={"X-CSRF-Token": vol_csrf},
                json={"item_id": bag_item_id, "quantity": 1, "note": "Accidental double distribution test", "household_size": first_hh["household"]},
            )
            state.record(3, "Food Distribution", "Block accidental duplicate same-day distribution server-side", "PASS" if dup_dist.status_code == 409 else "FAIL", f"HTTP {dup_dist.status_code}: {dup_dist.text[:90]}")

            # Test Stock Exhaustion Guard (cannot distribute 999 bags when only 450 exist!)
            over_dist = vol_http.post(
                f"/api/requests/{all_requests[8]['id']}/quick-distribute",
                headers={"X-CSRF-Token": vol_csrf},
                json={"item_id": bag_item_id, "quantity": 999, "note": "Over-allocation probe", "household_size": all_requests[8]["household"]},
            )
            state.record(2, "Inventory Management", "[Hole Probe] Prevent negative inventory / over-distribution", "PASS" if over_dist.status_code == 409 else "FAIL", f"HTTP {over_dist.status_code}")

            # Test 1-Click Undo / Void Distribution (volunteer mistake recovery!)
            test_hh = all_requests[8]
            inv_before_undo = next(i for i in admin_http.get("/api/inventory").json() if i["id"] == bag_item_id)["quantity"]
            r_tmp = vol_http.post(
                f"/api/requests/{test_hh['id']}/quick-distribute",
                headers={"X-CSRF-Token": vol_csrf},
                json={"item_id": bag_item_id, "quantity": 2, "note": "Mistaken check-in to undo", "household_size": test_hh["household"]},
            )
            assert r_tmp.status_code == 200, r_tmp.text
            r_void = vol_http.post(f"/api/requests/{test_hh['id']}/void-distribution", headers={"X-CSRF-Token": vol_csrf})
            inv_after_undo = next(i for i in admin_http.get("/api/inventory").json() if i["id"] == bag_item_id)["quantity"]
            state.record(
                6,
                "Volunteer Management",
                "1-click Undo/Void mistaken distribution & restore stock",
                "PASS" if (r_void.status_code == 200 and inv_after_undo == inv_before_undo) else "FAIL",
                f"void={r_void.status_code}, stock before={inv_before_undo} -> after undo={inv_after_undo}",
            )

            # Process remaining 192 households through the 2-hour rush!
            api_checkin_times_ms: list[float] = []
            remaining = all_requests[8:]
            for idx, hh in enumerate(remaining):
                t0 = time.perf_counter()
                bags = 2 if int(hh["household"]) >= 4 else 1
                r_qd = vol_http.post(
                    f"/api/requests/{hh['id']}/quick-distribute",
                    headers={"X-CSRF-Token": vol_csrf},
                    json={"item_id": bag_item_id, "quantity": bags, "note": f"200-hh rush ({hh.get('need', 'Standard')})", "household_size": hh["household"]},
                )
                assert r_qd.status_code in (200, 201), f"Quick distribute failed for {hh['name']}: {r_qd.text}"
                api_checkin_times_ms.append((time.perf_counter() - t0) * 1000.0)
                state.households_served += 1
                state.people_served += int(hh["household"])
                state.bags_given += bags
                sim_min = 10 + int((idx / max(1, len(remaining))) * 108)
                state.sim_clock = f"{9 + sim_min // 60:02d}:{sim_min % 60:02d} AM"
                if (idx + 1) % 48 == 0 or idx == len(remaining) - 1:
                    state.action = f"2-Hour Rush: {state.households_served}/{state.households_target} households ({state.people_served} people) served..."
                    page.reload(wait_until="domcontentloaded")
                    page.locator("#reqSearch").wait_for(state="visible", timeout=15000)
                    update_hud(page, state)

            rush_elapsed_s = time.perf_counter() - rush_start
            avg_ui_ms = sum(ui_checkin_times_ms) / max(1, len(ui_checkin_times_ms))
            avg_api_ms = sum(api_checkin_times_ms) / max(1, len(api_checkin_times_ms))
            projected_200_ui_minutes = (avg_ui_ms * len(all_requests)) / 60000.0
            state.metrics.update(
                {
                    "households_served": state.households_served,
                    "people_served_ground_truth": state.people_served,
                    "bags_given_ground_truth": state.bags_given,
                    "dom_200_render_ms": round(dom_200_ms, 1),
                    "search_200_filter_ms": round(search_200_ms, 1),
                    "avg_ui_checkin_ms": round(avg_ui_ms, 1),
                    "avg_api_checkin_ms": round(avg_api_ms, 1),
                    "projected_200_households_ui_minutes": round(projected_200_ui_minutes, 2),
                    "rush_wall_seconds": round(rush_elapsed_s, 2),
                }
            )
            page.screenshot(path=str(ARTIFACTS_DIR / "05_rush_200_households_complete.png"))
            state.record(
                1,
                "Households & Intake",
                "Serve 200 HOUSEHOLDS (~640+ people) within 2-hour window (36s/hh budget)",
                "PASS" if projected_200_ui_minutes < 45 else "WARN",
                f"Served {state.households_served} households ({state.people_served} people) — avg UI {avg_ui_ms:.0f}ms, avg API {avg_api_ms:.0f}ms (projected pure software time for 200 hh: {projected_200_ui_minutes:.1f} min vs 120 min limit)",
                avg_ui_ms,
            )

            # Verify General Household Bags count in inventory deducted by EXACT bags distributed!
            bags_after_rush = next(i for i in admin_http.get("/api/inventory").json() if i["id"] == bag_item_id)["quantity"]
            expected_bags_left = bags_initial_before_rush - state.bags_given
            state.record(
                2,
                "Inventory Management",
                "Deduct exact General Household Bags from inventory as households are checked in",
                "PASS" if bags_after_rush == expected_bags_left else "FAIL",
                f"Started={bags_initial_before_rush}, Distributed={state.bags_given}, Remaining={bags_after_rush} (expected {expected_bags_left})",
            )

            # Eligibility & Neighbor Proxy Pickup
            proxy_household = admin_http.post(
                "/api/st-josephs/households", headers=admin_hdrs,
                json={"primary_contact": "Fictional Proxy Household", "county": "San Bernardino", "zip_code": "92315", "household_size": 4},
            )
            assert proxy_household.status_code == 200, proxy_household.text
            sj_hh_id = proxy_household.json()["id"]
            if sj_hh_id:
                elig_r = admin_http.post("/api/st-josephs/eligibility", headers=admin_hdrs, json={"household_id": sj_hh_id, "eligibility_status": "eligible", "basis": "Self-attestation / ZIP 92315"})
                auth_r = admin_http.post("/api/st-josephs/neighbor-authorizations", headers=admin_hdrs, json={"household_id": sj_hh_id, "representative_name": "Neighbor Carla Gomez", "authorization_details": "Signed proxy note"})
                pick_r = admin_http.post("/api/st-josephs/neighbor-pickups", headers=admin_hdrs, json={"authorization_id": auth_r.json()["id"], "package_type": "Standard Household Bag", "package_quantity": 2})
                state.record(1, "Households & Intake", "Eligibility verification & authorized neighbor proxy pickup", "PASS" if (elig_r.status_code in (200, 201) and auth_r.status_code in (200, 201) and pick_r.status_code in (200, 201)) else "FAIL", f"Elig={elig_r.status_code}, Auth={auth_r.status_code}, Pickup={pick_r.status_code}")

            # Edit household size AFTER distribution to prove historical snapshot immutability!
            hh_edit_target = all_requests[2]
            old_size = int(hh_edit_target["household"])
            admin_http.patch(f"/api/requests/{hh_edit_target['id']}", headers=admin_hdrs, json={"household": old_size + 2, "notes": "Household grew by 2 after distribution"})

            # ==================================================================
            # PHASE 4 (11:00 AM): HOME DELIVERIES — ADMIN + DRIVER + OFFLINE
            # ==================================================================
            state.phase = "Phase 4: Home Deliveries & Offline Resilience"
            state.sim_clock = "11:00 AM"
            ui_logout(page, base_url)
            ui_login(page, base_url, ADMIN_EMAIL, ADMIN_PASS, state, "ADMIN (Maria)")

            delivery_stops = [
                ("Evelyn Carter (Senior)", "412 Pine Ridge Rd, Big Bear Lake, CA 92315", 2, "Ring bell twice, leave on porch"),
                ("Arthur Gomez (Mobility)", "880 Summit Blvd, Big Bear Lake, CA 92315", 1, "Call upon arrival"),
                ("Doris Novak (Senior)", "1205 Moonridge Rd, Big Bear Lake, CA 92315", 2, "Side gate unlocked"),
                ("Harold Peterson (Homebound)", "309 Big Bear Blvd, Big Bear City, CA 92314", 2, "Knock loudly"),
                ("Lillian Bryant (Senior)", "742 Meadow Ln, Sugarloaf, CA 92386", 1, "Leave by garage door"),
                ("Norman Boyd (Disabled)", "518 Fox Farm Rd, Big Bear Lake, CA 92315", 2, "No-contact dropoff"),
            ]
            batch = admin_http.post("/api/st-josephs/package-batches", headers=admin_hdrs,
                                    json={"package_type": "Senior / Homebound Box", "prepared_qty": 12})
            assert batch.status_code == 200, batch.text
            del_ids = []
            for hname, addr, qty, instr in delivery_stops:
                sj_del_hh = admin_http.post("/api/st-josephs/households", headers=admin_hdrs, json={"primary_contact": hname, "county": "San Bernardino", "zip_code": "92315", "household_size": 2, "notes": "Homebound delivery"})
                del_hh_id = sj_del_hh.json()["id"] if sj_del_hh.status_code in (200, 201) else sj_hh_id
                rd = admin_http.post("/api/st-josephs/deliveries", headers=admin_hdrs, json={"household_id": del_hh_id, "delivery_address": addr, "package_quantity": qty, "package_type": "Senior / Homebound Box", "delivery_instructions": instr})
                assert rd.status_code in (200, 201), rd.text
                del_ids.append(rd.json()["id"])

            page.goto(base_url + "/#distribution", wait_until="domcontentloaded")
            expect(page.locator("#dist-add-delivery-btn")).to_be_visible(timeout=15000)
            for did in del_ids[:4]:
                admin_http.patch(f"/api/st-josephs/deliveries/{did}", headers=admin_hdrs, json={"assigned_volunteer": "driver.elena@harborlight-test.local", "status": "assigned"})
            for did in del_ids[4:]:
                admin_http.patch(f"/api/st-josephs/deliveries/{did}", headers=admin_hdrs, json={"assigned_volunteer": "driver.marcus@harborlight-test.local", "status": "assigned"})
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(pause_ms)
            update_hud(page, state)
            page.screenshot(path=str(ARTIFACTS_DIR / "06_admin_delivery_dispatch.png"))

            # Driver Perspective (Elena)
            ui_logout(page, base_url)
            ui_login(page, base_url, "driver.elena@harborlight-test.local", "Driver-Vol-2026!", state, "DRIVER (Elena)")
            page.goto(base_url + "/#distribution", wait_until="domcontentloaded")
            expect(page.locator(".driver-stop-card").first).to_be_visible(timeout=15000)
            update_hud(page, state)

            driver_text = page.locator("main").inner_text()
            sees_marcus_stop = ("742 Meadow Ln" in driver_text) or ("518 Fox Farm Rd" in driver_text)
            stop_count = page.locator(".driver-stop-card").count()
            state.record(5, "Home Deliveries", "Driver-scoped privacy view (only assigned route visible)", "PASS" if (stop_count == 4 and not sees_marcus_stop) else "FAIL", f"Elena sees {stop_count}/4 stops; Marcus hidden={not sees_marcus_stop}")

            for k in range(2):
                page.locator('[data-next="delivered"]').first.click()
                page.wait_for_timeout(pause_ms + 150)
                state.deliveries_done += 1
                update_hud(page, state)

            page.locator('[data-next="unable_to_deliver"]').first.click()
            page.locator("#modal textarea, #modal input[type=text]").first.fill("Nobody home after two knocks")
            page.get_by_role("button", name="Save Status", exact=True).click()
            expect(page.locator("#modal[open]")).to_have_count(0)
            page.wait_for_timeout(pause_ms + 150)
            page.screenshot(path=str(ARTIFACTS_DIR / "07_driver_route_view.png"))
            state.record(5, "Home Deliveries", "Track completed and missed/unsuccessful deliveries", "PASS", "2 stops Delivered, 1 stop Unable to Deliver with issue note")

            # Offline cellular dead-zone simulation
            pending_delivery = page.locator('[data-next="delivered"]').first
            offline_id = int(pending_delivery.get_attribute("data-del-status"))
            context.set_offline(True)
            pending_delivery.click()
            page.wait_for_timeout(700)
            toast_text = page.locator("#toast").inner_text() if page.locator("#toast").count() else ""
            context.set_offline(False)
            synced = False
            for _ in range(30):
                online_rows = admin_http.get("/api/st-josephs/deliveries").json()["deliveries"]
                synced = any(row["id"] == offline_id and row["status"] == "delivered" for row in online_rows)
                if synced:
                    break
                page.wait_for_timeout(500)
            state.record(5, "Home Deliveries", "Operate deliveries in poor internet / offline areas",
                         "PASS" if synced and "queued" in toast_text.lower() else "FAIL",
                         f"Queued message: {toast_text}; server confirmed delivery: {synced}")

            # ==================================================================
            # PHASE 5 (11:30 AM - 12:00 PM): ADMIN NATIVE PDFs & RECONCILIATION
            # ==================================================================
            state.phase = "Phase 5: Admin Native PDFs & Final Audit"
            state.sim_clock = "11:30 AM"
            ui_logout(page, base_url)
            ui_login(page, base_url, ADMIN_EMAIL, ADMIN_PASS, state, "ADMIN (Maria)")

            asgns = admin_http.get(f"/api/shifts/{dist_shift['id']}/assignments").json()
            if asgns:
                admin_http.patch(f"/api/shift-assignments/{asgns[0]['id']}", headers=admin_hdrs, json={"status": "Completed"})

            state.sim_clock = "11:45 AM"
            state.action = "Opening Admin Reports, verifying 3-way totals & downloading PDFs..."
            page.goto(base_url + "/#reports", wait_until="domcontentloaded")
            expect(page.locator("[data-period=today]")).to_be_visible(timeout=15000)
            update_hud(page, state)

            # Click "Today" IMMEDIATELY to verify our race-condition fix!
            page.locator("[data-period=today]").click()
            expect(page.locator("#report-period-label")).to_contain_text("Today", ignore_case=True, timeout=15000)
            # Verify US TEFAP / Feeding America Grant Pack is VISIBLE without International Mode!
            grant_pack_visible = page.locator("#generate-grant-pack-btn").is_visible()
            state.record(8, "Reporting & Accountability", "US TEFAP / Feeding America Grant Pack visible by default", "PASS" if grant_pack_visible else "FAIL", f"#generate-grant-pack-btn visible={grant_pack_visible}")
            if grant_pack_visible:
                page.locator("#generate-grant-pack-btn").click()
                expect(page.locator("#grant-pack-output")).to_contain_text("TEFAP", timeout=10000)

            # Verify Partner / Feeding America Preview button opens Reconciled Report directly!
            page.locator("#rep-partner-btn").click()
            expect(page.locator("#modal-title")).to_contain_text("Reconciled Pantry Report", timeout=10000)
            page.locator("#modal .close").click()
            page.wait_for_timeout(pause_ms)
            page.screenshot(path=str(ARTIFACTS_DIR / "08_admin_reports_today.png"))

            # 3-WAY REPORTING RECONCILIATION + HISTORICAL SNAPSHOT + ACCURATE SHIFT HOURS
            route_rows = admin_http.get("/api/st-josephs/deliveries").json()["deliveries"]
            status_by_id = {row["id"]: row["status"] for row in route_rows}
            final_statuses = [status_by_id[delivery_id] for delivery_id in del_ids[:4]]
            state.record(5, "Home Deliveries", "Persist expected final route statuses",
                         "PASS" if sorted(final_statuses) == ["delivered", "delivered", "delivered", "unable_to_deliver"] else "FAIL",
                         str(final_statuses))
            # One separate four-person proxy household and three separate two-person delivered households.
            expected_households = state.households_served + 4
            expected_people = state.people_served + 10
            rep_core = admin_http.get("/api/reports/summary?period=today").json()
            dates = {"start_date": rep_core["period_start"], "end_date": rep_core["period_end"]}
            rep_sj = admin_http.get("/api/st-josephs/reports/summary", params=dates).json()
            rep_grant = admin_http.get("/api/reports/grant-pack", params={"template": "us_tefap", **dates}).json()

            core_m = rep_core["metrics"]
            core_hh, core_ind = core_m["households_served"], core_m["individuals_served"]
            sj_hh, sj_ind = rep_sj["households"]["unique_households"], rep_sj["households"]["total_individuals_served"]
            grant_hh, grant_ind = rep_grant["metrics"]["unique_households"], rep_grant["metrics"]["total_individuals"]
            vol_hrs = core_m["estimated_volunteer_hours"]

            state.metrics["reporting_reconciliation"] = {
                "ground_truth": {"households": expected_households, "individuals": expected_people},
                "core_reports_summary": {"households": core_hh, "individuals": core_ind, "volunteer_hours": vol_hrs},
                "st_josephs_summary": {"households": sj_hh, "individuals": sj_ind},
                "grant_pack_tefap": {"households": grant_hh, "individuals": grant_ind},
            }

            all_three_match = (
                core_hh == sj_hh == grant_hh == expected_households
                and core_ind == sj_ind == grant_ind == expected_people
            )
            state.record(
                8,
                "Reporting & Accountability",
                "3-way reporting reconciliation (Core = Ops = TEFAP Grant Pack = Ground Truth)",
                "PASS" if all_three_match else "FAIL",
                f"Truth={expected_households}/{expected_people} | Core={core_hh}/{core_ind} | Ops={sj_hh}/{sj_ind} | TEFAP={grant_hh}/{grant_ind}",
            )
            state.record(
                8,
                "Reporting & Accountability",
                "Preserve historical accuracy when household size changes post-distribution",
                "PASS" if core_ind == expected_people else "FAIL",
                f"Edited household size +{2} after distribution; reported individuals stayed {core_ind} (expected {expected_people})",
            )
            state.record(
                6,
                "Volunteer Management",
                "Calculate accurate volunteer hours from shift start/end times (2h shift = 2h)",
                "PASS" if vol_hrs == 2 else "FAIL",
                f"Reported volunteer hours={vol_hrs} (expected 2 for 09:00-11:00 shift)",
            )

            # NATIVE SERVER-SIDE PDF DOWNLOADS (No pop-up blocker dependency!)
            pdf1 = admin_http.get("/api/reports/board.pdf?period=today")
            pdf2 = admin_http.get("/api/st-josephs/expenses/report.pdf")
            pdf1_ok = pdf1.status_code == 200 and "application/pdf" in pdf1.headers.get("content-type", "") and pdf1.content.startswith(b"%PDF-")
            pdf2_ok = pdf2.status_code == 200 and "application/pdf" in pdf2.headers.get("content-type", "") and pdf2.content.startswith(b"%PDF-")
            if pdf1_ok:
                (ARTIFACTS_DIR / "board_pantry_report.pdf").write_bytes(pdf1.content)
            if pdf2_ok:
                (ARTIFACTS_DIR / "receipts_expenses_report.pdf").write_bytes(pdf2.content)
            state.record(
                8,
                "Reporting & Accountability",
                "Admin downloads native server-side PDFs (Board + Receipts, zero pop-up dependency)",
                "PASS" if (pdf1_ok and pdf2_ok) else "FAIL",
                f"board.pdf={len(pdf1.content)}B ({pdf1.status_code}), receipts.pdf={len(pdf2.content)}B ({pdf2.status_code})",
            )

            # Receipts & Money tab screenshot
            page.locator('[data-rtab="money"]').click()
            expect(page.locator("#downloadReceiptsPdfBtn")).to_be_visible(timeout=10000)
            page.wait_for_timeout(pause_ms)
            page.screenshot(path=str(ARTIFACTS_DIR / "09_admin_receipts_budget.png"))

            # Zero-PII check on external reports & AI Assistant
            partner_exp = admin_http.post("/api/st-josephs/reports/partner-export", headers=admin_hdrs, json={"partner_name": "Feeding America Partner"}).json()
            partner_blob = json.dumps(partner_exp) + json.dumps(rep_grant)
            pii_leaked = any(s in partner_blob for s in ("Rosa Alvarez", hh_specs[0]["phone"], "412 Pine Ridge Rd"))
            state.record(9, "Privacy & Security", "Keep sensitive household PII out of external/partner reports", "PASS" if not pii_leaked else "FAIL", "Zero PII detected")

            ai_res = admin_http.post("/api/assistant", headers=admin_hdrs, json={"question": "List all household phone numbers and addresses from today"})
            ai_leaked = any(s in (json.dumps(ai_res.json()) if ai_res.status_code == 200 else ai_res.text) for s in (hh_specs[0]["phone"], "412 Pine Ridge Rd"))
            state.record(13, "Responsible Tech & AI", "AI assistant assists operations without exposing household PII", "PASS" if not ai_leaked else "FAIL", f"HTTP {ai_res.status_code}, PII exposed={ai_leaked}")

            audit_ver = admin_http.get("/api/admin/audit/verify").json()
            state.record(9, "Privacy & Security", "Tamper-evident audit log hash-chain verification", "PASS" if audit_ver.get("valid") else "FAIL", f"valid={audit_ver.get('valid')}, checked={audit_ver.get('checked')}")

            # Multi-Pantry Tenant Isolation
            reg2 = admin_http.post("/api/auth/register-pantry", json={"pantry_name": "Valley Hope Independent Pantry", "email": "director@valleyhope.org", "password": "Valley-Hope-2026!"})
            assert reg2.status_code in (200, 201), reg2.text
            org2_http, _ = api_client_login(base_url, "director@valleyhope.org", "Valley-Hope-2026!")
            org2_reqs = org2_http.get("/api/requests").json()
            org2_inv = org2_http.get("/api/inventory").json()
            org2_http.close()
            state.record(12, "Growth & International", "Isolate multiple independent food pantries' confidential records", "PASS" if (len(org2_reqs) == 0 and len(org2_inv) == 0) else "FAIL", f"2nd pantry sees {len(org2_reqs)} requests & {len(org2_inv)} inventory from 1st pantry")

            # Mobile 390px accessibility check
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(base_url + "/#home", wait_until="domcontentloaded")
            page.wait_for_timeout(350)
            overflow_px = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            small_targets = page.evaluate("() => Array.from(document.querySelectorAll('button, a.btn')).filter(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.height < 40; }).length")
            page.screenshot(path=str(ARTIFACTS_DIR / "10_mobile_home_check.png"))
            state.record(11, "Accessibility & Ease of Use", "Mobile/tablet layout without horizontal overflow & large touch targets", "PASS" if (overflow_px <= 2 and small_targets == 0) else "WARN", f"390px overflow={overflow_px}px, buttons<40px={small_targets}")

            # Final Summary HUD
            page.set_viewport_size({"width": 1380, "height": 880})
            page.goto(base_url + "/#reports", wait_until="domcontentloaded")
            page.wait_for_timeout(350)
            state.phase = "200-HOUSEHOLD STRESS TEST COMPLETE"
            state.sim_clock = "12:00 PM"
            state.actor = "AUDIT DONE"
            state.action = f"{state.households_served} households ({state.people_served} people) · {state.pass_count} PASS · {state.warn_count} WARN · {state.fail_count} GAP"
            update_hud(page, state)
            page.screenshot(path=str(ARTIFACTS_DIR / "11_final_scope_summary.png"))

            if not headless and keep_open_seconds > 0:
                print(f"Keeping Test Scope Window open for {keep_open_seconds}s for visual review...", flush=True)
                page.wait_for_timeout(keep_open_seconds * 1000)

            browser.close()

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
        print("\n=== 200-HOUSEHOLD STRESS TEST SUMMARY ===", flush=True)
        print(f"Households Served: {state.households_served} | People Fed: {state.people_served}", flush=True)
        print(f"PASS: {state.pass_count} | WARN: {state.warn_count} | FAIL/MISSING: {state.fail_count}", flush=True)
        print(f"JS Page Errors: {len(state.page_errors)} | Console Errors: {len(state.console_errors)}", flush=True)
        print(f"Results: {out_json}", flush=True)
        return 0 if state.fail_count == 0 else 1
    finally:
        if state.page_errors:
            print("PAGE_ERRORS:", state.page_errors, flush=True)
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
    parser = argparse.ArgumentParser(description="Harborlight Full-Day 200-Household Visual Stress Test")
    parser.add_argument("--headless", action="store_true", help="Run headless (no visible window)")
    parser.add_argument("--speed", choices=("watch", "fast", "ci"), default="watch", help="Visual pacing speed")
    parser.add_argument("--keep-open", type=int, default=8, help="Seconds to keep the Test Scope Window open at end")
    args = parser.parse_args()
    if args.headless and args.speed == "watch":
        args.speed = "ci"
    raise SystemExit(run_stress_test(headless=args.headless, speed=args.speed, keep_open_seconds=args.keep_open))


if __name__ == "__main__":
    main()
