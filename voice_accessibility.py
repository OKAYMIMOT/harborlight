"""Harborlight Voice-First Adaptive Accessibility Engine (VA-00 through VA-11).

Implements:
- Safe-by-default per-tenant feature flags & kill switches (no unapproved external egress).
- Per-user presentation preferences (guidance level, text size, readback, language, reduced motion, pause tolerance).
- Explicit allowlisted Workflow Registry (13 canonical workflows; Section 11 camera+voice explicitly excluded).
- Deterministic speech-to-form parser (numbers, units, date label types & precision, multi-lot splitting,
  spoken corrections, Spanish/English support, tenant vocabulary aliases, prompt-injection defense).
- Expiring, revision-checked, idempotent voice drafts (zero business writes before explicit confirmation).
- Multi-item inventory counting sessions with event_id deduplication and incremental correction math.
- Canonical write delegation to St. Joseph's / Harborlight core handlers with live role re-verification.
- Aggregate zero-PII telemetry & pilot measurement endpoints.
"""
from __future__ import annotations

import difflib
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ai_operations import detect_and_sanitize_injection, minimize_pii_for_provider
from smart_workflows import CA_ZIP_LOOKUP
from st_josephs_ops import (
    ROLE_PERMISSIONS,
    DeliveryStatusUpdateRequest,
    ExpenseCreateRequest,
    GiveGeneralBagsRequest,
    HouseholdCreateRequest,
    InventoryReceiveRequest,
    NeighborPickupRequest,
    PackageBatchRequest,
    PantryNeedRequest,
    VisitCreateRequest,
    _actor,
    _audit,
    _driver_identities,
    _m,
    _now_iso,
    _org_id,
    _require_permission,
    _resolve_role,
    create_expense,
    create_household,
    create_package_batch,
    create_visit,
    ensure_st_josephs_tables,
    give_general_household_bags,
    receive_inventory,
    record_neighbor_pickup,
    update_delivery_status,
    upsert_pantry_need,
)

router = APIRouter(prefix="/api/voice", tags=["voice-accessibility"])

SCHEMA_VERSION = "2026.12.va1"
DRAFT_TTL_MINUTES = 15
SESSION_TTL_MINUTES = 45

SUPPORTED_LOCALES: Dict[str, Dict[str, Any]] = {
    "en-US": {"label": "English (US)", "date_order": "MDY", "measurement": "imperial", "currency": "USD"},
    "en-GB": {"label": "English (UK)", "date_order": "DMY", "measurement": "metric", "currency": "GBP"},
    "es-US": {"label": "Español (EE. UU.)", "date_order": "MDY", "measurement": "imperial", "currency": "USD"},
    "es-MX": {"label": "Español (México)", "date_order": "DMY", "measurement": "metric", "currency": "MXN"},
}

GUIDANCE_LEVELS = ("independent", "assisted", "guided")
TEXT_SIZES = ("standard", "large", "extra_large")

# ---------------------------------------------------------------------------
# Explicit Allowlisted Workflow Registry (FormRegistry)
# ---------------------------------------------------------------------------

WORKFLOW_REGISTRY: Dict[str, Dict[str, Any]] = {
    "returning_checkin": {
        "workflow_id": "returning_checkin",
        "title": "Check In Returning Household",
        "short_label": "Check In Neighbor",
        "route": "#households",
        "required_permissions": ["households:read", "visits:write"],
        "required_fields": ["household_id", "individuals_served", "bag_quantity"],
        "optional_fields": ["household_name", "representative_name", "update_permanent_size", "package_type", "notes"],
        "sensitive_fields": ["household_name", "representative_name"],
        "confirm_label": "Confirm Check-In & Bags",
        "example_prompt": "Check in the Johnson family. Four people today and two bags.",
        "guided_steps": [
            {"field": "household_id", "prompt": "Say the family's name to find their record."},
            {"field": "individuals_served", "prompt": "How many people are being served today?"},
            {"field": "bag_quantity", "prompt": "How many bags are they receiving?"},
        ],
    },
    "new_household": {
        "workflow_id": "new_household",
        "title": "Register New Household",
        "short_label": "New Household",
        "route": "#households",
        "required_permissions": ["households:write"],
        "required_fields": ["primary_contact", "county", "zip_code", "household_size"],
        "optional_fields": ["city", "contact_info", "notes", "allow_duplicate"],
        "sensitive_fields": ["primary_contact", "contact_info"],
        "confirm_label": "Register Household",
        "example_prompt": "New household Mary Anderson, Big Bear City, San Bernardino County, ZIP 92314, three people.",
        "guided_steps": [
            {"field": "primary_contact", "prompt": "What is the neighbor's full name?"},
            {"field": "household_size", "prompt": "How many people live in this household?"},
            {"field": "zip_code", "prompt": "What is their ZIP or postal code?"},
            {"field": "county", "prompt": "Which county do they live in?"},
        ],
    },
    "inventory_count": {
        "workflow_id": "inventory_count",
        "title": "Physical Inventory Count",
        "short_label": "Count Stock",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["item_name", "quantity", "unit"],
        "optional_fields": ["date_label_type", "date_value", "date_precision", "printed_date_text", "storage_location", "lots"],
        "sensitive_fields": [],
        "confirm_label": "Reconcile Stock Count",
        "example_prompt": "Counted 36 cans of green beans, best by September 12, 2027.",
        "guided_steps": [
            {"field": "item_name", "prompt": "Which food item are you counting?"},
            {"field": "quantity", "prompt": "How many did you count?"},
            {"field": "unit", "prompt": "What unit is it in (cans, boxes, pounds)?"},
            {"field": "date_value", "prompt": "What date is printed on the label, if any?"},
        ],
    },
    "inventory_receive": {
        "workflow_id": "inventory_receive",
        "title": "Receive Food Into Inventory",
        "short_label": "Receive Food",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["item_name", "quantity", "unit"],
        "optional_fields": ["donor_or_vendor", "source_type", "date_label_type", "date_value", "date_precision", "printed_date_text", "storage_location", "category", "lots"],
        "sensitive_fields": [],
        "confirm_label": "Confirm Food Receipt",
        "example_prompt": "Received 18 cans of corn, best by October 3, 2027.",
        "guided_steps": [
            {"field": "item_name", "prompt": "What food item was received?"},
            {"field": "quantity", "prompt": "How many were received?"},
            {"field": "unit", "prompt": "What unit (cans, pounds, boxes)?"},
            {"field": "donor_or_vendor", "prompt": "Who donated or supplied this food?"},
        ],
    },
    "inventory_distribute": {
        "workflow_id": "inventory_distribute",
        "title": "Distribute Food / Bags",
        "short_label": "Give Bags",
        "route": "#distribution",
        "required_permissions": ["visits:write"],
        "required_fields": ["bag_quantity"],
        "optional_fields": ["household_id", "household_name", "package_type", "individuals_served", "item_name", "quantity", "unit"],
        "sensitive_fields": ["household_name"],
        "confirm_label": "Confirm Distribution",
        "example_prompt": "Give two regular bags to the Johnson family.",
        "guided_steps": [
            {"field": "household_name", "prompt": "Which household is receiving the food?"},
            {"field": "bag_quantity", "prompt": "How many bags are you giving out?"},
        ],
    },
    "counting_session": {
        "workflow_id": "counting_session",
        "title": "Multi-Item Counting Session",
        "short_label": "Count Session",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["lines"],
        "optional_fields": ["storage_location"],
        "sensitive_fields": [],
        "confirm_label": "Confirm All Counted Items",
        "example_prompt": "20 cans of peas best by Jan 2028; another six same date.",
        "guided_steps": [
            {"field": "lines", "prompt": "Speak each item, count, unit, and date. Say 'actually...' to fix the last count."},
        ],
    },
    "donation_record": {
        "workflow_id": "donation_record",
        "title": "Record Food Donation",
        "short_label": "Record Donation",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["item_name", "quantity", "unit", "donor_or_vendor"],
        "optional_fields": ["date_label_type", "date_value", "date_precision", "storage_location", "category"],
        "sensitive_fields": [],
        "confirm_label": "Save Donation Receipt",
        "example_prompt": "Received 50 pounds of rice from Vons.",
        "guided_steps": [
            {"field": "donor_or_vendor", "prompt": "Who donated this food?"},
            {"field": "item_name", "prompt": "What item was donated?"},
            {"field": "quantity", "prompt": "How much was donated?"},
        ],
    },
    "bag_preparation": {
        "workflow_id": "bag_preparation",
        "title": "Record Bag Preparation",
        "short_label": "Prep Bags",
        "route": "#distribution",
        "required_permissions": ["packages:write"],
        "required_fields": ["prepared_qty"],
        "optional_fields": ["package_type"],
        "sensitive_fields": [],
        "confirm_label": "Save Prepared Bags",
        "example_prompt": "Prepared 40 general bags.",
        "guided_steps": [
            {"field": "prepared_qty", "prompt": "How many bags were prepared?"},
            {"field": "package_type", "prompt": "What type of bag (Standard Household Bag, Senior Bag)?"},
        ],
    },
    "volunteer_shift": {
        "workflow_id": "volunteer_shift",
        "title": "Volunteer Shift Check-In / Out",
        "short_label": "My Shift",
        "route": "#volunteers",
        "required_permissions": ["home:read"],
        "required_fields": ["shift_action"],
        "optional_fields": ["shift_id", "shift_label"],
        "sensitive_fields": [],
        "confirm_label": "Confirm Shift Update",
        "example_prompt": "I'm here for my morning shift.",
        "guided_steps": [
            {"field": "shift_action", "prompt": "Are you checking in or checking out of your shift?"},
        ],
    },
    "assigned_delivery": {
        "workflow_id": "assigned_delivery",
        "title": "Update My Assigned Delivery",
        "short_label": "My Delivery",
        "route": "#volunteers",
        "required_permissions": ["deliveries:update"],
        "required_fields": ["delivery_id", "status"],
        "optional_fields": ["issue_note"],
        "sensitive_fields": ["delivery_address"],
        "confirm_label": "Update Delivery Status",
        "example_prompt": "Mark my current delivery completed.",
        "guided_steps": [
            {"field": "delivery_id", "prompt": "Select your assigned delivery stop."},
            {"field": "status", "prompt": "What is the new status (Out for Delivery, Delivered, Unable to Deliver)?"},
        ],
    },
    "admin_expense": {
        "workflow_id": "admin_expense",
        "title": "Record Pantry Expense",
        "short_label": "Log Expense",
        "route": "#reports",
        "required_permissions": ["expenses:write"],
        "required_fields": ["amount", "category", "vendor"],
        "optional_fields": ["purchase_date", "purpose", "no_receipt_reason", "receipt_ref"],
        "sensitive_fields": [],
        "confirm_label": "Save Expense",
        "example_prompt": "Spent 85 dollars on canned vegetables at Smart and Final.",
        "guided_steps": [
            {"field": "amount", "prompt": "How much was spent?"},
            {"field": "category", "prompt": "What expense category is this?"},
            {"field": "vendor", "prompt": "Which store or vendor was paid?"},
        ],
    },
    "pantry_needs": {
        "workflow_id": "pantry_needs",
        "title": "Update Pantry Needs List",
        "short_label": "Needs List",
        "route": "#inventory",
        "required_permissions": ["needs:write"],
        "required_fields": ["items"],
        "optional_fields": ["priority", "target_quantity"],
        "sensitive_fields": [],
        "confirm_label": "Add to Needs List",
        "example_prompt": "Add pasta and cereal to our needs list.",
        "guided_steps": [
            {"field": "items", "prompt": "Which items should be added to the pantry needs list?"},
        ],
    },
    "operational_help": {
        "workflow_id": "operational_help",
        "title": "Pantry Help & Navigation",
        "short_label": "Help",
        "route": "#home",
        "required_permissions": ["home:read"],
        "required_fields": [],
        "optional_fields": ["target_view", "topic"],
        "sensitive_fields": [],
        "confirm_label": "Go There",
        "example_prompt": "Take me to donations.",
        "guided_steps": [],
    },
}

# Explicit Section 11 camera+voice blocklist
CAMERA_VOICE_PATTERNS = re.compile(
    r"\b(camera\s+and\s+voice|voice\s+and\s+camera|scan\s+with\s+voice|photo\s+plus\s+voice|take\s+a\s+photo\s+and\s+say|snap\s+and\s+speak)\b",
    re.I,
)

# ---------------------------------------------------------------------------
# Database Table Setup (Additive, SQLite + PostgreSQL Production-Safe)
# ---------------------------------------------------------------------------

# Tenant-scoped in-memory fallbacks used ONLY when running in production
# before additive `va_*` tables are applied by the migration role.
_VA_MEM_FLAGS: Dict[int, Dict[str, Any]] = {}
_VA_MEM_PREFS: Dict[Tuple[int, str], Dict[str, Any]] = {}
_VA_MEM_DRAFTS: Dict[str, Dict[str, Any]] = {}
_VA_MEM_SESSIONS: Dict[str, Dict[str, Any]] = {}
_VA_MEM_LINES: Dict[str, List[Dict[str, Any]]] = {}
_VA_MEM_ALIASES: Dict[int, List[Dict[str, Any]]] = {}
_VA_MEM_TELEMETRY: Dict[int, List[Dict[str, Any]]] = {}


def _va_tables_ready() -> bool:
    """Check in an isolated connection whether additive va_* tables exist (never aborts caller's PG tx)."""
    m = _m()
    try:
        with m.connect() as c:
            c.execute("SELECT 1 FROM va_voice_drafts LIMIT 1").fetchone()
            return True
    except Exception:
        return False


