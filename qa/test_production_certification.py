"""PR 1.7 — Phase 7: Production Certification tests.

Covers:
- PR 35: Full-System Integration Testing (end-to-end lifecycle + failure/rollback)
- PR 36: Performance & Scale Validation (SLO benchmarks + concurrent reservation safety)
- PR 37: Independent Security & Privacy Remediation Gate
- PR 38: Production Deployment, Backup/Restore & Rollback Drill Validation
- PR 39: Final Operational Acceptance & Multi-Party Sign-Off
"""
from __future__ import annotations

import concurrent.futures
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def cert_client(monkeypatch, tmp_path):
    db_file = tmp_path / "harborlight_phase7_cert.db"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("AUTH_DISABLED", "true")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")

    saved_modules = {}
    for mod in list(sys.modules):
        if mod in {"main", "production_certification", "resource_network"}:
            saved_modules[mod] = sys.modules.pop(mod)

    import main as hl

    hl.init()
    client = TestClient(hl.app)
    try:
        yield client
    finally:
        client.close()
        for mod in ("main", "production_certification", "resource_network"):
            sys.modules.pop(mod, None)
        sys.modules.update(saved_modules)


def test_pr35_full_system_integration_and_rollback(cert_client):
    """PR 35: End-to-end resource intake, reservation, failure/rollback, transfer, delivery & impact report."""
    # 1. Create resource lot
    lot = cert_client.post(
        "/api/network/resources",
        json={
            "name": "Emergency Family Hygiene Kits",
            "category": "hygiene supplies",
            "tracking_mode": "lot",
            "unit": "kits",
            "storage_location": "Bay 3",
            "condition": "New",
            "quantity_available": 25,
            "estimated_market_value": 500.0,
            "contribution_value": 450.0,
        },
    )
    assert lot.status_code == 200, lot.text
    asset_id = lot.json()["id"]

    # 2. Failure/rollback check: attempting to reserve more than available must fail cleanly without mutating stock
    over_reserve = cert_client.post(
        f"/api/network/resources/{asset_id}/reserve",
        json={"quantity": 999},
    )
    assert over_reserve.status_code == 409

    # 3. Valid reservation succeeds
    reserve = cert_client.post(
        f"/api/network/resources/{asset_id}/reserve",
        json={"quantity": 10},
    )
    assert reserve.status_code == 200
    assert reserve.json()["quantity_available"] == 15
    assert reserve.json()["quantity_reserved"] == 10

    # 4. Partner transfer & logistics delivery with POD gate
    partner = cert_client.post(
        "/api/network/partners",
        json={
            "name": "Harbor Community Pantry",
            "partner_org_slug": "harbor-pantry",
            "relationship_status": "Active",
            "share_inventory_offers": True,
            "share_requests": True,
        },
    ).json()
    transfer = cert_client.post(
        "/api/network/transfers",
        json={"partner_id": partner["id"], "asset_id": asset_id, "direction": "Offer", "quantity": 5},
    ).json()
    assert cert_client.post(f"/api/network/transfers/{transfer['id']}/approve").status_code == 200
    assert (
        cert_client.post(
            f"/api/network/transfers/{transfer['id']}/receive",
            json={"receipt_note": "Verified on dock"},
        ).status_code
        == 200
    )

    delivery = cert_client.post(
        "/api/network/logistics",
        json={
            "transfer_id": transfer["id"],
            "operation_type": "Delivery",
            "assigned_to": "Driver Cert-1",
            "scheduled_date": "2026-12-22",
            "time_window": "10:00-12:00",
            "address": "200 Dockside Ave",
            "manifest": [{"item": "Emergency Family Hygiene Kits", "qty": 5}],
        },
    ).json()
    # Missing POD must fail
    assert cert_client.post(f"/api/network/logistics/{delivery['id']}/status", json={"status": "Delivered"}).status_code == 400
    # With POD succeeds
    assert (
        cert_client.post(
            f"/api/network/logistics/{delivery['id']}/status",
            json={"status": "Delivered", "proof_of_delivery": "Signed manifest #CERT-01"},
        ).status_code
        == 200
    )

    # 5. Reconciled impact report
    report = cert_client.get("/api/network/impact-report")
    assert report.status_code == 200
    assert report.json()["valuation_distinction"]["estimated_market_value"] == 500.0


