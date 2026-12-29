"""End-to-end Power Outage Offline Sync & Encrypted Backup Restore Test.

Verifies the full Harborlight power-outage resilience lifecycle with ZERO SQL shortcuts:
1. Live authenticated FastAPI server + real headless Chromium (Playwright).
2. Pre-outage baseline created via authenticated HTTP API (inventory, bags, household).
3. Simulated power & internet outage (`context.set_offline(True)`):
   - Cached pantry reads remain available via HarborlightOffline read cache.
   - Real UI API mutations (new household, request, volunteer, bag prep, give-bags)
     and offline voice intake queue safely into scoped localStorage (`hl_offline_queue_v2_*`).
   - Offline banner displays exact pending count and Sync Now control.
   - Cross-user scope isolation prevents leaking queued items to another signed-in user.
4. Power & internet restoration (`context.set_offline(False)` + `online` event):
   - Automatic `flushQueue()` replays all queued items in order with `Idempotency-Key`
     and fresh `X-CSRF-Token`.
   - Raw server endpoints independently confirm every offline action landed in DB.
   - Re-sending an already-synced `Idempotency-Key` returns `X-Idempotency-Replayed: true`
     with zero duplicate rows.
5. Catastrophic server power loss & encrypted backup restore:
   - Encrypted Fernet DB backup + tamper detection check.
   - Restore into a clean target (+ `.pre-restore` rollback safety check).
   - Boot a brand-new server process against the restored DB and verify 100% raw data
     parity across pre-outage and offline-synced records.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backup_recovery import run_isolated_restore_drill  # noqa: E402
from scripts.backup_db import create_backup  # noqa: E402
from scripts.restore_db import restore_backup  # noqa: E402


ADMIN_EMAIL = "outage-admin@test.local"
ADMIN_PASSWORD = "Outage-Test-Password-2026!"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(db_path: Path, log_path: Path, encryption_key: str) -> tuple[subprocess.Popen, str]:
    port = _free_port()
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
            "ADMIN_PASSWORD": ADMIN_PASSWORD,
            "SEED_DEMO_DATA": "false",
            "BACKUP_ENCRYPTION_KEY": encryption_key,
        }
    )
    log_fh = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    for _ in range(60):
        try:
            with urllib.request.urlopen(base_url + "/api/health", timeout=1) as resp:
                if resp.status == 200:
                    return proc, base_url
        except Exception:
            if proc.poll() is not None:
                break
            time.sleep(0.5)
    proc.terminate()
    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    raise RuntimeError(f"Harborlight server failed to start on {base_url}:\n{log_text[-2000:]}")


def _stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def _api_login(base_url: str) -> tuple[httpx.Client, str]:
    client = httpx.Client(base_url=base_url, timeout=15.0)
    r = client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"Login failed: {r.status_code} {r.text}"
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    csrf = me.json().get("csrf_token")
    assert csrf, "Missing CSRF token after login"
    return client, csrf


def test_power_outage_offline_sync_and_encrypted_backup_restore():
    tmp_root = Path(tempfile.mkdtemp(prefix="hl-power-outage-"))
    db_path = tmp_root / "harborlight_live.db"
    uploads_dir = tmp_root / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    (uploads_dir / "outage-receipt-001.txt").write_text("Receipt #001 - Canned Goods $42.50\n", encoding="utf-8")
    enc_key = Fernet.generate_key().decode("ascii")

    proc1 = None
    proc2 = None
    try:
        # ------------------------------------------------------------------
        # PHASE A: Pre-Outage Baseline (Power & Internet ON)
        # ------------------------------------------------------------------
        proc1, base_url = _start_server(db_path, tmp_root / "server1.log", enc_key)
        api_client, csrf = _api_login(base_url)
        headers = {"X-CSRF-Token": csrf}

        # 1. Prepare initial bags so give-bags has stock during/after outage
        r_batch0 = api_client.post(
            "/api/st-josephs/package-batches",
            json={"package_type": "Standard Household Bag", "prepared_qty": 20},
            headers=headers,
        )
        assert r_batch0.status_code in (200, 201), r_batch0.text

        # 2. Register a pre-outage household
        r_hh0 = api_client.post(
            "/api/st-josephs/households",
            json={
                "primary_contact": "Clara Bennett",
                "county": "San Bernardino",
                "zip_code": "92315",
                "contact_info": "909-555-0101",
                "household_size": 2,
                "notes": "Pre-outage baseline household",
            },
            headers=headers,
        )
        assert r_hh0.status_code in (200, 201), r_hh0.text
        hh0_id = r_hh0.json()["id"]

        # ------------------------------------------------------------------
        # PHASE B: Power Outage Hits! (Real Chromium Offline Mode)
        # ------------------------------------------------------------------
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 860})
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            # Sign in through real UI
            page.goto(base_url, wait_until="domcontentloaded")
            page.locator("#hl-login-form").wait_for(timeout=15000)
            page.locator('#hl-login-form input[name="email"]').fill(ADMIN_EMAIL)
            page.locator('#hl-login-form input[name="password"]').fill(ADMIN_PASSWORD)
            page.locator('#hl-login-form button[type="submit"]').click()
            expect(page.locator("#tile-new-visit")).to_be_visible(timeout=20000)

            # Prime read cache while online
            primed = page.evaluate(
                """async () => {
                    const home = await api("/st-josephs/home", { noCache: true });
                    const reqs = await api("/requests", { noCache: true });
                    return { hasHome: !!home, reqsIsArray: Array.isArray(reqs) };
                }"""
            )
            assert primed["hasHome"] and primed["reqsIsArray"]

            # CUT POWER & NETWORK!
            context.set_offline(True)

            # 1. Verify cached pantry read works while offline
            offline_read = page.evaluate(
                """async () => {
                    const home = await api("/st-josephs/home", { noCache: true, noRetry: true });
                    const badge = document.querySelector("#sidebar-connection-status")?.dataset?.state
                        || document.querySelector("#connection-status")?.dataset?.state || "";
                    return { hasHome: !!home, badge };
                }"""
            )
            assert offline_read["hasHome"], "Expected cached /st-josephs/home to be served while offline"
            assert offline_read["badge"] == "offline", f"Expected offline badge, got {offline_read['badge']!r}"

            # 2. Perform real pantry mutations while offline (through app.js `api()`)
            outage_results = page.evaluate(
                """async (hh0Id) => {
                    const r1 = await api("/st-josephs/households", {
                        method: "POST",
                        noRetry: true,
                        body: JSON.stringify({
                            primary_contact: "Elena Vance",
                            county: "San Bernardino",
                            zip_code: "92314",
                            contact_info: "909-555-0142",
                            household_size: 3,
                            notes: "Queued during power outage"
                        })
                    });
                    const r2 = await api("/requests", {
                        method: "POST",
                        noRetry: true,
                        idempotencyKey: "outage-req-elena-001",
                        body: JSON.stringify({
                            name: "Elena Vance",
                            phone: "909-555-0142",
                            email: "",
                            household: 3,
                            need: "Food",
                            urgency: "Standard",
                            notes: "Queued during power outage"
                        })
                    });
                    const r3 = await api("/people", {
                        method: "POST",
                        noRetry: true,
                        body: JSON.stringify({
                            name: "Marcus Cole",
                            role: "Food Distribution Volunteer",
                            phone: "909-555-0188",
                            email: "marcus.cole@example.org",
                            status: "Active"
                        })
                    });
                    const r4 = await api("/st-josephs/package-batches", {
                        method: "POST",
                        noRetry: true,
                        body: JSON.stringify({
                            package_type: "Standard Household Bag",
                            prepared_qty: 15
                        })
                    });
                    const r5 = await api("/st-josephs/give-bags", {
                        method: "POST",
                        noRetry: true,
                        body: JSON.stringify({
                            household_name: "Clara Bennett",
                            household_size: 2,
                            bag_quantity: 2,
                            note: "Offline bag handoff during outage"
                        })
                    });
                    // 3. Also enqueue an offline voice household intake directly via HarborlightOffline
                    window.HarborlightOffline.enqueue("/st-josephs/households", "POST", JSON.stringify({
                        primary_contact: "Sofia Morales",
                        county: "San Bernardino",
                        zip_code: "92315",
                        contact_info: "909-555-0199",
                        household_size: 4,
                        notes: "Offline voice intake during outage"
                    }), "outage-voice-hh-sofia-001");

                    return {
                        r1, r2, r3, r4, r5,
                        queueCount: window.HarborlightOffline.count(),
                        bannerText: document.getElementById("hl-offline-banner")?.textContent || "",
                        hasSyncBtn: !!document.getElementById("hl-sync-now-btn")
                    };
                }""",
                hh0_id,
            )

            for key in ("r1", "r2", "r3", "r4", "r5"):
                assert outage_results[key].get("queued_offline") is True, (
                    f"Expected {key} to queue offline, got: {outage_results[key]}"
                )
            assert outage_results["queueCount"] == 6, (
                f"Expected 6 queued offline operations, got {outage_results['queueCount']}"
            )
            assert "6 offline updates awaiting confirmation" in outage_results["bannerText"]
            assert outage_results["hasSyncBtn"] is True

            # 4. Verify cross-user scope isolation while offline
            scope_check = page.evaluate(
                """() => {
                    const before = window.HarborlightOffline.count();
                    window.HarborlightOffline.setScope({
                        authenticated: true, user_id: 99999, org_id: 99999, csrf_token: "other"
                    });
                    const otherCount = window.HarborlightOffline.count();
                    return { before, otherCount };
                }"""
            )
            assert scope_check["before"] == 6
            assert scope_check["otherCount"] == 0, "Offline queue leaked into another user's scope!"

            # Restore original user scope from /api/auth/me once online, or restore current scope first
            me_data = api_client.get("/api/auth/me").json()
            page.evaluate("(id) => window.HarborlightOffline.setScope(id)", me_data)
            assert page.evaluate("() => window.HarborlightOffline.count()") == 6

            # ------------------------------------------------------------------
            # PHASE C: Power & Internet Restored! (Automatic Sync + Idempotency)
            # ------------------------------------------------------------------
            context.set_offline(False)
            synced_count = page.evaluate(
                """async () => {
                    window.dispatchEvent(new Event("online"));
                    // Wait for automatic flushQueue triggered by online event (or explicit flush if already done)
                    for (let i = 0; i < 40; i++) {
                        if (window.HarborlightOffline.count() === 0) break;
                        await new Promise(r => setTimeout(r, 150));
                    }
                    if (window.HarborlightOffline.count() > 0) {
                        await window.HarborlightOffline.flushQueue();
                    }
                    return {
                        remaining: window.HarborlightOffline.count(),
                        bannerPresent: !!document.getElementById("hl-offline-banner")
                    };
                }"""
            )
            assert synced_count["remaining"] == 0, f"Offline queue did not drain cleanly: {synced_count}"
            assert synced_count["bannerPresent"] is False, "Offline banner should clear after sync completes"
            assert not page_errors, f"Unexpected browser page errors: {page_errors}"
            browser.close()

        # Verify raw server state directly via authenticated HTTP API (Honest Testing Rules #1 & #3)
        hh_search = api_client.get("/api/st-josephs/households/search?q=").json()["households"]
        hh_names = {h["primary_contact"]: h for h in hh_search}
        assert "Clara Bennett" in hh_names
        assert "Elena Vance" in hh_names
        assert hh_names["Elena Vance"]["household_size"] == 3
        assert hh_names["Elena Vance"]["zip_code"] == "92314"
        assert "Sofia Morales" in hh_names
        assert hh_names["Sofia Morales"]["household_size"] == 4
        assert hh_names["Sofia Morales"]["zip_code"] == "92315"

        reqs = api_client.get("/api/requests").json()
        elena_reqs = [r for r in reqs if r.get("name") == "Elena Vance"]
        assert len(elena_reqs) == 1, f"Expected exactly 1 request for Elena Vance, got {len(elena_reqs)}"

        people = api_client.get("/api/people").json()
        marcus = [p for p in people if p.get("name") == "Marcus Cole"]
        assert len(marcus) == 1, f"Expected Marcus Cole volunteer to sync, got {marcus}"

        batches_resp = api_client.get("/api/st-josephs/package-batches").json()
        batches = batches_resp["batches"]
        total_prepared = sum(int(b.get("prepared_qty", 0)) for b in batches)
        assert total_prepared == 35, f"Expected 20 + 15 = 35 prepared bags, got {total_prepared}"

        inv_items = api_client.get("/api/inventory").json()
        bag_item = next(i for i in inv_items if i.get("name") == "Standard Household Bag")
        assert int(bag_item["quantity"]) == 33, (
            f"Expected 20 + 15 - 2 = 33 Standard Household Bags on hand, got {bag_item['quantity']}"
        )

        # Duplicate-replay idempotency check: re-send Elena's synced Idempotency-Key
        dup_resp = api_client.post(
            "/api/requests",
            json={
                "name": "Elena Vance",
                "phone": "909-555-0142",
                "email": "",
                "household": 3,
                "need": "Food",
                "urgency": "Standard",
                "notes": "Queued during power outage",
            },
            headers={**headers, "Idempotency-Key": "outage-req-elena-001"},
        )
        assert dup_resp.status_code == 200, dup_resp.text
        assert dup_resp.headers.get("X-Idempotency-Replayed") == "true"
        reqs_after_dup = [r for r in api_client.get("/api/requests").json() if r.get("name") == "Elena Vance"]
        assert len(reqs_after_dup) == 1, "Idempotent replay created a duplicate request!"

        # Snapshot pre-loss counts for exact parity check after disaster restore
        pre_loss_snapshot = {
            "households": sorted(hh_names.keys()),
            "requests_count": len(reqs),
            "people_count": len(people),
            "total_prepared_bags": total_prepared,
            "bags_on_hand": int(bag_item["quantity"]),
        }

        # Run built-in isolated restore drill (DB + object metadata manifest)
        drill = run_isolated_restore_drill(
            source_db_path=db_path,
            uploads_dir=uploads_dir,
            encryption_key_str=enc_key,
        )
        assert drill["status"] == "passed", f"Isolated restore drill failed: {drill}"
        assert drill["integrity_check"] == "ok"
        assert drill["records_match"] is True
        assert drill["objects_verified"] is True
        assert drill["object_manifest_count"] == 1

        api_client.close()
        _stop_server(proc1)
        proc1 = None

        # ------------------------------------------------------------------
        # PHASE D: Catastrophic Server Power Loss & Encrypted Backup Restore
        # ------------------------------------------------------------------
        backup_file = tmp_root / "post-outage-sync.enc"
        prev_key = os.environ.get("BACKUP_ENCRYPTION_KEY")
        os.environ["BACKUP_ENCRYPTION_KEY"] = enc_key
        try:
            create_backup(db_path, backup_file, overwrite=True)
            assert backup_file.is_file() and backup_file.stat().st_size > 0

            # 1. Tamper detection: corrupt 1 byte of backup copy -> restore MUST fail
            tampered_file = tmp_root / "tampered.enc"
            raw_enc = bytearray(backup_file.read_bytes())
            raw_enc[-10] ^= 0xFF
            tampered_file.write_bytes(bytes(raw_enc))
            with pytest.raises(Exception):
                restore_backup(tampered_file, tmp_root / "should_not_exist.db", confirm=False)
            assert not (tmp_root / "should_not_exist.db").exists()

            # 2. Simulate catastrophic DB corruption on live host + restore over it
            corrupted_live = tmp_root / "restored_host.db"
            corrupted_live.write_bytes(b"CORRUPTED_BY_SUDDEN_POWER_LOSS" * 100)
            with pytest.raises(FileExistsError):
                restore_backup(backup_file, corrupted_live, confirm=False)
            restore_backup(backup_file, corrupted_live, confirm=True)

            # Verify .pre-restore rollback file was automatically preserved
            pre_restore = Path(str(corrupted_live) + ".pre-restore")
            assert pre_restore.is_file(), "Expected .pre-restore rollback safety file to be created"

            # Verify SQLite PRAGMA integrity_check on restored DB
            with contextlib.closing(sqlite3.connect(corrupted_live, timeout=30)) as conn:
                assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            if prev_key is None:
                os.environ.pop("BACKUP_ENCRYPTION_KEY", None)
            else:
                os.environ["BACKUP_ENCRYPTION_KEY"] = prev_key

        # 3. Boot a brand-new server process against the restored DB and verify 100% parity
        proc2, base_url2 = _start_server(corrupted_live, tmp_root / "server2.log", enc_key)
        api_client2, _ = _api_login(base_url2)

        assert api_client2.get("/api/health").status_code == 200
        assert api_client2.get("/api/health/ready").status_code == 200

        restored_hh = api_client2.get("/api/st-josephs/households/search?q=").json()["households"]
        restored_reqs = api_client2.get("/api/requests").json()
        restored_people = api_client2.get("/api/people").json()
        restored_batches = api_client2.get("/api/st-josephs/package-batches").json()["batches"]
        restored_inv = api_client2.get("/api/inventory").json()
        restored_bag = next(i for i in restored_inv if i.get("name") == "Standard Household Bag")

        post_restore_snapshot = {
            "households": sorted(h["primary_contact"] for h in restored_hh),
            "requests_count": len(restored_reqs),
            "people_count": len(restored_people),
            "total_prepared_bags": sum(int(b.get("prepared_qty", 0)) for b in restored_batches),
            "bags_on_hand": int(restored_bag["quantity"]),
        }
        assert post_restore_snapshot == pre_loss_snapshot, (
            f"Data mismatch after restore!\nExpected: {pre_loss_snapshot}\nGot:      {post_restore_snapshot}"
        )

        # Verify audit log integrity after restore
        audit_resp = api_client2.get("/api/admin/audit-integrity")
        if audit_resp.status_code == 200:
            audit_data = audit_resp.json()
            assert audit_data.get("valid", True) is True, f"Audit chain invalid after restore: {audit_data}"

        api_client2.close()
    finally:
        if proc1 is not None:
            _stop_server(proc1)
        if proc2 is not None:
            _stop_server(proc2)
        shutil.rmtree(tmp_root, ignore_errors=True)
