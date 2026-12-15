"""Unit and API tests for PR 1.17 — AI safety and reliability."""

from fastapi.testclient import TestClient
import pytest

import main
from ai_safety_reliability import (
    ALLOWED_AI_ACTIONS,
    RESTRICTED_SENSITIVE_DECISIONS,
    ApprovalStatus,
    SensitiveDecisionType,
    evaluate_action_boundary,
    governance,
    validate_structured_output,
)


@pytest.fixture(autouse=True)
def _reset_governance():
    governance.reset()
    yield
    governance.reset()


def test_action_boundary_allows_advisory_and_blocks_sensitive():
    for action in ALLOWED_AI_ACTIONS:
        res = evaluate_action_boundary(action)
        assert res.autonomous_allowed is True
        assert res.requires_human_approval is False
        assert res.category == "advisory_ai"

    for decision in RESTRICTED_SENSITIVE_DECISIONS:
        res = evaluate_action_boundary(decision)
        assert res.autonomous_allowed is False
        assert res.requires_human_approval is True
        assert res.category == "sensitive_decision"

    unknown = evaluate_action_boundary("auto_disburse_funds")
    assert unknown.autonomous_allowed is False
    assert unknown.requires_human_approval is True
    assert unknown.category == "unknown_blocked"


def test_structured_output_validation():
    ok = validate_structured_output(
        "classify_need",
        {"category": "food", "urgency": "high", "confidence": 0.91},
    )
    assert ok.valid is True
    assert ok.errors == []

    bad = validate_structured_output(
        "classify_need",
        {"category": "invalid_cat", "urgency": "high", "confidence": 1.5},
    )
    assert bad.valid is False
    assert len(bad.errors) == 2

    # bool must not pass as int for household_size
    bool_err = validate_structured_output(
        "extract_intake",
        {"requested_items": ["coat"], "household_size": True, "confidence": 0.8},
    )
    assert bool_err.valid is False
    assert any("household_size" in e for e in bool_err.errors)

    # recommend_match must require human approval
    bypass = validate_structured_output(
        "recommend_match",
        {
            "recommended_resource_ids": ["res-1"],
            "rationale": "Closest pantry",
            "requires_human_approval": False,
            "confidence": 0.9,
        },
    )
    assert bypass.valid is False
    assert any("requires_human_approval" in e for e in bypass.errors)


def test_execute_with_fallback_on_provider_error_invalid_and_low_confidence():
    # 1. Valid provider output -> no fallback, provenance recorded
    res_ok = governance.execute_with_fallback(
        org_id="org-alpha",
        task_type="classify_need",
        payload={"text": "Need groceries for family"},
        provider="gemini",
        model="gemini-2.5-flash",
        provider_fn=lambda _p: {"category": "food", "urgency": "medium", "confidence": 0.88},
    )
    assert res_ok.provenance.used_fallback is False
    assert res_ok.provenance.provider == "gemini"
    assert res_ok.provenance.model == "gemini-2.5-flash"
    assert res_ok.output["category"] == "food"

    # 2. Provider exception -> deterministic fallback
    def _boom(_p):
        raise TimeoutError("upstream timeout")

    res_err = governance.execute_with_fallback(
        org_id="org-alpha",
        task_type="classify_need",
        payload={"text": "Urgent eviction notice tonight"},
        provider_fn=_boom,
    )
    assert res_err.provenance.used_fallback is True
    assert res_err.provenance.provider == "deterministic_fallback"
    assert res_err.provenance.fallback_reason == "provider_error:TimeoutError"
    assert res_err.output["category"] == "housing"
    assert res_err.output["urgency"] == "high"

    # 3. Invalid structured output -> deterministic fallback
    res_inv = governance.execute_with_fallback(
        org_id="org-alpha",
        task_type="classify_need",
        payload={"text": "Need winter coat"},
        provider_fn=lambda _p: {"category": "not_a_real_cat", "urgency": "low", "confidence": 0.9},
    )
    assert res_inv.provenance.used_fallback is True
    assert res_inv.provenance.fallback_reason == "invalid_structured_output"
    assert len(res_inv.provenance.validation_errors) >= 1
    assert res_inv.output["category"] == "clothing"

    # 4. Low confidence -> deterministic fallback
    res_low = governance.execute_with_fallback(
        org_id="org-alpha",
        task_type="classify_need",
        payload={"text": "Need bus pass"},
        provider_fn=lambda _p: {"category": "other", "urgency": "low", "confidence": 0.2},
    )
    assert res_low.provenance.used_fallback is True
    assert res_low.provenance.fallback_reason.startswith("low_confidence:")
    assert res_low.output["category"] == "transportation"


