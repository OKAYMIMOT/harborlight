"""
PR 1.17 — AI Safety and Reliability

Enforces Harborlight's AI safety and reliability standards:
1. Action boundary enforcement: AI may classify, extract, summarize, forecast,
   and recommend. It MUST NOT independently make sensitive eligibility,
   acceptance, allocation, or distribution decisions.
2. Structured output validation: validates AI outputs against registered schemas
   (required fields, types, enums, confidence bounds).
3. Model/provider provenance recording: immutable audit trail of provider,
   model, prompt hash, validation outcome, fallback usage, and approval links.
4. Deterministic fallback behavior: automatic rule-based fallback when an AI
   provider fails, times out, returns invalid structured output, or falls below
   confidence thresholds.
5. Authorized human approval gate: sensitive decisions require explicit approval
   from an authorized human role (never an AI or system actor) scoped to the
   same tenant organization.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Constants & Enums
# ---------------------------------------------------------------------------

class AIActionType(str, Enum):
    """Autonomous advisory/assistive actions AI is permitted to perform."""
    CLASSIFY = "classify"
    EXTRACT = "extract"
    SUMMARIZE = "summarize"
    FORECAST = "forecast"
    RECOMMEND = "recommend"


class SensitiveDecisionType(str, Enum):
    """Sensitive decisions that AI MUST NOT make independently."""
    ELIGIBILITY = "eligibility"
    ACCEPTANCE = "acceptance"
    ALLOCATION = "allocation"
    DISTRIBUTION = "distribution"


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


ALLOWED_AI_ACTIONS = frozenset(a.value for a in AIActionType)
RESTRICTED_SENSITIVE_DECISIONS = frozenset(d.value for d in SensitiveDecisionType)
AUTHORIZED_HUMAN_ROLES = frozenset({"admin", "program_director", "case_manager", "staff"})
FORBIDDEN_APPROVER_ROLES = frozenset({"ai", "ai_agent", "system", "bot", "viewer", "anonymous"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _prompt_hash(payload: Any) -> str:
    raw = repr(payload).encode("utf-8", errors="replace")
    return hashlib.sha256(raw).hexdigest()[:16]


# ---------------------------------------------------------------------------
# 1. Action Boundary Enforcement
# ---------------------------------------------------------------------------

class BoundaryEvaluation(BaseModel):
    action: str
    autonomous_allowed: bool
    requires_human_approval: bool
    category: str  # "advisory_ai" | "sensitive_decision" | "unknown_blocked"
    reason: str


def evaluate_action_boundary(action: str) -> BoundaryEvaluation:
    """Determine whether an action may be performed autonomously by AI."""
    normalized = (action or "").strip().lower()
    if normalized in ALLOWED_AI_ACTIONS:
        return BoundaryEvaluation(
            action=normalized,
            autonomous_allowed=True,
            requires_human_approval=False,
            category="advisory_ai",
            reason=f"Action '{normalized}' is a permitted advisory AI capability.",
        )
    if normalized in RESTRICTED_SENSITIVE_DECISIONS:
        return BoundaryEvaluation(
            action=normalized,
            autonomous_allowed=False,
            requires_human_approval=True,
            category="sensitive_decision",
            reason=(
                f"Action '{normalized}' is a sensitive decision. AI may recommend, "
                "but an authorized human must approve before execution."
            ),
        )
    return BoundaryEvaluation(
        action=normalized,
        autonomous_allowed=False,
        requires_human_approval=True,
        category="unknown_blocked",
        reason=f"Action '{normalized}' is not in the permitted autonomous AI allowlist.",
    )


# ---------------------------------------------------------------------------
# 2. Structured Output Validation
# ---------------------------------------------------------------------------

class FieldSpec(BaseModel):
    field_type: str  # "str", "int", "float", "bool", "list", "dict"
    required: bool = True
    allowed_values: Optional[List[Any]] = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    non_empty: bool = False


class OutputSchema(BaseModel):
    task_type: str
    action_type: AIActionType
    fields: Dict[str, FieldSpec]
    min_confidence: float = 0.5


class ValidationResult(BaseModel):
    valid: bool
    task_type: str
    errors: List[str] = Field(default_factory=list)


_TYPE_MAP: Dict[str, Tuple[type, ...]] = {
    "str": (str,),
    "int": (int,),
    "float": (int, float),
    "bool": (bool,),
    "list": (list,),
    "dict": (dict,),
}


DEFAULT_OUTPUT_SCHEMAS: Dict[str, OutputSchema] = {
    "classify_need": OutputSchema(
        task_type="classify_need",
        action_type=AIActionType.CLASSIFY,
        fields={
            "category": FieldSpec(
                field_type="str",
                required=True,
                allowed_values=[
                    "food", "housing", "clothing", "furniture",
                    "hygiene", "medical", "transportation", "other",
                ],
            ),
            "urgency": FieldSpec(
                field_type="str",
                required=True,
                allowed_values=["low", "medium", "high", "critical"],
            ),
            "confidence": FieldSpec(
                field_type="float",
                required=True,
                min_value=0.0,
                max_value=1.0,
            ),
        },
        min_confidence=0.55,
    ),
    "extract_intake": OutputSchema(
        task_type="extract_intake",
        action_type=AIActionType.EXTRACT,
        fields={
            "requested_items": FieldSpec(field_type="list", required=True),
            "household_size": FieldSpec(field_type="int", required=True, min_value=1, max_value=30),
            "confidence": FieldSpec(field_type="float", required=True, min_value=0.0, max_value=1.0),
        },
        min_confidence=0.5,
    ),
    "summarize_case": OutputSchema(
        task_type="summarize_case",
        action_type=AIActionType.SUMMARIZE,
        fields={
            "summary": FieldSpec(field_type="str", required=True, non_empty=True),
            "key_points": FieldSpec(field_type="list", required=True),
            "confidence": FieldSpec(field_type="float", required=True, min_value=0.0, max_value=1.0),
        },
        min_confidence=0.5,
    ),
    "forecast_demand": OutputSchema(
        task_type="forecast_demand",
        action_type=AIActionType.FORECAST,
        fields={
            "category": FieldSpec(field_type="str", required=True, non_empty=True),
            "projected_units": FieldSpec(field_type="int", required=True, min_value=0),
            "horizon_days": FieldSpec(field_type="int", required=True, min_value=1, max_value=365),
            "confidence": FieldSpec(field_type="float", required=True, min_value=0.0, max_value=1.0),
        },
        min_confidence=0.5,
    ),
    "recommend_match": OutputSchema(
        task_type="recommend_match",
        action_type=AIActionType.RECOMMEND,
        fields={
            "recommended_resource_ids": FieldSpec(field_type="list", required=True),
            "rationale": FieldSpec(field_type="str", required=True, non_empty=True),
            "requires_human_approval": FieldSpec(field_type="bool", required=True),
            "confidence": FieldSpec(field_type="float", required=True, min_value=0.0, max_value=1.0),
        },
        min_confidence=0.55,
    ),
}


def validate_structured_output(
    task_type: str,
    output: Any,
    schemas: Optional[Dict[str, OutputSchema]] = None,
) -> ValidationResult:
    """Validate structured AI output against the registered task schema."""
    registry = schemas or DEFAULT_OUTPUT_SCHEMAS
    if task_type not in registry:
        return ValidationResult(
            valid=False,
            task_type=task_type,
            errors=[f"Unknown task_type '{task_type}'."],
        )
    if not isinstance(output, dict):
        return ValidationResult(
            valid=False,
            task_type=task_type,
            errors=["Structured output must be a JSON object (dict)."],
        )

    schema = registry[task_type]
    errors: List[str] = []

    for field_name, spec in schema.fields.items():
        if field_name not in output or output[field_name] is None:
            if spec.required:
                errors.append(f"Missing required field '{field_name}'.")
            continue

        val = output[field_name]
        expected_types = _TYPE_MAP.get(spec.field_type, (object,))
        # In Python, bool is a subclass of int; reject bool for int/float fields.
        if spec.field_type in ("int", "float") and isinstance(val, bool):
            errors.append(f"Field '{field_name}' must be {spec.field_type}, got bool.")
            continue
        if not isinstance(val, expected_types):
            errors.append(
                f"Field '{field_name}' must be {spec.field_type}, got {type(val).__name__}."
            )
            continue

        if spec.non_empty and isinstance(val, str) and not val.strip():
            errors.append(f"Field '{field_name}' must not be empty.")
        if spec.allowed_values is not None and val not in spec.allowed_values:
            errors.append(
                f"Field '{field_name}' value '{val}' not in allowed values {spec.allowed_values}."
            )
        if spec.min_value is not None and isinstance(val, (int, float)) and val < spec.min_value:
            errors.append(f"Field '{field_name}' ({val}) is below minimum {spec.min_value}.")
        if spec.max_value is not None and isinstance(val, (int, float)) and val > spec.max_value:
            errors.append(f"Field '{field_name}' ({val}) exceeds maximum {spec.max_value}.")

    # Guardrail: recommend_match must never claim human approval is unnecessary.
    if task_type == "recommend_match" and output.get("requires_human_approval") is False:
        errors.append("Field 'requires_human_approval' must be true for resource match recommendations.")

    return ValidationResult(valid=len(errors) == 0, task_type=task_type, errors=errors)


# ---------------------------------------------------------------------------
# 3. Deterministic Fallback Engine
# ---------------------------------------------------------------------------

_KEYWORD_CATEGORIES: List[Tuple[str, Tuple[str, ...]]] = [
    ("food", ("food", "meal", "pantry", "groceries", "formula", "diaper")),
    ("housing", ("rent", "eviction", "shelter", "housing", "utility", "utilities")),
    ("clothing", ("coat", "shirt", "shoes", "clothing", "jacket", "clothes")),
    ("furniture", ("bed", "mattress", "sofa", "table", "chair", "furniture")),
    ("hygiene", ("soap", "shampoo", "hygiene", "toothbrush", "sanitary")),
    ("medical", ("medicine", "clinic", "medical", "prescription", "doctor")),
    ("transportation", ("bus", "transit", "ride", "gas", "transportation")),
]


def deterministic_fallback(task_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic, zero-LLM rule-based fallback for every registered AI task."""
    text = str(payload.get("text", "") or payload.get("description", "")).lower()

    if task_type == "classify_need":
        category = "other"
        for cat, keywords in _KEYWORD_CATEGORIES:
            if any(k in text for k in keywords):
                category = cat
                break
        urgency = "high" if any(w in text for w in ("urgent", "emergency", "eviction", "tonight", "critical")) else "medium"
        return {"category": category, "urgency": urgency, "confidence": 0.75}

    if task_type == "extract_intake":
        items = payload.get("items") or ([text.strip()] if text.strip() else ["general_assistance"])
        household = int(payload.get("household_size", 1) or 1)
        household = max(1, min(household, 30))
        return {"requested_items": list(items), "household_size": household, "confidence": 0.7}

    if task_type == "summarize_case":
        snippet = (text.strip()[:160] + "...") if len(text.strip()) > 160 else (text.strip() or "No case notes provided.")
        return {"summary": snippet, "key_points": [snippet], "confidence": 0.7}

    if task_type == "forecast_demand":
        category = str(payload.get("category", "food") or "food")
        baseline = max(0, int(payload.get("recent_units", 10) or 10))
        horizon = max(1, min(int(payload.get("horizon_days", 14) or 14), 365))
        return {
            "category": category,
            "projected_units": baseline,
            "horizon_days": horizon,
            "confidence": 0.7,
        }

    if task_type == "recommend_match":
        candidates = payload.get("candidate_resource_ids") or []
        return {
            "recommended_resource_ids": list(candidates[:3]),
            "rationale": "Deterministic rule-based match ordering; requires authorized staff review.",
            "requires_human_approval": True,
            "confidence": 0.7,
        }

    raise ValueError(f"No deterministic fallback registered for task_type '{task_type}'.")