def ensure_voice_tables() -> None:
    m = _m()
    if getattr(m, "APP_ENV", "") == "production":
        # Schema ownership belongs to the migration role, not the HTTP runtime.
        return
    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS va_feature_flags (
                org_id INTEGER PRIMARY KEY,
                voice_enabled INTEGER NOT NULL DEFAULT 1,
                external_speech_provider_enabled INTEGER NOT NULL DEFAULT 0,
                external_llm_enabled INTEGER NOT NULL DEFAULT 0,
                approved_speech_provider TEXT NOT NULL DEFAULT 'browser_local_unverified_pii_blocked',
                approved_data_classes_json TEXT NOT NULL DEFAULT '["operational_non_pii","fictional_pilot"]',
                allowed_workflows_json TEXT NOT NULL DEFAULT '[]',
                updated_by TEXT NOT NULL DEFAULT 'system',
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS va_user_preferences (
                id INTEGER PRIMARY KEY,
                org_id INTEGER NOT NULL,
                user_email TEXT NOT NULL,
                guidance_level TEXT NOT NULL DEFAULT 'assisted',
                text_size TEXT NOT NULL DEFAULT 'standard',
                spoken_readback_enabled INTEGER NOT NULL DEFAULT 0,
                private_readback_allowed INTEGER NOT NULL DEFAULT 0,
                language TEXT NOT NULL DEFAULT 'en-US',
                reduced_motion INTEGER NOT NULL DEFAULT 0,
                voice_enabled INTEGER NOT NULL DEFAULT 1,
                pause_tolerance_ms INTEGER NOT NULL DEFAULT 2500,
                contextual_help_enabled INTEGER NOT NULL DEFAULT 1,
                difficulty_prompts_enabled INTEGER NOT NULL DEFAULT 1,
                consent_version TEXT NOT NULL DEFAULT '',
                consent_granted_at TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(org_id, user_email)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS va_voice_drafts (
                draft_id TEXT PRIMARY KEY,
                org_id INTEGER NOT NULL,
                user_email TEXT NOT NULL,
                workflow_id TEXT NOT NULL,
                schema_version TEXT NOT NULL,
                operation TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'draft',
                source_mode TEXT NOT NULL DEFAULT 'voice',
                fields_json TEXT NOT NULL DEFAULT '{}',
                field_status_json TEXT NOT NULL DEFAULT '{}',
                candidates_json TEXT NOT NULL DEFAULT '[]',
                warnings_json TEXT NOT NULL DEFAULT '[]',
                clarifications_json TEXT NOT NULL DEFAULT '[]',
                idempotency_key TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT '{}',
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                confirmed_at TEXT
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS va_counting_sessions (
                session_id TEXT PRIMARY KEY,
                org_id INTEGER NOT NULL,
                user_email TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                revision INTEGER NOT NULL DEFAULT 1,
                event_ids_json TEXT NOT NULL DEFAULT '[]',
                idempotency_key TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT '{}',
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                confirmed_at TEXT
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS va_counting_lines (
                line_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                org_id INTEGER NOT NULL,
                item_id INTEGER,
                item_name TEXT NOT NULL,
                quantity REAL NOT NULL,
                unit TEXT NOT NULL,
                operation TEXT NOT NULL DEFAULT 'count',
                date_label_type TEXT NOT NULL DEFAULT 'unknown',
                date_value TEXT NOT NULL DEFAULT '',
                date_precision TEXT NOT NULL DEFAULT 'missing',
                printed_date_text TEXT NOT NULL DEFAULT '',
                donor_or_vendor TEXT NOT NULL DEFAULT '',
                storage_location TEXT NOT NULL DEFAULT '',
                last_delta REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS va_vocabulary_aliases (
                id INTEGER PRIMARY KEY,
                org_id INTEGER NOT NULL,
                alias_type TEXT NOT NULL,
                spoken_term TEXT NOT NULL,
                canonical_value TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                approved_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE(org_id, alias_type, spoken_term)
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS va_telemetry_events (
                id INTEGER PRIMARY KEY,
                org_id INTEGER NOT NULL,
                workflow_id TEXT NOT NULL,
                input_mode TEXT NOT NULL DEFAULT 'voice',
                outcome TEXT NOT NULL DEFAULT 'completed',
                duration_ms INTEGER NOT NULL DEFAULT 0,
                error_code TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        c.execute("CREATE INDEX IF NOT EXISTS idx_va_drafts_org_user ON va_voice_drafts(org_id, user_email, status)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_va_lines_session ON va_counting_lines(session_id, org_id, status)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_va_aliases_org ON va_vocabulary_aliases(org_id, alias_type)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_va_telemetry_org ON va_telemetry_events(org_id, workflow_id)")


def _va_audit(org_id: int, actor: str, action: str, target_type: str, target_id: str, detail: Dict[str, Any]) -> None:
    m = _m()
    try:
        with m.connect() as c:
            _audit(c, org_id, actor, action, target_type, str(target_id), json.dumps(detail, default=str))
    except Exception:
        pass


def _purge_expired_drafts(conn, org_id: int) -> None:
    now_iso = _now_iso()
    if _va_tables_ready():
        conn.execute(
            "UPDATE va_voice_drafts SET status='expired', fields_json='{}', candidates_json='[]', updated_at=? WHERE org_id=? AND status IN ('draft','clarification') AND expires_at < ?",
            (now_iso, org_id, now_iso),
        )
        conn.execute(
            "UPDATE va_counting_sessions SET status='expired', updated_at=? WHERE org_id=? AND status='active' AND expires_at < ?",
            (now_iso, org_id, now_iso),
        )
    for d in _VA_MEM_DRAFTS.values():
        if int(d["org_id"]) == int(org_id) and d["status"] in ("draft", "clarification") and d["expires_at"] < now_iso:
            d["status"] = "expired"
            d["fields_json"] = "{}"
            d["candidates_json"] = "[]"
            d["updated_at"] = now_iso


def _has_workflow_permission(role: str, workflow_id: str) -> bool:
    wf = WORKFLOW_REGISTRY.get(workflow_id)
    if not wf or not role or role not in ROLE_PERMISSIONS:
        return False
    perms = ROLE_PERMISSIONS[role]
    return all(p in perms for p in wf["required_permissions"])


def _require_workflow_permission(request: Request, workflow_id: str) -> str:
    wf = WORKFLOW_REGISTRY.get(workflow_id)
    if not wf:
        raise HTTPException(400, f"Unknown or unsupported workflow '{workflow_id}'.")
    role = _resolve_role(request)
    if not _has_workflow_permission(role, workflow_id):
        raise HTTPException(403, f"Your role ({role or 'unassigned'}) is not authorized for '{wf['title']}'.")
    return role


def _get_org_flags(conn, org_id: int) -> Dict[str, Any]:
    row = None
    if _va_tables_ready():
        row = conn.execute("SELECT * FROM va_feature_flags WHERE org_id = ?", (org_id,)).fetchone()
    all_wfs = list(WORKFLOW_REGISTRY.keys())
    if not row:
        if org_id in _VA_MEM_FLAGS:
            return dict(_VA_MEM_FLAGS[org_id])
        return {
            "org_id": org_id,
            "voice_enabled": True,
            "external_speech_provider_enabled": False,
            "external_llm_enabled": False,
            "approved_speech_provider": "browser_local_unverified_pii_blocked",
            "approved_data_classes": ["operational_non_pii", "fictional_pilot"],
            "allowed_workflows": all_wfs,
            "camera_voice_combined_enabled": False,  # Permanently false (Section 11 excluded)
            "updated_by": "system",
            "updated_at": _now_iso(),
        }
    allowed = json.loads(row["allowed_workflows_json"] or "[]") or all_wfs
    return {
        "org_id": org_id,
        "voice_enabled": bool(row["voice_enabled"]),
        "external_speech_provider_enabled": bool(row["external_speech_provider_enabled"]),
        "external_llm_enabled": bool(row["external_llm_enabled"]),
        "approved_speech_provider": str(row["approved_speech_provider"] or "browser_local_unverified_pii_blocked"),
        "approved_data_classes": json.loads(row["approved_data_classes_json"] or '["operational_non_pii","fictional_pilot"]'),
        "allowed_workflows": [w for w in allowed if w in WORKFLOW_REGISTRY],
        "camera_voice_combined_enabled": False,  # Permanently false (Section 11 excluded)
        "updated_by": str(row["updated_by"] or "system"),
        "updated_at": str(row["updated_at"] or ""),
    }


def _get_user_prefs(conn, org_id: int, user_email: str) -> Dict[str, Any]:
    row = None
    if _va_tables_ready():
        row = conn.execute(
            "SELECT * FROM va_user_preferences WHERE org_id = ? AND lower(user_email) = lower(?)",
            (org_id, user_email),
        ).fetchone()
    if not row:
        mem_key = (int(org_id), user_email.strip().lower())
        if mem_key in _VA_MEM_PREFS:
            return dict(_VA_MEM_PREFS[mem_key])
        return {
            "guidance_level": "assisted",
            "text_size": "standard",
            "spoken_readback_enabled": False,
            "private_readback_allowed": False,
            "language": "en-US",
            "reduced_motion": False,
            "voice_enabled": True,
            "pause_tolerance_ms": 2500,
            "contextual_help_enabled": True,
            "difficulty_prompts_enabled": True,
            "consent_version": "",
            "consent_granted_at": "",
        }
    return {
        "guidance_level": row["guidance_level"] if row["guidance_level"] in GUIDANCE_LEVELS else "assisted",
        "text_size": row["text_size"] if row["text_size"] in TEXT_SIZES else "standard",
        "spoken_readback_enabled": bool(row["spoken_readback_enabled"]),
        "private_readback_allowed": bool(row["private_readback_allowed"]),
        "language": str(row["language"] or "en-US"),
        "reduced_motion": bool(row["reduced_motion"]),
        "voice_enabled": bool(row["voice_enabled"]),
        "pause_tolerance_ms": int(row["pause_tolerance_ms"] or 2500),
        "contextual_help_enabled": bool(row["contextual_help_enabled"]),
        "difficulty_prompts_enabled": bool(row["difficulty_prompts_enabled"]),
        "consent_version": str(row["consent_version"] or ""),
        "consent_granted_at": str(row["consent_granted_at"] or ""),
    }


def _load_org_aliases(conn, org_id: int) -> Dict[str, Dict[str, Dict[str, Any]]]:
    rows = (
        conn.execute(
            "SELECT id, alias_type, spoken_term, canonical_value, metadata_json FROM va_vocabulary_aliases WHERE org_id = ?",
            (org_id,),
        ).fetchall()
        if _va_tables_ready()
        else _VA_MEM_ALIASES.get(int(org_id), [])
    )
    out: Dict[str, Dict[str, Dict[str, Any]]] = {"product": {}, "donor": {}, "unit": {}, "case_size": {}}
    for r in rows:
        atype = str(r["alias_type"])
        if atype in out:
            out[atype][str(r["spoken_term"]).strip().lower()] = {
                "id": r["id"],
                "canonical_value": str(r["canonical_value"]).strip(),
                "metadata": json.loads(r["metadata_json"] or "{}"),
            }
    return out


# ---------------------------------------------------------------------------
# Deterministic Speech Normalization & Parsing (English + Spanish)
# ---------------------------------------------------------------------------

_ONES = {
    "zero": 0, "cero": 0,
    "one": 1, "a": 1, "an": 1, "uno": 1, "una": 1, "un": 1,
    "two": 2, "dos": 2,
    "three": 3, "tres": 3,
    "four": 4, "cuatro": 4,
    "five": 5, "cinco": 5,
    "six": 6, "seis": 6,
    "seven": 7, "siete": 7,
    "eight": 8, "ocho": 8,
    "nine": 9, "nueve": 9,
    "ten": 10, "diez": 10,
    "eleven": 11, "once": 11,
    "twelve": 12, "doce": 12,
    "thirteen": 13, "trece": 13,
    "fourteen": 14, "catorce": 14,
    "fifteen": 15, "quince": 15,
    "sixteen": 16, "dieciseis": 16, "dieciséis": 16,
    "seventeen": 17, "diecisiete": 17,
    "eighteen": 18, "dieciocho": 18,
    "nineteen": 19, "diecinueve": 19,
}

_TENS = {
    "twenty": 20, "veinte": 20,
    "thirty": 30, "treinta": 30,
    "forty": 40, "cuarenta": 40,
    "fifty": 50, "cincuenta": 50,
    "sixty": 60, "sesenta": 60,
    "seventy": 70, "setenta": 70,
    "eighty": 80, "ochenta": 80,
    "ninety": 90, "noventa": 90,
}

_MONTHS: Dict[str, int] = {
    "jan": 1, "january": 1, "enero": 1, "ene": 1,
    "feb": 2, "february": 2, "febrero": 2,
    "mar": 3, "march": 3, "marzo": 3,
    "apr": 4, "april": 4, "abril": 4, "abr": 4,
    "may": 5, "mayo": 5,
    "jun": 6, "june": 6, "junio": 6,
    "jul": 7, "july": 7, "julio": 7,
    "aug": 8, "august": 8, "agosto": 8, "ago": 8,
    "sep": 9, "sept": 9, "september": 9, "septiembre": 9,
    "oct": 10, "october": 10, "octubre": 10,
    "nov": 11, "november": 11, "noviembre": 11,
    "dec": 12, "december": 12, "diciembre": 12, "dic": 12,
}

_UNIT_CANONICAL: Dict[str, str] = {
    "can": "cans", "cans": "cans", "lata": "cans", "latas": "cans",
    "box": "boxes", "boxes": "boxes", "caja": "boxes", "cajas": "boxes",
    "bag": "bags", "bags": "bags", "bolsa": "bags", "bolsas": "bags",
    "lb": "lbs", "lbs": "lbs", "pound": "lbs", "pounds": "lbs", "libra": "lbs", "libras": "lbs",
    "kg": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
    "oz": "oz", "ounce": "oz", "ounces": "oz",
    "jar": "jars", "jars": "jars", "frasco": "jars", "frascos": "jars",
    "bottle": "bottles", "bottles": "bottles", "botella": "bottles", "botellas": "bottles",
    "pack": "packs", "packs": "packs", "package": "packs", "packages": "packs", "paquete": "packs", "paquetes": "packs",
    "carton": "cartons", "cartons": "cartons",
    "loaf": "loaves", "loaves": "loaves",
    "case": "cases", "cases": "cases",
    "crate": "crates", "crates": "crates",
    "pallet": "pallets", "pallets": "pallets",
    "item": "items", "items": "items", "unit": "units", "units": "units",
}

AMBIGUOUS_PACKAGING_UNITS = {"cases", "crates", "pallets"}


def parse_spoken_number(token_str: str) -> Optional[float]:
    """Parse digits or English/Spanish spoken number phrases (including dozen/couple)."""
    s = re.sub(r"[-,]", " ", (token_str or "").strip().lower())
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s) if "." in s else int(s)
    if s in ("half dozen", "half a dozen", "media docena"):
        return 6
    if s in ("dozen", "a dozen", "one dozen", "una docena", "docena"):
        return 12
    m_doz = re.fullmatch(r"(\w+)\s+dozen", s)
    if m_doz:
        mult = parse_spoken_number(m_doz.group(1))
        if mult is not None:
            return int(mult * 12)
    if s in ("couple", "a couple", "a couple of"):
        return 2
    parts = [p for p in s.split() if p not in ("and", "y")]
    if not parts:
        return None
    total = 0
    matched_any = False
    i = 0
    while i < len(parts):
        w = parts[i]
        if w in _TENS:
            total += _TENS[w]
            matched_any = True
        elif w in _ONES and w not in ("a", "an"):
            total += _ONES[w]
            matched_any = True
        elif w in ("a", "an") and len(parts) == 1:
            total += 1
            matched_any = True
        elif w == "hundred":
            total = max(1, total) * 100
            matched_any = True
        else:
            return None
        i += 1
    return total if matched_any else None


def normalize_accent_and_asr(text: str) -> str:
    """Normalize conversational fillers, accent/ASR homophones, dialect variants, and Spanglish
    so elderly volunteers and diverse speakers accomplish tasks with minimal friction.
    Never invents missing quantities, dates, or names.
    """
    s = (text or "").strip()
    if not s:
        return ""
    # 1. Strip conversational fillers & wake-like lead-ins (safe, non-semantic)
    s = re.sub(r"^(?:hey\s+harborlight|ok(?:ay)?\s+harborlight|hi\s+harborlight|hello\s+harborlight)[,!.\s]*", "", s, flags=re.I)
    s = re.sub(r"\b(?:um+|uh+|uhh+|er+|erm+|hmm+|you\s+know|por\s+favor)\b[,.\s]*", " ", s, flags=re.I)
    s = re.sub(r"^(?:okay\s+so|alright\s+so|well\s+so|hi\s+there|can\s+you\s+please|could\s+you\s+please|can\s+you|could\s+you|go\s+ahead\s+and|i\s+just\s+want\s+to|we\s+just\s+need\s+to|i\s+wanna|please)\s+", "", s, flags=re.I)

    # 2. Spanglish / Spanish pantry phrase normalization
    s = re.sub(r"\bla\s+familia\s+", "the ", s, flags=re.I)
    s = re.sub(r"\bfamilia\s+", "", s, flags=re.I)
    s = re.sub(r"\b(?:lleg[oó]|registrando\s+a?)\s+", "check in ", s, flags=re.I)
    s = re.sub(r"\bgast[eé]\s+", "spent ", s, flags=re.I)
    s = re.sub(r"\bd[oó]lares\b", "dollars", s, flags=re.I)
    s = re.sub(r"\bmi\s+turno\b", "my shift", s, flags=re.I)
    s = re.sub(r"\b(?:preparamos|armamos)\s+", "prepared ", s, flags=re.I)
    s = re.sub(r"\b(?:donaron|trajeron)\s+", "received ", s, flags=re.I)
    s = re.sub(r"\bnecesitamos\s+", "add ", s, flags=re.I)
    s = re.sub(r"\ba\s+la\s+lista\s+de\s+necesidades\b", "to our needs list", s, flags=re.I)

    # 3. Accent & ASR number homophones ONLY in unambiguous quantity-before-noun contexts
    qty_ctx = r"(?=\s+(?:regular\s+|general\s+|standard\s+|senior\s+)?(?:cans?|kans?|tins?|boxes?|baxes?|bags?|sacks?|totes?|lbs?|pounds?|pouns?|kg|kilos?|jars?|jors?|bottles?|botles?|packs?|cases?|people|persons|members|personas|more|dollars?))"
    homophones = [
        (rf"\b(?:won|juan)\b{qty_ctx}", "1"),
        (rf"\b(?:to|too|tu)\b{qty_ctx}", "2"),
        (rf"\b(?:tree|free)\b{qty_ctx}", "3"),
        (rf"\b(?:for|fore|fo)\b{qty_ctx}", "4"),
        (rf"\b(?:fife|faiv)\b{qty_ctx}", "5"),
        (rf"\b(?:sicks|seeks)\b{qty_ctx}", "6"),
        (rf"\b(?:ate|ait)\b{qty_ctx}", "8"),
        (rf"\b(?:tin)\b{qty_ctx}", "10"),
        (rf"\b(?:twelv)\b{qty_ctx}", "12"),
        (rf"\b(?:tirty|thurty)\b{qty_ctx}", "30"),
        (rf"\b(?:fourty|fawty)\b{qty_ctx}", "40"),
        (rf"\b(?:fiddy|fifdy)\b{qty_ctx}", "50"),
    ]
    for pat, repl in homophones:
        s = re.sub(pat, repl, s, flags=re.I)

    # 4. Accent & ASR unit variants
    unit_fixes = [
        (r"\b(?:kans?|canns?|tins?)\b", "cans"),
        (r"\b(?:baxes|boxs)\b", "boxes"),
        (r"\b(?:sacks?|totes?)\b", "bags"),
        (r"\b(?:pouns?|pownds?|el\s+bees?)\b", "pounds"),
        (r"\b(?:botles?)\b", "bottles"),
        (r"\b(?:jors?)\b", "jars"),
    ]
    for pat, repl in unit_fixes:
        s = re.sub(pat, repl, s, flags=re.I)

    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_spoken_numbers_in_text(text: str) -> str:
    """Replace unambiguous number-word phrases with digits while preserving years & ZIPs."""
    s = normalize_accent_and_asr(text)
    # Handle "two dozen", "three dozen", "a dozen", "half a dozen"
    s = re.sub(r"\bhalf\s+(?:a\s+)?dozen\b", "6", s, flags=re.I)
    s = re.sub(
        r"\b(one|two|three|four|five|six|seven|eight|nine|ten|a)\s+dozen\b",
        lambda m: str(int((parse_spoken_number(m.group(1)) or 1) * 12)),
        s,
        flags=re.I,
    )
    # Compound tens + ones: "twenty five", "thirty-six"
    tens_pat = "|".join(_TENS.keys())
    ones_pat = "|".join(k for k in _ONES.keys() if k not in ("a", "an", "un", "una"))
    s = re.sub(
        rf"\b({tens_pat})[\s-]+({ones_pat})\b",
        lambda m: str(_TENS[m.group(1).lower()] + _ONES[m.group(2).lower()]),
        s,
        flags=re.I,
    )
    # Standalone number words when followed by a unit/noun/date keyword or preceded by another/plus/not/actually
    num_words = "|".join(list(_TENS.keys()) + [k for k in _ONES.keys() if k not in ("a", "an", "un", "una")])
    s = re.sub(
        rf"\b({num_words})\b(?=\s+(?:cans?|boxes?|bags?|lbs?|pounds?|kg|kilos?|jars?|bottles?|packs?|cases?|crates?|people|persons|members|more|not|same|of|regular|general|standard|best|use|sell|latas?|cajas?|bolsas?|libras?|personas?))",
        lambda m: str(parse_spoken_number(m.group(1))),
        s,
        flags=re.I,
    )
    s = re.sub(
        rf"\b(another|plus|not|actually)\s+({num_words})\b",
        lambda m: f"{m.group(1)} {parse_spoken_number(m.group(2))}",
        s,
        flags=re.I,
    )
    return s


def parse_date_label(text: str) -> Dict[str, Any]:
    """Extract date label type, normalized value, precision (day|month|year|missing|unreadable), and exact printed text.
    Never invents a day for month-only dates or a year when missing!
    """
    raw = text or ""
    low = raw.lower()
    label_type = "unknown"
    if re.search(r"\b(best\s*by|best\s*before|bb|mejor\s*antes\s*de)\b", low):
        label_type = "best_by"
    elif re.search(r"\b(use\s*by|expir(?:es|ation|ing)?|exp|usar\s*antes\s*de|caduca)\b", low):
        label_type = "use_by"
    elif re.search(r"\b(sell\s*by|vender\s*antes\s*de)\b", low):
        label_type = "sell_by"
    elif re.search(r"\b(packed\s*on|packaged\s*on)\b", low):
        label_type = "packed_on"

    if re.search(r"\b(unreadable|smudged|cant\s*read|can't\s*read|illegible|torn\s*label)\b", low):
        return {
            "date_label_type": label_type,
            "date_value": "",
            "date_precision": "unreadable",
            "printed_date_text": "unreadable",
            "needs_year": False,
        }
    if re.search(r"\b(no\s+date|missing\s+date|sin\s+fecha)\b", low):
        return {
            "date_label_type": label_type,
            "date_value": "",
            "date_precision": "missing",
            "printed_date_text": "",
            "needs_year": False,
        }

    # 1) Full ISO date: 2027-09-12
    m_iso = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", raw)
    if m_iso:
        yr, mo, dy = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= mo <= 12 and 1 <= dy <= 31:
            return {
                "date_label_type": label_type,
                "date_value": f"{yr:04d}-{mo:02d}-{dy:02d}",
                "date_precision": "day",
                "printed_date_text": m_iso.group(0),
                "needs_year": False,
            }

    # 2) Numeric slash date: 09/12/2027 or 09/2027
    m_slash_full = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", raw)
    if m_slash_full:
        mo, dy, yr = int(m_slash_full.group(1)), int(m_slash_full.group(2)), int(m_slash_full.group(3))
        if 1 <= mo <= 12 and 1 <= dy <= 31:
            return {
                "date_label_type": label_type,
                "date_value": f"{yr:04d}-{mo:02d}-{dy:02d}",
                "date_precision": "day",
                "printed_date_text": m_slash_full.group(0),
                "needs_year": False,
            }
    m_slash_mo = re.search(r"\b(\d{1,2})/(20\d{2})\b", raw)
    if m_slash_mo:
        mo, yr = int(m_slash_mo.group(1)), int(m_slash_mo.group(2))
        if 1 <= mo <= 12:
            return {
                "date_label_type": label_type,
                "date_value": f"{yr:04d}-{mo:02d}",
                "date_precision": "month",
                "printed_date_text": m_slash_mo.group(0),
                "needs_year": False,
            }

    month_pat = "|".join(sorted(_MONTHS.keys(), key=len, reverse=True))
    # 3) Month Day, Year (e.g. "September 12, 2027", "Oct 3 2027")
    m_mdy = re.search(rf"\b({month_pat})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d{{2}})\b", low)
    if m_mdy:
        mo = _MONTHS[m_mdy.group(1)]
        dy = int(m_mdy.group(2))
        yr = int(m_mdy.group(3))
        if 1 <= dy <= 31:
            return {
                "date_label_type": label_type,
                "date_value": f"{yr:04d}-{mo:02d}-{dy:02d}",
                "date_precision": "day",
                "printed_date_text": m_mdy.group(0),
                "needs_year": False,
            }

    # 4) Month Year (e.g. "December 2027", "Jan 2028") -> month precision, NO fabricated day!
    m_my = re.search(rf"\b({month_pat})\.?\s+(20\d{{2}})\b", low)
    if m_my:
        mo = _MONTHS[m_my.group(1)]
        yr = int(m_my.group(2))
        return {
            "date_label_type": label_type,
            "date_value": f"{yr:04d}-{mo:02d}",
            "date_precision": "month",
            "printed_date_text": m_my.group(0),
            "needs_year": False,
        }

    # 5) Month without year (e.g. "best by October 3" or "best by December") -> flag needs_year!
    m_no_yr = re.search(rf"\b({month_pat})\.?(?:\s+(\d{{1,2}})(?:st|nd|rd|th)?)?\b", low)
    if m_no_yr and label_type != "unknown":
        return {
            "date_label_type": label_type,
            "date_value": "",
            "date_precision": "missing",
            "printed_date_text": m_no_yr.group(0),
            "needs_year": True,
        }

    return {
        "date_label_type": label_type,
        "date_value": "",
        "date_precision": "missing",
        "printed_date_text": "",
        "needs_year": False,
    }


def _apply_product_alias(item_name: str, aliases: Dict[str, Dict[str, Dict[str, Any]]]) -> str:
    clean = re.sub(r"\s+", " ", (item_name or "").strip())
    low = clean.lower()
    if low in aliases.get("product", {}):
        return aliases["product"][low]["canonical_value"]
    return clean.title() if clean and clean.islower() else clean


def _apply_donor_alias(donor: str, aliases: Dict[str, Dict[str, Dict[str, Any]]]) -> str:
    clean = re.sub(r"\s+", " ", (donor or "").strip())
    low = clean.lower()
    if low in aliases.get("donor", {}):
        return aliases["donor"][low]["canonical_value"]
    return clean.title() if clean and clean.islower() else clean


def _canonical_unit(raw_unit: str, aliases: Dict[str, Dict[str, Dict[str, Any]]]) -> str:
    low = (raw_unit or "").strip().lower()
    if low in aliases.get("unit", {}):
        return aliases["unit"][low]["canonical_value"]
    return _UNIT_CANONICAL.get(low, low or "units")


def _extract_item_qty_unit(segment: str, aliases: Dict[str, Dict[str, Dict[str, Any]]]) -> Dict[str, Any]:
    """Extract quantity, unit, item_name, donor, and date info from an inventory phrase."""
    norm = normalize_spoken_numbers_in_text(segment)
    date_info = parse_date_label(norm)

    # Extract donor if "from <Donor>"
    donor = ""
    m_donor = re.search(r"\b(?:from|donated\s+by|de\s+parte\s+de)\s+([A-Za-z0-9&'.\-\s]{2,45}?)(?:[.,;]|$|\s+(?:best|use|sell|expir))", norm, re.I)
    if m_donor:
        donor = _apply_donor_alias(m_donor.group(1).strip(), aliases)

    # Strip date clause & donor clause before finding item name
    body = norm
    if m_donor:
        body = body[:m_donor.start()] + " " + body[m_donor.end():]
    body = re.sub(r"\b(?:best\s*by|best\s*before|use\s*by|sell\s*by|expir(?:es|ation)?|packed\s*on)\b.*$", "", body, flags=re.I).strip()
    body = re.sub(r"^(?:i\s+|we\s+)?(?:counted|count|have|got\s+in|got|received|receive|logged|distributed|gave\s+out|give\s+out|handed\s+out|dropped\s+off|brought\s+in|stock\s+check|inventory\s+check|there\s+are|add|another|plus|cont[eé]|recib[ií]|tenemos)\s+", "", body, flags=re.I).strip()

    unit_pat = "|".join(sorted(_UNIT_CANONICAL.keys(), key=len, reverse=True))
    m_qu = re.search(rf"\b(\d+(?:\.\d+)?)\s+({unit_pat})\b(?:\s+(?:of|de)\s+)?(.*)", body, re.I)
    qty: Optional[float] = None
    unit = ""
    item_name = ""
    if m_qu:
        raw_q = m_qu.group(1)
        qty = float(raw_q) if "." in raw_q else int(raw_q)
        unit = _canonical_unit(m_qu.group(2), aliases)
        item_name = re.sub(r"[.,;!?]+$", "", m_qu.group(3)).strip()
    else:
        # Try bare quantity + item (no explicit unit)
        m_q = re.search(r"\b(\d+(?:\.\d+)?)\s+([A-Za-z][A-Za-z\s'-]{1,40})", body)
        if m_q:
            raw_q = m_q.group(1)
            qty = float(raw_q) if "." in raw_q else int(raw_q)
            item_name = re.sub(r"[.,;!?]+$", "", m_q.group(2)).strip()
        else:
            item_name = re.sub(r"[.,;!?]+$", "", body).strip()

    if item_name:
        item_name = _apply_product_alias(item_name, aliases)

    return {
        "item_name": item_name,
        "quantity": qty,
        "unit": unit,
        "donor_or_vendor": donor,
        **date_info,
    }


def _extract_multi_lots(text: str, base_item: str, base_unit: str, aliases: Dict[str, Dict[str, Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Detect split-date lots such as:
    'Twenty cans of beans; twelve best by December 2027 and eight best by February 2028.'
    """
    norm = normalize_spoken_numbers_in_text(text)
    month_pat = "|".join(sorted(_MONTHS.keys(), key=len, reverse=True))
    lot_matches = list(
        re.finditer(
            rf"\b(\d+(?:\.\d+)?)\s+(?:(?:cans?|boxes?|bags?|lbs?|pounds?|units?|items?)\s+(?:of\s+)?)?(best\s*by|use\s*by|sell\s*by|expir(?:es|ation)?)\s+((?:{month_pat})\.?\s+(?:\d{{1,2}},?\s+)?20\d{{2}}|\d{{1,2}}/(?:\d{{1,2}}/)?20\d{{2}}|20\d{{2}}-\d{{1,2}}-\d{{1,2}})",
            norm,
            re.I,
        )
    )
    if len(lot_matches) < 2:
        return []
    lots: List[Dict[str, Any]] = []
    for lm in lot_matches:
        q = float(lm.group(1)) if "." in lm.group(1) else int(lm.group(1))
        dinfo = parse_date_label(f"{lm.group(2)} {lm.group(3)}")
        lots.append(
            {
                "item_name": base_item,
                "quantity": q,
                "unit": base_unit or "units",
                **dinfo,
            }
        )
    return lots


def classify_intent(text: str, explicit_workflow: Optional[str] = None) -> str:
    """Deterministically classify a spoken pantry instruction into an allowlisted workflow_id."""
    if explicit_workflow:
        wf = explicit_workflow.strip()
        if wf not in WORKFLOW_REGISTRY:
            raise HTTPException(400, f"Unknown workflow '{wf}'.")
        return wf

    low = normalize_accent_and_asr(text).lower()
    if re.search(r"\b(what\s+now|take\s+me\s+to|go\s+to|open\s+|show\s+me|help\s+me|where\s+do\s+i|how\s+do\s+i|ayuda)\b", low):
        return "operational_help"
    if re.search(r"\b(new\s+household|register\s+(?:a\s+)?(?:new\s+)?(?:household|neighbor|family)|add\s+(?:a\s+)?new\s+(?:household|neighbor|family)|sign\s+up\s+(?:a\s+)?(?:new\s+)?(?:household|neighbor|family)|nuevo\s+hogar)\b", low):
        return "new_household"
    if re.search(r"\b(check\s*in|checking\s+in|sign\s+in|arrived\s+for\s+pickup|pickup\s+for|picking\s+up\s+for|here\s+for\s+food|stopped\s+by)\b", low) and not re.search(r"\bshift\b", low):
        return "returning_checkin"
    if re.search(r"\b(my\s+(?:morning|afternoon|evening|volunteer)?\s*shift|here\s+for\s+my\s+shift|clock\s*(?:me\s+)?(?:in|out)|starting\s+my\s+shift|finishing\s+my\s+shift|leaving\s+my\s+shift|check\s*in\s+for\s+(?:my\s+)?shift|check\s*out\s+of\s+(?:my\s+)?shift|done\s+with\s+my\s+shift)\b", low):
        return "volunteer_shift"
    if re.search(r"\b(my\s+(?:current\s+)?delivery|mark\s+(?:my\s+)?(?:current\s+)?delivery|dropped\s+off\s+my\s+delivery|finished\s+my\s+delivery|completed\s+my\s+stop|delivery\s+(?:completed|delivered|done|out\s+for\s+delivery|unable))\b", low):
        return "assigned_delivery"
    if re.search(r"\b(spent|paid|expense|bought\s+.*\s+(?:dollars|bucks|\$\d+)|cost\s+\$?\d+|\$\s*\d+)\b", low):
        return "admin_expense"
    if re.search(r"\b(needs?\s+list|running\s+low\s+on|almost\s+out\s+of|we\s+need(?:\s+more)?)\b", low):
        return "pantry_needs"
    if re.search(r"\b(prepared|prepped|built|packed|assembled|made)\s+\d+|\b(prepared|prepped|built|packed|assembled|made)\s+(?:one|two|three|four|five|ten|twenty|thirty|forty|fifty)\b.*\bbags?\b", low):
        return "bag_preparation"
    if re.search(r"\b(give|gave\s+out|handed\s+out|hand\s+out|pass\s+out|distribute|distributed)\b.*\bbags?\b", low):
        return "inventory_distribute"
    if (re.search(r"\b(received|donated|donation|dropped\s+off|brought\s+in|recib[ií])\b", low) and re.search(r"\bfrom\b", low)) or re.search(r"\b(donated|donation)\b", low):
        return "donation_record"
    if re.search(r"\b(received|receive|got\s+a\s+shipment|got\s+in|brought\s+in|recib[ií])\b", low):
        return "inventory_receive"
    if re.search(r"\b(counted|count|stock\s+check|inventory\s+check|we\s+have|there\s+are|cont[eé]|on\s+the\s+shelf|in\s+stock)\b", low):
        return "inventory_count"
    if re.search(r"\b(gave\s+out|distributed)\b", low):
        return "inventory_distribute"
    # Fallback: concise single-sentence household check-in ("Johnson family, 4 people, 2 bags")
    if re.search(r"\b(family|household)\b", low) and re.search(r"\b(people|persons?|bags?)\b", low):
        return "returning_checkin"
    # Fallback: if there's a quantity + food unit + date label, treat as inventory_count
    if re.search(r"\b(cans?|boxes?|lbs?|pounds?|jars?|cases?)\b", low) and re.search(r"\b(best\s*by|use\s*by|sell\s*by|20\d{2})\b", low):
        return "inventory_count"
    return "operational_help"


def _phonetic_key(text: str) -> str:
    """Lightweight deterministic phonetic key for accent/ASR-tolerant name matching
    (e.g., Jonson/Johnsen -> jonsn, Alvares/Alvarez -> albrs, Kowalsky/Kowalski -> klsi).
    """
    s = re.sub(r"[^a-z\s]", "", (text or "").strip().lower())
    if not s:
        return ""
    tokens = []
    for tok in s.split():
        t = tok
        t = t.replace("ph", "f").replace("ck", "k").replace("qu", "k").replace("q", "k")
        t = t.replace("z", "s").replace("c", "s").replace("v", "b").replace("y", "i").replace("j", "g")
        t = re.sub(r"(.)\1+", r"\1", t)
        # Keep first char + strip inner vowels for consonant skeleton
        if len(t) > 2:
            t = t[0] + re.sub(r"[aeiouh]", "", t[1:])
        tokens.append(t)
    return " ".join(tokens)


def _search_households_authorized(conn, org_id: int, query: str) -> List[Dict[str, Any]]:
    """Search tenant-scoped households with exact, substring, phonetic, and fuzzy matching.
    Returns redacted authorized display fields only.
    """
    q = (query or "").strip()
    if not q:
        return []
    rows = conn.execute(
        "SELECT id, primary_contact, county, zip_code, household_size FROM sj_households WHERE org_id = ? ORDER BY primary_contact ASC",
        (org_id,),
    ).fetchall()
    q_low = q.lower()
    q_phon = _phonetic_key(q_low)
    q_phon_toks = q_phon.split()
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for r in rows:
        name = str(r["primary_contact"] or "").strip()
        n_low = name.lower()
        n_phon = _phonetic_key(n_low)
        score = 0.0
        if n_low == q_low:
            score = 1.0
        elif q_phon and n_phon == q_phon:
            score = 0.96
        elif q_low in n_low or any(tok == q_low for tok in n_low.split()):
            score = 0.9
        elif q_phon and q_phon_toks and all(pt in n_phon.split() for pt in q_phon_toks):
            score = 0.89
        else:
            ratio = difflib.SequenceMatcher(None, q_low, n_low).ratio()
            tok_ratios = [difflib.SequenceMatcher(None, q_low, tok).ratio() for tok in n_low.split()]
            best = max([ratio] + tok_ratios)
            if best >= 0.72:
                score = best
        if score > 0:
            scored.append(
                (
                    score,
                    {
                        "household_id": r["id"],
                        "display_name": name,
                        "household_size": int(r["household_size"] or 1),
                        "zip_prefix": str(r["zip_code"] or "")[:5],
                        "county": str(r["county"] or ""),
                        "match_score": round(score, 2),
                    },
                )
            )
    scored.sort(key=lambda x: (-x[0], x[1]["display_name"]))
    return [item for _, item in scored[:8]]


def _parse_workflow_fields(
    conn,
    org_id: int,
    actor: str,
    workflow_id: str,
    text: str,
    locale: str,
    aliases: Dict[str, Dict[str, Dict[str, Any]]],
) -> Tuple[Dict[str, Any], Dict[str, str], List[Dict[str, Any]], List[str], List[Dict[str, Any]]]:
    """Parse transcript into constrained typed fields, field statuses, candidates, warnings, and clarifications."""
    norm = normalize_spoken_numbers_in_text(text)
    low = norm.lower()
    fields: Dict[str, Any] = {}
    statuses: Dict[str, str] = {}
    candidates: List[Dict[str, Any]] = []
    warnings: List[str] = []
    clarifications: List[Dict[str, Any]] = []

    if locale not in SUPPORTED_LOCALES:
        warnings.append(f"Locale '{locale}' is not supported for speech parsing; please review or edit fields manually.")

    # -----------------------------------------------------------------------
    # 1. Returning Household Check-In (VA-03)
    # -----------------------------------------------------------------------
    if workflow_id == "returning_checkin":
        # Extract household name (supports check in, checking in, sign in, pickup for)
        m_name = re.search(
            r"(?:check\s*in|checking\s+in|sign\s+in|for|pickup\s+for)\s+(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+)?)(?:\s+(?:family|household))?",
            norm,
            re.I,
        )
        spoken_name = m_name.group(1).strip() if m_name else ""
        if spoken_name.lower() in ("a", "the", "my", "our", "this", "today"):
            spoken_name = ""
        if spoken_name:
            fields["household_name"] = spoken_name.title()
            statuses["household_name"] = "provided"
            candidates = _search_households_authorized(conn, org_id, spoken_name)
            exact_matches = [c for c in candidates if c["match_score"] >= 0.96]
            if len(exact_matches) == 1:
                cand = exact_matches[0]
                fields["household_id"] = cand["household_id"]
                fields["household_name"] = cand["display_name"]
                fields["permanent_household_size"] = cand["household_size"]
                statuses["household_id"] = "verified_record"
                statuses["permanent_household_size"] = "verified_record"
            elif len(candidates) == 1 and candidates[0]["match_score"] >= 0.85:
                cand = candidates[0]
                fields["household_id"] = cand["household_id"]
                fields["household_name"] = cand["display_name"]
                fields["permanent_household_size"] = cand["household_size"]
                statuses["household_id"] = "verified_record"
                statuses["permanent_household_size"] = "verified_record"
            elif len(candidates) > 1:
                statuses["household_id"] = "ambiguous"
                clarifications.append(
                    {
                        "field": "household_id",
                        "question": f"Found {len(candidates)} households matching '{spoken_name}'. Which household is checking in?",
                        "options": candidates,
                    }
                )
            else:
                statuses["household_id"] = "missing"
                clarifications.append(
                    {
                        "field": "household_id",
                        "question": f"No existing household matched '{spoken_name}'. Please select a household or register a new one.",
                        "options": [],
                    }
                )
        else:
            statuses["household_id"] = "missing"
            clarifications.append({"field": "household_id", "question": "Which household is checking in?", "options": []})

        # Visit headcount (distinct from permanent household size!)
        m_ppl = re.search(r"\b(\d{1,2})\s+(?:people|persons|members|individuals|personas)\b", low)
        if m_ppl:
            fields["individuals_served"] = int(m_ppl.group(1))
            statuses["individuals_served"] = "provided"
            if fields.get("permanent_household_size") and fields["individuals_served"] != fields["permanent_household_size"]:
                warnings.append(
                    f"Visit count today ({fields['individuals_served']}) differs from permanent household size ({fields['permanent_household_size']}). Permanent size will NOT be changed unless you choose to update it."
                )
        elif fields.get("permanent_household_size"):
            fields["individuals_served"] = fields["permanent_household_size"]
            statuses["individuals_served"] = "verified_record"
        else:
            statuses["individuals_served"] = "missing"
            clarifications.append({"field": "individuals_served", "question": "How many people are being served today?", "options": []})

        # Bags
        m_bags = re.search(r"\b(\d{1,2})\s+(?:regular\s+|general\s+|standard\s+|senior\s+)?(?:bags?|boxes?|bolsas?)\b", low)
        if m_bags:
            fields["bag_quantity"] = int(m_bags.group(1))
            statuses["bag_quantity"] = "provided"
        else:
            statuses["bag_quantity"] = "missing"
            clarifications.append({"field": "bag_quantity", "question": "How many bags are being given today?", "options": []})

        # Proxy pickup detection -> route to canonical authorization validation
        m_proxy = re.search(r"\b(?:proxy|neighbor\s+pickup|picking\s+up\s+for|representative)\s+(?:is\s+|by\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+)?)", norm, re.I)
        if m_proxy:
            rep = m_proxy.group(1).strip().title()
            fields["representative_name"] = rep
            statuses["representative_name"] = "provided"
            fields["is_proxy_pickup"] = True
            if fields.get("household_id"):
                auth_row = conn.execute(
                    "SELECT id, representative_name, expires_on FROM sj_neighbor_authorizations WHERE org_id=? AND household_id=? AND lower(representative_name) LIKE lower(?) ORDER BY id DESC LIMIT 1",
                    (org_id, fields["household_id"], f"%{rep}%"),
                ).fetchone()
                if auth_row:
                    fields["authorization_id"] = auth_row["id"]
                    statuses["authorization_id"] = "verified_record"
                else:
                    statuses["authorization_id"] = "missing"
                    warnings.append(f"No active proxy authorization found on file for '{rep}'. Staff must verify authorization before confirming.")

        # Duplicate same-day visit check (read-only warning at draft stage)
        if fields.get("household_id"):
            today_str = date.today().isoformat()
            dup = conn.execute(
                "SELECT id FROM sj_visits WHERE org_id=? AND household_id=? AND visit_date=?",
                (org_id, fields["household_id"], today_str),
            ).fetchone()
            if dup:
                warnings.append("This household already has a recorded visit today. Duplicate same-day check-in guard applies.")

        fields["update_permanent_size"] = False
        fields["package_type"] = "Standard Household Bag"

    # -----------------------------------------------------------------------
    # 2. New Household Registration (VA-04)
    # -----------------------------------------------------------------------
    elif workflow_id == "new_household":
        m_name = re.search(
            r"(?:new\s+household|register(?:\s+new)?\s+(?:household|neighbor|family)|add\s+new\s+(?:household|neighbor)|nuevo\s+hogar)\s+([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,2})",
            norm,
            re.I,
        )
        if m_name:
            name_val = m_name.group(1).strip().title()
            fields["primary_contact"] = name_val
            statuses["primary_contact"] = "provided"
        else:
            statuses["primary_contact"] = "missing"
            clarifications.append({"field": "primary_contact", "question": "What is the neighbor's full name?", "options": []})

        # ZIP code (preserve leading zeros!)
        m_zip = re.search(r"\b(?:zip(?:\s+code)?|postal(?:\s+code)?|c[oó]digo\s+postal)\s*(?:is\s+)?([A-Za-z0-9][A-Za-z0-9\-\s]{3,9}?)(?:[,.;]|$|\s+(?:three|four|five|\d+\s+people))", norm, re.I)
        if not m_zip:
            m_zip = re.search(r"\b(\d{5}(?:-\d{4})?)\b", norm)
        if m_zip:
            z = m_zip.group(1).strip()
            fields["zip_code"] = z
            statuses["zip_code"] = "provided"
            if z[:5] in CA_ZIP_LOOKUP:
                fields["city"] = CA_ZIP_LOOKUP[z[:5]]["city"]
                statuses["city"] = "verified_record"
                fields["county"] = CA_ZIP_LOOKUP[z[:5]]["county"]
                statuses["county"] = "verified_record"
        else:
            statuses["zip_code"] = "missing"
            clarifications.append({"field": "zip_code", "question": "What is their ZIP or postal code?", "options": []})

        # Explicit county override
        m_county = re.search(r"\b([A-Za-z][A-Za-z\s]{1,30}?)\s+County\b", norm, re.I)
        if m_county:
            fields["county"] = m_county.group(1).strip().title()
            statuses["county"] = "provided"
        elif "county" not in fields:
            statuses["county"] = "missing"
            clarifications.append({"field": "county", "question": "Which county do they live in?", "options": []})

        # City if mentioned
        for zinfo in CA_ZIP_LOOKUP.values():
            if zinfo["city"].lower() in low and "city" not in fields:
                fields["city"] = zinfo["city"]
                statuses["city"] = "provided"
                break

        # Household size (never default silently to 1!)
        m_size = re.search(r"\b(\d{1,2})\s+(?:people|persons|members|in\s+the\s+household|personas)\b|(?:family|household)\s+of\s+(\d{1,2})\b", low)
        if m_size:
            sz = int(m_size.group(1) or m_size.group(2))
            fields["household_size"] = sz
            statuses["household_size"] = "provided"
        else:
            statuses["household_size"] = "missing"
            clarifications.append({"field": "household_size", "question": "How many people live in this household?", "options": []})

        # Optional phone
        m_phone = re.search(r"\b(\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})\b", norm)
        if m_phone:
            fields["contact_info"] = m_phone.group(1).strip()
            statuses["contact_info"] = "provided"

        # Duplicate candidate review (redacted authorized info only)
        if fields.get("primary_contact"):
            dups = _search_households_authorized(conn, org_id, fields["primary_contact"])
            if dups:
                candidates = dups
                warnings.append(f"Possible existing household match found ({len(dups)} candidate(s)). Please confirm this is a new household before saving.")

    # -----------------------------------------------------------------------
    # 3. Inventory Count / Receive / Donation (VA-05)
    # -----------------------------------------------------------------------
    elif workflow_id in ("inventory_count", "inventory_receive", "donation_record"):
        parsed = _extract_item_qty_unit(text, aliases)
        item_name = parsed["item_name"]
        qty = parsed["quantity"]
        unit = parsed["unit"]
        donor = parsed["donor_or_vendor"]

        # Check for multi-lot split dates!
        lots = _extract_multi_lots(text, item_name, unit or "units", aliases)
        if lots:
            fields["lots"] = lots
            statuses["lots"] = "provided"
            fields["item_name"] = item_name or lots[0]["item_name"]
            statuses["item_name"] = "provided" if fields["item_name"] else "missing"
            fields["quantity"] = sum(l["quantity"] for l in lots)
            statuses["quantity"] = "provided"
            fields["unit"] = unit or lots[0]["unit"]
            statuses["unit"] = "provided"
        else:
            if item_name:
                fields["item_name"] = item_name
                statuses["item_name"] = "provided"
            else:
                statuses["item_name"] = "missing"
                clarifications.append({"field": "item_name", "question": "Which food item is this?", "options": []})

            if qty is not None and qty > 0:
                fields["quantity"] = qty
                statuses["quantity"] = "provided"
            else:
                statuses["quantity"] = "missing"
                clarifications.append({"field": "quantity", "question": "How many items? (We never guess 1.)", "options": []})

            if unit:
                fields["unit"] = unit
                statuses["unit"] = "provided"
            else:
                statuses["unit"] = "missing"
                clarifications.append({"field": "unit", "question": "What unit (cans, boxes, pounds)?", "options": []})

            fields["date_label_type"] = parsed["date_label_type"]
            fields["date_value"] = parsed["date_value"]
            fields["date_precision"] = parsed["date_precision"]
            fields["printed_date_text"] = parsed["printed_date_text"]
            statuses["date_value"] = "provided" if parsed["date_value"] else ("ambiguous" if parsed["needs_year"] else "missing")
            if parsed["needs_year"]:
                clarifications.append(
                    {
                        "field": "date_value",
                        "question": f"You mentioned '{parsed['printed_date_text']}' without a year. What year is on the label?",
                        "options": [],
                    }
                )

        # Ambiguous packaging check (e.g. "two cases" without tenant case_size alias)
        if fields.get("unit") in AMBIGUOUS_PACKAGING_UNITS:
            alias_key = f"{fields.get('item_name', '').lower()}:{fields['unit']}"
            cs_alias = aliases.get("case_size", {}).get(alias_key) or aliases.get("case_size", {}).get(fields.get("item_name", "").lower())
            if cs_alias:
                fields["units_per_case"] = cs_alias["metadata"].get("units_per_case")
                statuses["unit"] = "verified_record"
            else:
                statuses["unit"] = "ambiguous"
                clarifications.append(
                    {
                        "field": "unit",
                        "question": f"How many individual units are in each {fields['unit'][:-1]} of {fields.get('item_name') or 'this item'}?",
                        "options": [],
                    }
                )

        if donor:
            fields["donor_or_vendor"] = donor
            statuses["donor_or_vendor"] = "provided"
        elif workflow_id == "donation_record":
            statuses["donor_or_vendor"] = "missing"
            clarifications.append({"field": "donor_or_vendor", "question": "Who donated this food?", "options": []})

        if workflow_id == "inventory_count":
            fields["operation"] = "count"
            # Lookup current stock for reconciliation preview (NEVER mutates!)
            if fields.get("item_name"):
                cur_row = conn.execute(
                    "SELECT id, name, quantity, unit FROM inventory WHERE org_id=? AND lower(name)=lower(?)",
                    (org_id, fields["item_name"]),
                ).fetchone()
                if cur_row:
                    fields["current_stock"] = int(cur_row["quantity"] or 0)
                    fields["item_id"] = cur_row["id"]
                    if fields.get("quantity") is not None:
                        fields["variance"] = int(round(fields["quantity"])) - int(cur_row["quantity"] or 0)
        elif workflow_id == "donation_record":
            fields["source_type"] = "donated"
        else:
            fields["source_type"] = "donated" if donor else "purchased"

    # -----------------------------------------------------------------------
    # 4. Inventory Distribution (VA-08)
    # -----------------------------------------------------------------------
    elif workflow_id == "inventory_distribute":
        m_bags = re.search(r"\b(\d{1,2})\s+(?:regular\s+|general\s+|standard\s+|senior\s+)?(?:bags?|boxes?|bolsas?)\b", low)
        if m_bags:
            fields["bag_quantity"] = int(m_bags.group(1))
            statuses["bag_quantity"] = "provided"
        else:
            statuses["bag_quantity"] = "missing"
            clarifications.append({"field": "bag_quantity", "question": "How many bags are being distributed?", "options": []})
        m_name = re.search(r"\bto\s+(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+)?)(?:\s+(?:family|household))?", norm, re.I)
        if m_name:
            spoken = m_name.group(1).strip()
            candidates = _search_households_authorized(conn, org_id, spoken)
            if len(candidates) == 1 and candidates[0]["match_score"] >= 0.85:
                fields["household_id"] = candidates[0]["household_id"]
                fields["household_name"] = candidates[0]["display_name"]
                statuses["household_id"] = "verified_record"
            elif len(candidates) > 1:
                statuses["household_id"] = "ambiguous"
                clarifications.append({"field": "household_id", "question": f"Select which '{spoken}' household:", "options": candidates})
        fields["package_type"] = "Standard Household Bag"

    # -----------------------------------------------------------------------
    # 5. Bag Preparation (VA-08)
    # -----------------------------------------------------------------------
    elif workflow_id == "bag_preparation":
        m_qty = re.search(r"\b(\d{1,4})\s+(?:general\s+|standard\s+|regular\s+|senior\s+)?bags?\b", low)
        if m_qty:
            fields["prepared_qty"] = int(m_qty.group(1))
            statuses["prepared_qty"] = "provided"
        else:
            statuses["prepared_qty"] = "missing"
            clarifications.append({"field": "prepared_qty", "question": "How many bags were prepared?", "options": []})
        fields["package_type"] = "Senior Bag" if "senior" in low else "Standard Household Bag"
        statuses["package_type"] = "provided"

    # -----------------------------------------------------------------------
    # 6. Volunteer Shift (VA-08)
    # -----------------------------------------------------------------------
    elif workflow_id == "volunteer_shift":
        action = "check_out" if re.search(r"\b(check\s*out|leaving|done|finished|end)\b", low) else "check_in"
        fields["shift_action"] = action
        statuses["shift_action"] = "provided"
        # Look up actor's own scheduled shifts today
        today_str = date.today().isoformat()
        rows = conn.execute(
            """
            SELECT a.id AS assignment_id, s.id AS shift_id, s.title, s.shift_date, s.start_time, s.end_time, a.status
            FROM volunteer_shift_assignments a
            JOIN shifts s ON s.id = a.shift_id
            JOIN people p ON p.id = a.person_id
            WHERE a.org_id = ? AND lower(p.email) = lower(?) AND a.status NOT IN ('Cancelled','No-show')
            ORDER BY s.shift_date ASC, s.start_time ASC
            """,
            (org_id, actor),
        ).fetchall()
        candidates = [
            {
                "assignment_id": r["assignment_id"],
                "shift_id": r["shift_id"],
                "title": r["title"],
                "shift_date": r["shift_date"],
                "start_time": r["start_time"],
                "status": r["status"],
            }
            for r in rows
        ]
        if len(candidates) == 1:
            fields["assignment_id"] = candidates[0]["assignment_id"]
            fields["shift_id"] = candidates[0]["shift_id"]
            fields["shift_label"] = f"{candidates[0]['title']} ({candidates[0]['shift_date']} {candidates[0]['start_time']})"
            statuses["shift_id"] = "verified_record"
        elif len(candidates) > 1:
            statuses["shift_id"] = "ambiguous"
            clarifications.append({"field": "shift_id", "question": "Select which of your scheduled shifts:", "options": candidates})
        else:
            warnings.append("No assigned shift found for your account today. Ask your coordinator if you need to be added to a shift.")

    # -----------------------------------------------------------------------
    # 7. Assigned Delivery (VA-08)
    # -----------------------------------------------------------------------
    elif workflow_id == "assigned_delivery":
        if re.search(r"\b(unable|couldn'?t|failed|no\s+one\s+home)\b", low):
            fields["status"] = "unable_to_deliver"
        elif re.search(r"\b(out\s+for\s+delivery|on\s+my\s+way|starting)\b", low):
            fields["status"] = "out_for_delivery"
        else:
            fields["status"] = "delivered"
        statuses["status"] = "provided"

        driver_ids = _driver_identities(conn, org_id, actor)
        rows = conn.execute(
            "SELECT id, household_id, status, assigned_volunteer, package_type, package_quantity FROM sj_deliveries WHERE org_id=? AND status NOT IN ('delivered','cancelled') ORDER BY id ASC",
            (org_id,),
        ).fetchall()
        my_stops = [
            {
                "delivery_id": r["id"],
                "status": r["status"],
                "package_type": r["package_type"],
                "package_quantity": r["package_quantity"],
            }
            for r in rows
            if str(r["assigned_volunteer"] or "").strip().lower() in driver_ids
        ]
        candidates = my_stops
        if len(my_stops) == 1:
            fields["delivery_id"] = my_stops[0]["delivery_id"]
            statuses["delivery_id"] = "verified_record"
        elif len(my_stops) > 1:
            statuses["delivery_id"] = "ambiguous"
            clarifications.append({"field": "delivery_id", "question": "You have multiple open stops. Select the exact stop to update:", "options": my_stops})
        else:
            statuses["delivery_id"] = "missing"
            warnings.append("No open deliveries are currently assigned to you.")

    # -----------------------------------------------------------------------
    # 8. Admin Expense (VA-08) — NO camera+voice!
    # -----------------------------------------------------------------------
    elif workflow_id == "admin_expense":
        m_amt = re.search(r"\$\s*(\d+(?:\.\d{1,2})?)|\b(\d+(?:\.\d{1,2})?)\s+dollars?\b", low)
        if m_amt:
            fields["amount"] = float(m_amt.group(1) or m_amt.group(2))
            statuses["amount"] = "provided"
        else:
            statuses["amount"] = "missing"
            clarifications.append({"field": "amount", "question": "What was the exact dollar amount?", "options": []})

        m_cat = re.search(r"\bon\s+([A-Za-z][A-Za-z\s&'-]{2,40}?)(?:\s+at\s+|[.,;]|$)", norm, re.I)
        if m_cat:
            fields["category"] = m_cat.group(1).strip().title()
            statuses["category"] = "provided"
        else:
            statuses["category"] = "missing"
            clarifications.append({"field": "category", "question": "What expense category is this (e.g. Food Purchase, Supplies)?", "options": []})

        m_ven = re.search(r"\b(?:at|to|from)\s+([A-Za-z0-9&'.\-\s]{2,45}?)(?:[.,;]|$)", norm, re.I)
        if m_ven:
            fields["vendor"] = m_ven.group(1).strip().title()
            statuses["vendor"] = "provided"
        else:
            statuses["vendor"] = "missing"
            clarifications.append({"field": "vendor", "question": "Which vendor or store was paid?", "options": []})

        fields["purchase_date"] = date.today().isoformat()
        statuses["purchase_date"] = "verified_record"

    # -----------------------------------------------------------------------
    # 9. Pantry Needs List (VA-08)
    # -----------------------------------------------------------------------
    elif workflow_id == "pantry_needs":
        body = re.sub(r"^(?:please\s+)?(?:add|put)\s+", "", norm, flags=re.I)
        body = re.sub(r"\s+(?:to|on)\s+(?:our\s+|the\s+)?(?:pantry\s+)?needs?\s+list.*$", "", body, flags=re.I).strip()
        raw_items = [re.sub(r"[.,;!?]+$", "", x).strip() for x in re.split(r",|\band\b|\by\b", body, flags=re.I) if x.strip()]
        items = [_apply_product_alias(it, aliases) for it in raw_items if it]
        if items:
            fields["items"] = items
            statuses["items"] = "provided"
        else:
            statuses["items"] = "missing"
            clarifications.append({"field": "items", "question": "Which items should be added to the needs list?", "options": []})
        fields["priority"] = "high" if any(w in low for w in ("urgent", "critical", "out of")) else "medium"
        fields["target_quantity"] = 20

    # -----------------------------------------------------------------------
    # 10. Operational Help & Navigation (VA-08) — Read-only allowlisted
    # -----------------------------------------------------------------------
    elif workflow_id == "operational_help":
        nav_map = {
            "donations": ("#inventory", "Open Inventory & Donations to receive or trace donations."),
            "donation": ("#inventory", "Open Inventory & Donations to receive or trace donations."),
            "inventory": ("#inventory", "Open Inventory & Donations to count stock or check expiration lots."),
            "households": ("#households", "Open Households & Intake to check in neighbors or register a new household."),
            "intake": ("#households", "Open Households & Intake to check in neighbors or register a new household."),
            "check in": ("#households", "Open Households & Intake to check in a returning neighbor."),
            "distribution": ("#distribution", "Open Distribution for bag station counts and pickups."),
            "bags": ("#distribution", "Open Distribution for bag preparation and household bag hand-outs."),
            "volunteers": ("#volunteers", "Open Volunteers for shift check-in and assigned deliveries."),
            "shifts": ("#volunteers", "Open Volunteers to manage your shift."),
            "deliveries": ("#volunteers", "Open Volunteers to view and update your assigned delivery stops."),
            "reports": ("#reports", "Open Reports & Money for summaries, exports, and expense logs."),
            "expenses": ("#reports", "Open Reports & Money to review or record pantry expenses."),
            "settings": ("#settings", "Open Settings to adjust text size, voice guidance, and preferences."),
        }
        target_view = "#home"
        guidance = "Tap any large tile on Home, or tap 'Tap to speak' and say what you want to do (for example: 'Check in the Johnson family, four people and two bags')."
        for kw, (route, msg) in nav_map.items():
            if kw in low:
                target_view = route
                guidance = msg
                break
        fields["target_view"] = target_view
        fields["guidance"] = guidance
        statuses["target_view"] = "verified_record"

    return fields, statuses, candidates, warnings, clarifications


# ---------------------------------------------------------------------------
# Request Models
# ---------------------------------------------------------------------------

class VoiceFlagsUpdateRequest(BaseModel):
    voice_enabled: Optional[bool] = None
    external_speech_provider_enabled: Optional[bool] = None
    external_llm_enabled: Optional[bool] = None
    approved_speech_provider: Optional[str] = None
    approved_data_classes: Optional[List[str]] = None
    allowed_workflows: Optional[List[str]] = None


class VoicePreferencesUpdateRequest(BaseModel):
    guidance_level: Optional[str] = None
    text_size: Optional[str] = None
    spoken_readback_enabled: Optional[bool] = None
    private_readback_allowed: Optional[bool] = None
    language: Optional[str] = None
    reduced_motion: Optional[bool] = None
    voice_enabled: Optional[bool] = None
    pause_tolerance_ms: Optional[int] = Field(default=None, ge=1000, le=8000)
    contextual_help_enabled: Optional[bool] = None
    difficulty_prompts_enabled: Optional[bool] = None
    consent_version: Optional[str] = None


class VoiceDraftCreateRequest(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=1200)
    workflow_id: Optional[str] = None
    source_mode: str = "voice"
    locale: str = "en-US"


class VoiceDraftPatchRequest(BaseModel):
    revision: int = Field(..., ge=1)
    field_updates: Dict[str, Any] = Field(default_factory=dict)
    spoken_correction: Optional[str] = None


class VoiceDraftConfirmRequest(BaseModel):
    confirmed: bool = False
    revision: int = Field(..., ge=1)
    idempotency_key: str = Field(default="", max_length=120)


class CountingSessionUtteranceRequest(BaseModel):
    transcript: str = Field(..., min_length=1, max_length=1200)
    event_id: str = Field(..., min_length=1, max_length=120)
    locale: str = "en-US"
    confirm_clear: bool = False


class CountingLinePatchRequest(BaseModel):
    item_name: Optional[str] = None
    quantity: Optional[float] = Field(default=None, gt=0)
    unit: Optional[str] = None
    date_label_type: Optional[str] = None
    date_value: Optional[str] = None
    date_precision: Optional[str] = None
    storage_location: Optional[str] = None


class CountingSessionConfirmRequest(BaseModel):
    confirmed: bool = False
    revision: int = Field(..., ge=1)
    idempotency_key: str = Field(default="", max_length=120)


class VocabularyAliasCreateRequest(BaseModel):
    alias_type: str  # product | donor | unit | case_size
    spoken_term: str = Field(..., min_length=1, max_length=120)
    canonical_value: str = Field(..., min_length=1, max_length=160)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class VoiceTelemetryRequest(BaseModel):
    workflow_id: str
    input_mode: str = "voice"  # voice | manual | mixed
    outcome: str = "completed"  # completed | cancelled | fallback_manual | error
    duration_ms: int = Field(default=0, ge=0, le=3600000)
    error_code: str = Field(default="", max_length=64)


# ---------------------------------------------------------------------------
# Endpoints: Config, Feature Flags & User Preferences (VA-00, VA-01, VA-09)
# ---------------------------------------------------------------------------

@router.get("/config")
def get_voice_config(request: Request):
    ensure_st_josephs_tables()
    ensure_voice_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    role = _resolve_role(request)
    m = _m()
    with m.connect() as c:
        flags = _get_org_flags(c, org_id)
        prefs = _get_user_prefs(c, org_id, actor)
        aliases = _load_org_aliases(c, org_id)

    authorized_workflows = [
        {
            "workflow_id": wf["workflow_id"],
            "title": wf["title"],
            "short_label": wf["short_label"],
            "route": wf["route"],
            "required_fields": wf["required_fields"],
            "sensitive_fields": wf["sensitive_fields"],
            "confirm_label": wf["confirm_label"],
            "example_prompt": wf["example_prompt"],
            "guided_steps": wf["guided_steps"],
        }
        for wid, wf in WORKFLOW_REGISTRY.items()
        if wid in flags["allowed_workflows"] and _has_workflow_permission(role, wid)
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "role": role,
        "flags": flags,
        "preferences": prefs,
        "supported_locales": SUPPORTED_LOCALES,
        "workflows": authorized_workflows,
        "alias_counts": {k: len(v) for k, v in aliases.items()},
        "camera_voice_combined_supported": False,
    }


@router.put("/flags")
def update_voice_flags(payload: VoiceFlagsUpdateRequest, request: Request):
    _require_permission(request, "rbac:manage")
    ensure_voice_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        current = _get_org_flags(c, org_id)
        voice_enabled = current["voice_enabled"] if payload.voice_enabled is None else bool(payload.voice_enabled)
        ext_speech = current["external_speech_provider_enabled"] if payload.external_speech_provider_enabled is None else bool(payload.external_speech_provider_enabled)
        ext_llm = current["external_llm_enabled"] if payload.external_llm_enabled is None else bool(payload.external_llm_enabled)
        provider = payload.approved_speech_provider if payload.approved_speech_provider is not None else current["approved_speech_provider"]
        data_classes = payload.approved_data_classes if payload.approved_data_classes is not None else current["approved_data_classes"]
        allowed_wfs = (
            [w for w in payload.allowed_workflows if w in WORKFLOW_REGISTRY]
            if payload.allowed_workflows is not None
            else current["allowed_workflows"]
        )
        now = _now_iso()
        if _va_tables_ready():
            c.execute(
                """
                INSERT INTO va_feature_flags
                (org_id, voice_enabled, external_speech_provider_enabled, external_llm_enabled, approved_speech_provider, approved_data_classes_json, allowed_workflows_json, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(org_id) DO UPDATE SET
                    voice_enabled=excluded.voice_enabled,
                    external_speech_provider_enabled=excluded.external_speech_provider_enabled,
                    external_llm_enabled=excluded.external_llm_enabled,
                    approved_speech_provider=excluded.approved_speech_provider,
                    approved_data_classes_json=excluded.approved_data_classes_json,
                    allowed_workflows_json=excluded.allowed_workflows_json,
                    updated_by=excluded.updated_by,
                    updated_at=excluded.updated_at
                """,
                (
                    org_id,
                    int(voice_enabled),
                    int(ext_speech),
                    int(ext_llm),
                    provider,
                    json.dumps(data_classes),
                    json.dumps(allowed_wfs),
                    actor,
                    now,
                ),
            )
            updated = _get_org_flags(c, org_id)
        else:
            updated = {
                "org_id": org_id,
                "voice_enabled": voice_enabled,
                "external_speech_provider_enabled": ext_speech,
                "external_llm_enabled": ext_llm,
                "approved_speech_provider": provider,
                "approved_data_classes": data_classes,
                "allowed_workflows": allowed_wfs,
                "camera_voice_combined_enabled": False,
                "updated_by": actor,
                "updated_at": now,
            }
            _VA_MEM_FLAGS[org_id] = updated
    _va_audit(org_id, actor, "va_flags_updated", "va_feature_flags", str(org_id), {"voice_enabled": voice_enabled})
    return {"ok": True, "flags": updated}


@router.get("/preferences")
def get_voice_preferences(request: Request):
    ensure_voice_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        prefs = _get_user_prefs(c, org_id, actor)
    return {"preferences": prefs, "supported_locales": SUPPORTED_LOCALES}


@router.put("/preferences")
def update_voice_preferences(payload: VoicePreferencesUpdateRequest, request: Request):
    ensure_voice_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        cur = _get_user_prefs(c, org_id, actor)
        guidance = payload.guidance_level if payload.guidance_level is not None else cur["guidance_level"]
        if guidance not in GUIDANCE_LEVELS:
            raise HTTPException(422, f"guidance_level must be one of {GUIDANCE_LEVELS}.")
        text_size = payload.text_size if payload.text_size is not None else cur["text_size"]
        if text_size not in TEXT_SIZES:
            raise HTTPException(422, f"text_size must be one of {TEXT_SIZES}.")
        spoken_rb = cur["spoken_readback_enabled"] if payload.spoken_readback_enabled is None else bool(payload.spoken_readback_enabled)
        priv_rb = cur["private_readback_allowed"] if payload.private_readback_allowed is None else bool(payload.private_readback_allowed)
        lang = (payload.language or cur["language"] or "en-US").strip()[:16]
        red_motion = cur["reduced_motion"] if payload.reduced_motion is None else bool(payload.reduced_motion)
        v_en = cur["voice_enabled"] if payload.voice_enabled is None else bool(payload.voice_enabled)
        pause_ms = payload.pause_tolerance_ms if payload.pause_tolerance_ms is not None else cur["pause_tolerance_ms"]
        ctx_help = cur["contextual_help_enabled"] if payload.contextual_help_enabled is None else bool(payload.contextual_help_enabled)
        diff_prompts = cur["difficulty_prompts_enabled"] if payload.difficulty_prompts_enabled is None else bool(payload.difficulty_prompts_enabled)
        consent_ver = payload.consent_version if payload.consent_version is not None else cur["consent_version"]
        consent_at = _now_iso() if (payload.consent_version and payload.consent_version != cur["consent_version"]) else cur["consent_granted_at"]
        now = _now_iso()
        if _va_tables_ready():
            c.execute(
                """
                INSERT INTO va_user_preferences
                (org_id, user_email, guidance_level, text_size, spoken_readback_enabled, private_readback_allowed,
                 language, reduced_motion, voice_enabled, pause_tolerance_ms, contextual_help_enabled,
                 difficulty_prompts_enabled, consent_version, consent_granted_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(org_id, user_email) DO UPDATE SET
                    guidance_level=excluded.guidance_level,
                    text_size=excluded.text_size,
                    spoken_readback_enabled=excluded.spoken_readback_enabled,
                    private_readback_allowed=excluded.private_readback_allowed,
                    language=excluded.language,
                    reduced_motion=excluded.reduced_motion,
                    voice_enabled=excluded.voice_enabled,
                    pause_tolerance_ms=excluded.pause_tolerance_ms,
                    contextual_help_enabled=excluded.contextual_help_enabled,
                    difficulty_prompts_enabled=excluded.difficulty_prompts_enabled,
                    consent_version=excluded.consent_version,
                    consent_granted_at=excluded.consent_granted_at,
                    updated_at=excluded.updated_at
                """,
                (
                    org_id, actor, guidance, text_size, int(spoken_rb), int(priv_rb),
                    lang, int(red_motion), int(v_en), int(pause_ms), int(ctx_help),
                    int(diff_prompts), consent_ver, consent_at, now,
                ),
            )
            updated = _get_user_prefs(c, org_id, actor)
        else:
            updated = {
                "guidance_level": guidance,
                "text_size": text_size,
                "spoken_readback_enabled": spoken_rb,
                "private_readback_allowed": priv_rb,
                "language": lang,
                "reduced_motion": red_motion,
                "voice_enabled": v_en,
                "pause_tolerance_ms": int(pause_ms),
                "contextual_help_enabled": ctx_help,
                "difficulty_prompts_enabled": diff_prompts,
                "consent_version": consent_ver,
                "consent_granted_at": consent_at,
            }
            _VA_MEM_PREFS[(int(org_id), actor.strip().lower())] = updated
    return {"ok": True, "preferences": updated}


# ---------------------------------------------------------------------------
# Endpoints: Voice-to-Form Draft Engine (VA-02, VA-03, VA-04, VA-05, VA-08)
# ---------------------------------------------------------------------------

def _serialize_draft(row: Any) -> Dict[str, Any]:
    wf = WORKFLOW_REGISTRY.get(row["workflow_id"], {})
    fields = json.loads(row["fields_json"] or "{}")
    clarifications = json.loads(row["clarifications_json"] or "[]")
    return {
        "draft_id": row["draft_id"],
        "workflow_id": row["workflow_id"],
        "workflow_title": wf.get("title", row["workflow_id"]),
        "route": wf.get("route", "#home"),
        "confirm_label": wf.get("confirm_label", "Confirm & Save"),
        "schema_version": row["schema_version"],
        "operation": row["operation"],
        "revision": int(row["revision"]),
        "status": row["status"],
        "source_mode": row["source_mode"],
        "fields": fields,
        "field_status": json.loads(row["field_status_json"] or "{}"),
        "candidates": json.loads(row["candidates_json"] or "[]"),
        "warnings": json.loads(row["warnings_json"] or "[]"),
        "clarifications": clarifications,
        "ready_to_confirm": row["status"] == "draft" and len(clarifications) == 0,
        "requires_confirmation": True,
        "direct_write_allowed": False,
        "expires_at": row["expires_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.post("/draft")
def create_voice_draft(payload: VoiceDraftCreateRequest, request: Request):
    ensure_st_josephs_tables()
    ensure_voice_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()

    raw_text = payload.transcript.strip()
    if CAMERA_VOICE_PATTERNS.search(raw_text):
        raise HTTPException(400, "Combined camera and voice workflows are not supported. Use voice or the separate receipt photo tool independently.")

    inj = detect_and_sanitize_injection(raw_text)
    if inj.detected:
        raise HTTPException(
            400,
            "Spoken input contained disallowed instruction-override patterns and was blocked. Please describe the pantry task in plain language.",
        )

    with m.connect() as c:
        _purge_expired_drafts(c, org_id)
        flags = _get_org_flags(c, org_id)
        if not flags["voice_enabled"] and payload.source_mode == "voice":
            raise HTTPException(403, "Voice input is currently turned off for this pantry. Use manual touch or keyboard entry.")

        workflow_id = classify_intent(inj.sanitized_text, payload.workflow_id)
        if workflow_id not in flags["allowed_workflows"]:
            raise HTTPException(403, f"Voice workflow '{workflow_id}' is disabled by pantry settings. Use manual entry.")

        _require_workflow_permission(request, workflow_id)
        aliases = _load_org_aliases(c, org_id)
        fields, field_status, candidates, warnings, clarifications = _parse_workflow_fields(
            c, org_id, actor, workflow_id, inj.sanitized_text, payload.locale, aliases
        )

        draft_id = "vad_" + secrets.token_urlsafe(12)
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        exp_iso = (now_dt + timedelta(minutes=DRAFT_TTL_MINUTES)).isoformat()
        status = "clarification" if clarifications else "draft"

        draft_row_dict = {
            "draft_id": draft_id,
            "org_id": org_id,
            "user_email": actor,
            "workflow_id": workflow_id,
            "schema_version": SCHEMA_VERSION,
            "operation": workflow_id,
            "revision": 1,
            "status": status,
            "source_mode": payload.source_mode if payload.source_mode in ("voice", "text", "mixed") else "voice",
            "fields_json": json.dumps(fields, default=str),
            "field_status_json": json.dumps(field_status),
            "candidates_json": json.dumps(candidates, default=str),
            "warnings_json": json.dumps(warnings),
            "clarifications_json": json.dumps(clarifications, default=str),
            "idempotency_key": "",
            "result_json": "{}",
            "expires_at": exp_iso,
            "created_at": now_iso,
            "updated_at": now_iso,
            "confirmed_at": None,
        }
        if _va_tables_ready():
            c.execute(
                """
                INSERT INTO va_voice_drafts
                (draft_id, org_id, user_email, workflow_id, schema_version, operation, revision, status, source_mode,
                 fields_json, field_status_json, candidates_json, warnings_json, clarifications_json, expires_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    draft_id, org_id, actor, workflow_id, SCHEMA_VERSION, workflow_id, status,
                    draft_row_dict["source_mode"],
                    draft_row_dict["fields_json"],
                    draft_row_dict["field_status_json"],
                    draft_row_dict["candidates_json"],
                    draft_row_dict["warnings_json"],
                    draft_row_dict["clarifications_json"],
                    exp_iso, now_iso, now_iso,
                ),
            )
            row = c.execute("SELECT * FROM va_voice_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
        else:
            _VA_MEM_DRAFTS[draft_id] = draft_row_dict
            row = draft_row_dict
    # Audit metadata only — never raw speech transcript!
    _va_audit(org_id, actor, "va_draft_created", "va_voice_draft", draft_id, {"workflow_id": workflow_id, "status": status})
    return _serialize_draft(row)


@router.patch("/draft/{draft_id}")
def patch_voice_draft(draft_id: str, payload: VoiceDraftPatchRequest, request: Request):
    ensure_voice_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        _purge_expired_drafts(c, org_id)
        use_db = _va_tables_ready()
        if use_db:
            row = c.execute(
                "SELECT * FROM va_voice_drafts WHERE draft_id = ? AND org_id = ? AND lower(user_email) = lower(?)",
                (draft_id, org_id, actor),
            ).fetchone()
        else:
            cand_row = _VA_MEM_DRAFTS.get(draft_id)
            row = cand_row if (cand_row and int(cand_row["org_id"]) == int(org_id) and cand_row["user_email"].lower() == actor.lower()) else None
        if not row:
            raise HTTPException(404, "Voice draft not found.")
        if row["status"] == "expired":
            raise HTTPException(410, "This draft expired. Please start a new voice or manual entry.")
        if row["status"] in ("confirmed", "cancelled"):
            raise HTTPException(409, f"This draft is already {row['status']}.")
        if int(row["revision"]) != int(payload.revision):
            raise HTTPException(409, "Draft was updated elsewhere (stale revision). Please refresh and review.")

        workflow_id = row["workflow_id"]
        _require_workflow_permission(request, workflow_id)
        wf = WORKFLOW_REGISTRY[workflow_id]
        allowed_fields = set(wf["required_fields"]) | set(wf["optional_fields"]) | {"authorization_id", "permanent_household_size", "assignment_id"}

        fields = json.loads(row["fields_json"] or "{}")
        field_status = json.loads(row["field_status_json"] or "{}")
        candidates = json.loads(row["candidates_json"] or "[]")
        warnings = json.loads(row["warnings_json"] or "[]")

        # Optional spoken correction (e.g. spelling a name or changing one field without erasing others)
        if payload.spoken_correction:
            inj = detect_and_sanitize_injection(payload.spoken_correction)
            if inj.detected:
                raise HTTPException(400, "Correction contained disallowed patterns.")
            corr = inj.sanitized_text.strip()
            # Selective name spelling correction: "spell name M-a-r-y A-n-d-e-r-s-o-n" or "name is Mary Andersen"
            m_spell = re.search(r"\b(?:name\s+is|spelled|spell\s+name)\s+([A-Za-z][A-Za-z\s'-]{1,50})", corr, re.I)
            if m_spell and workflow_id == "new_household":
                fields["primary_contact"] = m_spell.group(1).strip().title()
                field_status["primary_contact"] = "provided"
            else:
                # Re-parse only fields explicitly mentioned in the correction
                aliases = _load_org_aliases(c, org_id)
                new_f, new_s, _, _, _ = _parse_workflow_fields(c, org_id, actor, workflow_id, corr, "en-US", aliases)
                for k, v in new_f.items():
                    if k in allowed_fields and new_s.get(k) == "provided" and v not in (None, "", []):
                        fields[k] = v
                        field_status[k] = "provided"

        # Apply explicit field updates (reject unknown fields!)
        for k, v in payload.field_updates.items():
            if k not in allowed_fields:
                raise HTTPException(400, f"Field '{k}' is not allowed for workflow '{workflow_id}'.")
            fields[k] = v
            field_status[k] = "provided"
            # If user selected a household candidate, populate verified record details
            if k == "household_id" and v:
                hrow = c.execute(
                    "SELECT id, primary_contact, household_size FROM sj_households WHERE org_id=? AND id=?",
                    (org_id, int(v)),
                ).fetchone()
                if not hrow:
                    raise HTTPException(404, "Selected household was not found in your pantry.")
                fields["household_name"] = hrow["primary_contact"]
                fields["permanent_household_size"] = int(hrow["household_size"] or 1)
                field_status["household_id"] = "verified_record"

        # Recompute remaining clarifications based on required fields
        clarifications: List[Dict[str, Any]] = []
        for req_f in wf["required_fields"]:
            val = fields.get(req_f)
            if val is None or val == "" or val == []:
                clarifications.append({"field": req_f, "question": f"Please provide {req_f.replace('_', ' ')}.", "options": []})

        new_rev = int(row["revision"]) + 1
        new_status = "clarification" if clarifications else "draft"
        now_iso = _now_iso()
        if use_db:
            c.execute(
                """
                UPDATE va_voice_drafts
                SET revision=?, status=?, fields_json=?, field_status_json=?, candidates_json=?, warnings_json=?, clarifications_json=?, updated_at=?
                WHERE draft_id=? AND org_id=?
                """,
                (
                    new_rev, new_status, json.dumps(fields, default=str), json.dumps(field_status),
                    json.dumps(candidates, default=str), json.dumps(warnings), json.dumps(clarifications, default=str),
                    now_iso, draft_id, org_id,
                ),
            )
            updated = c.execute("SELECT * FROM va_voice_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
        else:
            row.update({
                "revision": new_rev,
                "status": new_status,
                "fields_json": json.dumps(fields, default=str),
                "field_status_json": json.dumps(field_status),
                "candidates_json": json.dumps(candidates, default=str),
                "warnings_json": json.dumps(warnings),
                "clarifications_json": json.dumps(clarifications, default=str),
                "updated_at": now_iso,
            })
            updated = row
    return _serialize_draft(updated)


@router.post("/draft/{draft_id}/cancel")
def cancel_voice_draft(draft_id: str, request: Request):
    ensure_voice_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        use_db = _va_tables_ready()
        if use_db:
            row = c.execute(
                "SELECT * FROM va_voice_drafts WHERE draft_id = ? AND org_id = ? AND lower(user_email) = lower(?)",
                (draft_id, org_id, actor),
            ).fetchone()
        else:
            cand_row = _VA_MEM_DRAFTS.get(draft_id)
            row = cand_row if (cand_row and int(cand_row["org_id"]) == int(org_id) and cand_row["user_email"].lower() == actor.lower()) else None
        if not row:
            raise HTTPException(404, "Voice draft not found.")
        if row["status"] == "confirmed":
            raise HTTPException(409, "Confirmed drafts cannot be cancelled.")
        if use_db:
            c.execute(
                "UPDATE va_voice_drafts SET status='cancelled', fields_json='{}', candidates_json='[]', updated_at=? WHERE draft_id=? AND org_id=?",
                (_now_iso(), draft_id, org_id),
            )
        else:
            row["status"] = "cancelled"
            row["fields_json"] = "{}"
            row["candidates_json"] = "[]"
            row["updated_at"] = _now_iso()
    _va_audit(org_id, actor, "va_draft_cancelled", "va_voice_draft", draft_id, {"workflow_id": row["workflow_id"]})
    return {"ok": True, "draft_id": draft_id, "status": "cancelled"}


def _commit_canonical_workflow(workflow_id: str, fields: Dict[str, Any], request: Request, org_id: int, actor: str, idem_key: str) -> Dict[str, Any]:
    """Commit validated draft fields through Harborlight's canonical handlers — never bypassing safeguards."""
    m = _m()

    if workflow_id == "returning_checkin":
        hh_id = int(fields["household_id"])
        people_today = int(fields["individuals_served"])
        bags = int(fields["bag_quantity"])
        if fields.get("is_proxy_pickup"):
            if not fields.get("authorization_id"):
                raise HTTPException(400, "Authorized proxy record is required before confirming a neighbor proxy pickup.")
            res = record_neighbor_pickup(
                NeighborPickupRequest(
                    authorization_id=int(fields["authorization_id"]),
                    package_type=str(fields.get("package_type") or "Standard Household Bag"),
                    package_quantity=bags,
                ),
                request,
            )
            return {"canonical_action": "neighbor_pickup", "visit": res}

        visit_res = create_visit(
            VisitCreateRequest(
                household_id=hh_id,
                individuals_served=people_today,
                package_type=str(fields.get("package_type") or "Standard Household Bag"),
                package_quantity=bags,
                service_method="in_person",
            ),
            request,
        )
        return {"canonical_action": "visit_recorded", "visit": visit_res}

    if workflow_id == "new_household":
        res = create_household(
            HouseholdCreateRequest(
                primary_contact=str(fields["primary_contact"]).strip(),
                county=str(fields["county"]).strip(),
                zip_code=str(fields["zip_code"]).strip(),
                contact_info=str(fields.get("contact_info") or "").strip(),
                household_size=int(fields["household_size"]),
                notes=str(fields.get("notes") or "").strip(),
                allow_duplicate=bool(fields.get("allow_duplicate", False)),
            ),
            request,
        )
        return {"canonical_action": "household_created", "household": res}

    if workflow_id == "inventory_count":
        # Reconcile physical count — NEVER blindly adds to inventory!
        lots = fields.get("lots") or [fields]
        reconciled = []
        now_s = _now_iso()
        with m.connect() as c:
            for entry in lots:
                iname = str(entry["item_name"]).strip()
                counted_qty = int(round(float(entry["quantity"])))
                unit = str(entry.get("unit") or "units")
                existing = c.execute(
                    "SELECT id, quantity FROM inventory WHERE org_id=? AND lower(name)=lower(?)",
                    (org_id, iname),
                ).fetchone()
                if existing:
                    prev_qty = int(existing["quantity"] or 0)
                    delta = counted_qty - prev_qty
                    c.execute("UPDATE inventory SET quantity=?, updated_at=? WHERE id=?", (counted_qty, now_s, existing["id"]))
                    c.execute(
                        "INSERT INTO movements(item_id, delta, reason, note, created_at, org_id) VALUES(?,?,?,?,?,?)",
                        (existing["id"], delta, "Physical count reconciliation", f"Voice count reconciled ({prev_qty} -> {counted_qty})", now_s, org_id),
                    )
                    reconciled.append({"item_id": existing["id"], "item_name": iname, "previous_quantity": prev_qty, "counted_quantity": counted_qty, "variance": delta, "unit": unit, "date_value": entry.get("date_value", ""), "date_precision": entry.get("date_precision", "missing")})
                else:
                    row_new = c.execute(
                        "INSERT INTO inventory(name, category, quantity, unit, reorder_at, location, updated_at, org_id) VALUES(?,?,?,?,?,?,?,?) RETURNING id",
                        (iname, "Food", counted_qty, unit, 5, str(entry.get("storage_location") or "Main Pantry"), now_s, org_id),
                    ).fetchone()
                    iid = row_new["id"] if row_new else None
                    if iid:
                        c.execute(
                            "INSERT INTO movements(item_id, delta, reason, note, created_at, org_id) VALUES(?,?,?,?,?,?)",
                            (iid, counted_qty, "Physical count reconciliation", "Initial voice physical count", now_s, org_id),
                        )
                    reconciled.append({"item_id": iid, "item_name": iname, "previous_quantity": 0, "counted_quantity": counted_qty, "variance": counted_qty, "unit": unit, "date_value": entry.get("date_value", ""), "date_precision": entry.get("date_precision", "missing")})
        return {"canonical_action": "inventory_count_reconciled", "reconciled": reconciled}

    if workflow_id in ("inventory_receive", "donation_record"):
        lots = fields.get("lots") or [fields]
        received_lots = []
        for idx, entry in enumerate(lots):
            dl_type = str(entry.get("date_label_type") or "best_by")
            dval = str(entry.get("date_value") or "")
            dprec = str(entry.get("date_precision") or "missing")
            # Preserve precision without fabricating day: store full ISO date in date column only if day precision;
            # keep month/year precision in lot_number metadata so no day is ever invented!
            best_by = dval if (dl_type in ("best_by", "unknown") and dprec == "day") else ""
            use_by = dval if (dl_type == "use_by" and dprec == "day") else ""
            sell_by = dval if (dl_type == "sell_by" and dprec == "day") else ""
            lot_meta = f"date:{dl_type}:{dval}({dprec})" if (dval and dprec != "day") else ""
            res = receive_inventory(
                InventoryReceiveRequest(
                    source_type="donated" if workflow_id == "donation_record" else str(fields.get("source_type") or "donated"),
                    donor_or_vendor=str(fields.get("donor_or_vendor") or entry.get("donor_or_vendor") or "Walk-In Donor"),
                    item_name=str(entry["item_name"]).strip(),
                    category=str(fields.get("category") or "Food"),
                    quantity=float(entry["quantity"]),
                    unit=str(entry.get("unit") or fields.get("unit") or "units"),
                    lot_number=lot_meta,
                    storage_location=str(fields.get("storage_location") or "Main Pantry"),
                    best_by_date=best_by,
                    use_by_date=use_by,
                    sell_by_date=sell_by,
                    idempotency_key=f"{idem_key}:{idx}" if idem_key else None,
                ),
                request,
            )
            received_lots.append({"lot": res, "date_value": dval, "date_precision": dprec, "date_label_type": dl_type})
        return {"canonical_action": workflow_id, "lots": received_lots}

    if workflow_id == "inventory_distribute":
        res = give_general_household_bags(
            GiveGeneralBagsRequest(
                household_name=str(fields.get("household_name") or "Walk-In Neighbor"),
                household_size=int(fields.get("individuals_served") or 1),
                bag_quantity=int(fields["bag_quantity"]),
                note="Confirmed via voice distribution draft",
            ),
            request,
        )
        return {"canonical_action": "bags_distributed", "distribution": res}

    if workflow_id == "bag_preparation":
        res = create_package_batch(
            PackageBatchRequest(
                package_type=str(fields.get("package_type") or "Standard Household Bag"),
                prepared_qty=int(fields["prepared_qty"]),
            ),
            request,
        )
        return {"canonical_action": "package_batch_created", "batch": res}

    if workflow_id == "volunteer_shift":
        action = str(fields.get("shift_action") or "check_in")
        aid = fields.get("assignment_id")
        if not aid:
            raise HTTPException(400, "No eligible assigned shift selected for your account.")
        now_s = _now_iso()
        with m.connect() as c:
            row = c.execute(
                """
                SELECT a.id, a.status, p.email FROM volunteer_shift_assignments a
                JOIN people p ON p.id = a.person_id
                WHERE a.id=? AND a.org_id=? AND lower(p.email)=lower(?)
                """,
                (int(aid), org_id, actor),
            ).fetchone()
            if not row:
                raise HTTPException(403, "You can only update your own assigned shift.")
            if action == "check_in":
                if row["status"] == "Checked in":
                    return {"canonical_action": "shift_already_checked_in", "assignment_id": row["id"], "status": "Checked in"}
                c.execute(
                    "UPDATE volunteer_shift_assignments SET status='Checked in', check_in_at=? WHERE id=? AND org_id=?",
                    (now_s, row["id"], org_id),
                )
                return {"canonical_action": "shift_checked_in", "assignment_id": row["id"], "status": "Checked in"}
            c.execute(
                "UPDATE volunteer_shift_assignments SET status='Completed', check_out_at=? WHERE id=? AND org_id=?",
                (now_s, row["id"], org_id),
            )
            return {"canonical_action": "shift_checked_out", "assignment_id": row["id"], "status": "Completed"}

    if workflow_id == "assigned_delivery":
        did = int(fields["delivery_id"])
        res = update_delivery_status(
            did,
            DeliveryStatusUpdateRequest(
                status=str(fields["status"]),
                issue_note=str(fields.get("issue_note") or ""),
            ),
            request,
        )
        return {"canonical_action": "delivery_updated", "delivery": res}

    if workflow_id == "admin_expense":
        res = create_expense(
            ExpenseCreateRequest(
                purchase_date=str(fields.get("purchase_date") or date.today().isoformat()),
                vendor=str(fields["vendor"]).strip(),
                amount=float(fields["amount"]),
                category=str(fields["category"]).strip(),
                purpose=str(fields.get("purpose") or "Recorded via voice expense draft"),
                receipt_ref=str(fields.get("receipt_ref") or ""),
                no_receipt_reason=str(fields.get("no_receipt_reason") or ("Pending receipt upload" if not fields.get("receipt_ref") else "")),
            ),
            request,
        )
        return {"canonical_action": "expense_recorded", "expense": res}

    if workflow_id == "pantry_needs":
        created = []
        for it in fields.get("items") or []:
            res = upsert_pantry_need(
                PantryNeedRequest(
                    item_name=str(it).strip(),
                    target_quantity=float(fields.get("target_quantity") or 20),
                    priority=str(fields.get("priority") or "medium"),
                ),
                request,
            )
            created.append(res)
        return {"canonical_action": "pantry_needs_added", "needs": created}

    if workflow_id == "operational_help":
        return {"canonical_action": "navigation_help", "target_view": fields.get("target_view", "#home"), "guidance": fields.get("guidance", "")}

    raise HTTPException(400, f"Unsupported workflow '{workflow_id}'.")


@router.post("/draft/{draft_id}/confirm")
def confirm_voice_draft(draft_id: str, payload: VoiceDraftConfirmRequest, request: Request):
    ensure_st_josephs_tables()
    ensure_voice_tables()
    if payload.confirmed is not True:
        raise HTTPException(400, "Explicit confirmation (confirmed=true) is required before saving.")

    org_id = _org_id(request)
    actor = _actor(request)
    idem_key = (payload.idempotency_key or request.headers.get("Idempotency-Key") or "").strip()[:120]
    m = _m()

    use_db = _va_tables_ready()
    with m.connect() as c:
        _purge_expired_drafts(c, org_id)
        if idem_key:
            if use_db:
                prev = c.execute(
                    "SELECT * FROM va_voice_drafts WHERE org_id=? AND idempotency_key=? AND status='confirmed'",
                    (org_id, idem_key),
                ).fetchone()
            else:
                prev = next((d for d in _VA_MEM_DRAFTS.values() if int(d["org_id"]) == int(org_id) and d["idempotency_key"] == idem_key and d["status"] == "confirmed"), None)
            if prev:
                return {
                    "ok": True,
                    "idempotent_replay": True,
                    "draft_id": prev["draft_id"],
                    "workflow_id": prev["workflow_id"],
                    "result": json.loads(prev["result_json"] or "{}"),
                    "confirmed_at": prev["confirmed_at"],
                }

        if use_db:
            row = c.execute(
                "SELECT * FROM va_voice_drafts WHERE draft_id = ? AND org_id = ? AND lower(user_email) = lower(?)",
                (draft_id, org_id, actor),
            ).fetchone()
        else:
            cand_row = _VA_MEM_DRAFTS.get(draft_id)
            row = cand_row if (cand_row and int(cand_row["org_id"]) == int(org_id) and cand_row["user_email"].lower() == actor.lower()) else None
        if not row:
            raise HTTPException(404, "Voice draft not found.")
        if row["status"] == "confirmed":
            return {
                "ok": True,
                "idempotent_replay": True,
                "draft_id": draft_id,
                "workflow_id": row["workflow_id"],
                "result": json.loads(row["result_json"] or "{}"),
                "confirmed_at": row["confirmed_at"],
            }
        if row["status"] == "cancelled":
            raise HTTPException(409, "This draft was cancelled and cannot be confirmed.")
        if row["status"] == "expired":
            raise HTTPException(410, "This draft expired. Please create a new draft.")
        if int(row["revision"]) != int(payload.revision):
            raise HTTPException(409, "Draft revision mismatch. Please review the latest draft before confirming.")

        workflow_id = row["workflow_id"]
        # Re-verify live role permission at commit time! (Handles revoked role mid-draft)
        _require_workflow_permission(request, workflow_id)

        clarifications = json.loads(row["clarifications_json"] or "[]")
        if clarifications:
            raise HTTPException(422, f"Resolve missing or ambiguous fields before confirming: {clarifications[0].get('question')}")

        fields = json.loads(row["fields_json"] or "{}")

    # Commit via canonical Harborlight handlers
    result = _commit_canonical_workflow(workflow_id, fields, request, org_id, actor, idem_key or draft_id)
    now_iso = _now_iso()
    if use_db:
        with m.connect() as c:
            c.execute(
                """
                UPDATE va_voice_drafts
                SET status='confirmed', idempotency_key=?, result_json=?, confirmed_at=?, updated_at=?
                WHERE draft_id=? AND org_id=?
                """,
                (idem_key or draft_id, json.dumps(result, default=str), now_iso, now_iso, draft_id, org_id),
            )
    elif draft_id in _VA_MEM_DRAFTS:
        _VA_MEM_DRAFTS[draft_id].update({
            "status": "confirmed",
            "idempotency_key": idem_key or draft_id,
            "result_json": json.dumps(result, default=str),
            "confirmed_at": now_iso,
            "updated_at": now_iso,
        })
    _va_audit(org_id, actor, "va_draft_confirmed", "va_voice_draft", draft_id, {"workflow_id": workflow_id})
    return {
        "ok": True,
        "idempotent_replay": False,
        "draft_id": draft_id,
        "workflow_id": workflow_id,
        "result": result,
        "confirmed_at": now_iso,
    }


# ---------------------------------------------------------------------------
# Endpoints: Multi-Item Counting Sessions & Spoken Corrections (VA-06)
# ---------------------------------------------------------------------------

def _serialize_session(conn, session_row: Any) -> Dict[str, Any]:
    if _va_tables_ready():
        lines = conn.execute(
            "SELECT * FROM va_counting_lines WHERE session_id=? AND org_id=? AND status='active' ORDER BY created_at ASC",
            (session_row["session_id"], session_row["org_id"]),
        ).fetchall()
    else:
        lines = [l for l in _VA_MEM_LINES.get(session_row["session_id"], []) if l["status"] == "active"]
    line_list = [
        {
            "line_id": l["line_id"],
            "item_id": l["item_id"],
            "item_name": l["item_name"],
            "quantity": int(l["quantity"]) if float(l["quantity"]).is_integer() else float(l["quantity"]),
            "unit": l["unit"],
            "operation": l["operation"],
            "date_label_type": l["date_label_type"],
            "date_value": l["date_value"],
            "date_precision": l["date_precision"],
            "printed_date_text": l["printed_date_text"],
            "donor_or_vendor": l["donor_or_vendor"],
            "storage_location": l["storage_location"],
            "last_delta": int(l["last_delta"]) if float(l["last_delta"]).is_integer() else float(l["last_delta"]),
        }
        for l in lines
    ]
    return {
        "session_id": session_row["session_id"],
        "status": session_row["status"],
        "revision": int(session_row["revision"]),
        "line_count": len(line_list),
        "total_units": sum(float(l["quantity"]) for l in line_list),
        "lines": line_list,
        "expires_at": session_row["expires_at"],
        "updated_at": session_row["updated_at"],
    }


@router.post("/counting-sessions")
def create_counting_session(request: Request):
    ensure_st_josephs_tables()
    ensure_voice_tables()
    _require_workflow_permission(request, "counting_session")
    org_id = _org_id(request)
    actor = _actor(request)
    sid = "vcs_" + secrets.token_urlsafe(10)
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    exp_iso = (now_dt + timedelta(minutes=SESSION_TTL_MINUTES)).isoformat()
    m = _m()
    with m.connect() as c:
        if _va_tables_ready():
            c.execute(
                """
                INSERT INTO va_counting_sessions(session_id, org_id, user_email, status, revision, event_ids_json, expires_at, created_at, updated_at)
                VALUES(?, ?, ?, 'active', 1, '[]', ?, ?, ?)
                """,
                (sid, org_id, actor, exp_iso, now_iso, now_iso),
            )
            row = c.execute("SELECT * FROM va_counting_sessions WHERE session_id=?", (sid,)).fetchone()
        else:
            row = {
                "session_id": sid, "org_id": org_id, "user_email": actor, "status": "active",
                "revision": 1, "event_ids_json": "[]", "idempotency_key": "", "result_json": "{}",
                "expires_at": exp_iso, "created_at": now_iso, "updated_at": now_iso, "confirmed_at": None,
            }
            _VA_MEM_SESSIONS[sid] = row
            _VA_MEM_LINES[sid] = []
        return _serialize_session(c, row)


@router.post("/counting-sessions/{session_id}/utterance")
def add_counting_session_utterance(session_id: str, payload: CountingSessionUtteranceRequest, request: Request):
    ensure_voice_tables()
    _require_workflow_permission(request, "counting_session")
    org_id = _org_id(request)
    actor = _actor(request)
    inj = detect_and_sanitize_injection(payload.transcript)
    if inj.detected:
        raise HTTPException(400, "Utterance contained disallowed patterns.")
    text = inj.sanitized_text.strip()
    norm = normalize_spoken_numbers_in_text(text)
    low = norm.lower()
    m = _m()

    with m.connect() as c:
        _purge_expired_drafts(c, org_id)
        srow = c.execute(
            "SELECT * FROM va_counting_sessions WHERE session_id=? AND org_id=? AND lower(user_email)=lower(?)",
            (session_id, org_id, actor),
        ).fetchone()
        if not srow:
            raise HTTPException(404, "Counting session not found.")
        if srow["status"] != "active":
            raise HTTPException(409, f"Counting session is {srow['status']} and cannot be modified.")

        event_ids: List[str] = json.loads(srow["event_ids_json"] or "[]")
        if payload.event_id in event_ids:
            # Safe deduplication against retries or duplicate interim events!
            out = _serialize_session(c, srow)
            out["deduplicated"] = True
            return out

        aliases = _load_org_aliases(c, org_id)
        now_iso = _now_iso()
        active_lines = c.execute(
            "SELECT * FROM va_counting_lines WHERE session_id=? AND org_id=? AND status='active' ORDER BY updated_at DESC",
            (session_id, org_id),
        ).fetchall()
        last_line = active_lines[0] if active_lines else None
        notice = ""
        clarification = None

        # 1) Undo / remove last item
        if re.search(r"\b(remove\s+last(?:\s+item)?|undo(?:\s+last)?|delete\s+last)\b", low):
            if last_line:
                c.execute("UPDATE va_counting_lines SET status='removed', updated_at=? WHERE line_id=?", (now_iso, last_line["line_id"]))
                notice = f"Removed {last_line['item_name']}."
            else:
                notice = "No items to remove."

        # 2) Start over (requires confirm_clear=True)
        elif re.search(r"\b(start\s+over|clear\s+(?:all|session)|reset\s+count)\b", low):
            if not payload.confirm_clear:
                out = _serialize_session(c, srow)
                out["clarification"] = {"action": "confirm_clear", "question": "Clear all items in this counting session? Confirm to start over."}
                return out
            c.execute("UPDATE va_counting_lines SET status='removed', updated_at=? WHERE session_id=? AND org_id=?", (now_iso, session_id, org_id))
            notice = "Cleared counting session."

        # 3) Incremental correction: "actually eight more, not six" -> replaces previous increment!
        elif re.search(r"\bactually\s+(\d+(?:\.\d+)?)\s+(?:(?:more|cans?|boxes?|bags?|lbs?|units?|items?)\s*)*,?\s*not\s+(\d+(?:\.\d+)?)\b", low):
            mc = re.search(r"\bactually\s+(\d+(?:\.\d+)?)\s+(?:(?:more|cans?|boxes?|bags?|lbs?|units?|items?)\s*)*,?\s*not\s+(\d+(?:\.\d+)?)\b", low)
            new_inc = float(mc.group(1))
            old_inc = float(mc.group(2))
            if not last_line:
                clarification = {"question": "There is no previous item to correct yet."}
            else:
                prev_delta = float(last_line["last_delta"] or 0)
                # Adjust by replacing old_inc with new_inc (so 20 + 6 = 26 -> 26 - 6 + 8 = 28!)
                if abs(prev_delta - old_inc) < 0.001 or prev_delta > 0:
                    updated_qty = float(last_line["quantity"]) - old_inc + new_inc
                else:
                    updated_qty = new_inc
                if updated_qty <= 0:
                    clarification = {"question": "Correction would result in zero or negative quantity. Please edit the line directly."}
                else:
                    c.execute(
                        "UPDATE va_counting_lines SET quantity=?, last_delta=?, updated_at=? WHERE line_id=?",
                        (updated_qty, new_inc, now_iso, last_line["line_id"]),
                    )
                    notice = f"Updated {last_line['item_name']} from {int(last_line['quantity'])} to {int(updated_qty)} {last_line['unit']}."

        # 4) Add more to same item/date: "another six same date", "plus 4 more"
        elif re.search(r"\b(another|plus|add)\s+(\d+(?:\.\d+)?)\b", low) and re.search(r"\b(same\s+date|more|of\s+those|same)\b", low):
            ma = re.search(r"\b(?:another|plus|add)\s+(\d+(?:\.\d+)?)\b", low)
            add_qty = float(ma.group(1))
            if not last_line:
                clarification = {"question": "Which item should I add those to?"}
            else:
                new_qty = float(last_line["quantity"]) + add_qty
                c.execute(
                    "UPDATE va_counting_lines SET quantity=?, last_delta=?, updated_at=? WHERE line_id=?",
                    (new_qty, add_qty, now_iso, last_line["line_id"]),
                )
                notice = f"Added {int(add_qty)} to {last_line['item_name']} (now {int(new_qty)} {last_line['unit']})."

        # 5) Normal item entry (supports semicolon-separated items AND multi-lot split dates!)
        else:
            # First check if the whole utterance is a single item split into multiple date lots
            base_parsed = _extract_item_qty_unit(text, aliases)
            multi_lots = _extract_multi_lots(text, base_parsed["item_name"], base_parsed["unit"] or "units", aliases)
            entries: List[Dict[str, Any]] = []
            if multi_lots:
                entries = multi_lots
            else:
                segments = [seg.strip() for seg in re.split(r";|\band\s+(?=\d+\s+(?:cans?|boxes?|bags?|lbs?|pounds?|jars?|bottles?|packs?))", norm, flags=re.I) if seg.strip()]
                for seg in segments:
                    parsed = _extract_item_qty_unit(seg, aliases)
                    if parsed["item_name"] and parsed["quantity"] is not None and parsed["quantity"] > 0:
                        entries.append(parsed)

            if not entries:
                clarification = {"question": "Could not find an item name and quantity. Try saying '20 cans of peas best by Jan 2028'."}
            else:
                for entry in entries:
                    iname = entry["item_name"]
                    qty = float(entry["quantity"])
                    unit = entry.get("unit") or "units"
                    dl_type = entry.get("date_label_type") or "unknown"
                    dval = entry.get("date_value") or ""
                    dprec = entry.get("date_precision") or "missing"
                    printed = entry.get("printed_date_text") or ""

                    # Group ONLY if product, unit, date_label_type, date_value, and date_precision all match!
                    existing_line = c.execute(
                        """
                        SELECT * FROM va_counting_lines
                        WHERE session_id=? AND org_id=? AND status='active'
                          AND lower(item_name)=lower(?) AND lower(unit)=lower(?)
                          AND date_label_type=? AND date_value=? AND date_precision=?
                        LIMIT 1
                        """,
                        (session_id, org_id, iname, unit, dl_type, dval, dprec),
                    ).fetchone()
                    if existing_line:
                        new_q = float(existing_line["quantity"]) + qty
                        c.execute(
                            "UPDATE va_counting_lines SET quantity=?, last_delta=?, updated_at=? WHERE line_id=?",
                            (new_q, qty, now_iso, existing_line["line_id"]),
                        )
                    else:
                        lid = "vcl_" + secrets.token_urlsafe(8)
                        c.execute(
                            """
                            INSERT INTO va_counting_lines
                            (line_id, session_id, org_id, item_name, quantity, unit, operation, date_label_type, date_value, date_precision, printed_date_text, donor_or_vendor, last_delta, status, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, 'count', ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                            """,
                            (lid, session_id, org_id, iname, qty, unit, dl_type, dval, dprec, printed, entry.get("donor_or_vendor", ""), qty, now_iso, now_iso),
                        )
                notice = f"Recorded {len(entries)} item line(s) in draft."

        event_ids.append(payload.event_id)
        new_rev = int(srow["revision"]) + 1
        c.execute(
            "UPDATE va_counting_sessions SET revision=?, event_ids_json=?, updated_at=? WHERE session_id=? AND org_id=?",
            (new_rev, json.dumps(event_ids[-200:]), now_iso, session_id, org_id),
        )
        updated_srow = c.execute("SELECT * FROM va_counting_sessions WHERE session_id=?", (session_id,)).fetchone()
        out = _serialize_session(c, updated_srow)
        out["deduplicated"] = False
        out["notice"] = notice
        if clarification:
            out["clarification"] = clarification
        return out


@router.patch("/counting-sessions/{session_id}/lines/{line_id}")
def patch_counting_line(session_id: str, line_id: str, payload: CountingLinePatchRequest, request: Request):
    ensure_voice_tables()
    _require_workflow_permission(request, "counting_session")
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        srow = c.execute(
            "SELECT * FROM va_counting_sessions WHERE session_id=? AND org_id=? AND lower(user_email)=lower(?) AND status='active'",
            (session_id, org_id, actor),
        ).fetchone()
        if not srow:
            raise HTTPException(404, "Active counting session not found.")
        lrow = c.execute(
            "SELECT * FROM va_counting_lines WHERE line_id=? AND session_id=? AND org_id=? AND status='active'",
            (line_id, session_id, org_id),
        ).fetchone()
        if not lrow:
            raise HTTPException(404, "Counting line not found.")
        now_iso = _now_iso()
        c.execute(
            """
            UPDATE va_counting_lines
            SET item_name=?, quantity=?, unit=?, date_label_type=?, date_value=?, date_precision=?, storage_location=?, updated_at=?
            WHERE line_id=? AND org_id=?
            """,
            (
                payload.item_name if payload.item_name is not None else lrow["item_name"],
                payload.quantity if payload.quantity is not None else lrow["quantity"],
                payload.unit if payload.unit is not None else lrow["unit"],
                payload.date_label_type if payload.date_label_type is not None else lrow["date_label_type"],
                payload.date_value if payload.date_value is not None else lrow["date_value"],
                payload.date_precision if payload.date_precision is not None else lrow["date_precision"],
                payload.storage_location if payload.storage_location is not None else lrow["storage_location"],
                now_iso, line_id, org_id,
            ),
        )
        c.execute("UPDATE va_counting_sessions SET revision=revision+1, updated_at=? WHERE session_id=?", (now_iso, session_id))
        updated_srow = c.execute("SELECT * FROM va_counting_sessions WHERE session_id=?", (session_id,)).fetchone()
        return _serialize_session(c, updated_srow)


@router.post("/counting-sessions/{session_id}/confirm")
def confirm_counting_session(session_id: str, payload: CountingSessionConfirmRequest, request: Request):
    ensure_st_josephs_tables()
    ensure_voice_tables()
    if payload.confirmed is not True:
        raise HTTPException(400, "Explicit confirmation (confirmed=true) is required.")
    _require_workflow_permission(request, "counting_session")
    org_id = _org_id(request)
    actor = _actor(request)
    idem_key = (payload.idempotency_key or request.headers.get("Idempotency-Key") or "").strip()[:120]
    m = _m()
    with m.connect() as c:
        srow = c.execute(
            "SELECT * FROM va_counting_sessions WHERE session_id=? AND org_id=? AND lower(user_email)=lower(?)",
            (session_id, org_id, actor),
        ).fetchone()
        if not srow:
            raise HTTPException(404, "Counting session not found.")
        if srow["status"] == "confirmed":
            return {"ok": True, "idempotent_replay": True, "session_id": session_id, "result": json.loads(srow["result_json"] or "{}")}
        if srow["status"] != "active":
            raise HTTPException(409, f"Counting session is {srow['status']}.")
        if int(srow["revision"]) != int(payload.revision):
            raise HTTPException(409, "Counting session changed; please review before confirming.")
        lines = c.execute(
            "SELECT * FROM va_counting_lines WHERE session_id=? AND org_id=? AND status='active'",
            (session_id, org_id),
        ).fetchall()
        if not lines:
            raise HTTPException(422, "Add at least one item before confirming the counting session.")

        # Aggregate totals by item_name for stock reconciliation while preserving lot breakdown
        grouped_totals: Dict[str, Dict[str, Any]] = {}
        lot_breakdown = []
        for l in lines:
            key = str(l["item_name"]).strip().lower()
            if key not in grouped_totals:
                grouped_totals[key] = {"item_name": l["item_name"], "quantity": 0.0, "unit": l["unit"], "storage_location": l["storage_location"]}
            grouped_totals[key]["quantity"] += float(l["quantity"])
            lot_breakdown.append({"line_id": l["line_id"], "item_name": l["item_name"], "quantity": l["quantity"], "unit": l["unit"], "date_value": l["date_value"], "date_precision": l["date_precision"]})

    result = _commit_canonical_workflow("inventory_count", {"lots": list(grouped_totals.values())}, request, org_id, actor, idem_key or session_id)
    result["lot_breakdown"] = lot_breakdown
    now_iso = _now_iso()
    with m.connect() as c:
        c.execute(
            "UPDATE va_counting_sessions SET status='confirmed', idempotency_key=?, result_json=?, confirmed_at=?, updated_at=? WHERE session_id=? AND org_id=?",
            (idem_key or session_id, json.dumps(result, default=str), now_iso, now_iso, session_id, org_id),
        )
    _va_audit(org_id, actor, "va_counting_session_confirmed", "va_counting_session", session_id, {"line_count": len(lot_breakdown)})
    return {"ok": True, "idempotent_replay": False, "session_id": session_id, "result": result, "confirmed_at": now_iso}


@router.post("/counting-sessions/{session_id}/cancel")
def cancel_counting_session(session_id: str, request: Request):
    ensure_voice_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        if _va_tables_ready():
            srow = c.execute(
                "SELECT * FROM va_counting_sessions WHERE session_id=? AND org_id=? AND lower(user_email)=lower(?)",
                (session_id, org_id, actor),
            ).fetchone()
            if not srow:
                raise HTTPException(404, "Counting session not found.")
            c.execute("UPDATE va_counting_sessions SET status='cancelled', updated_at=? WHERE session_id=?", (_now_iso(), session_id))
        else:
            srow = _VA_MEM_SESSIONS.get(session_id)
            if not srow or int(srow["org_id"]) != int(org_id):
                raise HTTPException(404, "Counting session not found.")
            srow["status"] = "cancelled"
            srow["updated_at"] = _now_iso()
    return {"ok": True, "session_id": session_id, "status": "cancelled"}


# ---------------------------------------------------------------------------
# Endpoints: Tenant Vocabulary Aliases (VA-07)
# ---------------------------------------------------------------------------

@router.get("/aliases")
def list_vocabulary_aliases(request: Request):
    ensure_voice_tables()
    _require_permission(request, "inventory:read")
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = c.execute(
            "SELECT id, alias_type, spoken_term, canonical_value, metadata_json, approved_by, created_at FROM va_vocabulary_aliases WHERE org_id=? ORDER BY alias_type, spoken_term",
            (org_id,),
        ).fetchall()
    return {
        "aliases": [
            {
                "id": r["id"],
                "alias_type": r["alias_type"],
                "spoken_term": r["spoken_term"],
                "canonical_value": r["canonical_value"],
                "metadata": json.loads(r["metadata_json"] or "{}"),
                "approved_by": r["approved_by"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    }


@router.post("/aliases")
def create_vocabulary_alias(payload: VocabularyAliasCreateRequest, request: Request):
    ensure_voice_tables()
    _require_permission(request, "inventory:write")
    if payload.alias_type not in ("product", "donor", "unit", "case_size"):
        raise HTTPException(422, "alias_type must be product, donor, unit, or case_size. Household aliases are prohibited.")
    org_id = _org_id(request)
    actor = _actor(request)
    now_iso = _now_iso()
    spoken = payload.spoken_term.strip().lower()
    canon = payload.canonical_value.strip()
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            INSERT INTO va_vocabulary_aliases(org_id, alias_type, spoken_term, canonical_value, metadata_json, approved_by, created_at)
            VALUES(?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(org_id, alias_type, spoken_term) DO UPDATE SET
                canonical_value=excluded.canonical_value,
                metadata_json=excluded.metadata_json,
                approved_by=excluded.approved_by
            """,
            (org_id, payload.alias_type, spoken, canon, json.dumps(payload.metadata), actor, now_iso),
        )
        row = c.execute(
            "SELECT * FROM va_vocabulary_aliases WHERE org_id=? AND alias_type=? AND spoken_term=?",
            (org_id, payload.alias_type, spoken),
        ).fetchone()
    _va_audit(org_id, actor, "va_alias_saved", "va_vocabulary_alias", str(row["id"]), {"alias_type": payload.alias_type})
    return {"ok": True, "alias": dict(row)}


@router.delete("/aliases/{alias_id}")
def delete_vocabulary_alias(alias_id: int, request: Request):
    ensure_voice_tables()
    _require_permission(request, "inventory:write")
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        res = c.execute("DELETE FROM va_vocabulary_aliases WHERE id=? AND org_id=?", (alias_id, org_id))
        if res.rowcount == 0:
            raise HTTPException(404, "Alias not found.")
    _va_audit(org_id, actor, "va_alias_deleted", "va_vocabulary_alias", str(alias_id), {})
    return {"ok": True, "deleted_id": alias_id}


# ---------------------------------------------------------------------------
# Endpoints: Aggregate Zero-PII Telemetry & Pilot Metrics (VA-10, VA-11)
# ---------------------------------------------------------------------------

@router.post("/telemetry")
def record_voice_telemetry(payload: VoiceTelemetryRequest, request: Request):
    ensure_voice_tables()
    org_id = _org_id(request)
    if payload.workflow_id not in WORKFLOW_REGISTRY:
        raise HTTPException(400, "Unknown workflow_id.")
    mode = payload.input_mode if payload.input_mode in ("voice", "manual", "mixed") else "voice"
    outcome = payload.outcome if payload.outcome in ("completed", "cancelled", "fallback_manual", "error") else "completed"
    # Strip any accidental PII from error_code
    safe_err = re.sub(r"[^a-zA-Z0-9_:\-]", "", payload.error_code or "")[:48]
    m = _m()
    if _va_tables_ready():
        with m.connect() as c:
            c.execute(
                "INSERT INTO va_telemetry_events(org_id, workflow_id, input_mode, outcome, duration_ms, error_code, created_at) VALUES(?,?,?,?,?,?,?)",
                (org_id, payload.workflow_id, mode, outcome, int(payload.duration_ms), safe_err, _now_iso()),
            )
    else:
        _VA_MEM_TELEMETRY.setdefault(int(org_id), []).append(
            {"workflow_id": payload.workflow_id, "input_mode": mode, "outcome": outcome, "duration_ms": int(payload.duration_ms), "error_code": safe_err}
        )
    return {"ok": True}


@router.get("/pilot-metrics")
def get_voice_pilot_metrics(request: Request):
    """Aggregate operational pilot metrics (zero individual scoring, zero transcripts/PII)."""
    ensure_voice_tables()
    _require_permission(request, "reports:read")
    org_id = _org_id(request)
    m = _m()
    if _va_tables_ready():
        with m.connect() as c:
            rows = c.execute(
                "SELECT workflow_id, input_mode, outcome, duration_ms, error_code FROM va_telemetry_events WHERE org_id=?",
                (org_id,),
            ).fetchall()
    else:
        rows = _VA_MEM_TELEMETRY.get(int(org_id), [])

    by_wf: Dict[str, Dict[str, List[int]]] = {}
    total_completed = 0
    no_typing_completed = 0
    error_count = 0
    for r in rows:
        wf = r["workflow_id"]
        by_wf.setdefault(wf, {"voice_ms": [], "manual_ms": [], "errors": []})
        if r["outcome"] == "completed":
            total_completed += 1
            if r["input_mode"] == "voice":
                no_typing_completed += 1
                by_wf[wf]["voice_ms"].append(int(r["duration_ms"]))
            else:
                by_wf[wf]["manual_ms"].append(int(r["duration_ms"]))
        elif r["outcome"] == "error":
            error_count += 1
            by_wf[wf]["errors"].append(1)

    workflow_summary = {}
    for wf, stats in by_wf.items():
        workflow_summary[wf] = {
            "voice_sample_size": len(stats["voice_ms"]),
            "voice_median_ms": int(median(stats["voice_ms"])) if stats["voice_ms"] else None,
            "manual_sample_size": len(stats["manual_ms"]),
            "manual_median_ms": int(median(stats["manual_ms"])) if stats["manual_ms"] else None,
            "error_count": len(stats["errors"]),
        }

    return {
        "org_id": org_id,
        "total_events": len(rows),
        "total_completed": total_completed,
        "no_typing_completion_rate": round(no_typing_completed / total_completed, 3) if total_completed else None,
        "error_count": error_count,
        "targets": {
            "returning_checkin_median_ms": 20000,
            "new_household_median_ms": 60000,
            "no_typing_completion_rate": 0.90,
        },
        "workflows": workflow_summary,
    }
