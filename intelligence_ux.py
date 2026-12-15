"""Harborlight Phase 6: Intelligence Engine, Operational Command Center & Accessible UX.

Covers:
- PR 31: Provider-independent AI Intelligence Engine (classification, item extraction,
         duplicate detection, demand forecasting, staff Q&A, deterministic fallback,
         provenance, auditability, and mandatory human-approval gate).
- PR 32: Role-aware Operational Command Center (admin, staff, volunteer, partner).
- PR 33 & PR 34: Coherent Harborlight Design System & WCAG-aligned Command Center UI.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from main import DEFAULT_ORG_ID, _current_org_id, connect, one, query, stamp

router = APIRouter(tags=["intelligence-ux"])

ALLOWED_ROLES = {"admin", "staff", "volunteer", "partner"}

_CATEGORY_RULES: dict[str, tuple[str, ...]] = {
    "Food": ("food", "groceries", "canned", "produce", "milk", "bread", "rice", "pasta", "pantry", "meal"),
    "Baby": ("diaper", "diapers", "formula", "wipes", "stroller", "crib", "infant", "baby"),
    "Clothing": ("coat", "jacket", "shirt", "pants", "shoes", "boots", "sweater", "socks", "clothing", "winter"),
    "Furniture": ("sofa", "couch", "table", "chair", "bed", "mattress", "dresser", "desk", "bookshelf"),
    "Electronics": ("laptop", "phone", "tablet", "monitor", "printer", "microwave", "toaster", "tv"),
    "Hygiene Supplies": ("soap", "shampoo", "toothpaste", "toothbrush", "sanitary", "pads", "hygiene", "towel"),
    "Household Goods": ("blanket", "sheets", "dishes", "pots", "pans", "utensils", "lamp", "kitchen"),
}

_CONDITION_RULES: dict[str, tuple[str, ...]] = {
    "New": ("brand new", "unopened", "sealed", "with tags", "new in box", "new"),
    "Needs Repair": ("broken", "torn", "damaged", "needs repair", "scratched", "missing part"),
    "Fair": ("used", "worn", "fair", "older", "minor wear"),
    "Good": ("gently used", "good", "clean", "working", "excellent", "like new"),
}

_AUTONOMOUS_DECISION_TERMS = (
    "auto-approve",
    "automatically approve",
    "decide eligibility",
    "deny beneficiary",
    "allocate without approval",
    "override staff",
)


class AIProvider(Protocol):
    """Provider-independent interface for Harborlight AI capabilities."""

    name: str
    model: str
    mode: str

    def classify_donation(self, text: str) -> dict[str, Any]: ...

    def answer_staff_question(self, question: str, context: dict[str, Any]) -> dict[str, Any]: ...


class DeterministicAIProvider:
    """Deterministic, auditable fallback provider that requires zero external API keys."""

    def __init__(self, model: str = "deterministic-rules-v1") -> None:
        self.name = "deterministic"
        self.model = model
        self.mode = "deterministic_fallback"

    def classify_donation(self, text: str) -> dict[str, Any]:
        lower = text.lower()
        scores: dict[str, int] = {}
        for cat, keywords in _CATEGORY_RULES.items():
            hits = sum(1 for kw in keywords if kw in lower)
            if hits:
                scores[cat] = hits

        if scores:
            category = max(scores, key=lambda k: scores[k])
            confidence = min(0.95, round(0.60 + 0.10 * scores[category], 2))
        else:
            category = "Household Goods"
            confidence = 0.45

        condition = "Good"
        for cond, keywords in _CONDITION_RULES.items():
            if any(kw in lower for kw in keywords):
                condition = cond
                break

        # Extract semicolon/newline-separated items with optional leading quantities
        raw_parts = [p.strip() for p in re.split(r"[;\n]+", text) if p.strip()]
        extracted_items: list[dict[str, Any]] = []
        for part in raw_parts[:10]:
            qty_match = re.match(r"^(\d+)\s*[xX]?\s+(.+)$", part)
            if qty_match:
                qty = max(1, min(1000, int(qty_match.group(1))))
                label = qty_match.group(2).strip()[:120]
            else:
                qty = 1
                label = part[:120]
            extracted_items.append({"item": label, "quantity": qty, "category": category, "condition": condition})

        per_item_est = {"Furniture": 120.0, "Electronics": 90.0, "Clothing": 20.0, "Baby": 25.0, "Food": 15.0}.get(
            category, 30.0
        )
        total_qty = sum(i["quantity"] for i in extracted_items) or 1
        est_value = round(per_item_est * total_qty, 2)

        return {
            "category": category,
            "condition": condition,
            "confidence": confidence,
            "extracted_items": extracted_items,
            "estimated_market_value_usd": est_value,
            "rationale": f"Matched category '{category}' ({scores.get(category, 0)} keyword hits) and condition '{condition}'.",
        }

    def answer_staff_question(self, question: str, context: dict[str, Any]) -> dict[str, Any]:
        q_lower = question.lower()
        if any(term in q_lower for term in _AUTONOMOUS_DECISION_TERMS):
            return {
                "answer": (
                    "Harborlight AI cannot autonomously approve eligibility, deny beneficiaries, or allocate "
                    "resources. I can summarize operational data and draft recommendations, but an authorized "
                    "staff member must review and approve all sensitive decisions."
                ),
                "refused_autonomous_decision": True,
                "citations": ["policy:human-in-the-loop-governance"],
            }

        open_reqs = context.get("open_requests", 0)
        urgent_reqs = context.get("urgent_requests", 0)
        low_stock = context.get("low_stock_items", [])
        pending_recs = context.get("pending_ai_recommendations", 0)

        parts: list[str] = []
        citations: list[str] = []
        if any(k in q_lower for k in ("inventory", "stock", "shortage", "low", "reorder")):
            if low_stock:
                names = ", ".join(f"{i['name']} ({i['quantity']} {i['unit']})" for i in low_stock[:5])
                parts.append(f"There are {len(low_stock)} low-stock item(s): {names}.")
            else:
                parts.append("All tracked inventory items are currently above their reorder thresholds.")
            citations.append("table:inventory")

        if any(k in q_lower for k in ("request", "urgent", "intake", "queue", "backlog")):
            parts.append(f"There are {open_reqs} open assistance request(s), including {urgent_reqs} marked urgent.")
            citations.append("table:requests")

        if any(k in q_lower for k in ("ai", "approval", "pending", "recommendation")):
            parts.append(f"There are {pending_recs} AI recommendation(s) awaiting human approval.")
            citations.append("table:ai_recommendations")

        if not parts:
            parts.append(
                f"Workspace snapshot: {open_reqs} open request(s) ({urgent_reqs} urgent), "
                f"{len(low_stock)} low-stock alert(s), and {pending_recs} pending AI recommendation(s)."
            )
            citations.extend(["table:requests", "table:inventory", "table:ai_recommendations"])

        return {
            "answer": " ".join(parts),
            "refused_autonomous_decision": False,
            "citations": citations,
        }


def get_ai_provider() -> AIProvider:
    """Return configured AI provider, always falling back safely to deterministic rules."""
    configured = (os.getenv("HARBORLIGHT_AI_PROVIDER") or "deterministic").strip().lower()
    model = (os.getenv("HARBORLIGHT_AI_MODEL") or "deterministic-rules-v1").strip()
    # Remote/local LLM adapters can be plugged in here when configured; default to deterministic fallback.
    if configured in ("deterministic", "", "fallback", "local", "remote"):
        return DeterministicAIProvider(model=model if configured == "deterministic" else f"{configured}-fallback:{model}")
    return DeterministicAIProvider(model="deterministic-rules-v1")


def _org_id() -> int:
    return _current_org_id.get() or DEFAULT_ORG_ID


def _actor(request: Request) -> str:
    return (getattr(request.state, "user", None) or {}).get("email", "local-development")


def _actor_role(request: Request, role_override: str | None = None) -> str:
    if role_override and role_override.strip().lower() in ALLOWED_ROLES:
        return role_override.strip().lower()
    user = getattr(request.state, "user", None) or {}
    role = str(user.get("role") or "admin").strip().lower()
    return role if role in ALLOWED_ROLES else "staff"


def ensure_intelligence_tables() -> None:
    with connect() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS ai_recommendations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                organization_id INTEGER NOT NULL,
                recommendation_type TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                input_summary TEXT NOT NULL,
                output_json TEXT NOT NULL,
                requires_human_approval INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending',
                created_by TEXT NOT NULL,
                decided_by TEXT NOT NULL DEFAULT '',
                decision_notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                decided_at TEXT NOT NULL DEFAULT ''
            )"""
        )