# ---------------------------------------------------------------------------
# 4. Model/Provider Provenance Ledger & Approval Gate
# ---------------------------------------------------------------------------

class ProvenanceRecord(BaseModel):
    record_id: str
    org_id: str
    task_type: str
    action_type: str
    provider: str
    model: str
    model_version: str
    prompt_hash: str
    used_fallback: bool
    fallback_reason: Optional[str] = None
    validation_passed: bool
    validation_errors: List[str] = Field(default_factory=list)
    confidence: Optional[float] = None
    requires_human_approval: bool = False
    created_at: str


class ApprovalRequest(BaseModel):
    approval_id: str
    org_id: str
    decision_type: SensitiveDecisionType
    subject_id: str
    ai_provenance_id: Optional[str] = None
    recommendation_summary: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_by: str
    requested_at: str
    reviewer_id: Optional[str] = None
    reviewer_role: Optional[str] = None
    rationale: Optional[str] = None
    reviewed_at: Optional[str] = None


class ExecutionResult(BaseModel):
    output: Dict[str, Any]
    provenance: ProvenanceRecord


class AISafetyGovernance:
    """In-memory governance engine for AI safety, provenance, fallback, and human approvals."""

    def __init__(self) -> None:
        self._provenance: Dict[str, ProvenanceRecord] = {}
        self._approvals: Dict[str, ApprovalRequest] = {}

    def reset(self) -> None:
        self._provenance.clear()
        self._approvals.clear()

    def execute_with_fallback(
        self,
        *,
        org_id: str,
        task_type: str,
        payload: Dict[str, Any],
        provider: str = "gemini",
        model: str = "gemini-2.5-flash",
        model_version: str = "2026-01",
        provider_fn: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    ) -> ExecutionResult:
        """
        Execute an advisory AI task with structured output validation,
        deterministic fallback on error/invalid/low-confidence output,
        and full provenance recording.
        """
        if task_type not in DEFAULT_OUTPUT_SCHEMAS:
            raise ValueError(f"Unknown AI task_type '{task_type}'.")

        schema = DEFAULT_OUTPUT_SCHEMAS[task_type]
        boundary = evaluate_action_boundary(schema.action_type.value)
        if not boundary.autonomous_allowed:
            raise PermissionError(boundary.reason)

        used_fallback = False
        fallback_reason: Optional[str] = None
        validation_errors: List[str] = []
        raw_output: Any = None
        effective_provider = provider
        effective_model = model
        effective_version = model_version

        if provider_fn is None:
            used_fallback = True
            fallback_reason = "no_provider_configured"
        else:
            try:
                raw_output = provider_fn(payload)
            except Exception as exc:
                used_fallback = True
                fallback_reason = f"provider_error:{type(exc).__name__}"

        if not used_fallback:
            v_res = validate_structured_output(task_type, raw_output)
            if not v_res.valid:
                used_fallback = True
                fallback_reason = "invalid_structured_output"
                validation_errors = v_res.errors
            else:
                conf = float(raw_output.get("confidence", 0.0))
                if conf < schema.min_confidence:
                    used_fallback = True
                    fallback_reason = f"low_confidence:{conf:.2f}<{schema.min_confidence:.2f}"

        if used_fallback:
            final_output = deterministic_fallback(task_type, payload)
            effective_provider = "deterministic_fallback"
            effective_model = "rule_based_v1"
            effective_version = "1.0.0"
            v_final = validate_structured_output(task_type, final_output)
            validation_passed = v_final.valid
        else:
            final_output = raw_output
            validation_passed = True

        record = ProvenanceRecord(
            record_id=f"prov-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            task_type=task_type,
            action_type=schema.action_type.value,
            provider=effective_provider,
            model=effective_model,
            model_version=effective_version,
            prompt_hash=_prompt_hash(payload),
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            validation_passed=validation_passed,
            validation_errors=validation_errors,
            confidence=final_output.get("confidence"),
            requires_human_approval=bool(final_output.get("requires_human_approval", False)),
            created_at=_utc_now(),
        )
        self._provenance[record.record_id] = record
        return ExecutionResult(output=final_output, provenance=record)

    def list_provenance(
        self,
        org_id: Optional[str] = None,
        task_type: Optional[str] = None,
    ) -> List[ProvenanceRecord]:
        items = list(self._provenance.values())
        if org_id:
            items = [r for r in items if r.org_id == org_id]
        if task_type:
            items = [r for r in items if r.task_type == task_type]
        return items

    def reliability_metrics(self, org_id: Optional[str] = None) -> Dict[str, Any]:
        records = self.list_provenance(org_id=org_id)
        total = len(records)
        fallbacks = sum(1 for r in records if r.used_fallback)
        approvals = [a for a in self._approvals.values() if not org_id or a.org_id == org_id]
        pending = sum(1 for a in approvals if a.status == ApprovalStatus.PENDING)
        return {
            "total_executions": total,
            "fallback_count": fallbacks,
            "fallback_rate": round(fallbacks / total, 4) if total else 0.0,
            "pending_human_approvals": pending,
            "total_approvals": len(approvals),
        }

    def request_human_approval(
        self,
        *,
        org_id: str,
        decision_type: SensitiveDecisionType,
        subject_id: str,
        recommendation_summary: str,
        requested_by: str = "ai_assistant",
        ai_provenance_id: Optional[str] = None,
    ) -> ApprovalRequest:
        if ai_provenance_id and ai_provenance_id not in self._provenance:
            raise ValueError(f"Unknown ai_provenance_id '{ai_provenance_id}'.")
        req = ApprovalRequest(
            approval_id=f"appr-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            decision_type=decision_type,
            subject_id=subject_id,
            ai_provenance_id=ai_provenance_id,
            recommendation_summary=recommendation_summary,
            status=ApprovalStatus.PENDING,
            requested_by=requested_by,
            requested_at=_utc_now(),
        )
        self._approvals[req.approval_id] = req
        return req

    def decide_human_approval(
        self,
        *,
        approval_id: str,
        org_id: str,
        reviewer_id: str,
        reviewer_role: str,
        approve: bool,
        rationale: str,
    ) -> ApprovalRequest:
        req = self._approvals.get(approval_id)
        if req is None:
            raise KeyError(f"Approval request '{approval_id}' not found.")
        if req.org_id != org_id:
            raise PermissionError("Cross-tenant approval decision is forbidden.")
        role_norm = (reviewer_role or "").strip().lower()
        if role_norm in FORBIDDEN_APPROVER_ROLES or role_norm not in AUTHORIZED_HUMAN_ROLES:
            raise PermissionError(
                f"Role '{reviewer_role}' is not authorized to approve sensitive decisions. "
                f"Authorized human roles: {sorted(AUTHORIZED_HUMAN_ROLES)}."
            )
        if not (rationale or "").strip():
            raise ValueError("Human approval decision must include a non-empty rationale.")
        if req.status != ApprovalStatus.PENDING:
            raise ValueError(f"Approval request '{approval_id}' is already {req.status.value}.")

        req.status = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
        req.reviewer_id = reviewer_id
        req.reviewer_role = role_norm
        req.rationale = rationale.strip()
        req.reviewed_at = _utc_now()
        return req

    def verify_decision_authorized(self, approval_id: str, org_id: str) -> bool:
        req = self._approvals.get(approval_id)
        if req is None or req.org_id != org_id:
            return False
        return req.status == ApprovalStatus.APPROVED and req.reviewer_role in AUTHORIZED_HUMAN_ROLES

    def list_approvals(
        self,
        org_id: Optional[str] = None,
        status: Optional[ApprovalStatus] = None,
    ) -> List[ApprovalRequest]:
        items = list(self._approvals.values())
        if org_id:
            items = [a for a in items if a.org_id == org_id]
        if status:
            items = [a for a in items if a.status == status]
        return items


