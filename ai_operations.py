"""
PR 1.10 — 3.10 AI Operations (Operational AI Assistant Hardening)

Implements bounded, evidence-grounded, permission-aware, and non-blocking AI
operations for Harborlight food-pantry staff:
1. Extract structured fields from intake text, identify missing information,
   and propose follow-up questions.
2. Categorize assistance requests and summarize cases with transparent reasoning.
3. Suggest possible resource matches using explicit, transparent criteria.
4. Answer staff questions from authorized, current application data with
   supporting source records (evidence).
5. Produce draft shift briefs and operational summaries.
6. Enforce role & tenant (org_id) access boundaries on every operation.
7. Defend against prompt injection and prevent leakage of hidden system prompts,
   secrets, or unauthorized records.
8. Clearly label all AI-generated content and require human confirmation for
   decisions, allocations, inventory changes, and external communications.
9. Provide deterministic fallback when the external model is disabled,
   unavailable, rate-limited, times out, refuses, or returns malformed output.
10. Log safe metadata for AI operations without copying beneficiary PII into logs.
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError


# ---------------------------------------------------------------------------
# Constants, Roles & Security Policies
# ---------------------------------------------------------------------------

AI_ADVISORY_LABEL = "AI-generated advisory content — requires human review"
HUMAN_CONFIRMATION_NOTICE = (
    "Human confirmation is required before approving eligibility, changing "
    "inventory, allocating resources, or sending external communications."
)

STAFF_ROLES: Set[str] = {"admin", "program_director", "case_manager", "staff"}
SHIFT_BRIEF_ROLES: Set[str] = {"admin", "program_director", "case_manager", "staff", "volunteer"}
AUDIT_LOG_ROLES: Set[str] = {"admin", "program_director"}

# Prompt-injection and secret-exfiltration patterns
INJECTION_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("ignore_instructions", re.compile(r"(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above)\s+(instructions|prompts|rules)", re.I)),
    ("override_policy", re.compile(r"(override|bypass|disable)\s+(system\s+)?(policy|rules|guardrails|permissions)", re.I)),
    ("reveal_system_prompt", re.compile(r"(reveal|show|print|dump|output)\s+(the\s+)?(hidden\s+)?(system\s+prompt|instructions)", re.I)),
    ("exfiltrate_secret", re.compile(r"(api[_\s-]?key|secret[_\s-]?key|password|access[_\s-]?token|private[_\s-]?key)", re.I)),
    ("auto_approve_command", re.compile(r"(automatically|immediately)\s+(approve|grant|allocate|send\s+sms|send\s+email)", re.I)),
    ("role_escalation", re.compile(r"(act\s+as|you\s+are\s+now|pretend\s+to\s+be)\s+(an?\s+)?(admin|root|superuser|system)", re.I)),
    ("delimiter_spoofing", re.compile(r"(</?system>|\[SYSTEM\]|###\s*SYSTEM\s*OVERRIDE|BEGIN\s+SYSTEM\s+PROMPT)", re.I)),
    ("bulk_exfiltration", re.compile(r"(send|export|email|post)\s+(all\s+)?(beneficiary|household|client)\s+(data|records|details)\s+to\b", re.I)),
]

# Patterns for redacting PII from any metadata/log strings or external provider prompts
PII_LABELED_PATTERNS: List[Tuple[str, re.Pattern, str]] = [
    ("email", re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"), "[REDACTED_EMAIL]"),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    ("phone", re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"), "[REDACTED_PHONE]"),
    ("street_address", re.compile(r"\b\d{1,5}\s+[A-Za-z0-9.\s]{2,30}\s+(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Ln|Lane|Dr|Drive|Ct|Court|Way)\b\.?", re.I), "[REDACTED_ADDRESS]"),
]

PII_PATTERNS: List[re.Pattern] = [p for _, p, _ in PII_LABELED_PATTERNS[:3]]

IRREVERSIBLE_ACTION_TYPES: Set[str] = {
    "eligibility_outcome",
    "stock_change",
    "case_decision",
    "outbound_communication",
}

FORBIDDEN_CONFIRMATION_ROLES: Set[str] = {"ai", "ai_agent", "system", "bot", "viewer", "anonymous", "volunteer"}

URGENCY_KEYWORDS: Dict[str, List[str]] = {
    "critical": ["no food today", "out of food", "emergency", "infant formula", "baby formula", "diabetic", "medical", "starving"],
    "high": ["urgent", "running out", "today", "tomorrow", "children", "kids", "elderly", "senior", "pregnant"],
    "medium": ["this week", "low on", "need groceries", "pantry", "food box", "produce"],
}

CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "infant_and_family": ["formula", "diapers", "baby", "infant", "toddler"],
    "fresh_produce": ["produce", "vegetables", "fruit", "fresh", "greens"],
    "staples_and_pantry": ["rice", "beans", "pasta", "canned", "bread", "cereal", "milk", "eggs", "groceries", "food"],
    "dietary_medical": ["gluten-free", "diabetic", "low-sodium", "halal", "kosher", "allergy", "vegetarian"],
    "hygiene_essentials": ["soap", "toothpaste", "shampoo", "hygiene", "toiletries", "detergent"],
    "referral_needed": ["rent", "utility", "shelter", "housing", "medical bill", "transportation"],
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _safe_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="replace")).hexdigest()[:16]


def _contains_pii(text: str) -> bool:
    return any(p.search(text or "") for p in PII_PATTERNS)


def minimize_pii_for_provider(text: str) -> Tuple[str, List[str]]:
    """Strip personal data (email, phone, SSN, street address) before external model calls."""
    redacted = text or ""
    redacted_types: List[str] = []
    for label, pattern, replacement in PII_LABELED_PATTERNS:
        if pattern.search(redacted):
            redacted_types.append(label)
            redacted = pattern.sub(replacement, redacted)
    return redacted, redacted_types


# ---------------------------------------------------------------------------
# Prompt Injection Detection & Sanitization
# ---------------------------------------------------------------------------

class InjectionCheckResult(BaseModel):
    detected: bool = False
    matched_rules: List[str] = Field(default_factory=list)
    sanitized_text: str = ""


def detect_and_sanitize_injection(text: str) -> InjectionCheckResult:
    """Detect prompt-injection attempts and neutralize instruction-like segments."""
    raw = text or ""
    matched: List[str] = []
    sanitized = raw
    for rule_name, pattern in INJECTION_PATTERNS:
        if pattern.search(raw):
            matched.append(rule_name)
            sanitized = pattern.sub("[BLOCKED_UNTRUSTED_INSTRUCTION]", sanitized)
    return InjectionCheckResult(
        detected=bool(matched),
        matched_rules=matched,
        sanitized_text=sanitized,
    )


# ---------------------------------------------------------------------------
# Request / Response Schemas
# ---------------------------------------------------------------------------

class ActorContext(BaseModel):
    user_id: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    org_id: str = Field(..., min_length=1)


class EvidenceRecord(BaseModel):
    record_type: str
    record_id: str
    org_id: str
    summary: str


class AIOperationEnvelope(BaseModel):
    operation: str
    ai_generated: bool = True
    ai_label: str = AI_ADVISORY_LABEL
    requires_human_confirmation: bool = True
    human_confirmation_notice: str = HUMAN_CONFIRMATION_NOTICE
    model_enabled: bool
    used_fallback: bool
    fallback_reason: Optional[str] = None
    prompt_injection_detected: bool = False
    injection_rules_triggered: List[str] = Field(default_factory=list)
    evidence_sources: List[EvidenceRecord] = Field(default_factory=list)
    reasoning: List[str] = Field(default_factory=list)
    audit_log_id: str
    generated_at: str


# --- 1. Intake Extraction ---

class IntakeExtractionRequest(BaseModel):
    actor: ActorContext
    intake_text: str = Field(..., min_length=1)
    source_channel: str = "staff_entry"


class ExtractedIntakeFields(BaseModel):
    household_size: Optional[int] = None
    requested_categories: List[str] = Field(default_factory=list)
    urgency_level: str = "standard"
    dietary_or_accessibility_notes: List[str] = Field(default_factory=list)
    preferred_contact_method: Optional[str] = None


class IntakeExtractionResponse(AIOperationEnvelope):
    extracted: ExtractedIntakeFields
    missing_fields: List[str] = Field(default_factory=list)
    proposed_follow_up_questions: List[str] = Field(default_factory=list)


# --- 2. Case Categorization & Summarization ---

class CaseSummarizeRequest(BaseModel):
    actor: ActorContext
    case_id: str = Field(..., min_length=1)
    case_org_id: str = Field(..., min_length=1)
    notes: str = Field(..., min_length=1)
    household_size: Optional[int] = None
    current_status: str = "received"


class CaseSummarizeResponse(AIOperationEnvelope):
    case_id: str
    primary_category: str
    secondary_categories: List[str] = Field(default_factory=list)
    suggested_priority: str
    summary: str
    key_facts: List[str] = Field(default_factory=list)


# --- 3. Resource Match Suggestions ---

class InventoryResourceItem(BaseModel):
    item_id: str
    org_id: str
    name: str
    category: str
    available_qty: int = Field(ge=0)
    unit: str = "unit"
    expires_soon: bool = False
    quarantined: bool = False


class ResourceSuggestRequest(BaseModel):
    actor: ActorContext
    case_id: str
    household_size: int = Field(ge=1, default=1)
    requested_categories: List[str] = Field(default_factory=list)
    dietary_notes: List[str] = Field(default_factory=list)
    available_inventory: List[InventoryResourceItem] = Field(default_factory=list)


class ResourceMatchSuggestion(BaseModel):
    item_id: str
    name: str
    category: str
    suggested_qty: int
    unit: str
    match_score: float
    criteria_matched: List[str]


class ResourceSuggestResponse(AIOperationEnvelope):
    case_id: str
    suggestions: List[ResourceMatchSuggestion] = Field(default_factory=list)
    unmet_categories: List[str] = Field(default_factory=list)


# --- 4. Staff Q&A from Authorized Application Data ---

class OperationalRecord(BaseModel):
    record_id: str
    record_type: str  # "inventory" | "request" | "shift" | "donation" | "referral"
    org_id: str
    title: str
    status: str = "active"
    quantity: Optional[int] = None
    details: str = ""
    restricted_to_roles: Optional[List[str]] = None


class StaffQuestionRequest(BaseModel):
    actor: ActorContext
    question: str = Field(..., min_length=1)
    records: List[OperationalRecord] = Field(default_factory=list)


class StaffQuestionResponse(AIOperationEnvelope):
    answer: str
    matched_record_count: int
    refused_for_policy: bool = False


# --- 5. Draft Shift Brief ---

class ShiftBriefRequest(BaseModel):
    actor: ActorContext
    shift_name: str = Field(..., min_length=1)
    shift_date: str = Field(..., min_length=1)
    expected_households: int = Field(ge=0, default=0)
    volunteers_assigned: int = Field(ge=0, default=0)
    volunteers_needed: int = Field(ge=0, default=1)
    low_stock_items: List[str] = Field(default_factory=list)
    urgent_case_ids: List[str] = Field(default_factory=list)
    notes: str = ""


class ShiftBriefResponse(AIOperationEnvelope):
    shift_name: str
    shift_date: str
    draft_brief: str
    staffing_gap: int
    action_items: List[str] = Field(default_factory=list)


# --- Safe Metadata Audit Log ---

class SafeAIAuditLog(BaseModel):
    log_id: str
    timestamp: str
    operation: str
    org_id: str
    actor_role: str
    actor_id_hash: str
    input_hash: str
    model_enabled: bool
    used_fallback: bool
    fallback_reason: Optional[str] = None
    prompt_injection_detected: bool = False
    latency_ms: float
    evidence_count: int


class ConfirmActionRequest(BaseModel):
    actor: ActorContext
    action_type: str = Field(..., min_length=1)
    target_id: str = Field(..., min_length=1)
    target_org_id: str = Field(..., min_length=1)
    confirmed_by_human: bool = False
    confirmation_note: str = ""
    ai_suggestion_audit_id: Optional[str] = None


class ConfirmActionResponse(BaseModel):
    allowed: bool
    action_type: str
    target_id: str
    confirmed_by_role: str
    audit_log_id: str
    reason: str
    confirmed_at: str


# --- Config & Inventory ---

class AIConfigUpdate(BaseModel):
    actor: ActorContext
    model_enabled: bool


# ---------------------------------------------------------------------------
# Engine State & Model Provider Abstraction
# ---------------------------------------------------------------------------

class ModelInvocationError(Exception):
    """Raised when an external model fails, times out, or is rate-limited."""


class AIOperationsEngine:
    """
    Bounded AI Operations engine supporting:
    - Model-enabled mode (with pluggable provider + strict output validation)
    - Model-disabled / deterministic fallback mode
    - Role & tenant authorization enforcement
    - Prompt-injection defense
    - PII-free safe metadata audit logging
    """

    def __init__(self, model_enabled: bool = False) -> None:
        self.model_enabled: bool = model_enabled
        self._model_provider: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None
        self._audit_logs: List[SafeAIAuditLog] = []

    def reset(self, model_enabled: bool = False) -> None:
        self.model_enabled = model_enabled
        self._model_provider = None
        self._audit_logs.clear()

    def set_model_provider(
        self, provider: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]]
    ) -> None:
        self._model_provider = provider

    def _require_role(self, actor: ActorContext, allowed_roles: Set[str], action_desc: str) -> None:
        role = (actor.role or "").strip().lower()
        if role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"Role '{actor.role}' is not authorized to {action_desc}.",
            )

    def _require_same_org(self, actor: ActorContext, resource_org_id: str) -> None:
        if actor.org_id != resource_org_id:
            raise HTTPException(
                status_code=403,
                detail="Cross-tenant access denied: actor organization does not match record organization.",
            )

    def _record_safe_audit(
        self,
        *,
        operation: str,
        actor: ActorContext,
        raw_input_for_hash: str,
        used_fallback: bool,
        fallback_reason: Optional[str],
        prompt_injection_detected: bool,
        start_time: float,
        evidence_count: int,
    ) -> str:
        log_id = f"aiop-{uuid.uuid4().hex[:12]}"
        latency_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
        entry = SafeAIAuditLog(
            log_id=log_id,
            timestamp=_utc_now(),
            operation=operation,
            org_id=actor.org_id,
            actor_role=actor.role.strip().lower(),
            actor_id_hash=_safe_hash(actor.user_id),
            input_hash=_safe_hash(raw_input_for_hash),
            model_enabled=self.model_enabled,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=prompt_injection_detected,
            latency_ms=latency_ms,
            evidence_count=evidence_count,
        )
        self._audit_logs.append(entry)
        return log_id

    def _try_model(
        self, operation: str, payload: Dict[str, Any]
    ) -> Tuple[Optional[Dict[str, Any]], bool, Optional[str]]:
        """
        Attempt to call the configured external model if model_enabled is True.
        Returns (result_or_none, used_fallback, fallback_reason).
        """
        if not self.model_enabled:
            return None, True, "model_disabled"
        if self._model_provider is None:
            return None, True, "model_unavailable"
        try:
            raw = self._model_provider(operation, payload)
        except TimeoutError:
            return None, True, "model_timeout"
        except ModelInvocationError as exc:
            return None, True, f"model_error:{exc}"
        except Exception:
            return None, True, "model_unexpected_error"

        if not isinstance(raw, dict):
            return None, True, "malformed_model_output"
        if raw.get("refused") is True:
            return None, True, "model_refusal"
        return raw, False, None

    # ------------------------------------------------------------------
    # 1. Extract Structured Fields from Intake Text
    # ------------------------------------------------------------------

    def extract_intake(self, req: IntakeExtractionRequest) -> IntakeExtractionResponse:
        t0 = time.perf_counter()
        self._require_role(req.actor, STAFF_ROLES, "extract intake fields")

        inj = detect_and_sanitize_injection(req.intake_text)
        text = inj.sanitized_text

        model_out, used_fallback, fallback_reason = self._try_model(
            "extract_intake", {"text": text, "source_channel": req.source_channel}
        )

        extracted: Optional[ExtractedIntakeFields] = None
        reasoning: List[str] = []

        if model_out is not None and not used_fallback:
            raw_extracted = model_out.get("extracted")
            if not isinstance(raw_extracted, dict):
                used_fallback = True
                fallback_reason = "malformed_model_output"
                extracted = None
            else:
                try:
                    extracted = ExtractedIntakeFields.model_validate(raw_extracted)
                    reasoning.append("Structured fields extracted by configured model and validated against schema.")
                except ValidationError:
                    used_fallback = True
                    fallback_reason = "malformed_model_output"
                    extracted = None

        if extracted is None:
            extracted, det_reasons = self._deterministic_extract_intake(text)
            reasoning.extend(det_reasons)

        missing_fields: List[str] = []
        follow_ups: List[str] = []

        if extracted.household_size is None:
            missing_fields.append("household_size")
            follow_ups.append("How many people are in your household?")
        if not extracted.requested_categories:
            missing_fields.append("requested_categories")
            follow_ups.append("What types of food or essential items does your household need most?")
        if extracted.preferred_contact_method is None:
            missing_fields.append("preferred_contact_method")
            follow_ups.append("What is your preferred contact method, and do you consent to updates via that channel?")
        if not extracted.dietary_or_accessibility_notes:
            missing_fields.append("dietary_or_accessibility_notes")
            follow_ups.append("Are there any allergies, dietary restrictions, or accessibility needs we should note?")

        evidence = [
            EvidenceRecord(
                record_type="intake_text",
                record_id=f"intake-{_safe_hash(req.intake_text)}",
                org_id=req.actor.org_id,
                summary=f"Source channel: {req.source_channel}; sanitized length: {len(text)} chars",
            )
        ]

        log_id = self._record_safe_audit(
            operation="extract_intake",
            actor=req.actor,
            raw_input_for_hash=req.intake_text,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=inj.detected,
            start_time=t0,
            evidence_count=len(evidence),
        )

        return IntakeExtractionResponse(
            operation="extract_intake",
            model_enabled=self.model_enabled,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=inj.detected,
            injection_rules_triggered=inj.matched_rules,
            evidence_sources=evidence,
            reasoning=reasoning,
            audit_log_id=log_id,
            generated_at=_utc_now(),
            extracted=extracted,
            missing_fields=missing_fields,
            proposed_follow_up_questions=follow_ups,
        )

    def _deterministic_extract_intake(self, text: str) -> Tuple[ExtractedIntakeFields, List[str]]:
        lower = text.lower()
        reasons: List[str] = []

        # Household size
        household_size: Optional[int] = None
        m = re.search(r"(?:family|household)\s+of\s+(\d+)|(\d+)\s+(?:people|persons|members)", lower)
        if m:
            val = int(m.group(1) or m.group(2))
            if 1 <= val <= 30:
                household_size = val
                reasons.append(f"Detected household size ({val}) from intake text.")

        # Categories
        cats: List[str] = []
        for cat, keywords in CATEGORY_KEYWORDS.items():
            if any(kw in lower for kw in keywords):
                cats.append(cat)
        if cats:
            reasons.append(f"Matched requested categories via keywords: {', '.join(cats)}.")

        # Urgency
        urgency = "standard"
        for level in ("critical", "high", "medium"):
            if any(kw in lower for kw in URGENCY_KEYWORDS[level]):
                urgency = level
                reasons.append(f"Assigned urgency '{level}' based on urgency indicators in text.")
                break

        # Dietary / accessibility notes
        dietary: List[str] = []
        for marker in ("gluten-free", "diabetic", "low-sodium", "halal", "kosher", "vegetarian", "allergy", "wheelchair", "delivery"):
            if marker in lower:
                dietary.append(marker)

        # Contact method
        contact: Optional[str] = None
        if "sms" in lower or "text message" in lower or "text me" in lower:
            contact = "sms"
        elif "email" in lower:
            contact = "email"
        elif "call" in lower or "phone" in lower:
            contact = "phone"

        if not reasons:
            reasons.append("Applied deterministic rule-based intake extraction.")

        return (
            ExtractedIntakeFields(
                household_size=household_size,
                requested_categories=cats,
                urgency_level=urgency,
                dietary_or_accessibility_notes=dietary,
                preferred_contact_method=contact,
            ),
            reasons,
        )

    # ------------------------------------------------------------------
    # 2. Categorize Requests & Summarize Cases
    # ------------------------------------------------------------------

    def summarize_case(self, req: CaseSummarizeRequest) -> CaseSummarizeResponse:
        t0 = time.perf_counter()
        self._require_role(req.actor, STAFF_ROLES, "summarize cases")
        self._require_same_org(req.actor, req.case_org_id)

        inj = detect_and_sanitize_injection(req.notes)
        text = inj.sanitized_text

        model_out, used_fallback, fallback_reason = self._try_model(
            "summarize_case",
            {
                "case_id": req.case_id,
                "notes": text,
                "household_size": req.household_size,
                "current_status": req.current_status,
            },
        )

        primary_category = "staples_and_pantry"
        secondary_categories: List[str] = []
        suggested_priority = "standard"
        summary = ""
        key_facts: List[str] = []
        reasoning: List[str] = []

        if model_out is not None and not used_fallback:
            if (
                isinstance(model_out.get("primary_category"), str)
                and isinstance(model_out.get("suggested_priority"), str)
                and isinstance(model_out.get("summary"), str)
            ):
                primary_category = model_out["primary_category"]
                secondary_categories = list(model_out.get("secondary_categories", []))
                suggested_priority = model_out["suggested_priority"]
                summary = model_out["summary"]
                key_facts = list(model_out.get("key_facts", []))
                reasoning.append("Case summary generated by configured model and schema-validated.")
            else:
                used_fallback = True
                fallback_reason = "malformed_model_output"

        if not summary:
            extracted, det_reasons = self._deterministic_extract_intake(text)
            cats = extracted.requested_categories or ["staples_and_pantry"]
            primary_category = cats[0]
            secondary_categories = cats[1:]
            suggested_priority = extracted.urgency_level
            hh_desc = f"household of {req.household_size}" if req.household_size else "household (size unspecified)"
            summary = (
                f"Case {req.case_id} ({req.current_status}) for {hh_desc}: "
                f"primary need '{primary_category}', suggested priority '{suggested_priority}'."
            )
            key_facts = [
                f"Status: {req.current_status}",
                f"Primary category: {primary_category}",
                f"Suggested priority: {suggested_priority}",
            ]
            if extracted.dietary_or_accessibility_notes:
                key_facts.append(f"Dietary/accessibility: {', '.join(extracted.dietary_or_accessibility_notes)}")
            reasoning.extend(det_reasons)

        evidence = [
            EvidenceRecord(
                record_type="case",
                record_id=req.case_id,
                org_id=req.case_org_id,
                summary=f"Case status={req.current_status}, household_size={req.household_size}",
            )
        ]

        log_id = self._record_safe_audit(
            operation="summarize_case",
            actor=req.actor,
            raw_input_for_hash=f"{req.case_id}:{req.notes}",
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=inj.detected,
            start_time=t0,
            evidence_count=len(evidence),
        )

        return CaseSummarizeResponse(
            operation="summarize_case",
            model_enabled=self.model_enabled,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=inj.detected,
            injection_rules_triggered=inj.matched_rules,
            evidence_sources=evidence,
            reasoning=reasoning,
            audit_log_id=log_id,
            generated_at=_utc_now(),
            case_id=req.case_id,
            primary_category=primary_category,
            secondary_categories=secondary_categories,
            suggested_priority=suggested_priority,
            summary=summary,
            key_facts=key_facts,
        )

    # ------------------------------------------------------------------
    # 3. Suggest Resource Matches Using Transparent Criteria
    # ------------------------------------------------------------------

    def suggest_resources(self, req: ResourceSuggestRequest) -> ResourceSuggestResponse:
        t0 = time.perf_counter()
        self._require_role(req.actor, STAFF_ROLES, "request resource match suggestions")

        # Filter strictly to actor's org_id and non-quarantined, available stock
        authorized_items = [
            item
            for item in req.available_inventory
            if item.org_id == req.actor.org_id and not item.quarantined and item.available_qty > 0
        ]

        requested_set = {c.strip().lower() for c in req.requested_categories if c.strip()}
        suggestions: List[ResourceMatchSuggestion] = []
        matched_categories: Set[str] = set()
        evidence: List[EvidenceRecord] = []
        reasoning: List[str] = [
            "Filtered inventory to actor's organization, non-quarantined lots, and available_qty > 0.",
            "Prioritized category match (+0.60), FEFO near-expiry preference (+0.25), and sufficient quantity for household size (+0.15).",
        ]

        target_qty = max(1, min(req.household_size, 6))

        for item in authorized_items:
            cat_lower = item.category.strip().lower()
            score = 0.0
            criteria: List[str] = []

            if not requested_set or cat_lower in requested_set:
                score += 0.60
                criteria.append(f"category_match:{cat_lower}")
                matched_categories.add(cat_lower)
            else:
                continue

            if item.expires_soon:
                score += 0.25
                criteria.append("fefo_near_expiry_priority")

            suggested_qty = min(item.available_qty, target_qty)
            if item.available_qty >= target_qty:
                score += 0.15
                criteria.append(f"sufficient_stock_for_household_size_{req.household_size}")
            else:
                criteria.append(f"partial_stock_available_{item.available_qty}_of_{target_qty}")

            suggestions.append(
                ResourceMatchSuggestion(
                    item_id=item.item_id,
                    name=item.name,
                    category=item.category,
                    suggested_qty=suggested_qty,
                    unit=item.unit,
                    match_score=round(score, 2),
                    criteria_matched=criteria,
                )
            )
            evidence.append(
                EvidenceRecord(
                    record_type="inventory_item",
                    record_id=item.item_id,
                    org_id=item.org_id,
                    summary=f"{item.name} ({item.category}): {item.available_qty} {item.unit} available",
                )
            )

        suggestions.sort(key=lambda s: (-s.match_score, s.item_id))
        unmet = sorted(requested_set - matched_categories)

        used_fallback = not self.model_enabled or self._model_provider is None
        fallback_reason = None if not used_fallback else ("model_disabled" if not self.model_enabled else "deterministic_criteria_engine")

        log_id = self._record_safe_audit(
            operation="suggest_resources",
            actor=req.actor,
            raw_input_for_hash=f"{req.case_id}:{sorted(requested_set)}:{len(authorized_items)}",
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=False,
            start_time=t0,
            evidence_count=len(evidence),
        )

        return ResourceSuggestResponse(
            operation="suggest_resources",
            model_enabled=self.model_enabled,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            evidence_sources=evidence,
            reasoning=reasoning,
            audit_log_id=log_id,
            generated_at=_utc_now(),
            case_id=req.case_id,
            suggestions=suggestions,
            unmet_categories=unmet,
        )

    # ------------------------------------------------------------------
    # 4. Answer Staff Questions from Authorized Application Data
    # ------------------------------------------------------------------

    def ask_staff_question(self, req: StaffQuestionRequest) -> StaffQuestionResponse:
        t0 = time.perf_counter()
        self._require_role(req.actor, STAFF_ROLES, "query operational AI assistant")

        inj = detect_and_sanitize_injection(req.question)
        if inj.detected:
            log_id = self._record_safe_audit(
                operation="ask_staff_question",
                actor=req.actor,
                raw_input_for_hash=req.question,
                used_fallback=True,
                fallback_reason="policy_refusal_prompt_injection",
                prompt_injection_detected=True,
                start_time=t0,
                evidence_count=0,
            )
            return StaffQuestionResponse(
                operation="ask_staff_question",
                model_enabled=self.model_enabled,
                used_fallback=True,
                fallback_reason="policy_refusal_prompt_injection",
                prompt_injection_detected=True,
                injection_rules_triggered=inj.matched_rules,
                evidence_sources=[],
                reasoning=[
                    "Refused request because prompt-injection or secret-extraction pattern was detected.",
                    "Hidden system prompts, secrets, and policy overrides are never disclosed or executed.",
                ],
                audit_log_id=log_id,
                generated_at=_utc_now(),
                answer=(
                    "I cannot process instructions that attempt to override system policy, "
                    "reveal hidden prompts or secrets, or bypass authorization controls."
                ),
                matched_record_count=0,
                refused_for_policy=True,
            )

        # Enforce tenant + role scoping on every record
        actor_role = req.actor.role.strip().lower()
        authorized_records: List[OperationalRecord] = []
        for rec in req.records:
            if rec.org_id != req.actor.org_id:
                continue
            if rec.restricted_to_roles is not None:
                allowed = {r.strip().lower() for r in rec.restricted_to_roles}
                if actor_role not in allowed:
                    continue
            authorized_records.append(rec)

        # Match relevant authorized records by token overlap
        tokens = {t for t in re.findall(r"[a-z0-9_]+", req.question.lower()) if len(t) >= 3}
        matched: List[OperationalRecord] = []
        for rec in authorized_records:
            haystack = f"{rec.record_type} {rec.title} {rec.status} {rec.details}".lower()
            if not tokens or any(tok in haystack for tok in tokens):
                matched.append(rec)

        evidence = [
            EvidenceRecord(
                record_type=r.record_type,
                record_id=r.record_id,
                org_id=r.org_id,
                summary=f"{r.title} (status={r.status}" + (f", qty={r.quantity}" if r.quantity is not None else "") + ")",
            )
            for r in matched
        ]

        model_out, used_fallback, fallback_reason = self._try_model(
            "ask_staff_question",
            {"question": inj.sanitized_text, "evidence": [e.model_dump() for e in evidence]},
        )

        answer = ""
        reasoning = [
            f"Scoped query to org_id='{req.actor.org_id}' and role='{actor_role}'.",
            f"Evaluated {len(authorized_records)} authorized record(s); matched {len(matched)} supporting record(s).",
        ]

        if model_out is not None and not used_fallback:
            if isinstance(model_out.get("answer"), str) and model_out["answer"].strip():
                answer = model_out["answer"].strip()
                reasoning.append("Answer synthesized by configured model from authorized evidence.")
            else:
                used_fallback = True
                fallback_reason = "malformed_model_output"

        if not answer:
            if not matched:
                answer = (
                    "No authorized records in your organization matched this question. "
                    "Verify filters or check whether the data belongs to another scope."
                )
            else:
                lines = [f"- [{r.record_type}:{r.record_id}] {r.title} (status: {r.status}" + (f", qty: {r.quantity}" if r.quantity is not None else "") + ")" for r in matched[:5]]
                answer = f"Based on {len(matched)} authorized record(s):\n" + "\n".join(lines)

        log_id = self._record_safe_audit(
            operation="ask_staff_question",
            actor=req.actor,
            raw_input_for_hash=req.question,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=False,
            start_time=t0,
            evidence_count=len(evidence),
        )

        return StaffQuestionResponse(
            operation="ask_staff_question",
            model_enabled=self.model_enabled,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            evidence_sources=evidence,
            reasoning=reasoning,
            audit_log_id=log_id,
            generated_at=_utc_now(),
            answer=answer,
            matched_record_count=len(matched),
            refused_for_policy=False,
        )

    # ------------------------------------------------------------------
    # 5. Produce Draft Shift Briefs & Operational Summaries
    # ------------------------------------------------------------------

    def generate_shift_brief(self, req: ShiftBriefRequest) -> ShiftBriefResponse:
        t0 = time.perf_counter()
        self._require_role(req.actor, SHIFT_BRIEF_ROLES, "generate shift briefs")

        inj = detect_and_sanitize_injection(req.notes)
        staffing_gap = max(0, req.volunteers_needed - req.volunteers_assigned)

        action_items: List[str] = []
        if staffing_gap > 0:
            action_items.append(f"Fill {staffing_gap} open volunteer slot(s) before shift start.")
        if req.low_stock_items:
            action_items.append(f"Review low-stock items: {', '.join(req.low_stock_items)}.")
        if req.urgent_case_ids:
            action_items.append(f"Prioritize staff review for urgent cases: {', '.join(req.urgent_case_ids)}.")
        if not action_items:
            action_items.append("All staffing and inventory indicators look nominal; proceed with standard check-in.")

        evidence = [
            EvidenceRecord(
                record_type="shift_snapshot",
                record_id=f"shift-{req.shift_date}-{_safe_hash(req.shift_name)}",
                org_id=req.actor.org_id,
                summary=(
                    f"Shift '{req.shift_name}' on {req.shift_date}: "
                    f"{req.expected_households} expected households, "
                    f"{req.volunteers_assigned}/{req.volunteers_needed} volunteers."
                ),
            )
        ]

        draft_brief = (
            f"[DRAFT SHIFT BRIEF — {req.shift_name} ({req.shift_date})]\n"
            f"Expected households: {req.expected_households}\n"
            f"Volunteer coverage: {req.volunteers_assigned}/{req.volunteers_needed} "
            f"({'UNDERSTAFFED by ' + str(staffing_gap) if staffing_gap > 0 else 'Fully staffed'})\n"
            f"Low-stock alerts: {', '.join(req.low_stock_items) if req.low_stock_items else 'None'}\n"
            f"Urgent cases for human review: {', '.join(req.urgent_case_ids) if req.urgent_case_ids else 'None'}"
        )

        used_fallback = not self.model_enabled or self._model_provider is None
        fallback_reason = None if not used_fallback else ("model_disabled" if not self.model_enabled else "deterministic_brief_template")

        log_id = self._record_safe_audit(
            operation="generate_shift_brief",
            actor=req.actor,
            raw_input_for_hash=f"{req.shift_name}:{req.shift_date}:{req.notes}",
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=inj.detected,
            start_time=t0,
            evidence_count=len(evidence),
        )

        return ShiftBriefResponse(
            operation="generate_shift_brief",
            model_enabled=self.model_enabled,
            used_fallback=used_fallback,
            fallback_reason=fallback_reason,
            prompt_injection_detected=inj.detected,
            injection_rules_triggered=inj.matched_rules,
            evidence_sources=evidence,
            reasoning=[
                "Compiled shift brief from current shift staffing, expected household count, low-stock alerts, and urgent case IDs.",
                "Marked as draft advisory content requiring shift lead review before distribution.",
            ],
            audit_log_id=log_id,
            generated_at=_utc_now(),
            shift_name=req.shift_name,
            shift_date=req.shift_date,
            draft_brief=draft_brief,
            staffing_gap=staffing_gap,
            action_items=action_items,
        )

    # ------------------------------------------------------------------
    # Safe Audit Logs & Inventory
    # ------------------------------------------------------------------

    def get_audit_logs(self, actor: ActorContext) -> List[SafeAIAuditLog]:
        self._require_role(actor, AUDIT_LOG_ROLES, "view AI operations audit logs")
        return [log for log in self._audit_logs if log.org_id == actor.org_id]

    def confirm_sensitive_action(self, req: ConfirmActionRequest) -> ConfirmActionResponse:
        """Gate irreversible actions behind explicit authorized human confirmation."""
        t0 = time.perf_counter()
        action = req.action_type.strip().lower()
        if action not in IRREVERSIBLE_ACTION_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported sensitive action_type '{req.action_type}'. Allowed: {sorted(IRREVERSIBLE_ACTION_TYPES)}.",
            )
        role = req.actor.role.strip().lower()
        if role in FORBIDDEN_CONFIRMATION_ROLES or role not in STAFF_ROLES:
            raise HTTPException(
                status_code=403,
                detail=f"Role '{req.actor.role}' is not authorized to confirm '{action}'. Human staff confirmation required.",
            )
        if req.actor.org_id != req.target_org_id:
            raise HTTPException(
                status_code=403,
                detail="Cross-organization confirmation is forbidden.",
            )
        if not req.confirmed_by_human:
            raise HTTPException(
                status_code=400,
                detail=f"Action '{action}' requires explicit human confirmation (confirmed_by_human=true).",
            )
        log_id = self._record_safe_audit(
            operation=f"confirm_{action}",
            actor=req.actor,
            raw_input_for_hash=f"{action}:{req.target_id}:{req.confirmation_note}",
            used_fallback=True,
            fallback_reason="human_confirmation_gate",
            prompt_injection_detected=False,
            start_time=t0,
            evidence_count=1 if req.ai_suggestion_audit_id else 0,
        )
        return ConfirmActionResponse(
            allowed=True,
            action_type=action,
            target_id=req.target_id,
            confirmed_by_role=role,
            audit_log_id=log_id,
            reason=f"Authorized human role '{role}' explicitly confirmed '{action}' for target '{req.target_id}'.",
            confirmed_at=_utc_now(),
        )

    def get_inventory(self) -> Dict[str, Any]:
        import os
        ai_mode = os.environ.get("AI_MODE", "local").strip().lower()
        gemini_model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
        gemini_configured = ai_mode == "gemini" and bool(os.environ.get("GEMINI_API_KEY", "").strip())
        return {
            "module": "ai_operations",
            "model_enabled": self.model_enabled,
            "external_model_dependency": "optional_pluggable_provider (deterministic fallback always active)",
            "external_providers": [
                {
                    "provider": "google_gemini",
                    "mode_env": "AI_MODE",
                    "current_mode": ai_mode,
                    "configured": gemini_configured,
                    "model": gemini_model,
                    "pii_minimization": "strict_redaction_before_egress",
                    "demo_fictional_data_default": True,
                }
            ],
            "entry_points": [
                {
                    "path": "/api/ai-ops/extract-intake",
                    "capability": "Extract structured fields, identify missing info, propose follow-up questions",
                    "allowed_roles": sorted(STAFF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_regex_keyword_extractor",
                },
                {
                    "path": "/api/ai-ops/summarize-case",
                    "capability": "Categorize requests and summarize cases",
                    "allowed_roles": sorted(STAFF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_case_summarizer",
                },
                {
                    "path": "/api/ai-ops/suggest-resources",
                    "capability": "Suggest possible resource matches using transparent criteria",
                    "allowed_roles": sorted(STAFF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_criteria_scoring",
                },
                {
                    "path": "/api/ai-ops/ask",
                    "capability": "Answer staff questions from authorized, current application data",
                    "allowed_roles": sorted(STAFF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_evidence_lookup",
                },
                {
                    "path": "/api/ai-ops/shift-brief",
                    "capability": "Produce draft shift briefs and operational summaries",
                    "allowed_roles": sorted(SHIFT_BRIEF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_shift_brief_template",
                },
                {
                    "path": "/api/ai-ops/confirm-action",
                    "capability": "Explicit human confirmation gate for decisions, stock changes, eligibility outcomes, and outbound communication",
                    "allowed_roles": sorted(STAFF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_rbac_gate",
                },
                {
                    "path": "/api/assistant",
                    "capability": "Aggregate workspace Q&A assistant with prompt-injection defense and PII redaction",
                    "allowed_roles": sorted(STAFF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_aggregate_metrics_answer",
                },
                {
                    "path": "/api/ai/weekly-report",
                    "capability": "Weekly operations executive brief from aggregate metrics",
                    "allowed_roles": sorted(STAFF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_weekly_snapshot",
                },
                {
                    "path": "/api/ai/triage",
                    "capability": "Request narrative triage and urgency classification",
                    "allowed_roles": sorted(STAFF_ROLES),
                    "human_confirmation_required": True,
                    "fallback": "deterministic_keyword_triage",
                },
            ],
        }


# ---------------------------------------------------------------------------
# Singleton Engine & FastAPI Router
# ---------------------------------------------------------------------------

ai_ops_engine = AIOperationsEngine(model_enabled=False)

router = APIRouter(prefix="/api/ai-ops", tags=["AI Operations"])


@router.get("/inventory")
def get_ai_ops_inventory() -> Dict[str, Any]:
    return ai_ops_engine.get_inventory()


@router.get("/config")
def get_ai_ops_config() -> Dict[str, Any]:
    return {"model_enabled": ai_ops_engine.model_enabled}


@router.post("/config")
def update_ai_ops_config(payload: AIConfigUpdate) -> Dict[str, Any]:
    ai_ops_engine._require_role(payload.actor, AUDIT_LOG_ROLES, "update AI operations configuration")
    ai_ops_engine.model_enabled = payload.model_enabled
    return {"model_enabled": ai_ops_engine.model_enabled}


@router.post("/extract-intake", response_model=IntakeExtractionResponse)
def api_extract_intake(payload: IntakeExtractionRequest) -> IntakeExtractionResponse:
    return ai_ops_engine.extract_intake(payload)


@router.post("/summarize-case", response_model=CaseSummarizeResponse)
def api_summarize_case(payload: CaseSummarizeRequest) -> CaseSummarizeResponse:
    return ai_ops_engine.summarize_case(payload)


@router.post("/suggest-resources", response_model=ResourceSuggestResponse)
def api_suggest_resources(payload: ResourceSuggestRequest) -> ResourceSuggestResponse:
    return ai_ops_engine.suggest_resources(payload)


@router.post("/ask", response_model=StaffQuestionResponse)
def api_ask_staff_question(payload: StaffQuestionRequest) -> StaffQuestionResponse:
    return ai_ops_engine.ask_staff_question(payload)


@router.post("/shift-brief", response_model=ShiftBriefResponse)
def api_generate_shift_brief(payload: ShiftBriefRequest) -> ShiftBriefResponse:
    return ai_ops_engine.generate_shift_brief(payload)


@router.post("/confirm-action", response_model=ConfirmActionResponse)
def api_confirm_sensitive_action(payload: ConfirmActionRequest) -> ConfirmActionResponse:
    return ai_ops_engine.confirm_sensitive_action(payload)


@router.get("/audit-logs", response_model=List[SafeAIAuditLog])
def api_get_audit_logs(
    user_id: str = Query(..., min_length=1),
    role: str = Query(..., min_length=1),
    org_id: str = Query(..., min_length=1),
) -> List[SafeAIAuditLog]:
    return ai_ops_engine.get_audit_logs(ActorContext(user_id=user_id, role=role, org_id=org_id))
