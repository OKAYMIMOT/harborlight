"""PR 1.31 (PR D4): Backup, restore, and disaster recovery validation tests."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backup_recovery import (
    audit_backup_configuration,
    collect_object_metadata,
    get_recovery_objectives,
    run_isolated_restore_drill,
    validate_demo_isolation,
)
import main
from main import app
from scripts.backup_db import REQUIRED_TABLES


def _create_sample_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        for table in sorted(REQUIRED_TABLES):
            conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO organizations (id, name) VALUES (1, 'Big Bear Pantry')")
        conn.execute("INSERT INTO inventory (id, name) VALUES (1, 'Canned Beans'), (2, 'Rice')")
        conn.execute("INSERT INTO users (id, name) VALUES (1, 'admin')")
        conn.commit()
    finally:
        conn.close()


def test_audit_backup_configuration_passes_on_repo_policies():
    result = audit_backup_configuration()
    assert result["all_scripts_present"] is True
    assert result["iam_policy"]["least_privilege_verified"] is True
    assert result["iam_policy"]["findings"] == []
    assert result["bucket_policy"]["tls_enforced"] is True
    assert result["bucket_policy"]["kms_enforced"] is True
    assert result["retention"]["lifecycle_configured"] is True
    assert result["retention"]["expiration_days"] == 365
    assert result["retention"]["noncurrent_version_expiration_days"] == 90
    assert result["overall_policy_compliant"] is True


def test_audit_detects_overly_permissive_iam_policy(tmp_path: Path):
    bad_iam = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "TooBroad",
                "Effect": "Allow",
                "Action": ["s3:DeleteObject", "s3:*"],
                "Resource": "*",
            }
        ],
    }
    (tmp_path / "harborlight-backup-iam-policy.json").write_text(json.dumps(bad_iam), encoding="utf-8")
    result = audit_backup_configuration(infra_dir=tmp_path)
    assert result["iam_policy"]["least_privilege_verified"] is False
    assert any("Overly permissive" in f for f in result["iam_policy"]["findings"])
    assert any("Wildcard" in f for f in result["iam_policy"]["findings"])
    assert result["overall_policy_compliant"] is False


def test_recovery_objectives_and_runbook_documented():
    obj = get_recovery_objectives()
    assert obj["rpo"]["target_hours"] == 24
    assert obj["rto"]["target_minutes"] == 60
    assert len(obj["rollback_procedure"]) >= 3
    assert len(obj["restore_procedure"]) >= 4


def test_demo_isolation_guard_blocks_production_and_real_data():
    blocked_prod = validate_demo_isolation("production", "demo", contains_real_beneficiary_data=False)
    assert blocked_prod["allowed"] is False
    assert len(blocked_prod["blocked_reasons"]) == 1

    blocked_real = validate_demo_isolation("staging", "sandbox", contains_real_beneficiary_data=True)
    assert blocked_real["allowed"] is False
    assert len(blocked_real["blocked_reasons"]) == 1

    allowed_fictional = validate_demo_isolation("demo", "demo", contains_real_beneficiary_data=False)
    assert allowed_fictional["allowed"] is True
    assert allowed_fictional["blocked_reasons"] == []


def test_isolated_restore_drill_verifies_db_and_object_metadata(tmp_path: Path):
    db_path = tmp_path / "source.db"
    _create_sample_db(db_path)

    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "receipt-001.txt").write_text("Fictional donation receipt", encoding="utf-8")
    (uploads / "nested").mkdir()
    (uploads / "nested" / "intake-doc.txt").write_text("Fictional intake note", encoding="utf-8")

    key = Fernet.generate_key().decode()
    report = run_isolated_restore_drill(
        source_db_path=db_path,
        uploads_dir=uploads,
        encryption_key_str=key,
    )
    assert report["status"] == "passed"
    assert report["integrity_check"] == "ok"
    assert report["missing_tables"] == []
    assert report["records_match"] is True
    assert report["restored_record_counts"]["inventory"] == 2
    assert report["restored_record_counts"]["organizations"] == 1
    assert report["object_manifest_count"] == 2
    assert report["objects_verified"] is True
    assert len(collect_object_metadata(uploads)) == 2


def test_api_endpoints_and_ui_route(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    db_path = tmp_path / "api-drill.db"
    _create_sample_db(db_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setattr(main, "AUTH_DISABLED", True)

    client = TestClient(app)

    r_audit = client.get("/api/admin/backup-recovery/audit")
    assert r_audit.status_code == 200
    assert r_audit.json()["overall_policy_compliant"] is True

    r_obj = client.get("/api/admin/backup-recovery/objectives")
    assert r_obj.status_code == 200
    assert r_obj.json()["rpo"]["target_hours"] == 24

    r_drill = client.post("/api/admin/backup-recovery/drill")
    assert r_drill.status_code == 200
    assert r_drill.json()["status"] == "passed"
    assert r_drill.json()["records_match"] is True

    r_iso_bad = client.post(
        "/api/admin/backup-recovery/demo-isolation-check",
        json={
            "source_environment": "production",
            "target_environment": "demo",
            "contains_real_beneficiary_data": True,
        },
    )
    assert r_iso_bad.status_code == 400

    r_iso_ok = client.post(
        "/api/admin/backup-recovery/demo-isolation-check",
        json={
            "source_environment": "demo",
            "target_environment": "demo",
            "contains_real_beneficiary_data": False,
        },
    )
    assert r_iso_ok.status_code == 200
    assert r_iso_ok.json()["allowed"] is True

    r_ui = client.get("/backup-recovery")
    assert r_ui.status_code == 200
    assert "Backup, Restore &amp; Disaster Recovery Validation" in r_ui.text


def test_api_endpoints_require_admin_when_auth_enabled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setattr(main, "AUTH_DISABLED", False)
    client = TestClient(app)
    r = client.get("/api/admin/backup-recovery/audit")
    assert r.status_code in (401, 403)
