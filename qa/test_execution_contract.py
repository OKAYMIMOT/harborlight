"""Unit and integration tests for PR 1.12 — Execution contract."""
from __future__ import annotations

import gc
import json
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from execution_contract import (
    check_known_ci_findings,
    check_pr_duplication,
    inspect_canonical_docs,
    inspect_ci_workflows,
)


@pytest.fixture()
def contract_env(monkeypatch):
    tmp = tempfile.TemporaryDirectory(prefix="hl-pr112-", ignore_cleanup_errors=True)
    db_path = str(Path(tmp.name) / "pr112.db")

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", db_path)
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@harborlight.local")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123!")

    saved_modules = {}
    for mod in list(sys.modules):
        if mod in ("main", "execution_contract"):
            saved_modules[mod] = sys.modules.pop(mod)

    import main as hl

    client = TestClient(hl.app)
    try:
        yield hl, client
    finally:
        client.close()
        for mod in ("main", "execution_contract"):
            sys.modules.pop(mod, None)
        sys.modules.update(saved_modules)
        gc.collect()
        tmp.cleanup()


def _login_admin(client: TestClient) -> dict:
    resp = client.post(
        "/api/auth/login",
        json={"email": "admin@harborlight.local", "password": "AdminPass123!"},
    )
    assert resp.status_code == 200, resp.text
    return {"X-CSRF-Token": resp.json()["csrf_token"]}


def test_execution_contract_endpoints_require_authentication(contract_env):
    _, client = contract_env
    for path in (
        "/api/platform/execution-contract/status",
        "/api/platform/execution-contract/capability-matrix",
        "/api/platform/execution-contract/audit-report",
        "/api/platform/execution-contract/pr-check?pr_id=PR+1.12",
    ):
        resp = client.get(path)
        assert resp.status_code == 401, f"{path} should require auth"


def test_execution_contract_status_returns_8_mandatory_first_actions(contract_env):
    _, client = contract_env
    headers = _login_admin(client)

    resp = client.get("/api/platform/execution-contract/status", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["contract"] == "PR 1.12 — Execution contract"
    assert isinstance(data["ready_for_feature_work"], bool)
    actions = data["mandatory_first_actions"]
    assert len(actions) == 8
    assert [a["step"] for a in actions] == list(range(1, 9))
    for action in actions:
        assert action["status"] in ("completed", "attention_required")
        assert "evidence" in action


def test_capability_matrix_covers_all_required_dimensions(contract_env):
    _, client = contract_env
    headers = _login_admin(client)

    resp = client.get("/api/platform/execution-contract/capability-matrix", headers=headers)
    assert resp.status_code == 200, resp.text
    matrix = resp.json()

    for key in (
        "frontend_screens",
        "api_routes",
        "database_models_and_migrations",
        "permissions_and_auth",
        "integrations",
        "tests",
    ):
        assert key in matrix, f"Missing capability matrix section: {key}"

    assert matrix["api_routes"]["total_api_routes"] > 0
    assert matrix["tests"]["qa_test_file_count"] > 0
    assert matrix["permissions_and_auth"]["auth_enabled"] is True


def test_audit_report_never_leaks_secrets(contract_env, monkeypatch):
    _, client = contract_env
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-gemini-key-999")
    headers = _login_admin(client)

    resp = client.get("/api/platform/execution-contract/audit-report", headers=headers)
    assert resp.status_code == 200, resp.text
    body = json.dumps(resp.json())
    assert "super-secret-gemini-key-999" not in body

    data = resp.json()
    assert data["git_baseline"]["branch"] != ""
    assert data["canonical_docs"]["canonical_files"]["readme"] == "README.md"
    assert data["canonical_docs"]["canonical_files"]["design_system"] == "DESIGN.md"
    assert data["known_ci_findings"]["finding_id"] == "B310"


def test_pr_duplication_guard_detects_duplicates_and_unused_ids(contract_env):
    _, client = contract_env
    headers = _login_admin(client)

    dup = check_pr_duplication("PR 1.1", existing_pr_ids=["PR 1.1", "PR 1.2"])
    assert dup["is_duplicate"] is True

    unused = check_pr_duplication("99.99", existing_pr_ids=["PR 1.1", "PR 1.2"])
    assert unused["proposed_pr_id"] == "PR 99.99"
    assert unused["is_duplicate"] is False

    resp = client.get(
        "/api/platform/execution-contract/pr-check",
        params={"pr_id": "PR 99.99"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_duplicate"] is False


def test_known_ci_findings_and_docs_and_workflows_helpers():
    b310 = check_known_ci_findings()
    assert b310["finding_id"] == "B310"
    assert b310["status"] == "remediated"
    assert b310["matching_lines"] == []

    docs = inspect_canonical_docs()
    assert docs["all_core_docs_present"] is True

    wf = inspect_ci_workflows()
    assert wf["workflow_dir_present"] is True
    assert wf["workflow_count"] >= 1