def test_pr36_performance_slo_and_concurrent_reservations(cert_client):
    """PR 36: Measure API latency against SLO and verify concurrent reservation safety."""
    # Measure latency over 20 health/status calls
    latencies_ms = []
    for _ in range(20):
        t0 = time.perf_counter()
        r = cert_client.get("/api/certification/status")
        assert r.status_code == 200
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
    latencies_ms.sort()
    p95_ms = latencies_ms[int(len(latencies_ms) * 0.95) - 1]

    bench = cert_client.post(
        "/api/certification/benchmarks",
        json={
            "metric_name": "api_p95_latency_ms",
            "target_value": 250.0,
            "measured_value": round(p95_ms, 2),
            "unit": "ms",
            "comparator": "lte",
            "notes": "Phase 7 automated p95 latency check",
        },
    )
    assert bench.status_code == 200
    assert bench.json()["passed"] is True

    # Concurrent reservation stress test: 10 units available, 15 concurrent requests for 1 unit each
    lot = cert_client.post(
        "/api/network/resources",
        json={
            "name": "Winter Blankets",
            "category": "household goods",
            "tracking_mode": "lot",
            "unit": "blankets",
            "quantity_available": 10,
        },
    ).json()
    asset_id = lot["id"]

    def _try_reserve(_i: int) -> int:
        res = cert_client.post(f"/api/network/resources/{asset_id}/reserve", json={"quantity": 1})
        return res.status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(_try_reserve, range(15)))

    assert results.count(200) == 10
    assert results.count(409) == 5


def test_pr37_pr38_pr39_full_certification_gate_lifecycle(cert_client):
    """PR 37, 38, 39: Security findings gate, deployment drills, and 5-party operational sign-off."""
    # Initially uncertified with blockers
    initial = cert_client.get("/api/certification/status").json()
    assert initial["certified"] is False
    assert len(initial["blockers"]) >= 3

    # PR 36: Record passing benchmark
    assert (
        cert_client.post(
            "/api/certification/benchmarks",
            json={"metric_name": "api_p95_latency_ms", "target_value": 250.0, "measured_value": 42.5},
        ).status_code
        == 200
    )

    # PR 37: Open High finding blocks certification
    finding = cert_client.post(
        "/api/certification/findings",
        json={
            "assessment_type": "security",
            "title": "Verify strict CSP header on static intake",
            "severity": "High",
            "category": "headers",
        },
    ).json()
    status_blocked = cert_client.get("/api/certification/status").json()
    assert status_blocked["gates"]["security_privacy"]["passed"] is False
    assert status_blocked["gates"]["security_privacy"]["open_critical_high"] == 1

    # Remediate and retest finding
    updated = cert_client.patch(
        f"/api/certification/findings/{finding['id']}",
        json={"status": "Retested", "remediation_notes": "CSP verified by independent retest"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "Retested"

    # PR 38: Check deployment posture endpoint & record backup_restore + rollback drills
    dep_check = cert_client.get("/api/certification/deployment-check")
    assert dep_check.status_code == 200
    assert "checks" in dep_check.json()

    for drill_type in ("backup_restore", "rollback"):
        d = cert_client.post(
            "/api/certification/drills",
            json={
                "drill_type": drill_type,
                "environment": "staging-disposable",
                "rpo_seconds": 300,
                "rto_seconds": 600,
                "passed": True,
                "evidence_ref": f"drill-{drill_type}-2026-12-15",
            },
        )
        assert d.status_code == 200
        assert d.json()["passed"] is True

    # PR 39: Submit all 5 required operational acceptance sign-offs
    signoff_roles = [
        ("pilot_organization", "Pilot Director", "director@pilot.org"),
        ("security_privacy", "Security Lead", "sec@harborlight.org"),
        ("backup_recovery", "Ops Lead", "ops@harborlight.org"),
        ("support_ownership", "Support Manager", "support@harborlight.org"),
        ("incident_escalation", "On-Call Lead", "oncall@harborlight.org"),
    ]
    for role, name, email in signoff_roles:
        s = cert_client.post(
            "/api/certification/signoffs",
            json={
                "signoff_role": role,
                "signer_name": name,
                "signer_email": email,
                "status": "Approved",
                "authorized_data_classes": ["donor_contact", "inventory_records", "nonprofit_partner_transfers"],
                "authorized_workflows": ["donation_intake", "resource_matching", "partner_transfers"],
                "notes": "Verified against Phase 7 evidence register",
            },
        )
        assert s.status_code == 200, s.text

    # Final certification gate must now pass!
    final_status = cert_client.get("/api/certification/status").json()
    assert final_status["certified"] is True
    assert final_status["blockers"] == []
    assert final_status["gates"]["performance_slo"]["passed"] is True
    assert final_status["gates"]["security_privacy"]["passed"] is True
    assert final_status["gates"]["deployment_recovery"]["passed"] is True
    assert final_status["gates"]["operational_acceptance"]["passed"] is True
    assert "donation_intake" in final_status["authorized_workflows"]
    assert "inventory_records" in final_status["authorized_data_classes"]
