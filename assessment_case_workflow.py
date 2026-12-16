"""PR 1.2 — 3.2 Assessment and Case Workflow (Harborlight).

Provides a transparent, server-side validated case lifecycle state machine,
role-based authorization matrix, human-only decision guardrails (blocking AI
auto-approval/decline), auditable reopening, and operational queue views
(unassigned, overdue, urgent, waiting-for-information, needs-review) with
safe filtering, search, and pagination.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter(prefix="/api/cases", tags=["assessment-case-workflow"])

# ---------------------------------------------------------------------------
# Canonical Case Lifecycle State Machine (aligned with Harborlight requests)
# ---------------------------------------------------------------------------

CANONICAL_STATUSES: Tuple[str, ...] = (
    "New",
    "In review",
    "Information needed",
    "Assessed",
    "Ready",
    "In progress",
    "Partially fulfilled",
    "Fulfilled",
    "Closed",
    "Declined",
    "Cancelled",
)

OPEN_STATUSES: Set[str] = {
    "New",
    "In review",
    "Information needed",
    "Assessed",
    "Ready",
    "In progress",
    "Partially fulfilled",
}

TERMINAL_STATUSES: Set[str] = {"Fulfilled", "Closed", "Declined", "Cancelled"}

CASE_TRANSITIONS: Dict[str, Set[str]] = {
    "New": {"In review", "Information needed", "Cancelled"},
    "In review": {"Information needed", "Assessed", "Ready", "Declined", "Cancelled"},
    "Information needed": {"In review", "Cancelled"},
    "Assessed": {"Ready", "Declined", "Information needed", "Cancelled"},
    "Ready": {"In progress", "In review", "Fulfilled", "Partially fulfilled", "Cancelled"},
    "In progress": {"Partially fulfilled", "Fulfilled", "Ready", "Cancelled"},
    "Partially fulfilled": {"In progress", "Fulfilled", "Closed", "Cancelled"},
    "Fulfilled": {"Closed"},
    "Closed": set(),
    "Declined": set(),
    "Cancelled": set(),
}

# Sensitive target statuses or actions that always require an explicit reason
SENSITIVE_TRANSITION_TARGETS: Set[str] = {
    "Information needed",
    "Ready",
    "Declined",
    "Cancelled",
    "Closed",
}

# Role-based permission matrix
ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    "admin": {
        "view",
        "review",
        "request_info",
        "assess",
        "approve",
        "decline",
        "assign",
        "progress",
        "fulfill",
        "close",
        "cancel",
        "reopen",
    },
    "coordinator": {
        "view",
        "review",
        "request_info",
        "assess",
        "approve",
        "decline",
        "assign",
        "progress",
        "fulfill",
        "close",
        "cancel",
        "reopen",
    },
    "staff": {
        "view",
        "review",
        "request_info",
        "assess",
        "approve",
        "decline",
        "assign",
        "progress",
        "fulfill",
        "close",
        "cancel",
    },
    "case_worker": {
        "view",
        "review",
        "request_info",
        "assess",
        "approve",
        "decline",
        "assign",
        "progress",
        "fulfill",
        "close",
        "cancel",
    },
    "volunteer": {
        "view",
        "progress",
    },
    "viewer": {
        "view",
    },
}

TRANSITION_REQUIRED_PERMISSION: Dict[str, str] = {
    "In review": "review",
    "Information needed": "request_info",
    "Assessed": "assess",
    "Ready": "approve",
    "Declined": "decline",
    "In progress": "progress",
    "Partially fulfilled": "fulfill",
    "Fulfilled": "fulfill",
    "Closed": "close",
    "Cancelled": "cancel",
}

NEXT_ACTION_GUIDE: Dict[str, str] = {
    "New": "Move into review and assign a staff reviewer.",
    "In review": "Complete eligibility/needs assessment or request missing information.",
    "Information needed": "Follow up with household for missing details, then return to review.",
    "Assessed": "Authorized staff must approve (Ready) or decline with a documented reason.",
    "Ready": "Assign fulfillment staff/volunteer, reserve stock, and start fulfillment.",
    "In progress": "Complete or record partial fulfillment of reserved resources.",
    "Partially fulfilled": "Fulfill remaining items or close case with documented follow-up.",
    "Fulfilled": "Verify completion notes and close case.",
    "Closed": "No action required (closed; authorized staff may reopen with reason).",
    "Declined": "No action required (declined; authorized staff may reopen with reason).",
    "Cancelled": "No action required (cancelled; authorized staff may reopen with reason).",
}

URGENT_LEVELS: Set[str] = {"Urgent", "Emergency", "High"}


# ---------------------------------------------------------------------------
# Helpers (late-bound to main.py to avoid circular imports)
# ---------------------------------------------------------------------------


def _main():
    import main as m

    return m


def _actor_and_role(request: Request) -> Tuple[str, str]:
    user = getattr(request.state, "user", None)
    if isinstance(user, dict) and user:
        actor = str(user.get("email") or user.get("username") or "unknown")
        role = str(user.get("role") or "staff").strip().lower()
        return actor, role
    # Local development / AUTH_DISABLED fallback
    m = _main()
    if getattr(m, "AUTH_DISABLED", False):
        return "local-development", "admin"
    return "anonymous", "viewer"


def _require_permission(role: str, permission: str) -> None:
    allowed = ROLE_PERMISSIONS.get(role, set())
    if permission not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role}' is not authorized to perform '{permission}'.",
        )


def _reject_ai_decision(payload: Dict[str, Any]) -> None:
    """Enforce Roadmap 3.2 & PR B2: AI must never auto-approve or auto-decline."""
    source = str(payload.get("source") or "").strip().lower()
    if (
        source in ("ai", "llm", "model", "automated", "bot")
        or payload.get("ai_auto_decision") is True
        or payload.get("ai_initiated") is True
    ):
        raise HTTPException(
            status_code=403,
            detail="AI recommendations are advisory only and cannot automatically approve, decline, or change case status.",
        )


def _validate_reason(reason: Optional[str], *, required: bool) -> str:
    cleaned = str(reason or "").strip()
    if required and len(cleaned) < 3:
        raise HTTPException(
            status_code=400,
            detail="A documented reason (at least 3 characters) is required for this decision.",
        )
    if len(cleaned) > 2000:
        raise HTTPException(
            status_code=400,
            detail="Reason must be 2,000 characters or fewer.",
        )
    return cleaned


def _parse_iso_utc(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    raw = str(ts).strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _is_overdue(row: Dict[str, Any], now_utc: datetime, overdue_hours: int) -> bool:
    if row.get("status") not in OPEN_STATUSES:
        return False
    ref_ts = _parse_iso_utc(row.get("updated_at") or row.get("created_at"))
    if not ref_ts:
        return False
    return (now_utc - ref_ts) >= timedelta(hours=overdue_hours)


def _permitted_transitions_for_role(status: str, role: str) -> List[str]:
    allowed_perms = ROLE_PERMISSIONS.get(role, set())
    result: List[str] = []
    for target in sorted(CASE_TRANSITIONS.get(status, set())):
        req_perm = TRANSITION_REQUIRED_PERMISSION.get(target, "review")
        if req_perm in allowed_perms:
            result.append(target)
    return result


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/state-machine")
def get_case_state_machine() -> Dict[str, Any]:
    """Return canonical statuses, permitted transitions, role matrix, and rules."""
    return {
        "statuses": list(CANONICAL_STATUSES),
        "open_statuses": sorted(OPEN_STATUSES),
        "terminal_statuses": sorted(TERMINAL_STATUSES),
        "transitions": {k: sorted(v) for k, v in CASE_TRANSITIONS.items()},
        "sensitive_targets": sorted(SENSITIVE_TRANSITION_TARGETS),
        "role_permissions": {k: sorted(v) for k, v in ROLE_PERMISSIONS.items()},
        "next_action_guide": NEXT_ACTION_GUIDE,
        "ai_policy": "advisory_only_human_decision_required",
    }


@router.get("/queues")
def get_case_queues(
    request: Request,
    queue: str = Query(
        "all",
        description="Queue view: all, unassigned, overdue, urgent, waiting_for_info, needs_review, ready",
    ),
    status: Optional[str] = Query(None),
    urgency: Optional[str] = Query(None),
    assigned_to: Optional[str] = Query(None),
    q: Optional[str] = Query(None, max_length=120),
    overdue_hours: int = Query(48, ge=1, le=720),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
) -> Dict[str, Any]:
    """Operational case queues with safe filters, search, pagination, and next-action hints."""
    _, role = _actor_and_role(request)
    _require_permission(role, "view")

    valid_queues = {
        "all",
        "unassigned",
        "overdue",
        "urgent",
        "waiting_for_info",
        "needs_review",
        "ready",
    }
    if queue not in valid_queues:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid queue '{queue}'. Must be one of: {', '.join(sorted(valid_queues))}.",
        )

    m = _main()
    rows = m.query("SELECT * FROM requests ORDER BY created_at DESC")
    now_utc = datetime.now(timezone.utc)

    # Compute summary counts across all rows before queue filtering
    counts = {
        "all": len(rows),
        "unassigned": 0,
        "overdue": 0,
        "urgent": 0,
        "waiting_for_info": 0,
        "needs_review": 0,
        "ready": 0,
    }
    for r in rows:
        st = r.get("status") or "New"
        is_open = st in OPEN_STATUSES
        if is_open and not str(r.get("assigned_to") or "").strip():
            counts["unassigned"] += 1
        if _is_overdue(r, now_utc, overdue_hours):
            counts["overdue"] += 1
        if is_open and str(r.get("urgency") or "") in URGENT_LEVELS:
            counts["urgent"] += 1
        if st == "Information needed":
            counts["waiting_for_info"] += 1
        if st in ("New", "In review"):
            counts["needs_review"] += 1
        if st in ("Ready", "In progress"):
            counts["ready"] += 1

    # Filter by queue
    filtered: List[Dict[str, Any]] = []
    search_term = str(q or "").strip().lower()
    for r in rows:
        st = r.get("status") or "New"
        is_open = st in OPEN_STATUSES
        if queue == "unassigned" and not (is_open and not str(r.get("assigned_to") or "").strip()):
            continue
        if queue == "overdue" and not _is_overdue(r, now_utc, overdue_hours):
            continue
        if queue == "urgent" and not (is_open and str(r.get("urgency") or "") in URGENT_LEVELS):
            continue
        if queue == "waiting_for_info" and st != "Information needed":
            continue
        if queue == "needs_review" and st not in ("New", "In review"):
            continue
        if queue == "ready" and st not in ("Ready", "In progress"):
            continue

        if status and st != status:
            continue
        if urgency and str(r.get("urgency") or "") != urgency:
            continue
        if assigned_to is not None and assigned_to != "":
            if str(r.get("assigned_to") or "").lower() != assigned_to.lower():
                continue
        if search_term:
            haystack = " ".join(
                str(r.get(f) or "") for f in ("ref", "name", "need", "assigned_to", "status")
            ).lower()
            if search_term not in haystack:
                continue

        item = dict(r)
        item["overdue"] = _is_overdue(r, now_utc, overdue_hours)
        item["next_action"] = NEXT_ACTION_GUIDE.get(st, "Review case status.")
        item["permitted_transitions"] = _permitted_transitions_for_role(st, role)
        filtered.append(item)

    total = len(filtered)
    start = (page - 1) * page_size
    end = start + page_size
    page_items = filtered[start:end]

    return {
        "queue": queue,
        "counts": counts,
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": page_items,
    }


@router.get("/{rid}")
def get_case_detail(rid: int, request: Request) -> Dict[str, Any]:
    """Return full case detail, permitted transitions for caller's role, and audit history."""
    _, role = _actor_and_role(request)
    _require_permission(role, "view")

    m = _main()
    case_row = m.one("SELECT * FROM requests WHERE id=?", (rid,))
    if not case_row:
        raise HTTPException(status_code=404, detail="Case not found.")
    assessments = m.query(
        "SELECT * FROM request_assessments WHERE request_id=? ORDER BY id DESC", (rid,)
    )
    allocations = m.query(
        "SELECT a.*, i.name item_name, i.unit FROM fulfillment_allocations a "
        "JOIN inventory i ON i.id=a.item_id WHERE a.request_id=? ORDER BY a.id DESC",
        (rid,),
    )
    events = m.query(
        "SELECT * FROM fulfillment_events WHERE request_id=? ORDER BY id DESC", (rid,)
    )
    st = case_row.get("status") or "New"
    can_reopen = st in TERMINAL_STATUSES and "reopen" in ROLE_PERMISSIONS.get(role, set())
    return {
        "case": case_row,
        "next_action": NEXT_ACTION_GUIDE.get(st, "Review case status."),
        "permitted_transitions": _permitted_transitions_for_role(st, role),
        "can_reopen": can_reopen,
        "assessments": assessments,
        "allocations": allocations,
        "history": events,
    }