governance = AISafetyGovernance()


# ---------------------------------------------------------------------------
# 5. FastAPI Router
# ---------------------------------------------------------------------------

router = APIRouter(prefix="/api/v1/ai-safety", tags=["ai-safety-reliability"])


class BoundaryCheckPayload(BaseModel):
    action: str


class ValidateOutputPayload(BaseModel):
    task_type: str
    output: Any


class ExecuteTaskPayload(BaseModel):
    org_id: str = "default-org"
    task_type: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    provider: str = "gemini"
    model: str = "gemini-2.5-flash"
    model_version: str = "2026-01"
    simulated_output: Optional[Dict[str, Any]] = None


class CreateApprovalPayload(BaseModel):
    org_id: str = "default-org"
    decision_type: SensitiveDecisionType
    subject_id: str
    recommendation_summary: str
    requested_by: str = "ai_assistant"
    ai_provenance_id: Optional[str] = None


class DecideApprovalPayload(BaseModel):
    org_id: str = "default-org"
    reviewer_id: str
    reviewer_role: str
    approve: bool
    rationale: str


@router.get("/policy")
def get_ai_safety_policy() -> Dict[str, Any]:
    return {
        "allowed_autonomous_actions": sorted(ALLOWED_AI_ACTIONS),
        "restricted_sensitive_decisions": sorted(RESTRICTED_SENSITIVE_DECISIONS),
        "authorized_human_roles": sorted(AUTHORIZED_HUMAN_ROLES),
        "registered_schemas": sorted(DEFAULT_OUTPUT_SCHEMAS.keys()),
    }


