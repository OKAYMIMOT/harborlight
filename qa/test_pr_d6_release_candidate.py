"""PR 1.33 (PR D6): Release Candidate Certification tests."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main as app_main
from release_candidate_certification import REPORT_PATH, ensure_rc_certification_tables


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "rc_cert_test.db"
    monkeypatch.setenv("HARBORLIGHT_DB_BACKEND", "sqlite")
    monkeypatch.setenv("HARBORLIGHT_DB_PATH", str(db_file))
    monkeypatch.setenv("HARBORLIGHT_COMMIT_SHA", "5020fc5deadbeef")
    monkeypatch.setattr(app_main, "AUTH_DISABLED", True)
    monkeypatch.setattr(app_main, "DB", db_file)
    ensure_rc_certification_tables()
    with TestClient(app_main.app) as c:
        yield c


def test_release_candidate_status_and_demo_vs_production_distinction(client):
    res = client.get("/api/release-candidate/status")
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["pr_code"] == "PR 1.33 (PR D6)"
    assert data["commit_sha"] == "5020fc5deadbeef"
    assert data["report_present"] is True
    assert data["demo_readiness"]["authorized"] is True
    assert data["demo_readiness"]["status"] == "certified_for_controlled_demo"
    # Production authorization must remain explicitly separate and False.
    assert data["production_authorization"]["authorized"] is False
    assert data["production_authorization"]["status"] == "not_authorized_by_demo_certification"
    assert len(data["gates"]) == 8
    assert len(data["limitations"]) >= 3


def test_record_evidence_updates_gate_and_blocks_on_failure(client):
    # Record a failed release-blocking gate.
    r_fail = client.post(
        "/api/release-candidate/evidence",
        json={
            "gate_name": "backup_restore_drill",
            "status": "failed",
            "command": "pytest qa/test_pr_d4_backup_recovery.py",
            "notes": "Simulated checksum mismatch",
            "duration_ms": 420,
        },
    )
    assert r_fail.status_code == 200, r_fail.text
    assert r_fail.json()["status"] == "failed"

    status_blocked = client.get("/api/release-candidate/status").json()
    assert status_blocked["blocking_failures"] == 1
    assert status_blocked["demo_readiness"]["authorized"] is False
    assert status_blocked["demo_readiness"]["status"] == "blocked"

    # Record a subsequent passing run for the same gate.
    r_pass = client.post(
        "/api/release-candidate/evidence",
        json={
            "gate_name": "backup_restore_drill",
            "status": "passed",
            "command": "pytest qa/test_pr_d4_backup_recovery.py",
            "notes": "Isolated restore verified",
            "duration_ms": 380,
        },
    )
    assert r_pass.status_code == 200, r_pass.text

    status_ok = client.get("/api/release-candidate/status").json()
    assert status_ok["blocking_failures"] == 0
    assert status_ok["demo_readiness"]["authorized"] is True

    listing = client.get("/api/release-candidate/evidence").json()
    assert listing["count"] == 2
    assert listing["items"][0]["status"] == "passed"


def test_record_evidence_validation(client):
    bad_gate = client.post(
        "/api/release-candidate/evidence",
        json={"gate_name": "unknown_gate", "status": "passed"},
    )
    assert bad_gate.status_code == 400

    bad_status = client.post(
        "/api/release-candidate/evidence",
        json={"gate_name": "ci_full_suite", "status": "maybe"},
    )
    assert bad_status.status_code == 400


def test_release_candidate_report_endpoint_and_markdown_artifact(client):
    assert Path(REPORT_PATH).exists(), "docs/RELEASE_CANDIDATE_REPORT.md must exist"
    res = client.get("/api/release-candidate/report")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["path"] == "docs/RELEASE_CANDIDATE_REPORT.md"
    assert body["distinguishes_demo_from_production"] is True
    assert "Known Limitations" in body["content"]
    assert "5020fc5" in body["content"]


def test_release_candidate_ui_renders_accessible_dashboard(client):
    res = client.get("/release-candidate")
    assert res.status_code == 200
    html = res.text
    assert 'role="main"' in html
    assert "Release Candidate Certification (PR 1.33 / PR D6)" in html
    assert "Controlled Demo Readiness" in html
    assert "Production Authorization" in html
    assert "5020fc5deadbeef" in html


def test_lifecycle_health_and_readiness_probes(client):
    live = client.get("/api/health/live")
    assert live.status_code == 200
    health = client.get("/api/health")
    assert health.status_code == 200