def test_human_approval_gate_enforces_roles_and_tenant_isolation():
    exec_res = governance.execute_with_fallback(
        org_id="org-alpha",
        task_type="recommend_match",
        payload={"candidate_resource_ids": ["res-10", "res-20"]},
    )
    req = governance.request_human_approval(
        org_id="org-alpha",
        decision_type=SensitiveDecisionType.ALLOCATION,
        subject_id="case-101",
        recommendation_summary="Allocate res-10 to case-101",
        ai_provenance_id=exec_res.provenance.record_id,
    )
    assert req.status == ApprovalStatus.PENDING
    assert governance.verify_decision_authorized(req.approval_id, "org-alpha") is False

    # AI agent cannot approve its own recommendation
    with pytest.raises(PermissionError):
        governance.decide_human_approval(
            approval_id=req.approval_id,
            org_id="org-alpha",
            reviewer_id="bot-1",
            reviewer_role="ai_agent",
            approve=True,
            rationale="auto-approve",
        )

    # Cross-tenant staff cannot approve
    with pytest.raises(PermissionError):
        governance.decide_human_approval(
            approval_id=req.approval_id,
            org_id="org-beta",
            reviewer_id="staff-9",
            reviewer_role="case_manager",
            approve=True,
            rationale="looks good",
        )

    # Authorized human in same org approves
    decided = governance.decide_human_approval(
        approval_id=req.approval_id,
        org_id="org-alpha",
        reviewer_id="staff-1",
        reviewer_role="case_manager",
        approve=True,
        rationale="Verified household eligibility and stock availability.",
    )
    assert decided.status == ApprovalStatus.APPROVED
    assert governance.verify_decision_authorized(req.approval_id, "org-alpha") is True
    assert governance.verify_decision_authorized(req.approval_id, "org-beta") is False


def test_api_endpoints_require_auth_when_enabled(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", False)
    client = TestClient(main.app)
    assert client.get("/api/v1/ai-safety/policy").status_code == 401
    assert client.get("/api/v1/ai-safety/provenance").status_code == 401
    assert client.get("/api/v1/ai-safety/approvals").status_code == 401


def test_api_endpoints_mounted_on_main_app(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    client = TestClient(main.app)

    policy = client.get("/api/v1/ai-safety/policy")
    assert policy.status_code == 200
    body = policy.json()
    assert "classify" in body["allowed_autonomous_actions"]
    assert "eligibility" in body["restricted_sensitive_decisions"]

    b = client.post("/api/v1/ai-safety/evaluate-boundary", json={"action": "distribution"})
    assert b.status_code == 200
    assert b.json()["autonomous_allowed"] is False
    assert b.json()["requires_human_approval"] is True

    ex = client.post(
        "/api/v1/ai-safety/execute",
        json={
            "org_id": "org-api",
            "task_type": "classify_need",
            "payload": {"text": "Need baby formula and groceries"},
        },
    )
    assert ex.status_code == 200
    prov_id = ex.json()["provenance"]["record_id"]
    assert ex.json()["output"]["category"] == "food"

    prov = client.get("/api/v1/ai-safety/provenance", params={"org_id": "org-api"})
    assert prov.status_code == 200
    assert prov.json()["metrics"]["total_executions"] == 1

    appr = client.post(
        "/api/v1/ai-safety/approvals",
        json={
            "org_id": "org-api",
            "decision_type": "eligibility",
            "subject_id": "client-77",
            "recommendation_summary": "Eligible for food pantry",
            "ai_provenance_id": prov_id,
        },
    )
    assert appr.status_code == 200
    appr_id = appr.json()["approval_id"]

    # Unauthorized role blocked with 403
    bad_dec = client.post(
        f"/api/v1/ai-safety/approvals/{appr_id}/decide",
        json={
            "org_id": "org-api",
            "reviewer_id": "ai-1",
            "reviewer_role": "ai_agent",
            "approve": True,
            "rationale": "auto",
        },
    )
    assert bad_dec.status_code == 403

    # Authorized human succeeds
    ok_dec = client.post(
        f"/api/v1/ai-safety/approvals/{appr_id}/decide",
        json={
            "org_id": "org-api",
            "reviewer_id": "director-1",
            "reviewer_role": "program_director",
            "approve": True,
            "rationale": "Confirmed intake documentation.",
        },
    )
    assert ok_dec.status_code == 200
    assert ok_dec.json()["status"] == "approved"
