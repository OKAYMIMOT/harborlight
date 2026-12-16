"""Unit tests for PR 1.13: Mandatory first actions."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import main
import mandatory_first_actions as mfa


def test_mandatory_first_actions_endpoints_require_auth(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", False)
    client = TestClient(main.app)
    for path in (
        "/api/platform/mandatory-first-actions/audit",
        "/api/platform/mandatory-first-actions/capability-matrix",
        "/api/platform/mandatory-first-actions/checklist",
        "/api/platform/mandatory-first-actions/report.md",
    ):
        resp = client.get(path)
        assert resp.status_code == 401, f"Expected 401 for {path}, got {resp.status_code}"


def test_audit_endpoint_returns_live_baseline_and_8_steps(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    client = TestClient(main.app)
    resp = client.get("/api/platform/mandatory-first-actions/audit")
    assert resp.status_code == 200
    data = resp.json()

    assert data["pr"] == "PR 1.13"
    assert data["title"] == "Mandatory first actions"
    assert data["summary"]["total_steps"] == 8
    assert len(data["checklist"]) == 8
    assert data["git_baseline"]["branch"] != ""
    assert data["documents"]["root_file_count"] > 0
    assert data["ci_workflows"]["workflow_count"] >= 1
    assert data["bandit_b310_check"]["rule"] == "B310"
    assert data["capability_matrix"]["api_routes"]["total_count"] > 0


def test_capability_matrix_endpoint(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    client = TestClient(main.app)
    resp = client.get("/api/platform/mandatory-first-actions/capability-matrix")
    assert resp.status_code == 200
    cap = resp.json()

    assert cap["frontend_screens"]["count"] >= 1
    assert cap["api_routes"]["total_count"] > 0
    assert "/api/platform" in cap["api_routes"]["groups"]
    assert cap["database_models_and_migrations"]["has_database_changes_governance"] is True
    assert cap["permissions"]["has_tenant_ownership"] is True
    assert cap["permissions"]["has_security_correctness"] is True
    assert cap["integrations"]["count"] >= 1
    assert cap["tests"]["count"] >= 1


def test_checklist_and_markdown_report_endpoints(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    client = TestClient(main.app)

    cl_resp = client.get("/api/platform/mandatory-first-actions/checklist")
    assert cl_resp.status_code == 200
    cl_data = cl_resp.json()
    assert len(cl_data["checklist"]) == 8
    for item in cl_data["checklist"]:
        assert item["status"] in ("complete", "attention")
        assert item["evidence"]

    md_resp = client.get("/api/platform/mandatory-first-actions/report.md")
    assert md_resp.status_code == 200
    assert "text/markdown" in md_resp.headers.get("content-type", "")
    assert "# Harborlight — Mandatory First Actions Audit Report (PR 1.13)" in md_resp.text
    assert "## Capability Matrix Summary" in md_resp.text


def test_bandit_b310_inspector_detects_and_clears(tmp_path: Path):
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    (clean_dir / "main.py").write_text("import httpx\n# urlopen() in comment\n", encoding="utf-8")
    clean_res = mfa.inspect_bandit_b310_status(repo_root=clean_dir)
    assert clean_res["remediated"] is True
    assert clean_res["finding_count"] == 0

    flagged_dir = tmp_path / "flagged"
    flagged_dir.mkdir()
    (flagged_dir / "main.py").write_text(
        "import urllib.request\nresp = urllib.request.urlopen('https://example.com')\n",
        encoding="utf-8",
    )
    flagged_res = mfa.inspect_bandit_b310_status(repo_root=flagged_dir)
    assert flagged_res["remediated"] is False
    assert flagged_res["finding_count"] == 1
    assert flagged_res["findings"][0]["line"] == 2