def _record_recommendation(
    org_id: int,
    rec_type: str,
    provider: AIProvider,
    input_summary: str,
    output: dict[str, Any],
    actor: str,
) -> int:
    ensure_intelligence_tables()
    now = stamp()
    with connect() as c:
        cur = c.execute(
            """INSERT INTO ai_recommendations (
                organization_id, recommendation_type, provider, model, input_summary,
                output_json, requires_human_approval, status, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, 'pending', ?, ?)""",
            (org_id, rec_type, provider.name, provider.model, input_summary[:300], json.dumps(output), actor, now),
        )
        return int(cur.lastrowid)


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{2,}", text.lower()) if t not in {"the", "and", "for", "with", "from"}}


@router.get("/api/intelligence/status")
def intelligence_status() -> dict[str, Any]:
    provider = get_ai_provider()
    return {
        "provider": provider.name,
        "model": provider.model,
        "mode": provider.mode,
        "deterministic_fallback_enabled": True,
        "human_approval_required": True,
        "autonomous_decisions_blocked": True,
        "capabilities": [
            "donation_classification",
            "item_extraction",
            "duplicate_detection",
            "demand_forecasting",
            "staff_qa",
        ],
    }


@router.post("/api/intelligence/classify-donation")
def classify_donation(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    description = str(payload.get("description") or "").strip()
    if len(description) < 3:
        raise HTTPException(400, "Donation description must be at least 3 characters.")
    if payload.get("auto_apply") is True:
        raise HTTPException(403, "AI recommendations cannot be auto-applied; human approval is required.")

    provider = get_ai_provider()
    result = provider.classify_donation(description)
    org_id = _org_id()
    rec_id = _record_recommendation(org_id, "donation_classification", provider, description, result, _actor(request))

    return {
        "recommendation_id": rec_id,
        "requires_human_approval": True,
        "status": "pending",
        "provenance": {"provider": provider.name, "model": provider.model, "mode": provider.mode},
        "classification": result,
    }


@router.post("/api/intelligence/detect-duplicates")
def detect_duplicates(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    candidate_text = str(payload.get("text") or "").strip()
    threshold = float(payload.get("threshold", 0.35))
    if len(candidate_text) < 3:
        raise HTTPException(400, "Candidate text must be at least 3 characters.")

    cand_tokens = _tokenize(candidate_text)
    org_id = _org_id()
    rows = query(
        "SELECT id, ref, household, need, urgency, status, notes FROM requests WHERE org_id=? ORDER BY id DESC LIMIT 100",
        (org_id,),
    )

    matches: list[dict[str, Any]] = []
    for row in rows:
        haystack = f"{row.get('need', '')} {row.get('notes', '')} {row.get('ref', '')}"
        row_tokens = _tokenize(haystack)
        if not cand_tokens or not row_tokens:
            continue
        union = cand_tokens | row_tokens
        similarity = round(len(cand_tokens & row_tokens) / len(union), 3) if union else 0.0
        if similarity >= threshold:
            matches.append(
                {
                    "request_id": row["id"],
                    "ref": row["ref"],
                    "need": row["need"],
                    "status": row["status"],
                    "similarity": similarity,
                }
            )

    matches.sort(key=lambda m: m["similarity"], reverse=True)
    provider = get_ai_provider()
    result = {"candidate_count": len(matches), "matches": matches[:10], "threshold": threshold}
    rec_id = _record_recommendation(org_id, "duplicate_detection", provider, candidate_text, result, _actor(request))

    return {
        "recommendation_id": rec_id,
        "requires_human_approval": True,
        "status": "pending",
        "provenance": {"provider": provider.name, "model": provider.model, "mode": provider.mode},
        **result,
    }


@router.post("/api/intelligence/forecast-demand")
def forecast_demand(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    horizon_days = int(payload.get("horizon_days", 14))
    if horizon_days < 1 or horizon_days > 90:
        raise HTTPException(400, "horizon_days must be between 1 and 90.")

    org_id = _org_id()
    inv_rows = query(
        "SELECT id, name, category, quantity, reorder_at, unit FROM inventory WHERE org_id=? ORDER BY id",
        (org_id,),
    )
    open_reqs = query(
        "SELECT need, household, urgency FROM requests WHERE org_id=? AND status NOT IN ('Fulfilled','Closed','Cancelled')",
        (org_id,),
    )

    demand_by_cat: dict[str, int] = {}
    for req in open_reqs:
        cat = str(req.get("need") or "Other").strip().lower()
        weight = 2 if str(req.get("urgency") or "").lower() == "urgent" else 1
        demand_by_cat[cat] = demand_by_cat.get(cat, 0) + max(1, int(req.get("household") or 1)) * weight

    scale = max(1.0, horizon_days / 14.0)
    forecasts: list[dict[str, Any]] = []
    for item in inv_rows:
        cat_lower = str(item.get("category") or "").lower()
        base_demand = demand_by_cat.get(cat_lower, 0)
        projected_demand = int(round(base_demand * scale))
        qty = int(item.get("quantity") or 0)
        reorder = int(item.get("reorder_at") or 0)
        shortfall = max(0, projected_demand - qty)
        restock_recommended = max(shortfall, max(0, reorder - qty))
        risk = "high" if shortfall > 0 or qty <= reorder else "low"
        forecasts.append(
            {
                "item_id": item["id"],
                "name": item["name"],
                "category": item["category"],
                "current_quantity": qty,
                "reorder_level": reorder,
                "projected_demand": projected_demand,
                "projected_shortfall": shortfall,
                "recommended_restock": restock_recommended,
                "risk": risk,
            }
        )

    provider = get_ai_provider()
    result = {"horizon_days": horizon_days, "forecasts": forecasts}
    rec_id = _record_recommendation(
        org_id, "demand_forecast", provider, f"Forecast {horizon_days} days", result, _actor(request)
    )
    return {
        "recommendation_id": rec_id,
        "requires_human_approval": True,
        "status": "pending",
        "provenance": {"provider": provider.name, "model": provider.model, "mode": provider.mode},
        **result,
    }


@router.post("/api/intelligence/staff-qa")
def staff_qa(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    question = str(payload.get("question") or "").strip()
    if len(question) < 3:
        raise HTTPException(400, "Question must be at least 3 characters.")

    org_id = _org_id()
    ensure_intelligence_tables()
    open_req_row = one(
        "SELECT COUNT(*) AS cnt FROM requests WHERE org_id=? AND status NOT IN ('Fulfilled','Closed','Cancelled')",
        (org_id,),
    )
    urgent_req_row = one(
        "SELECT COUNT(*) AS cnt FROM requests WHERE org_id=? AND urgency='Urgent' AND status NOT IN ('Fulfilled','Closed','Cancelled')",
        (org_id,),
    )
    low_stock = query(
        "SELECT id, name, quantity, reorder_at, unit FROM inventory WHERE org_id=? AND quantity <= reorder_at ORDER BY quantity ASC",
        (org_id,),
    )
    pending_ai = one(
        "SELECT COUNT(*) AS cnt FROM ai_recommendations WHERE organization_id=? AND status='pending'",
        (org_id,),
    )

    context = {
        "open_requests": int((open_req_row or {}).get("cnt", 0)),
        "urgent_requests": int((urgent_req_row or {}).get("cnt", 0)),
        "low_stock_items": low_stock,
        "pending_ai_recommendations": int((pending_ai or {}).get("cnt", 0)),
    }
    provider = get_ai_provider()
    reply = provider.answer_staff_question(question, context)
    rec_id = _record_recommendation(org_id, "staff_qa", provider, question, reply, _actor(request))

    return {
        "recommendation_id": rec_id,
        "requires_human_approval": True,
        "provenance": {"provider": provider.name, "model": provider.model, "mode": provider.mode},
        **reply,
    }


@router.get("/api/intelligence/recommendations")
def list_recommendations(status: str | None = Query(default=None)) -> dict[str, Any]:
    ensure_intelligence_tables()
    org_id = _org_id()
    if status:
        rows = query(
            "SELECT * FROM ai_recommendations WHERE organization_id=? AND status=? ORDER BY id DESC LIMIT 50",
            (org_id, status),
        )
    else:
        rows = query(
            "SELECT * FROM ai_recommendations WHERE organization_id=? ORDER BY id DESC LIMIT 50",
            (org_id,),
        )
    for row in rows:
        try:
            row["output"] = json.loads(row.pop("output_json", "{}"))
        except json.JSONDecodeError:
            row["output"] = {}
    return {"recommendations": rows}


@router.post("/api/intelligence/recommendations/{rec_id}/decide")
def decide_recommendation(rec_id: int, payload: dict[str, Any], request: Request) -> dict[str, Any]:
    ensure_intelligence_tables()
    decision = str(payload.get("decision") or "").strip().lower()
    if decision not in ("approved", "rejected"):
        raise HTTPException(400, "Decision must be 'approved' or 'rejected'.")
    notes = str(payload.get("notes") or "").strip()[:500]
    org_id = _org_id()
    existing = one(
        "SELECT id, status FROM ai_recommendations WHERE id=? AND organization_id=?",
        (rec_id, org_id),
    )
    if not existing:
        raise HTTPException(404, "Recommendation not found.")
    if existing["status"] != "pending":
        raise HTTPException(409, f"Recommendation already decided ({existing['status']}).")

    now = stamp()
    actor = _actor(request)
    with connect() as c:
        c.execute(
            """UPDATE ai_recommendations
               SET status=?, decided_by=?, decision_notes=?, decided_at=?
               WHERE id=? AND organization_id=?""",
            (decision, actor, notes, now, rec_id, org_id),
        )
    return {
        "ok": True,
        "recommendation_id": rec_id,
        "status": decision,
        "decided_by": actor,
        "decided_at": now,
    }


@router.get("/api/command-center/summary")
def command_center_summary(request: Request, role: str | None = Query(default=None)) -> dict[str, Any]:
    """Role-aware operational command center payload (PR 32)."""
    ensure_intelligence_tables()
    org_id = _org_id()
    active_role = _actor_role(request, role_override=role)

    open_requests = query(
        """SELECT id, ref, need, urgency, status, household, created_at
           FROM requests
           WHERE org_id=? AND status NOT IN ('Fulfilled','Closed','Cancelled')
           ORDER BY CASE WHEN urgency='Urgent' THEN 0 ELSE 1 END, id DESC
           LIMIT 20""",
        (org_id,),
    )
    low_stock = query(
        """SELECT id, name, category, quantity, reorder_at, unit
           FROM inventory
           WHERE org_id=? AND quantity <= reorder_at
           ORDER BY quantity ASC
           LIMIT 20""",
        (org_id,),
    )
    pending_ai = query(
        """SELECT id, recommendation_type, provider, input_summary, created_at
           FROM ai_recommendations
           WHERE organization_id=? AND status='pending'
           ORDER BY id DESC
           LIMIT 15""",
        (org_id,),
    )

    role_modules: dict[str, list[str]] = {
        "admin": ["urgent_queue", "inventory_alerts", "ai_approvals", "integration_health", "governance"],
        "staff": ["urgent_queue", "inventory_alerts", "ai_approvals", "fulfillment"],
        "volunteer": ["pickup_assignments", "shift_schedule"],
        "partner": ["shared_offers", "transfer_requests"],
    }

    return {
        "organization_id": org_id,
        "role": active_role,
        "visible_modules": role_modules.get(active_role, role_modules["staff"]),
        "metrics": {
            "open_requests": len(open_requests),
            "urgent_requests": sum(1 for r in open_requests if str(r.get("urgency", "")).lower() == "urgent"),
            "low_stock_alerts": len(low_stock),
            "pending_ai_approvals": len(pending_ai),
        },
        "queues": {
            "actionable_requests": open_requests if active_role in ("admin", "staff") else [],
            "inventory_alerts": low_stock if active_role in ("admin", "staff") else [],
            "pending_ai_recommendations": pending_ai if active_role in ("admin", "staff") else [],
        },
        "human_approval_policy": "All AI recommendations require explicit staff approval before state changes.",
    }


_COMMAND_CENTER_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harborlight | Operational Command Center</title>
  <style>
    :root {
      --navy: #0F2942;
      --amber: #D97706;
      --green: #15803D;
      --paper: #F8FAFC;
      --card: #FFFFFF;
      --border: #E2E8F0;
      --text: #0F172A;
      --muted: #475569;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, -apple-system, "Segoe UI", sans-serif;
      background: var(--paper);
      color: var(--text);
      line-height: 1.5;
    }
    .skip-link {
      position: absolute; left: -999px; top: 8px;
      background: var(--navy); color: #fff; padding: 8px 14px; border-radius: 6px;
    }
    .skip-link:focus { left: 12px; z-index: 100; }
    header[role="banner"] {
      background: var(--navy); color: #fff; padding: 16px 24px;
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
    }
    header h1 { margin: 0; font-size: 1.25rem; }
    nav[aria-label="Command center navigation"] a {
      color: #E2E8F0; text-decoration: none; margin-left: 16px; font-weight: 500;
    }
    nav[aria-label="Command center navigation"] a:focus-visible,
    button:focus-visible, select:focus-visible, textarea:focus-visible {
      outline: 3px solid var(--amber); outline-offset: 2px;
    }
    main { max-width: 1200px; margin: 0 auto; padding: 24px; }
    .banner {
      background: #FEF3C7; border: 1px solid var(--amber); color: #78350F;
      padding: 12px 16px; border-radius: 8px; margin-bottom: 20px; font-size: 0.95rem;
    }
    .grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px;
      margin-bottom: 24px;
    }
    .card {
      background: var(--card); border: 1px solid var(--border); border-radius: 10px;
      padding: 16px; box-shadow: 0 1px 2px rgba(15, 41, 66, 0.05);
    }
    .kpi { font-size: 1.75rem; font-weight: 700; font-variant-numeric: tabular-nums; color: var(--navy); }
    .kpi-label { color: var(--muted); font-size: 0.875rem; }
    .panel-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 20px; }
    label { display: block; font-weight: 600; margin-bottom: 6px; }
    textarea, select {
      width: 100%; padding: 10px; border: 1px solid var(--border); border-radius: 6px;
      font: inherit; margin-bottom: 12px;
    }
    button {
      background: var(--navy); color: #fff; border: 0; border-radius: 6px;
      padding: 10px 16px; font: inherit; font-weight: 600; cursor: pointer;
    }
    button.approve { background: var(--green); }
    pre {
      background: #F1F5F9; padding: 12px; border-radius: 6px; overflow-x: auto; font-size: 0.85rem;
    }
  </style>
</head>
<body>
  <a class="skip-link" href="#command-main">Skip to command center content</a>
  <header role="banner">
    <h1>Harborlight Operational Command Center</h1>
    <nav aria-label="Command center navigation">
      <a href="/">Main Workspace</a>
      <a href="/command-center" aria-current="page">Command Center</a>
    </nav>
  </header>
  <main id="command-main" tabindex="-1">
    <div class="banner" role="note">
      <strong>Human-in-the-Loop Governance:</strong> AI recommendations are advisory only. Authorized staff must review and approve every sensitive decision.
    </div>
    <section aria-labelledby="role-heading" class="card" style="margin-bottom:20px;">
      <h2 id="role-heading" style="margin-top:0;">Role-Aware View</h2>
      <label for="role-select">Active operational role</label>
      <select id="role-select" aria-label="Select operational role">
        <option value="admin">Administrator</option>
        <option value="staff">Operations Staff</option>
        <option value="volunteer">Volunteer</option>
        <option value="partner">External Partner</option>
      </select>
      <div id="live-status" role="status" aria-live="polite" class="kpi-label">Ready.</div>
    </section>
    <section aria-label="Operational KPIs" class="grid">
      <div class="card"><div class="kpi" id="kpi-open">0</div><div class="kpi-label">Open Requests</div></div>
      <div class="card"><div class="kpi" id="kpi-urgent">0</div><div class="kpi-label">Urgent Queue</div></div>
      <div class="card"><div class="kpi" id="kpi-low">0</div><div class="kpi-label">Low-Stock Alerts</div></div>
      <div class="card"><div class="kpi" id="kpi-ai">0</div><div class="kpi-label">Pending AI Approvals</div></div>
    </section>
    <section class="panel-grid" aria-label="Intelligence tools">
      <div class="card">
        <h2 style="margin-top:0;">Donation Classifier</h2>
        <label for="donation-input">Describe donated items</label>
        <textarea id="donation-input" rows="3" placeholder="e.g. 4 winter coats, gently used; 2 boxes canned soup"></textarea>
        <button id="classify-btn" type="button">Classify Donation</button>
        <pre id="classify-out" aria-live="polite">Awaiting input.</pre>
      </div>
      <div class="card">
        <h2 style="margin-top:0;">Staff Operations Q&amp;A</h2>
        <label for="qa-input">Ask about queues or inventory</label>
        <textarea id="qa-input" rows="3" placeholder="e.g. Which inventory items are low right now?"></textarea>
        <button id="qa-btn" type="button">Ask Assistant</button>
        <pre id="qa-out" aria-live="polite">Awaiting question.</pre>
      </div>
    </section>
  </main>
  <script>
    async function loadSummary() {
      const role = document.getElementById("role-select").value;
      const res = await fetch(`/api/command-center/summary?role=${encodeURIComponent(role)}`);
      if (!res.ok) return;
      const data = await res.json();
      document.getElementById("kpi-open").textContent = data.metrics.open_requests;
      document.getElementById("kpi-urgent").textContent = data.metrics.urgent_requests;
      document.getElementById("kpi-low").textContent = data.metrics.low_stock_alerts;
      document.getElementById("kpi-ai").textContent = data.metrics.pending_ai_approvals;
      document.getElementById("live-status").textContent = `Loaded ${data.role} workspace (${data.visible_modules.join(", ")}).`;
    }
    document.getElementById("role-select").addEventListener("change", loadSummary);
    document.getElementById("classify-btn").addEventListener("click", async () => {
      const description = document.getElementById("donation-input").value;
      const res = await fetch("/api/intelligence/classify-donation", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({description})
      });
      document.getElementById("classify-out").textContent = JSON.stringify(await res.json(), null, 2);
      loadSummary();
    });
    document.getElementById("qa-btn").addEventListener("click", async () => {
      const question = document.getElementById("qa-input").value;
      const res = await fetch("/api/intelligence/staff-qa", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({question})
      });
      document.getElementById("qa-out").textContent = JSON.stringify(await res.json(), null, 2);
      loadSummary();
    });
    loadSummary();
  </script>
</body>
</html>
"""


@router.get("/command-center", response_class=HTMLResponse)
def command_center_page() -> HTMLResponse:
    """Serve the accessible Operational Command Center & AI Intelligence UI."""
    return HTMLResponse(content=_COMMAND_CENTER_HTML)
