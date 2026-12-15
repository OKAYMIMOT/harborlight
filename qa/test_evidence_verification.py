"""Unit tests for PR 1.11 — Evidence over optimism."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main as m


@pytest.fixture()
def evidence_client(tmp_path, monkeypatch):
    import evidence_verification as ev

    db_file = tmp_path / "evidence_test.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    ev.ensure_evidence_tables()
    with TestClient(m.app) as client:
        yield client


def test_evidence_rules_endpoint(evidence_client):
    resp = evidence_client.get("/api/evidence/rules")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["rules"]) == 5
    principles = {r["principle"] for r in data["rules"]}
    assert "A passing unit test does not prove an end-to-end workflow." in principles
    assert "A configured service does not prove successful delivery." in principles
    assert "A backup script does not prove recoverability." in principles
    assert "An export endpoint does not prove continuous immutable audit replication." in principles
    assert "A UI control does not prove its action works." in principles


@pytest.mark.parametrize(
    "claimed_proof,insufficient,required",
    [
        ("e2e_workflow_proven", "unit_test", "e2e_workflow"),
        ("delivery_proven", "service_config", "delivery_receipt"),
        ("recoverability_proven", "backup_script", "restore_drill"),
        ("immutable_audit_replication_proven", "export_endpoint", "audit_replication"),
        ("ui_action_proven", "ui_control", "ui_action"),
    ],
)
def test_evaluate_claim_rejects_optimistic_claims_and_accepts_real_evidence(
    evidence_client, claimed_proof, insufficient, required
):
    # Optimistic claim must be rejected
    bad = evidence_client.post(
        "/api/evidence/evaluate-claim",
        json={"claimed_proof": claimed_proof, "provided_evidence_types": [insufficient]},
    )
    assert bad.status_code == 200
    bad_data = bad.json()
    assert bad_data["allowed"] is False
    assert len(bad_data["violations"]) == 1
    assert bad_data["required_evidence"] == required

    # Claim backed by required evidence must be allowed
    good = evidence_client.post(
        "/api/evidence/evaluate-claim",
        json={"claimed_proof": claimed_proof, "provided_evidence_types": [insufficient, required]},
    )
    assert good.status_code == 200
    good_data = good.json()
    assert good_data["allowed"] is True
    assert good_data["violations"] == []


def test_record_requires_what_remains_unverified_unless_production_proven(evidence_client):
    missing = evidence_client.post(
        "/api/evidence/records",
        json={
            "capability": "intake_workflow",
            "evidence_type": "unit_test",
            "evidence_level": "unit_tested",
            "status": "passed",
            "environment": "local-pytest",
            "what_was_tested": "Unit tests for intake payload validation",
            "what_remains_unverified": "",
        },
    )
    assert missing.status_code == 400
    assert "what_remains_unverified" in missing.text

    created = evidence_client.post(
        "/api/evidence/records",
        json={
            "capability": "intake_workflow",
            "evidence_type": "e2e_workflow",
            "evidence_level": "integration_verified",
            "status": "passed",
            "environment": "staging-ci",
            "runner": "pytest-e2e",
            "what_was_tested": "Full intake -> allocation -> fulfillment flow",
            "what_remains_unverified": "Production SMTP delivery receipt not yet observed",
            "artifact_ref": "ci/run-1234",
        },
    )
    assert created.status_code == 200
    row = created.json()
    assert row["capability"] == "intake_workflow"
    assert row["environment"] == "staging-ci"
    assert row["what_remains_unverified"] == "Production SMTP delivery receipt not yet observed"

    listed = evidence_client.get("/api/evidence/records", params={"capability": "intake_workflow"})
    assert listed.status_code == 200
    assert len(listed.json()["records"]) == 1


def test_evidence_summary_tracks_verified_and_unverified_gaps(evidence_client):
    # Initially all 5 domains are unverified
    initial = evidence_client.get("/api/evidence/summary")
    assert initial.status_code == 200
    init_data = initial.json()
    assert init_data["total_records"] == 0
    assert init_data["unverified_count"] == 5
    assert init_data["verified_domains"] == []

    # Record a passing restore_drill and passing e2e_workflow
    for ev_type, cap in (("restore_drill", "backup_recovery"), ("e2e_workflow", "core_intake")):
        r = evidence_client.post(
            "/api/evidence/records",
            json={
                "capability": cap,
                "evidence_type": ev_type,
                "evidence_level": "integration_verified",
                "status": "passed",
                "environment": "staging",
                "what_was_tested": f"Verified {ev_type}",
                "what_remains_unverified": "Production run pending",
            },
        )
        assert r.status_code == 200

    after = evidence_client.get("/api/evidence/summary")
    assert after.status_code == 200
    after_data = after.json()
    assert after_data["total_records"] == 2
    assert set(after_data["verified_domains"]) == {"backup_recoverability", "e2e_workflows"}
    assert after_data["unverified_count"] == 3