@router.post("/evaluate-boundary", response_model=BoundaryEvaluation)
def api_evaluate_boundary(body: BoundaryCheckPayload) -> BoundaryEvaluation:
    return evaluate_action_boundary(body.action)


@router.post("/validate-output", response_model=ValidationResult)
def api_validate_output(body: ValidateOutputPayload) -> ValidationResult:
    return validate_structured_output(body.task_type, body.output)


@router.post("/execute", response_model=ExecutionResult)
def api_execute_task(body: ExecuteTaskPayload) -> ExecutionResult:
    provider_fn = (lambda _p: body.simulated_output) if body.simulated_output is not None else None
    try:
        return governance.execute_with_fallback(
            org_id=body.org_id,
            task_type=body.task_type,
            payload=body.payload,
            provider=body.provider,
            model=body.model,
            model_version=body.model_version,
            provider_fn=provider_fn,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/provenance")
def api_list_provenance(
    org_id: Optional[str] = Query(default=None),
    task_type: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    records = governance.list_provenance(org_id=org_id, task_type=task_type)
    return {
        "records": [r.model_dump() for r in records],
        "metrics": governance.reliability_metrics(org_id=org_id),
    }


@router.post("/approvals", response_model=ApprovalRequest)
def api_create_approval(body: CreateApprovalPayload) -> ApprovalRequest:
    try:
        return governance.request_human_approval(
            org_id=body.org_id,
            decision_type=body.decision_type,
            subject_id=body.subject_id,
            recommendation_summary=body.recommendation_summary,
            requested_by=body.requested_by,
            ai_provenance_id=body.ai_provenance_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/approvals/{approval_id}/decide", response_model=ApprovalRequest)
def api_decide_approval(approval_id: str, body: DecideApprovalPayload) -> ApprovalRequest:
    try:
        return governance.decide_human_approval(
            approval_id=approval_id,
            org_id=body.org_id,
            reviewer_id=body.reviewer_id,
            reviewer_role=body.reviewer_role,
            approve=body.approve,
            rationale=body.rationale,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/approvals")
def api_list_approvals(
    org_id: Optional[str] = Query(default=None),
    status: Optional[ApprovalStatus] = Query(default=None),
) -> Dict[str, Any]:
    items = governance.list_approvals(org_id=org_id, status=status)
    return {"approvals": [a.model_dump() for a in items]}
