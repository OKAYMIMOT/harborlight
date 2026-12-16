"""Unit and API tests for PR 1.32 (PR D5) — Demo environment and resettable fictional dataset."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main as m
import demo_environment


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    return TestClient(m.app)


def test_demo_reset_blocked_in_non_demo_and_production(client, monkeypatch):
    """Demo reset must refuse to run in non-demo or production environments."""
    monkeypatch.delenv("HARBORLIGHT_DEMO_MODE", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "development")
    resp = client.post("/api/demo/reset")
    assert resp.status_code == 403
    assert "Demo mode is disabled" in resp.json()["detail"]

    # Even if HARBORLIGHT_DEMO_MODE=true, ENVIRONMENT=production MUST block reset.
    monkeypatch.setenv("HARBORLIGHT_DEMO_MODE", "true")
    monkeypatch.setenv("ENVIRONMENT", "production")
    resp_prod = client.post("/api/demo/reset")
    assert resp_prod.status_code == 403
    assert "production" in resp_prod.json()["detail"].lower()


def test_demo_reset_reliable_and_isolated_from_non_demo_org(client, monkeypatch):
    """Demo dataset can be recreated reliably without touching non-demo org records."""
    monkeypatch.setenv("HARBORLIGHT_DEMO_MODE", "true")
    monkeypatch.setenv("ENVIRONMENT", "demo")

    # Insert a non-demo sentinel record in the default org
    sentinel_ref = "NON-DEMO-SENTINEL-999"
    m.run("DELETE FROM requests WHERE ref=?", (sentinel_ref,))
    now = m.stamp()
    m.run(
        """INSERT INTO requests(ref, name, phone, email, household, need, urgency, notes, status, created_at, updated_at, org_id)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (sentinel_ref, "Real Org Sentinel", "555-9999", "real@example.org", 2, "Food", "Standard", "Do not touch", "New", now, now, m.DEFAULT_ORG_ID),
    )

    try:
        r1 = client.post("/api/demo/reset")
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["ok"] is True
        assert d1["demo_mode"] is True
        assert d1["ai_credentials_required"] is False
        assert d1["fictional_data_verification"]["valid"] is True
        assert d1["fictional_data_verification"]["real_records_used"] is False
        assert d1["seeded_counts"]["accounts"] == 4
        assert d1["seeded_counts"]["households_and_requests"] == 3
        assert d1["seeded_counts"]["inventory_items"] == 4
        assert d1["seeded_counts"]["donations"] == 2
        assert d1["seeded_counts"]["volunteers"] == 2
        assert d1["seeded_counts"]["partners"] == 2
        assert d1["seeded_counts"]["distributions"] == 1

        # Second reset must succeed cleanly and deterministically
        r2 = client.post("/api/demo/reset")
        assert r2.status_code == 200
        assert r2.json()["seeded_counts"] == d1["seeded_counts"]

        # Non-demo org sentinel must remain completely untouched
        sentinel = m.one("SELECT ref, name FROM requests WHERE ref=?", (sentinel_ref,))
        assert sentinel is not None
        assert sentinel["name"] == "Real Org Sentinel"
    finally:
        m.run("DELETE FROM requests WHERE ref=?", (sentinel_ref,))


def test_guided_walkthrough_and_director_report_without_ai_credentials(client, monkeypatch):
    """Guided 5-step walkthrough and director report work offline without AI credentials."""
    monkeypatch.setenv("HARBORLIGHT_DEMO_MODE", "true")
    monkeypatch.setenv("ENVIRONMENT", "demo")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert client.post("/api/demo/reset").status_code == 200

    walkthrough_resp = client.get("/api/demo/walkthrough")
    assert walkthrough_resp.status_code == 200
    wt = walkthrough_resp.json()
    assert wt["ai_credentials_required"] is False
    assert "DEMO ENVIRONMENT" in wt["demo_banner"]
    assert len(wt["known_limitations"]) >= 3

    step_ids = [s["id"] for s in wt["steps"]]
    assert step_ids == [
        "household-journey",
        "donation-to-inventory",
        "distribution",
        "low-stock-exception",
        "director-report",
    ]
    # Verify low-stock exception is surfaced
    low_stock_step = wt["steps"][3]
    assert len(low_stock_step["record"]) >= 1
    assert any("Infant Formula" in item["name"] for item in low_stock_step["record"])

    # Director report endpoint
    report_resp = client.get("/api/demo/director-report")
    assert report_resp.status_code == 200
    rep = report_resp.json()
    assert rep["ai_credentials_required"] is False
    assert rep["generation_mode"] == "deterministic_offline"
    assert rep["metrics"]["total_household_requests"] == 3
    assert rep["metrics"]["fulfilled_households"] == 1
    assert rep["metrics"]["low_stock_exceptions_count"] >= 1


def test_demo_status_and_ui_show_labels_accounts_and_limitations(client, monkeypatch):
    """Status API and /demo HTML UI clearly label demo mode, accounts, and limitations."""
    monkeypatch.setenv("HARBORLIGHT_DEMO_MODE", "true")
    monkeypatch.setenv("ENVIRONMENT", "demo")

    status_resp = client.get("/api/demo/status")
    assert status_resp.status_code == 200
    st = status_resp.json()
    assert st["demo_mode"] is True
    assert len(st["role_accounts"]) == 4
    assert all(a["email"].endswith("@demo.harborlight.invalid") for a in st["role_accounts"])
    assert len(st["known_limitations"]) >= 3

    ui_resp = client.get("/demo")
    assert ui_resp.status_code == 200
    html = ui_resp.text
    assert "DEMO ENVIRONMENT" in html
    assert "Visible Known Limitations" in html
    assert "director@demo.harborlight.invalid" in html
    assert "Guided 5-Step Demo Path" in html


def test_cli_reset_script_blocks_outside_demo_mode():
    """One-command CLI reset script exits non-zero when demo mode is not enabled."""
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "reset_demo_environment.py"
    env = {"PATH": "", "ENVIRONMENT": "production", "HARBORLIGHT_DEMO_MODE": "false"}
    proc = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 2
    assert "production" in proc.stderr.lower()