@router.post("/{rid}/transition")
def transition_case(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Server-side validated case state transition with role enforcement and audit trail."""
    _reject_ai_decision(payload)
    actor, role = _actor_and_role(request)

    target = str(payload.get("target_status") or "").strip()
    if target not in CASE_TRANSITIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown target status '{target}'.",
        )

    req_perm = TRANSITION_REQUIRED_PERMISSION.get(target, "review")
    _require_permission(role, req_perm)

    reason = _validate_reason(
        payload.get("reason"),
        required=(target in SENSITIVE_TRANSITION_TARGETS),
    )
    notes = str(payload.get("notes") or "").strip()
    if len(notes) > 2000:
        raise HTTPException(status_code=400, detail="Notes must be 2,000 characters or fewer.")

    m = _main()
    org_id = m._current_org_id.get() or m.DEFAULT_ORG_ID
    now = m.stamp()

    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        current = c.execute(
            "SELECT * FROM requests WHERE id=?" + (" FOR UPDATE" if m.DATABASE_URL else ""),
            (rid,),
        ).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Case not found.")

        cur_status = current["status"]
        if target == cur_status:
            raise HTTPException(status_code=409, detail=f"Case is already in '{cur_status}'.")
        if target not in CASE_TRANSITIONS.get(cur_status, set()):
            raise HTTPException(
                status_code=409,
                detail=f"Transition from '{cur_status}' to '{target}' is not permitted.",
            )

        if target == "Ready":
            assessment = c.execute(
                "SELECT result FROM request_assessments WHERE request_id=? ORDER BY id DESC LIMIT 1",
                (rid,),
            ).fetchone()
            if not assessment or assessment["result"] not in ("Approved", "Assessed"):
                raise HTTPException(
                    status_code=409,
                    detail="An approved or completed assessment is required before marking Ready.",
                )

        if target in ("Cancelled", "Declined"):
            c.execute(
                "UPDATE fulfillment_allocations SET status='Cancelled' WHERE request_id=? AND status='Reserved'",
                (rid,),
            )

        c.execute(
            "UPDATE requests SET status=?, updated_at=? WHERE id=?",
            (target, now, rid),
        )
        event_note = f"Status changed from {cur_status} to {target}."
        if reason:
            event_note += f" Reason: {reason}"
        if notes:
            event_note += f" Notes: {notes}"
        m._record_fulfillment_event(c, rid, "Case transition", event_note, actor, org_id)

    updated = m.one("SELECT * FROM requests WHERE id=?", (rid,))
    return {
        "case": updated,
        "transition": {
            "from_status": cur_status,
            "to_status": target,
            "actor": actor,
            "role": role,
            "reason": reason,
            "timestamp": now,
        },
        "next_action": NEXT_ACTION_GUIDE.get(target, "Review case status."),
    }


@router.post("/{rid}/assess")
def record_case_assessment(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Record a human-reviewed assessment decision with reason, actor, and timestamp."""
    _reject_ai_decision(payload)
    actor, role = _actor_and_role(request)

    decision = str(payload.get("decision") or payload.get("result") or "").strip()
    decision_map = {
        "Approved": ("approve", "Ready"),
        "Declined": ("decline", "Declined"),
        "Not eligible": ("decline", "Declined"),
        "Information needed": ("request_info", "Information needed"),
        "Follow-up required": ("request_info", "Information needed"),
        "Assessed": ("assess", "Assessed"),
    }
    if decision not in decision_map:
        raise HTTPException(
            status_code=400,
            detail="Decision must be Approved, Declined, Not eligible, Information needed, Follow-up required, or Assessed.",
        )

    req_perm, next_status = decision_map[decision]
    _require_permission(role, req_perm)

    reason = _validate_reason(
        payload.get("reason") or payload.get("notes"),
        required=(decision in ("Approved", "Declined", "Not eligible", "Information needed")),
    )
    notes = str(payload.get("notes") or "").strip()
    if len(notes) > 2000:
        raise HTTPException(status_code=400, detail="Assessment notes must be 2,000 characters or fewer.")

    m = _main()
    org_id = m._current_org_id.get() or m.DEFAULT_ORG_ID
    now = m.stamp()

    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        current = c.execute(
            "SELECT * FROM requests WHERE id=?" + (" FOR UPDATE" if m.DATABASE_URL else ""),
            (rid,),
        ).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Case not found.")
        cur_status = current["status"]
        if cur_status not in ("In review", "Assessed"):
            raise HTTPException(
                status_code=409,
                detail=f"Case must be in 'In review' or 'Assessed' to record an assessment (currently '{cur_status}').",
            )

        stored_notes = f"{reason}" + (f" | {notes}" if notes and notes != reason else "")
        c.execute(
            "INSERT INTO request_assessments(request_id,result,notes,assessed_by,created_at,org_id) VALUES(?,?,?,?,?,?)",
            (rid, decision, stored_notes, actor, now, org_id),
        )
        c.execute(
            "UPDATE requests SET status=?, updated_at=? WHERE id=?",
            (next_status, now, rid),
        )
        if next_status == "Declined":
            c.execute(
                "UPDATE fulfillment_allocations SET status='Cancelled' WHERE request_id=? AND status='Reserved'",
                (rid,),
            )
        m._record_fulfillment_event(
            c,
            rid,
            "Assessment decision",
            f"{decision} (from {cur_status} to {next_status}). Reason: {reason}",
            actor,
            org_id,
        )

    return {
        "case": m.one("SELECT * FROM requests WHERE id=?", (rid,)),
        "assessment": m.one(
            "SELECT * FROM request_assessments WHERE request_id=? ORDER BY id DESC LIMIT 1",
            (rid,),
        ),
        "next_action": NEXT_ACTION_GUIDE.get(next_status, "Review case status."),
    }


@router.post("/{rid}/assign")
def assign_case(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Assign an active staff member or volunteer to an open case."""
    actor, role = _actor_and_role(request)
    _require_permission(role, "assign")

    person_id = payload.get("person_id")
    if person_id not in (None, ""):
        try:
            person_id = int(person_id)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="A valid staff or volunteer ID is required.")
    else:
        person_id = None

    m = _main()
    org_id = m._current_org_id.get() or m.DEFAULT_ORG_ID
    now = m.stamp()

    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        current = c.execute(
            "SELECT * FROM requests WHERE id=?" + (" FOR UPDATE" if m.DATABASE_URL else ""),
            (rid,),
        ).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Case not found.")
        if current["status"] in TERMINAL_STATUSES:
            raise HTTPException(status_code=409, detail="Closed or terminal cases cannot be assigned.")

        assigned_name = ""
        if person_id is not None:
            person = c.execute(
                "SELECT id, name, status FROM people WHERE id=?", (person_id,)
            ).fetchone()
            if not person or person["status"] != "Active":
                raise HTTPException(status_code=400, detail="Choose an active staff member or volunteer.")
            assigned_name = person["name"]

        c.execute(
            "UPDATE requests SET assigned_to=?, updated_at=? WHERE id=?",
            (assigned_name, now, rid),
        )
        m._record_fulfillment_event(
            c,
            rid,
            "Case assigned",
            f"Assigned to {assigned_name}." if assigned_name else "Assignment cleared.",
            actor,
            org_id,
        )

    return {"case": m.one("SELECT * FROM requests WHERE id=?", (rid,))}


@router.post("/{rid}/reopen")
def reopen_case(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Auditable reopening of a Closed, Declined, Cancelled, or Fulfilled case."""
    _reject_ai_decision(payload)
    actor, role = _actor_and_role(request)
    _require_permission(role, "reopen")

    reason = _validate_reason(payload.get("reason"), required=True)
    m = _main()
    org_id = m._current_org_id.get() or m.DEFAULT_ORG_ID
    now = m.stamp()

    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        current = c.execute(
            "SELECT * FROM requests WHERE id=?" + (" FOR UPDATE" if m.DATABASE_URL else ""),
            (rid,),
        ).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Case not found.")
        cur_status = current["status"]
        if cur_status not in TERMINAL_STATUSES:
            raise HTTPException(
                status_code=409,
                detail=f"Only closed/terminal cases can be reopened (currently '{cur_status}').",
            )

        c.execute(
            "UPDATE requests SET status='In review', updated_at=? WHERE id=?",
            (now, rid),
        )
        m._record_fulfillment_event(
            c,
            rid,
            "Case reopened",
            f"Reopened from {cur_status} to In review. Reason: {reason}",
            actor,
            org_id,
        )

    return {
        "case": m.one("SELECT * FROM requests WHERE id=?", (rid,)),
        "reopened_from": cur_status,
        "actor": actor,
        "reason": reason,
        "timestamp": now,
    }


@router.post("/{rid}/request-info")
def request_case_info(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Request additional information from the household (transitions to Information needed)."""
    body = dict(payload)
    body["target_status"] = "Information needed"
    return transition_case(rid, body, request)


@router.post("/{rid}/approve")
def approve_case(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Human-only approval flow (transitions to Ready after assessment)."""
    body = dict(payload)
    body["target_status"] = "Ready"
    return transition_case(rid, body, request)


@router.post("/{rid}/decline")
def decline_case(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Human-only decline flow (transitions to Declined with required reason)."""
    body = dict(payload)
    body["target_status"] = "Declined"
    return transition_case(rid, body, request)


@router.post("/{rid}/fulfill")
def fulfill_case(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Record full or partial fulfillment (transitions to Fulfilled or Partially fulfilled)."""
    body = dict(payload)
    body["target_status"] = "Partially fulfilled" if bool(body.get("partial")) else "Fulfilled"
    return transition_case(rid, body, request)


@router.post("/{rid}/close")
def close_case(rid: int, payload: Dict[str, Any], request: Request) -> Dict[str, Any]:
    """Close a fulfilled or partially fulfilled case with required reason."""
    body = dict(payload)
    body["target_status"] = "Closed"
    return transition_case(rid, body, request)
