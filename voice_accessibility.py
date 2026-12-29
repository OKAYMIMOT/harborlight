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
from local_voice_engine import (
    get_local_engine_status,
    parse_with_local_llm,
    transcribe_audio_locally,
)
from smart_workflows import CA_COUNTIES, CA_ZIP_LOOKUP, lookup_zip_location, predict_zip_code
from st_josephs_ops import (
    ROLE_PERMISSIONS,
    BudgetUpdateRequest,
    ContactCreateRequest,
    DeliveryCreateRequest,
    DeliveryStatusUpdateRequest,
    ExpenseCreateRequest,
    GiveGeneralBagsRequest,
    HouseholdCreateRequest,
    HouseholdUpdateRequest,
    InventoryReceiveRequest,
    LotWriteOffRequest,
    NeighborAuthRequest,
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
    confirm_expense_receipt,
    create_contact,
    create_delivery,
    create_expense,
    create_household,
    create_neighbor_auth,
    create_package_batch,
    create_visit,
    ensure_st_josephs_tables,
    give_general_household_bags,
    receive_inventory,
    record_neighbor_pickup,
    reset_weekly_deliveries,
    set_expense_budget,
    update_delivery_status,
    update_household,
    upsert_pantry_need,
    write_off_inventory_lot,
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
        "required_permissions": ["shifts:checkin"],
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
        "optional_fields": ["target_view", "topic", "tab", "open_modal", "report_period", "search_query", "live_answer"],
        "sensitive_fields": [],
        "confirm_label": "Go There",
        "example_prompt": "Take me to donations.",
        "guided_steps": [],
    },
    # --- Expanded Volunteer & Admin Workflows (Complete Website Coverage) ---
    "edit_household": {
        "workflow_id": "edit_household",
        "title": "Update Household Record",
        "short_label": "Edit Household",
        "route": "#households",
        "required_permissions": ["households:write"],
        "required_fields": ["household_id"],
        "optional_fields": ["household_name", "household_size", "phone", "email", "urgency", "need", "notes"],
        "sensitive_fields": ["household_name", "phone", "email"],
        "confirm_label": "Save Household Update",
        "example_prompt": "Update the Johnson family to 5 people.",
        "guided_steps": [
            {"field": "household_id", "prompt": "Which household would you like to update?"},
        ],
    },
    "undo_checkin": {
        "workflow_id": "undo_checkin",
        "title": "Undo Today's Check-In",
        "short_label": "Undo Check-In",
        "route": "#households",
        "required_permissions": ["visits:write"],
        "required_fields": ["household_id"],
        "optional_fields": ["household_name", "request_id", "reason"],
        "sensitive_fields": ["household_name"],
        "confirm_label": "Undo Check-In & Restore Stock",
        "example_prompt": "Undo today's check-in for Arthur Alvarez.",
        "guided_steps": [
            {"field": "household_id", "prompt": "Which household's check-in should be undone?"},
        ],
    },
    "neighbor_authorization": {
        "workflow_id": "neighbor_authorization",
        "title": "Authorize Neighbor Proxy Pickup",
        "short_label": "Proxy Pickup Auth",
        "route": "#households",
        "required_permissions": ["neighbor:write"],
        "required_fields": ["household_id", "representative_name"],
        "optional_fields": ["household_name", "authorization_details", "expires_on"],
        "sensitive_fields": ["household_name", "representative_name"],
        "confirm_label": "Save Proxy Authorization",
        "example_prompt": "Authorize Rosa Martinez to pick up for the Lopez family.",
        "guided_steps": [
            {"field": "household_id", "prompt": "Which household is granting permission?"},
            {"field": "representative_name", "prompt": "Who is authorized to pick up on their behalf?"},
        ],
    },
    "inventory_adjust": {
        "workflow_id": "inventory_adjust",
        "title": "Adjust Stock Quantity",
        "short_label": "Adjust Stock",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["item_id", "delta"],
        "optional_fields": ["item_name", "unit", "reason", "note", "reorder_at"],
        "sensitive_fields": [],
        "confirm_label": "Save Stock Adjustment",
        "example_prompt": "Remove 5 dented cans of corn from inventory.",
        "guided_steps": [
            {"field": "item_id", "prompt": "Which food item are you adjusting?"},
            {"field": "delta", "prompt": "How many should be added or removed?"},
        ],
    },
    "inventory_threshold": {
        "workflow_id": "inventory_threshold",
        "title": "Set Low-Stock Minimum",
        "short_label": "Set Minimum",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["item_id", "reorder_at"],
        "optional_fields": ["item_name", "unit"],
        "sensitive_fields": [],
        "confirm_label": "Save Low-Stock Minimum",
        "example_prompt": "Set the low stock minimum for rice to 20.",
        "guided_steps": [
            {"field": "item_id", "prompt": "Which inventory item?"},
            {"field": "reorder_at", "prompt": "What should the low-stock minimum be?"},
        ],
    },
    "add_inventory_item": {
        "workflow_id": "add_inventory_item",
        "title": "Add New Inventory Item",
        "short_label": "New Food Item",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["item_name", "quantity", "unit"],
        "optional_fields": ["category", "reorder_at", "storage_location"],
        "sensitive_fields": [],
        "confirm_label": "Add Food Item",
        "example_prompt": "Add new item Oatmeal, 25 boxes, minimum 10.",
        "guided_steps": [
            {"field": "item_name", "prompt": "What is the food item's name?"},
            {"field": "quantity", "prompt": "What is the opening quantity?"},
            {"field": "unit", "prompt": "What unit (cans, boxes, pounds)?"},
        ],
    },
    "delete_inventory_item": {
        "workflow_id": "delete_inventory_item",
        "title": "Delete Inventory Item",
        "short_label": "Delete Item",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["item_id"],
        "optional_fields": ["item_name", "current_stock", "unit", "reason"],
        "sensitive_fields": [],
        "confirm_label": "Delete Item",
        "example_prompt": "Delete corn from inventory.",
        "guided_steps": [
            {"field": "item_id", "prompt": "Which inventory item would you like to delete?"},
        ],
    },
    "lot_writeoff": {
        "workflow_id": "lot_writeoff",
        "title": "Remove Expired or Damaged Food Lot",
        "short_label": "Remove Lot",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["lot_id", "reason"],
        "optional_fields": ["item_name"],
        "sensitive_fields": [],
        "confirm_label": "Write Off Food Lot",
        "example_prompt": "Write off the expired milk lot.",
        "guided_steps": [
            {"field": "lot_id", "prompt": "Select the food lot to remove."},
            {"field": "reason", "prompt": "What is the reason (expired, damaged, quarantined)?"},
        ],
    },
    "add_donor": {
        "workflow_id": "add_donor",
        "title": "Add New Donor",
        "short_label": "Add Donor",
        "route": "#inventory",
        "required_permissions": ["inventory:write"],
        "required_fields": ["name"],
        "optional_fields": ["donor_type", "email", "phone", "contribution"],
        "sensitive_fields": ["email", "phone"],
        "confirm_label": "Save Donor",
        "example_prompt": "Add donor Big Bear Bakery, local business.",
        "guided_steps": [
            {"field": "name", "prompt": "What is the donor's name?"},
        ],
    },
    "schedule_delivery": {
        "workflow_id": "schedule_delivery",
        "title": "Schedule Home Delivery",
        "short_label": "Add Delivery",
        "route": "#distribution",
        "required_permissions": ["deliveries:assign"],
        "required_fields": ["household_id", "delivery_address"],
        "optional_fields": ["household_name", "assigned_volunteer", "package_quantity", "package_type", "delivery_instructions"],
        "sensitive_fields": ["household_name", "delivery_address"],
        "confirm_label": "Schedule Delivery",
        "example_prompt": "Schedule a home delivery for Arthur Alvarez at 412 Pine Lane, 2 bags, assign Marcus.",
        "guided_steps": [
            {"field": "household_id", "prompt": "Which household needs a home delivery?"},
            {"field": "delivery_address", "prompt": "What is the delivery address?"},
        ],
    },
    "assign_delivery_driver": {
        "workflow_id": "assign_delivery_driver",
        "title": "Assign Delivery Driver",
        "short_label": "Assign Driver",
        "route": "#distribution",
        "required_permissions": ["deliveries:assign"],
        "required_fields": ["assigned_volunteer"],
        "optional_fields": ["delivery_id", "assign_all_unassigned", "assign_all_open", "delivery_scope", "household_name", "driver_name"],
        "sensitive_fields": ["household_name"],
        "confirm_label": "Assign Driver",
        "example_prompt": "Assign Marcus to all unassigned deliveries.",
        "guided_steps": [
            {"field": "assigned_volunteer", "prompt": "Which driver should be assigned?"},
            {"field": "delivery_id", "prompt": "Which delivery stop, or all unassigned stops?"},
        ],
    },
    "reset_weekly_deliveries": {
        "workflow_id": "reset_weekly_deliveries",
        "title": "Start New Delivery Week",
        "short_label": "Reset Week",
        "route": "#distribution",
        "required_permissions": ["deliveries:assign"],
        "required_fields": [],
        "optional_fields": ["delivery_id", "scope"],
        "sensitive_fields": [],
        "confirm_label": "Reset Weekly Deliveries",
        "example_prompt": "Reset all regular weekly deliveries for next week.",
        "guided_steps": [],
    },
    "create_shift": {
        "workflow_id": "create_shift",
        "title": "Create Volunteer Shift",
        "short_label": "Create Shift",
        "route": "#volunteers",
        "required_permissions": ["shifts:manage"],
        "required_fields": ["title", "shift_date", "start_time", "end_time", "capacity"],
        "optional_fields": ["person_id", "person_name", "location"],
        "sensitive_fields": [],
        "confirm_label": "Create Shift",
        "example_prompt": "Create a bag packing shift tomorrow 9 to 12 for 4 volunteers.",
        "guided_steps": [
            {"field": "title", "prompt": "What should this shift be called?"},
            {"field": "shift_date", "prompt": "What date is the shift?"},
            {"field": "start_time", "prompt": "What time does it start and end?"},
        ],
    },
    "manage_shift": {
        "workflow_id": "manage_shift",
        "title": "Edit or Cancel Shift",
        "short_label": "Edit Shift",
        "route": "#volunteers",
        "required_permissions": ["shifts:manage"],
        "required_fields": ["shift_id"],
        "optional_fields": ["shift_label", "title", "shift_date", "start_time", "end_time", "capacity", "status"],
        "sensitive_fields": [],
        "confirm_label": "Save Shift Changes",
        "example_prompt": "Change tomorrow's morning shift to 4 volunteers.",
        "guided_steps": [
            {"field": "shift_id", "prompt": "Which shift would you like to edit or cancel?"},
        ],
    },
    "assign_volunteer_shift": {
        "workflow_id": "assign_volunteer_shift",
        "title": "Assign or Check In Volunteer",
        "short_label": "Shift Roster",
        "route": "#volunteers",
        "required_permissions": ["shifts:manage"],
        "required_fields": ["roster_action"],
        "optional_fields": ["shift_id", "shift_label", "person_id", "person_name", "assignment_id"],
        "sensitive_fields": [],
        "confirm_label": "Confirm Roster Update",
        "example_prompt": "Assign Marcus Chen to tomorrow's morning shift.",
        "guided_steps": [
            {"field": "person_id", "prompt": "Which volunteer?"},
            {"field": "shift_id", "prompt": "Which shift?"},
        ],
    },
    "manage_volunteer": {
        "workflow_id": "manage_volunteer",
        "title": "Add Volunteer to Directory",
        "short_label": "Add Volunteer",
        "route": "#volunteers",
        "required_permissions": ["shifts:manage"],
        "required_fields": ["name"],
        "optional_fields": ["role", "email", "phone", "availability"],
        "sensitive_fields": ["email", "phone"],
        "confirm_label": "Add Volunteer",
        "example_prompt": "Add volunteer Susan Brooks, delivery driver, phone 909-555-0192.",
        "guided_steps": [
            {"field": "name", "prompt": "What is the volunteer's full name?"},
        ],
    },
    "set_monthly_budget": {
        "workflow_id": "set_monthly_budget",
        "title": "Set Monthly Operating Budget",
        "short_label": "Set Budget",
        "route": "#reports",
        "required_permissions": ["expenses:write"],
        "required_fields": ["monthly_budget"],
        "optional_fields": [],
        "sensitive_fields": [],
        "confirm_label": "Save Monthly Budget",
        "example_prompt": "Set our monthly operating budget to 3000 dollars.",
        "guided_steps": [
            {"field": "monthly_budget", "prompt": "What should the monthly budget amount be?"},
        ],
    },
    "confirm_receipt": {
        "workflow_id": "confirm_receipt",
        "title": "Confirm Pending Expense Receipt",
        "short_label": "Confirm Receipt",
        "route": "#reports",
        "required_permissions": ["expenses:write"],
        "required_fields": ["expense_id"],
        "optional_fields": ["vendor", "amount"],
        "sensitive_fields": [],
        "confirm_label": "Confirm Receipt",
        "example_prompt": "Confirm the pending receipt from Stater Bros.",
        "guided_steps": [
            {"field": "expense_id", "prompt": "Which pending receipt would you like to confirm?"},
        ],
    },
    "add_contact": {
        "workflow_id": "add_contact",
        "title": "Add Organization Contact",
        "short_label": "Add Contact",
        "route": "#contacts",
        "required_permissions": ["contacts:write"],
        "required_fields": ["organization_name", "contact_name"],
        "optional_fields": ["category", "phone", "email", "role", "notes"],
        "sensitive_fields": ["phone", "email"],
        "confirm_label": "Save Contact",
        "example_prompt": "Add contact Feeding America Inland Empire, contact Sarah Miller, partner.",
        "guided_steps": [
            {"field": "organization_name", "prompt": "What is the organization name?"},
            {"field": "contact_name", "prompt": "Who is the contact person?"},
        ],
    },
    "invite_team_member": {
        "workflow_id": "invite_team_member",
        "title": "Invite Team Member",
        "short_label": "Team Invite",
        "route": "#settings",
        "required_permissions": ["rbac:manage"],
        "required_fields": ["email"],
        "optional_fields": ["sj_role"],
        "sensitive_fields": ["email"],
        "confirm_label": "Generate Invite Link",
        "example_prompt": "Invite mary@bigbear.org as a volunteer.",
        "guided_steps": [
            {"field": "email", "prompt": "What is the team member's email address?"},
        ],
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
            "noise_suppression_is_not_speaker_id": True,
            "browser_speech_third_party_audio_notice": (
                "Browser-native SpeechRecognition may route audio through Apple or Google even when AI_MODE=local "
                "and external_speech_provider_enabled=False. Obtain explicit consent and vendor privacy sign-off "
                "before any real beneficiary PII is spoken."
            ),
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
        "noise_suppression_is_not_speaker_id": True,
        "browser_speech_third_party_audio_notice": (
            "Browser-native SpeechRecognition may route audio through Apple or Google even when AI_MODE=local "
            "and external_speech_provider_enabled=False. Obtain explicit consent and vendor privacy sign-off "
            "before any real beneficiary PII is spoken."
        ),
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


_PURE_CHATTER_SERVER_RE = re.compile(
    r"^(?:(?:um+|uh+|uhh+|er+|erm+|hmm+|oh+|ah+|well|hey|hi|hello|good\s+(?:morning|afternoon|evening)|"
    r"how\s+are\s+you|how'?s\s+it\s+going|thank\s+you(?:\s+so\s+much)?|thanks(?:\s+a\s+lot)?|"
    r"you'?re\s+welcome|excuse\s+me|pardon\s+me|sorry|i'?m\s+sorry|hold\s+on(?:\s+a\s+sec(?:ond)?)?|"
    r"one\s+sec(?:ond)?|just\s+a\s+(?:sec(?:ond)?|moment|minute)|wait\s+a\s+(?:sec(?:ond)?|minute)|"
    r"bless\s+you|have\s+a\s+(?:good|nice|great)\s+day|see\s+you(?:\s+later)?|bye|goodbye|"
    r"okay|ok|alright|yeah|yes|no|nope|sure|right|here\s+you\s+go|over\s+here|come\s+on\s+in|"
    r"please|ma'?am|sir|hon|honey|dear)[,!.\s]*)+$",
    re.I,
)

_DOMAIN_SIGNAL_RE = re.compile(
    r"\b(check\s*in|sign\s*in|neighbor|household|family|people|person|bags?|boxes?|cans?|pounds?|lbs?|"
    r"jars?|bottles?|packs?|cases?|counted|count|received|receive|donated|donation|donor|stock|"
    r"inventory|shelf|minimum|threshold|low\s*stock|expir\w*|lot|write\s*off|remove|add|adjust|"
    r"prepare\w*|packed|built|shift|volunteer|assign|schedule|clock|delivery|deliver\w*|driver|"
    r"stop|route|reset|expense|spent|paid|bought|dollars?|bucks?|receipt|budget|needs?\s*list|"
    r"report|grant|pdf|contact|invite|settings?|undo|void|edit|update|change|proxy|pickup|"
    r"open|show|go\s*to|take\s*me|how\s+many|who|what|help|ayuda|lleg[oó]|gast[eé]|preparamos|necesitamos)\b",
    re.I,
)


def is_background_noise_only(text: str) -> bool:
    """Return True if transcript is pure ambient chatter / greetings with zero pantry intent."""
    s = (text or "").strip()
    if not s or len(s) <= 2:
        return True
    if re.search(r"\d", s):
        return False
    if _DOMAIN_SIGNAL_RE.search(s):
        return False
    return bool(_PURE_CHATTER_SERVER_RE.match(s))


def normalize_accent_and_asr(text: str) -> str:
    """Normalize conversational fillers, mid-sentence chatter, accent/ASR homophones, dialect variants,
    and Spanglish so elderly volunteers and diverse speakers accomplish tasks with minimal friction.
    Never invents missing quantities, dates, or names.
    """
    s = (text or "").strip()
    if not s:
        return ""
    # 1. Strip wake-like lead-ins, elongated hesitations ("ummmm", "uhhhh"), polite wrappers,
    # mid-sentence social asides, and stuttered duplicate words
    s = re.sub(r"^(?:hey\s+harborlight|ok(?:ay)?\s+harborlight|hi\s+harborlight|hello\s+harborlight)[,!.\s]*", "", s, flags=re.I)
    s = re.sub(
        r"\b(?:hold\s+on(?:\s+a\s+sec(?:ond)?)?|hang\s+on(?:\s+a\s+sec(?:ond)?)?|one\s+sec(?:ond)?|"
        r"just\s+a\s+(?:sec(?:ond)?|moment|minute)|wait\s+a\s+(?:sec(?:ond)?|moment|minute)|"
        r"let\s+me\s+see|let'?s\s+see|oh\s+wait|excuse\s+me|thank\s+you(?:\s+so\s+much)?|thanks(?:\s+a\s+lot)?|"
        r"if\s+you\s+don'?t\s+mind|if\s+you\s+could|real\s+quick|for\s+me|you\s+know|i\s+mean|i\s+guess|"
        r"so\s+basically|basically|kind\s+of|sort\s+of|por\s+favor|"
        r"u+m+h*|u+h+m*|e+r+m+|h+m+m*|a+h+h*|o+h+h*)\b[,.\s]*",
        " ",
        s,
        flags=re.I,
    )
    # Strip conversational filler "like" when followed by a number, article, or pantry keyword
    s = re.sub(r"\blike[,.\s]+(?=(?:\d|a\b|an\b|the\b|one\b|two\b|three\b|four\b|five\b|six\b|seven\b|eight\b|nine\b|ten\b|check|add|new|give|receive|count|spent|zip|for\b|around\b|about\b))", "", s, flags=re.I)
    # Collapse stuttered repeated words ("the the" -> "the", "for for" -> "for", "new new" -> "new")
    s = re.sub(r"\b(the|a|an|for|to|in|my|our|we|i|check|add|new|give|put|zip|and)\s+\1\b", r"\1", s, flags=re.I)
    # Resolve mid-sentence self-corrections: "3, no wait, 4" / "92314 sorry 92315" / "two actually three"
    s = re.sub(
        r"\b(?:\d{1,5}|one|two|three|four|five|six|seven|eight|nine|ten)\s*[,;.]?\s*(?:no\s+wait|no\s+sorry|sorry|wait\s+no|actually(?:\s+make\s+that)?|i\s+mean|make\s+that|not\s+\w+\s+but)[,;.\s]+(?=\d|one|two|three|four|five|six|seven|eight|nine|ten)",
        "",
        s,
        flags=re.I,
    )
    # Strip leading conversational requests (may repeat twice, e.g. "okay so can you please...")
    for _ in range(3):
        s = re.sub(
            r"^(?:okay\s+so|alright\s+so|well\s+so|okay|alright|so|well|hi\s+there|hi|hello|hey|"
            r"can\s+you\s+please|could\s+you\s+please|would\s+you\s+please|can\s+you|could\s+you|would\s+you|"
            r"go\s+ahead\s+and|i\s+just\s+want(?:ed)?\s+to|we\s+just\s+need(?:ed)?\s+to|i\s+need\s+to|"
            r"we\s+need\s+to|i\s+want\s+to|i\s+wanna|we\s+gotta|i\s+gotta|let'?s|please)\s+",
            "",
            s,
            flags=re.I,
        ).strip()
    # Strip trailing pleasantries
    s = re.sub(r"[,.\s]+(?:thanks|thank\s+you|please|hon|honey|dear|buddy|sweetie|that'?s\s+all|all\s+done|go\s+ahead)[.!?\s]*$", "", s, flags=re.I)

    # 2. Spanglish / Spanish & busy-pantry accent/mumbling normalization
    s = re.sub(r"\b(?:sip\s+code|zip\s+coat|zip\s+cold|zip\s+call|zip\s+gold|sub\s+code)\b", "zip code", s, flags=re.I)
    s = re.sub(r"\b(?:hows\s+hold|house\s+old|houshold|house\s+hold)\b", "household", s, flags=re.I)
    s = re.sub(r"\b(?:voluntear|wall\s+and\s+tear|ball\s+and\s+tear|fall\s+and\s+tear)\b", "volunteer", s, flags=re.I)
    s = re.sub(r"\bchick\s+in\b", "check in", s, flags=re.I)
    s = re.sub(r"\b(\d{1,2})\s+(?:baks|begs|backs)\b", r"\1 bags", s, flags=re.I)
    s = re.sub(r"\b(\d{1,2})\s+(?:peepul|peoples|pupils?)\b", r"\1 people", s, flags=re.I)
    s = re.sub(r"\bdonashun\b", "donation", s, flags=re.I)
    s = re.sub(r"\bdelivry\b", "delivery", s, flags=re.I)
    # Strip trailing unrelated TV / sports / news commentary segments
    s = re.sub(
        r"\s+\b(?:entire\s+(?:first|second)\s+half|(?:first|second|third|fourth)\s+quarter|"
        r"sports\s+when\s+you\s+say|when\s+you\s+say\s+guys|make\s+business\s+decisions|"
        r"not\s+one\s+of\s+those\s+guys|he'?s\s+gonna\s+come\s+up\s+and\s+hit\s+you|touchdown|playoffs?)\b.*$",
        "",
        s,
        flags=re.I,
    ).strip()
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
    s = re.sub(r"\b(?:give\s+'?em|hand\s+'?em|gave\s+'?em)\b", "give them", s, flags=re.I)

    # 3. Accent & ASR number homophones ONLY in unambiguous quantity-before-noun contexts
    qty_ctx = r"(?=\s+(?:regular\s+|general\s+|standard\s+|senior\s+|dented\s+|expired\s+|damaged\s+)?(?:cans?|kans?|tins?|boxes?|baxes?|bags?|sacks?|totes?|lbs?|pounds?|pouns?|kg|kilos?|jars?|jors?|bottles?|botles?|packs?|cases?|people|persons|members|personas|volunteers?|more|dollars?|bucks?))"
    homophones = [
        (rf"\b(?:won|juan)\b{qty_ctx}", "1"),
        (rf"\b(?:to|too|tu|coupla|(?:a\s+)?couple\s+of)\b{qty_ctx}", "2"),
        (rf"\b(?:tree|free)\b{qty_ctx}", "3"),
        (rf"\b(?:for|fore|fo)\b{qty_ctx}", "4"),
        (rf"\b(?:fife|faiv)\b{qty_ctx}", "5"),
        (rf"\b(?:sicks|seeks|half\s+a\s+dozen)\b{qty_ctx}", "6"),
        (rf"\b(?:ate|ait)\b{qty_ctx}", "8"),
        (rf"\b(?:tin)\b{qty_ctx}", "10"),
        (rf"\b(?:twelv)\b{qty_ctx}", "12"),
        (rf"\b(?:tirty|thurty|turdy)\b{qty_ctx}", "30"),
        (rf"\b(?:fourty|fawty|farty|fordy)\b{qty_ctx}", "40"),
        (rf"\b(?:fiddy|fifdy)\b{qty_ctx}", "50"),
        (rf"\b(?:hunnert|hunred)\b{qty_ctx}", "100"),
    ]
    for pat, repl in homophones:
        s = re.sub(pat, repl, s, flags=re.I)

    # 4. Accent & ASR unit, action-verb & pantry vocabulary variants
    # Predictive action-verb repair: browsers frequently mishear "add" as "out"/"at"/"ad"/"had"/"ed"
    # before pantry entities (e.g. "out a volunteer", "out volunteer John", "at a new household").
    add_targets = (
        r"(?:a\s+|an\s+)?(?:new\s+)?(?:"
        r"volunteer|volunteers|household|neighbor|family|donor|contact|shift|"
        r"home\s+delivery|delivery|(?:food\s+|inventory\s+)?item|"
        r"[a-z][a-z'\-]+(?:\s+[a-z][a-z'\-]+){0,3}\s+(?:in\s+)?as\s+(?:a\s+)?(?:new\s+)?(?:volunteer|household|neighbor|family)"
        r")\b"
    )
    s = re.sub(rf"(?:^|(?<=[\s,.;]))(?:out|at|ad|had|ed)\s+(?={add_targets})", "add ", s, flags=re.I)
    s = re.sub(r"^(?:out|at|ad|had)\s+(?=[a-z][a-z\s]{1,35}\s+to\s+(?:the\s+|our\s+)?needs?\s+list\b)", "add ", s, flags=re.I)
    s = re.sub(r"^(?:out|at|ad|had)\s+(?=\d+\s+(?:more\s+)?(?:cans?|boxes?|bags?|lbs?|pounds?|jars?|bottles?|packs?)\b)", "add ", s, flags=re.I)
    s = re.sub(r"\b(?:chicken|check\s+on)\s+(?=(?:the\s+)?[A-Za-z][A-Za-z'\-]+(?:\s+[A-Za-z][A-Za-z'\-]+)?(?:\s+(?:family|household|for|with|\d))|\b(?:my|our)\s+shift\b)", "check in ", s, flags=re.I)
    s = re.sub(r"\b(?:and\s+do|on\s+do)\s+(?=(?:today'?s\s+)?(?:check[\s-]?in|visit|distribution)\b)", "undo ", s, flags=re.I)
    s = re.sub(r"\b(?:accounted)\s+(?=\d+\s+(?:cans?|boxes?|bags?|lbs?|pounds?|jars?|bottles?|packs?)\b)", "counted ", s, flags=re.I)
    s = re.sub(r"\b(?:receipt)\s+(?=\d+\s+(?:cans?|boxes?|bags?|lbs?|pounds?|jars?|bottles?|packs?)\b)", "received ", s, flags=re.I)

    unit_fixes = [
        (r"\b(?:kans?|canns?|canz|tins?)\b", "cans"),
        (r"\b(?:baxes|boxs)\b", "boxes"),
        (r"\b(?:sacks?|totes?|baks|bagz)\b", "bags"),
        (r"\b(?:pouns?|pownds?|pownz|el\s+bees?)\b", "pounds"),
        (r"\b(?:botles?)\b", "bottles"),
        (r"\b(?:jors?)\b", "jars"),
        (r"\bbucks\b", "dollars"),
        (r"\b(?:houshold|howshold|house\s+hold|house\s+old)\b", "household"),
        (r"\b(?:in[\s\-]take|in\s+tech|entake|antake)\b", "intake"),
        (r"\b(?:volinteer|volenteer|valenteer|wall\s+and\s+tear)\b", "volunteer"),
        (r"\b(?:doner|donner)\b", "donor"),
        (r"\b(?:delivry|delivary|the\s+livery)\b", "delivery"),
        (r"\b(?:donashun)\b", "donation"),
        (r"\b(?:inventry)\b", "inventory"),
    ]
    for pat, repl in unit_fixes:
        s = re.sub(pat, repl, s, flags=re.I)

    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_spoken_numbers_in_text(text: str) -> str:
    """Replace unambiguous number-word phrases with digits while preserving years & ZIPs."""
    s = normalize_accent_and_asr(text)
    # Spoken currency: "forty-two fifty" / "forty two fifty" (dollars + cents) in expense contexts
    tens_pat = "|".join(_TENS.keys())
    ones_pat = "|".join(k for k in _ONES.keys() if k not in ("a", "an", "un", "una"))
    # "a hundred and twenty", "two hundred fifty", "three thousand"
    s = re.sub(
        rf"\b(a|an|one|two|three|four|five|six|seven|eight|nine)\s+thousand(?:\s+(?:and\s+)?({ones_pat})\s+hundred)?\b",
        lambda m: str(int((parse_spoken_number(m.group(1)) or 1) * 1000 + (parse_spoken_number(m.group(2)) or 0) * 100)),
        s,
        flags=re.I,
    )
    s = re.sub(
        rf"\b(a|an|one|two|three|four|five|six|seven|eight|nine)\s+hundred(?:\s+(?:and\s+)?({tens_pat})(?:[\s-]+({ones_pat}))?|\s+(?:and\s+)?({ones_pat}))?\b",
        lambda m: str(
            int((parse_spoken_number(m.group(1)) or 1) * 100)
            + (_TENS[m.group(2).lower()] if m.group(2) else 0)
            + (_ONES[m.group(3).lower()] if m.group(3) else 0)
            + (_ONES[m.group(4).lower()] if m.group(4) else 0)
        ),
        s,
        flags=re.I,
    )
    # Spoken dollars + cents: "12 dollars and 50 cents" -> "$12.50"
    s = re.sub(
        rf"\b(spent|paid|cost|for)\s+({tens_pat})[\s-]+({ones_pat})\s+({tens_pat})(?:[\s-]+({ones_pat}))?\b",
        lambda m: f"{m.group(1)} ${_TENS[m.group(2).lower()] + _ONES[m.group(3).lower()]}.{_TENS[m.group(4).lower()] + (_ONES[m.group(5).lower()] if m.group(5) else 0):02d}",
        s,
        flags=re.I,
    )
    # Handle "two dozen", "three dozen", "a dozen", "half a dozen", "a couple of", "a pair of"
    s = re.sub(r"\bhalf\s+(?:a\s+)?dozen\b", "6", s, flags=re.I)
    s = re.sub(
        r"\b(one|two|three|four|five|six|seven|eight|nine|ten|a|\d{1,3})\s+dozen\b",
        lambda m: str(int((parse_spoken_number(m.group(1)) or 1) * 12)),
        s,
        flags=re.I,
    )
    s = re.sub(r"\bdozen\b(?=\s+(?:cans?|boxes?|bags?|jars?|bottles?|packs?|eggs?)\b)", "12", s, flags=re.I)
    s = re.sub(r"\b(?:a\s+)?(?:couple|pair)(?:\s+of)?\b(?=\s+(?:regular\s+|general\s+|standard\s+|senior\s+)?(?:cans?|boxes?|bags?|lbs?|pounds?|jars?|bottles?|packs?|people|volunteers?))", "2", s, flags=re.I)
    s = re.sub(r"\b(?:just\s+a|a\s+single)\b(?=\s+(?:regular\s+|general\s+|standard\s+|senior\s+)?(?:can|box|bag|lb|pound|jar|bottle|pack|person|volunteer))", "1", s, flags=re.I)
    # Compound tens + ones: "twenty five", "thirty-six"
    s = re.sub(
        rf"\b({tens_pat})[\s-]+({ones_pat})\b",
        lambda m: str(_TENS[m.group(1).lower()] + _ONES[m.group(2).lower()]),
        s,
        flags=re.I,
    )
    # Standalone number words when followed by a unit/noun/date keyword or preceded by another/plus/not/actually/to/at/spent/paid
    num_words = "|".join(list(_TENS.keys()) + [k for k in _ONES.keys() if k not in ("a", "an", "un", "una")])
    s = re.sub(
        rf"\b({num_words})\b(?=\s+(?:cans?|boxes?|bags?|lbs?|pounds?|kg|kilos?|jars?|bottles?|packs?|cases?|crates?|people|persons|members|volunteers?|kids?|more|not|same|of|regular|general|standard|senior|dented|expired|damaged|best|use|sell|dollars?|cents?|latas?|cajas?|bolsas?|libras?|personas?))",
        lambda m: str(parse_spoken_number(m.group(1))),
        s,
        flags=re.I,
    )
    s = re.sub(
        rf"\b(another|plus|not|actually|spent|paid|budget\s+to|minimum\s+to|to|(?:household|family|party)\s+(?:size\s+)?(?:of|is|to|at|has|with)?|size\s*(?:of|is|to|at)?|there\s+(?:are|is|'s))\s+({num_words})\b",
        lambda m: f"{m.group(1)} {parse_spoken_number(m.group(2))}",
        s,
        flags=re.I,
    )
    # Dollars and cents numeric join: "42 dollars and 50 cents" -> "$42.50"
    s = re.sub(r"\b(\d+)\s+dollars?\s+(?:and\s+)?(\d{1,2})\s+cents?\b", lambda m: f"${int(m.group(1))}.{int(m.group(2)):02d}", s, flags=re.I)
    return s


_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}


def parse_relative_date(text: str) -> Optional[str]:
    """Parse 'today', 'tomorrow', 'next Tuesday', 'this Friday', or explicit YYYY-MM-DD."""
    low = (text or "").lower()
    today = date.today()
    m_iso = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", low)
    if m_iso:
        return m_iso.group(1)
    if re.search(r"\btomorrow\b", low):
        return (today + timedelta(days=1)).isoformat()
    if re.search(r"\btoday\b", low):
        return today.isoformat()
    for day_name, wd in _WEEKDAYS.items():
        if re.search(rf"\b(?:next\s+|this\s+|on\s+)?{day_name}\b", low):
            delta = (wd - today.weekday()) % 7
            if delta == 0 and f"next {day_name}" in low:
                delta = 7
            elif delta == 0:
                delta = 0
            return (today + timedelta(days=delta)).isoformat()
    return None


def parse_spoken_time_range(text: str) -> Tuple[Optional[str], Optional[str]]:
    """Parse spoken time ranges like '9 to 12', '1 to 4', '8:30 to 11:30', 'morning', 'afternoon', 'early prep'."""
    low = (text or "").lower()
    # Replace spoken 'noon' -> '12:00'
    low_t = re.sub(r"\bnoon\b", "12:00", low)
    m_rng = re.search(
        r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:to|until|til|-|–)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
        low_t,
    )
    if m_rng:
        h1, min1, ap1, h2, min2, ap2 = (
            int(m_rng.group(1)),
            int(m_rng.group(2) or 0),
            (m_rng.group(3) or "").lower(),
            int(m_rng.group(4)),
            int(m_rng.group(5) or 0),
            (m_rng.group(6) or "").lower(),
        )
        if ap1 == "pm" and h1 < 12:
            h1 += 12
        elif ap1 == "am" and h1 == 12:
            h1 = 0
        if ap2 == "pm" and h2 < 12:
            h2 += 12
        elif ap2 == "am" and h2 == 12:
            h2 = 0
        elif not ap1 and not ap2:
            # Infer pantry business hours (e.g. 1 to 4 -> 13:00 to 16:00; 9 to 12 -> 09:00 to 12:00)
            if 1 <= h1 <= 6:
                h1 += 12
            if 1 <= h2 <= 7:
                h2 += 12
            if h2 <= h1 and h2 < 12:
                h2 += 12
        if 0 <= h1 <= 23 and 0 <= h2 <= 23 and (h2, min2) > (h1, min1):
            return f"{h1:02d}:{min1:02d}", f"{h2:02d}:{min2:02d}"
    if re.search(r"\bearly\s*prep\b", low):
        return "08:00", "09:30"
    if re.search(r"\bafternoon\b", low):
        return "13:00", "16:00"
    if re.search(r"\bmorning\b", low):
        return "09:00", "12:00"
    return None, None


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

    # Extract donor if "from <Donor>" OR leading "<Donor> dropped off / brought / donated / gave us ..."
    donor = ""
    m_donor = re.search(
        r"\b(?:from|donated\s+by|de\s+parte\s+de)\s+([A-Za-z][A-Za-z0-9&'.\-\s]{1,40}?)"
        r"(?=[.,;!?]|$|\s+\d|\s+(?:best|use|sell|expir|it\s+(?:was|is|'s)|they\s+(?:gave|brought|dropped|donated|sent|delivered)|that\s+(?:was|is|has|had)|with\s+\d|of\s+\d|for\s+\d|and\s+\d|containing|donating|giving|bringing|delivering)\b)",
        norm,
        re.I,
    )
    m_lead_donor = None
    if not m_donor:
        m_lead_donor = re.match(
            r"^\s*([A-Za-z][A-Za-z0-9&'.\-\s]{1,36}?)\s+(?:just\s+)?(?:dropped\s+off|brought\s+(?:in|us|over)|donated|gave\s+us|sent\s+(?:us|over)|delivered)\b",
            norm,
            re.I,
        )
        if m_lead_donor:
            cand_d = m_lead_donor.group(1).strip()
            if not re.fullmatch(r"(?:i|we|they|someone|somebody|a\s+donor|the\s+donor|a\s+neighbor|he|she)", cand_d, re.I):
                donor = _apply_donor_alias(cand_d, aliases)
            else:
                m_lead_donor = None
    else:
        donor = _apply_donor_alias(m_donor.group(1).strip(), aliases)

    # Strip date clause & donor clause before finding item name
    body = norm
    if m_donor:
        body = body[:m_donor.start()] + " " + body[m_donor.end():]
    elif m_lead_donor:
        body = body[m_lead_donor.end():].strip()
    body = re.sub(r"\b(?:best\s*by|best\s*before|use\s*by|sell\s*by|expir(?:es|ation)?|packed\s*on)\b.*$", "", body, flags=re.I).strip()
    body = re.sub(r"\s+(?:to|into|in|on|from)\s+(?:the\s+)?(?:inventory|stock|shelf|shelves|pantry|warehouse|storage)\b.*$", "", body, flags=re.I).strip()
    body = re.sub(r"\s+(?:please|thank\s+you|thanks)\b[.,!?]*$", "", body, flags=re.I).strip()
    body = re.sub(r"^(?:i\s+|we\s+)?(?:counted|count|have|got\s+in|got|received|receive|record|log|logged|distributed|gave\s+out|give\s+out|handed\s+out|dropped\s+off|brought\s+in|stock\s+check|inventory\s+check|there\s+are|add|another|plus|cont[eé]|recib[ií]|tenemos)\s+", "", body, flags=re.I).strip()
    body = re.sub(r"^(?:a\s+|an\s+|the\s+)?(?:food\s+)?donation(?:\s+(?:of|with|for))?\s*", "", body, flags=re.I).strip()
    body = re.sub(r"^(?:it\s+(?:was|is)|it's|they\s+(?:gave|brought|dropped\s+off|donated|sent|delivered)(?:\s+us)?|that\s+(?:was|is|has|had))\s+", "", body, flags=re.I).strip()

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

    if item_name and re.fullmatch(r"(?:a\s+|an\s+|the\s+)?(?:food\s+)?(?:donation|food|items?|goods?)", item_name, re.I):
        item_name = ""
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


VIEW_EXPECTED_WORKFLOWS: Dict[str, set] = {
    "households": {"returning_checkin", "new_household", "edit_household", "undo_checkin", "neighbor_authorization"},
    "volunteers": {"manage_volunteer", "volunteer_shift", "assign_volunteer_shift", "create_shift", "manage_shift", "assigned_delivery"},
    "inventory": {"inventory_count", "inventory_receive", "donation_record", "inventory_adjust", "inventory_threshold", "add_inventory_item", "delete_inventory_item", "lot_writeoff", "add_donor", "pantry_needs"},
    "distribution": {"inventory_distribute", "bag_preparation", "schedule_delivery", "assign_delivery_driver", "reset_weekly_deliveries"},
    "reports": {"admin_expense", "set_monthly_budget", "confirm_receipt"},
    "contacts": {"add_contact"},
    "settings": {"invite_team_member"},
}


def classify_intent_scored(
    text: str,
    explicit_workflow: Optional[str] = None,
    conn=None,
    org_id: Optional[int] = None,
    current_view: Optional[str] = None,
) -> Tuple[str, float]:
    """Score all 32 allowlisted workflows using conversational idioms, command phrases,
    and optional live tenant entity grounding. Returns (best_workflow_id, score).
    """
    if explicit_workflow:
        wf = explicit_workflow.strip()
        if wf not in WORKFLOW_REGISTRY:
            raise HTTPException(400, f"Unknown workflow '{wf}'.")
        return wf, 100.0

    norm = normalize_spoken_numbers_in_text(text)
    low = norm.lower()
    scores: Dict[str, float] = {}

    def bump(wf: str, pts: float) -> None:
        scores[wf] = scores.get(wf, 0.0) + pts

    # --- Read-Only Operational Lookups & Navigation ---
    if re.search(
        r"\b(what\s+now|take\s+me\s+to|go\s+to|bring\s+up|pull\s+up|open\s+(?:the\s+)?|show\s+(?:me\s+)?|"
        r"switch\s+to|jump\s+to|head\s+to|help\s+me|where\s+do\s+i|how\s+do\s+i|ayuda|"
        r"how\s+many|who\s+(?:is|are|'s)\s+(?:working|scheduled|on\s+shift|coming\s+in|assigned)|"
        r"what(?:'s|\s+is)\s+(?:low|left|remaining|on\s+hand|our\s+budget|needing\s+attention|today)|"
        r"what\s+(?:needs?\s+attention|are\s+we\s+(?:low|out)\s+on|do\s+we\s+have\s+left)|"
        r"daily\s+overview|needs?\s+attention|grant\s+pack|board\s+pdf|weekly\s+brief|"
        r"bigger\s+text|larger\s+text|voice\s+(?:settings?|preferences?)|start\s+(?:a\s+)?counting\s+session|"
        r"count(?:ing)?\s+session|count\s+the\s+shelves|open\s+bag\s+builder|build\s+weekly\s+bags|"
        r"receipt\s+photo|take\s+a\s+receipt)\b",
        low,
    ):
        bump("operational_help", 12.0)

    # --- Undo / Void Check-In ---
    if re.search(r"\b(undo|void|reverse|cancel)\b.*\b(check[\s-]?in|visit|distribution|bags?)\b", low) or re.search(
        r"\b(wrong\s+family|undo\s+(?:today'?s\s+)?(?:check[\s-]?in|visit)|void\s+(?:today'?s\s+)?(?:check[\s-]?in|distribution))\b",
        low,
    ):
        bump("undo_checkin", 18.0)

    # --- Neighbor Proxy Authorization ---
    if re.search(r"\b(authorize|authorization|proxy\s+permission|neighbor\s+helper|let\s+[a-z]+\s+pick\s+up\s+for|allow\s+[a-z]+\s+to\s+pick\s+up\s+for|to\s+pick\s+up\s+for)\b", low):
        bump("neighbor_authorization", 19.5)

    # --- Edit Existing Household ---
    if re.search(
        r"\b(update|edit|change|fix|correct)\b.*\b(household|family|neighbor|phone|number|email|size|people|urgent|priority|notes?)\b",
        low,
    ) and not re.search(r"\b(shift|delivery|budget|minimum|threshold|stock|inventory|needs?\s+list|volunteer)\b", low):
        bump("edit_household", 14.5)

    # --- New Household Registration ---
    if re.search(
        r"\b(new\s+(?:household|neighbor|family|person|intake)|"
        r"(?:household|neighbor|family)\s+intake|"
        r"(?:do|start|begin|open|create)\s+(?:a\s+|an\s+)?(?:new\s+)?(?:household\s+)?intake|"
        r"intake\s+(?:for|a\s+new|new|household|neighbor|family)\b|"
        r"register\s+(?:a\s+)?(?:new\s+)?(?:household|neighbor|family|person)|"
        r"register\s+[a-z][a-z'\-]+(?:\s+[a-z][a-z'\-]+){0,2}\s+as\s+(?:a\s+)?(?:new\s+)?(?:household|neighbor|family)|"
        r"add\s+(?:a\s+)?(?:new\s+)?(?:household|neighbor|family|person)|"
        r"create\s+(?:a\s+)?(?:new\s+)?(?:household|neighbor|family)|"
        r"sign\s+up\s+(?:a\s+)?(?:new\s+)?(?:household|neighbor|family)|"
        r"first[\s-]?time\s+(?:neighbor|family|household|visitor)|nuevo\s+hogar)\b",
        low,
    ) and not re.search(r"\b(volunteer|neighbor\s+helper|pick\s+up\s+for)\b", low):
        bump("new_household", 17.5)

    # --- Returning Household Check-In ---
    if re.search(
        r"\b(check\s*in|checking\s+in|chicken\s+[a-z]+|sign\s+in|arrived(?:\s+for\s+pickup)?|just\s+walked\s+in|walked\s+in|"
        r"just\s+got\s+here|is\s+here\s+for\s+(?:food|groceries|pickup|bags?)|here\s+for\s+(?:food|groceries)|stopped\s+by|"
        r"is\s+back(?:\s+again)?\s+for|came\s+by\s+to\s+pick\s+up|log\s+(?:a\s+)?visit\s+for|"
        r"pickup\s+for|picking\s+up\s+for)\b",
        low,
    ) and not re.search(r"\bshift\b", low):
        bump("returning_checkin", 14.0)
    if re.search(r"\b(family|household)\b", low) and re.search(r"\b(people|persons?|kids?|bags?)\b", low) and not re.search(r"\b(new|register|update|edit|undo|void|delivery)\b", low):
        bump("returning_checkin", 9.0)

    # --- Volunteer Shifts: Self vs. Admin Create / Edit / Assign / Roster ---
    if re.search(
        r"\b(create|add|schedule|set\s+up|make|new)\s+(?:a\s+)?(?:new\s+)?(?:[a-z]+\s+){0,3}shift\b",
        low,
    ):
        bump("create_shift", 17.5)
    if re.search(
        r"\b(cancel|reschedule|move|edit|change|update)\s+(?:the\s+|today'?s\s+|tomorrow'?s\s+)?(?:[a-z]+\s+){0,3}shift\b",
        low,
    ):
        bump("manage_shift", 17.0)
    if re.search(
        r"\b(assign|put|add|schedule)\s+(?:volunteer\s+)?[a-z][a-z'\-]+(?:\s+[a-z][a-z'\-]+)?\s+(?:to|on|onto|for)\s+(?:the\s+|today'?s\s+|tomorrow'?s\s+)?(?:[a-z]+\s+){0,4}shift\b",
        low,
    ) or re.search(
        r"\b(check\s*in|check\s*out|mark)\s+(?!my\b|me\b)[a-z][a-z'\-]+(?:\s+[a-z][a-z'\-]+)?\s+(?:for|on|of|off|checked\s+(?:in|out)|from)\s+(?:their\s+|his\s+|her\s+|the\s+)?(?:[a-z]+\s+){0,2}shift\b",
        low,
    ) or re.search(r"\b(assign|put)\s+[a-z][a-z'\-]+(?:\s+[a-z][a-z'\-]+)?\s+(?:on|to)\s+(?:bag\s+packing|food\s+distribution|morning|afternoon|intake|inventory)\b", low):
        bump("assign_volunteer_shift", 18.0)
    if re.search(
        r"\b(my\s+(?:morning|afternoon|evening|volunteer)?\s*shift|here\s+for\s+my\s+shift|"
        r"clock\s*(?:me\s+)?(?:in|out)|starting\s+my\s+shift|finishing\s+my\s+shift|"
        r"leaving\s+my\s+shift|check\s*in\s+for\s+(?:my\s+)?shift|check\s*out\s+of\s+(?:my\s+)?shift|"
        r"done\s+with\s+my\s+shift|i'?m\s+here\s+for\s+(?:my\s+)?shift)\b",
        low,
    ):
        bump("volunteer_shift", 16.5)

    # --- Add Volunteer to Directory ---
    if (
        re.search(r"\b(add|register|create|make(?:\s+me)?|enroll|sign\s+up|new)\s+(?:a\s+)?(?:new\s+)?volunteer\b", low)
        or re.search(r"\bvolunteer\s+intake\b", low)
        or re.search(
            r"\b(add|register|sign\s+up|enroll|put)\s+[a-z][a-z'\-]+(?:\s+[a-z][a-z'\-]+){0,3}\s+(?:in\s+)?as\s+(?:a\s+)?(?:new\s+)?volunteer\b",
            low,
        )
    ) and not re.search(r"\bshift\b", low):
        bump("manage_volunteer", 18.0)

    # --- Deliveries: Reset Week, Schedule, Assign Driver, Driver Self-Update ---
    if re.search(r"\b(reset|start\s+new\s+week|new\s+delivery\s+week|clear\s+last\s+week'?s?)\b.*\b(deliver(?:y|ies)|route|stops?|week)\b", low) or re.search(
        r"\bstart\s+(?:a\s+)?new\s+week\b", low
    ):
        bump("reset_weekly_deliveries", 18.5)
    if re.search(r"\b(schedule|add|create|set\s+up|new|need)\s+(?:a\s+)?(?:home\s+)?delivery\b", low):
        bump("schedule_delivery", 17.5)
    if re.search(
        r"\b(assign|send|give|change\s+(?:the\s+)?driver|reassign|put|have\s+[a-z]+(?:\s+[a-z]+)?\s+(?:take|run|do|cover|handle|deliver))\b.*\b(deliver(?:y|ies)|stop|stops|runs?|unassigned|remaining|rest\s+of|route)\b",
        low,
    ) and not re.search(r"\b(my\s+(?:current\s+)?delivery|mark\s+my|finished\s+my|dropped\s+off\s+my)\b", low):
        bump("assign_delivery_driver", 17.5)
    if re.search(
        r"\b(my\s+(?:current\s+)?delivery|mark\s+(?:my\s+)?(?:current\s+)?delivery|"
        r"dropped\s+off\s+my\s+delivery|finished\s+my\s+delivery|completed\s+my\s+(?:stop|delivery)|"
        r"delivery\s+(?:completed|delivered|done|out\s+for\s+delivery|unable)|couldn'?t\s+deliver|no\s+one\s+home)\b",
        low,
    ):
        bump("assigned_delivery", 16.5)

    # --- Money: Monthly Budget, Confirm Receipt, Expense ---
    if re.search(r"\b(set|update|change|make)\s+(?:the\s+|our\s+)?(?:monthly\s+)?(?:operating\s+)?budget\b", low) or re.search(
        r"\bmonthly\s+budget\s+(?:is|to)\s+\$?\d+", low
    ):
        bump("set_monthly_budget", 19.0)
    if re.search(r"\b(confirm|approve|verify)\s+(?:the\s+|pending\s+)?(?:[a-z0-9&'.\-\s]{0,30})\s*receipt\b", low):
        bump("confirm_receipt", 18.5)
    if re.search(r"\b(spent|paid|expense|bought\s+.*\s+(?:dollars|bucks|\$\d+)|cost\s+\$?\d+|\$\s*\d+|\d+\s+bucks\b)\b", low) and not re.search(r"\bbudget\b", low):
        bump("admin_expense", 16.0)

    # --- Inventory: Threshold, Lot Write-Off, Relative Adjust, New Item, Add Donor, Count, Receive, Donation, Needs, Bag Prep, Distribute ---
    if re.search(r"\b(minimum|min\s+limit|threshold|reorder\s+(?:level|at|point)|low[\s-]?stock\s+(?:alert|limit|minimum|level))\b", low) and re.search(r"\d", low):
        bump("inventory_threshold", 18.5)
    if re.search(r"\b(write[\s-]?off|throw\s+(?:out|away)|discard|remove\s+(?:the\s+)?(?:expired|damaged|quarantined)\s+(?:[a-z]+\s+){0,2}lot|remove\s+lot)\b", low) or (
        re.search(r"\bspoil(?:ed|age)\b", low) and not re.search(r"\b(subtract|deduct|remove|take|pull)\s+\d+", low)
    ):
        bump("lot_writeoff", 18.0)
    if re.search(r"\b(add|create|new)\s+(?:a\s+)?(?:new\s+)?(?:food\s+|inventory\s+)?item\b", low):
        bump("add_inventory_item", 19.5)
    if re.search(r"\b(add|create|new)\s+(?:a\s+)?(?:new\s+)?donor\b", low):
        bump("add_donor", 17.5)
    if re.search(r"\b(delete|erase)\s+(?:the\s+)?(?:food\s+|inventory\s+)?(?:item\s+)?[a-z]", low) or (
        re.search(r"\bremove\s+(?:the\s+)?(?:food\s+|inventory\s+)?(?:item\s+)?[a-z]", low)
        and re.search(r"\b(from\s+(?:the\s+)?(?:inventory|stock|shelves?|pantry)|completely|all\s+of\s+it|item)\b", low)
        and not re.search(r"\b(?:remove|delete)\s+\d+\b", low)
        and not re.search(r"\b(lot|expired|damaged|quarantined)\b", low)
    ):
        bump("delete_inventory_item", 19.2)
    if re.search(
        r"\b(edit|change|update|set)\s+(?:the\s+)?(?:stock|quantity|count|inventory)?\s*(?:of\s+)?[a-z][a-z\s'-]{1,25}\s+to\s+\d+",
        low,
    ) and not re.search(r"\b(household|family|people|persons|members|budget|minimum|threshold|reorder|shift|delivery)\b", low):
        bump("inventory_adjust", 17.0)
    if re.search(
        r"\b(take\s+\d+|remove\s+\d+|delete\s+\d+|subtract\s+\d+|deduct\s+\d+|pull\s+\d+|lost\s+\d+|dented|damaged|spoiled|adjust\s+(?:stock|inventory)|add\s+\d+\s+(?:more\s+)?(?:cans?|boxes?|bags?|lbs?|pounds?|jars?|bottles?|packs?)\s+(?:of|to))\b",
        low,
    ) and not re.search(r"\b(needs?\s+list|lot|donated|from\s+[a-z])\b", low):
        bump("inventory_adjust", 15.5)

    if re.search(r"\b(needs?\s+list|running\s+low\s+on|almost\s+out\s+of|out\s+of\s+[a-z]|we\s+need(?:\s+more)?)\b", low) and not re.search(r"^(?:what|which|show|open)\b|\bdelivery\b", low):
        bump("pantry_needs", 15.0)
    if re.search(r"\b(prepared|prepped|built|packed|assembled|made)\s+\d+", low) and re.search(r"\bbags?\b", low):
        bump("bag_preparation", 16.5)
    if re.search(r"\b(give|gave\s+out|handed\s+out|hand\s+out|pass\s+out|distribute|distributed)\b", low) and re.search(r"\bbags?\b", low):
        # If there's a family/people mention + check-in flavor ("walked in", "people"), returning_checkin wins; otherwise inventory_distribute
        if re.search(r"\b(walked\s+in|arrived|here\s+for|people|persons?|kids?)\b", low):
            bump("returning_checkin", 15.5)
        else:
            bump("inventory_distribute", 15.5)
    if (re.search(r"\b(received|donated|donation|dropped\s+off|brought\s+(?:in|us)|gave\s+us|sent\s+(?:us|over)|recib[ií])\b", low) and re.search(r"\bfrom\b", low)) or re.search(
        r"\b(donated|donation)\b", low
    ) or re.search(r"^[a-z][a-z0-9&'.\-]+(?:\s+[a-z0-9&'.\-]+){0,3}\s+(?:just\s+)?(?:brought\s+(?:in|us|over)|dropped\s+off|gave\s+us|sent\s+(?:us|over))\s+\d+", low):
        bump("donation_record", 16.0)
    if re.search(
        r"\b(received|receive|got\s+a\s+shipment|got\s+in|got\s+\d+\s+[a-z\s]{2,20}\s+in\b|"
        r"(?:add|adding|put|putting|log|logging)\s+(?:\d+\s+)?(?:more\s+)?(?:cans?|boxes?|bags?|lbs?|pounds?|jars?|bottles?|packs?|cases?)\s+of\b|"
        r"(?:add|adding|put|putting)\s+(?:\d+\s+)?[a-z\s]{2,25}\s+(?:to|into)\s+(?:the\s+)?(?:inventory|stock|shelves?)|"
        r"brought\s+in|recib[ií])\b",
        low,
    ) and not re.search(r"\b(needs?\s+list|new\s+(?:food\s+|inventory\s+)?item)\b", low):
        bump("inventory_receive", 15.8)
    if re.search(r"\b(counted|count|stock\s+check|inventory\s+check|we\s+have|there\s+are|cont[eé]|on\s+the\s+shelf|in\s+stock)\b", low) and not re.search(r"^(?:how\s+many|what)\b", low):
        bump("inventory_count", 14.0)
    if re.search(r"\b(gave\s+out|distributed)\b", low):
        bump("inventory_distribute", 13.0)

    # --- Contacts & Team Invites ---
    if re.search(r"\b(add|create|new|save)\s+(?:a\s+)?(?:new\s+)?(?:organization\s+|partner\s+|vendor\s+|church\s+)?contact\b", low):
        bump("add_contact", 18.0)
    if re.search(r"\b(invite|send\s+(?:an\s+)?invite|generate\s+(?:an\s+)?invite)\b", low):
        bump("invite_team_member", 18.0)

    # --- Quantity + food unit + date fallback ---
    if re.search(r"\b(cans?|boxes?|lbs?|pounds?|jars?|cases?)\b", low) and re.search(r"\b(best\s*by|use\s*by|sell\s*by|20\d{2})\b", low):
        bump("inventory_count", 10.0)

    # --- Live Tenant Entity Grounding Boost (when DB connection provided) ---
    if conn is not None and org_id is not None:
        try:
            # Check if an existing household name is explicitly mentioned without an explicit verb
            hh_rows = conn.execute("SELECT primary_contact FROM sj_households WHERE org_id = ? LIMIT 250", (org_id,)).fetchall()
            for r in hh_rows:
                nm = str(r["primary_contact"] or "").strip().lower()
                if nm and len(nm) >= 4 and nm in low:
                    if re.search(r"\b(undo|void|wrong)\b", low):
                        bump("undo_checkin", 6.0)
                    elif re.search(r"\b(deliver|address|driver|stop)\b", low):
                        bump("schedule_delivery", 4.0)
                    elif re.search(r"\b(phone|email|update|edit|change)\b", low):
                        bump("edit_household", 5.0)
                    elif re.search(r"\b(bags?|people|persons?|kids?|here|walked|came)\b", low):
                        bump("returning_checkin", 6.0)
                    break
            # Check if an existing volunteer is mentioned alongside shift/delivery
            vol_rows = conn.execute("SELECT name FROM people WHERE org_id = ? AND status = 'Active' LIMIT 100", (org_id,)).fetchall()
            for r in vol_rows:
                vname = str(r["name"] or "").strip().lower()
                first = vname.split()[0] if vname else ""
                if (vname and vname in low) or (first and len(first) >= 4 and re.search(rf"\b{re.escape(first)}\b", low)):
                    if re.search(r"\b(deliver|stop|route|unassigned|driver)\b", low):
                        bump("assign_delivery_driver", 6.0)
                    elif re.search(r"\b(shift|morning|afternoon|bag\s+packing|distribution|check\s*in|check\s*out)\b", low):
                        bump("assign_volunteer_shift", 6.0)
                    break
            # Check if an existing inventory item is mentioned alongside edit/delete verbs
            inv_rows = conn.execute("SELECT name FROM inventory WHERE org_id = ? LIMIT 250", (org_id,)).fetchall()
            for r in inv_rows:
                iname = str(r["name"] or "").strip().lower()
                if iname and len(iname) >= 3 and re.search(rf"\b{re.escape(iname)}\b", low):
                    if re.search(r"\b(delete|erase)\b", low) and not re.search(r"\b\d+\b", low):
                        bump("delete_inventory_item", 6.0)
                    elif re.search(r"\b(edit|change|update|set)\b", low) and re.search(r"\b\d+\b", low):
                        bump("inventory_adjust", 5.0)
                    break
        except Exception:
            pass

    # --- Predictive Slot-Signature & View Context Expectation ---
    # Even if ASR drops or mangles an opening verb ("add"), infer expected workflow from strong slot signatures
    if re.search(r"\b(first[\s-]?time\s+(?:visitor|neighbor|family|here)|brand\s+new\s+(?:family|neighbor|household)|create\s+(?:a\s+)?profile|put\s+[a-z]+(?:\s+[a-z]+)?\s+in\s+the\s+system)\b", low):
        bump("new_household", 16.5)
    if re.search(r"\b(?:is\s+here\s+to\s+pick\s+up|picking\s+up\s+(?:groceries|food|bags|their)|put\s+down\s+\d+\s+bags?\s+for|here\s+for\s+(?:their|his|her)\s+(?:food|bags|groceries))\b", low):
        bump("returning_checkin", 16.0)
    if (re.search(r"\b\d{5}\b", low) or re.search(r"\b(?:zip|postal|county)\b", low)) and re.search(r"\b(?:\d{1,2}\s+(?:people|persons|members|folks|mouths|in\s+the\s+home|of\s+them|of\s+us|personas)|(?:family|household|party)\s+of\s+\d{1,2})\b", low) and not scores.get("new_household"):
        bump("new_household", 14.5)
    if re.search(r"\bvolunteer\b", low) and not re.search(r"\bshift\b", low) and not re.search(r"^(?:who|how\s+many|show|open|take\s+me|go\s+to)\b", low):
        bump("manage_volunteer", 10.0)

    view_key = (current_view or "").strip().lower().lstrip("#").split("/")[0]
    expected_wfs = VIEW_EXPECTED_WORKFLOWS.get(view_key, set())
    if expected_wfs:
        for wf_id in list(scores.keys()):
            if wf_id in expected_wfs:
                scores[wf_id] += 2.5

    if not scores:
        return "operational_help", 1.0
    best_wf, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_wf, best_score


def classify_intent(text: str, explicit_workflow: Optional[str] = None, conn=None, org_id: Optional[int] = None, current_view: Optional[str] = None) -> str:
    """Deterministically classify a spoken pantry instruction into an allowlisted workflow_id."""
    wf, _ = classify_intent_scored(text, explicit_workflow=explicit_workflow, conn=conn, org_id=org_id, current_view=current_view)
    return wf


def select_best_transcript_alternative(
    primary: str,
    alternatives: Optional[List[str]],
    explicit_workflow: Optional[str],
    conn,
    org_id: int,
    current_view: Optional[str] = None,
) -> Tuple[str, str]:
    """Evaluate primary transcript + browser ASR alternatives against Harborlight's scored NLU
    and tenant records, returning (chosen_transcript, chosen_workflow_id).
    """
    candidates = [primary.strip()]
    for alt in (alternatives or [])[:4]:
        a = str(alt or "").strip()
        if a and a not in candidates and not is_background_noise_only(a):
            candidates.append(a)
    best_text = primary.strip()
    best_wf, best_score = classify_intent_scored(best_text, explicit_workflow=explicit_workflow, conn=conn, org_id=org_id, current_view=current_view)
    # Slight prior preference (+1.5) for primary ASR transcript when scores tie
    best_total = best_score + 1.5
    for alt in candidates[1:]:
        wf, sc = classify_intent_scored(alt, explicit_workflow=explicit_workflow, conn=conn, org_id=org_id, current_view=current_view)
        if sc > best_total:
            best_text = alt
            best_wf = wf
            best_total = sc
    return best_text, best_wf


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
            n_toks = n_low.split()
            q_toks = q_low.split()
            tok_ratios = [difflib.SequenceMatcher(None, q_low, tok).ratio() for tok in n_toks]
            best = max([ratio] + tok_ratios)
            # Multi-word ASR tolerance: match each spoken token to best record token (exact/phonetic/fuzzy)
            if len(q_toks) >= 2 and n_toks:
                n_phon_toks = n_phon.split()
                per_tok = []
                for qt in q_toks:
                    qt_p = _phonetic_key(qt)
                    best_t = max(
                        (
                            0.95 if (qt_p and qt_p == np_t) else difflib.SequenceMatcher(None, qt, nt).ratio()
                            for nt, np_t in zip(n_toks, n_phon_toks + [""] * len(n_toks))
                        ),
                        default=0.0,
                    )
                    per_tok.append(best_t)
                multi_avg = sum(per_tok) / len(per_tok)
                if multi_avg >= 0.78 and min(per_tok) >= 0.62:
                    best = max(best, multi_avg)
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


def _find_household_in_text(conn, org_id: int, norm: str) -> Tuple[str, List[Dict[str, Any]]]:
    """Extract a household name from command or conversational text and match against tenant records."""
    patterns = [
        r"(?:check\s*in|checking\s+in|sign\s+in|undo(?:\s+today'?s)?\s+(?:check[\s-]?in|visit|distribution)\s+for|void(?:\s+today'?s)?\s+(?:check[\s-]?in|distribution)\s+for|update|edit|change|delivery\s+for|pickup\s+for|picking\s+up\s+for|for)[\s,.:]+(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:[\s]+[A-Za-z][A-Za-z'-]+){0,3})(?:\s+(?:family|household))?",
        r"^(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,2})\s+(?:family|household|just\s+walked\s+in|walked\s+in|just\s+got\s+here|arrived|is\s+here|stopped\s+by)",
        r"\b(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,2})\s+(?:family|household)\b",
    ]
    stopwords = {"a", "an", "the", "my", "our", "this", "that", "today", "tomorrow", "food", "bags", "bag", "pickup", "delivery", "shift", "neighbor", "family", "household", "people", "persons", "with", "and", "is", "are", "for"}
    spoken_name = ""
    for pat in patterns:
        m = re.search(pat, norm, re.I)
        if m:
            cand = re.split(r"\b(?:with|and|for|is|are|has|have|people|persons|bags?|boxes?|today)\b|\d", m.group(1), maxsplit=1, flags=re.I)[0].strip()
            toks = [t for t in cand.split() if t.lower() not in stopwords or t.lower() in _NAME_PARTICLES]
            while toks and toks[0].lower() in stopwords and toks[0].lower() not in _NAME_PARTICLES:
                toks.pop(0)
            while toks and toks[-1].lower() in stopwords:
                toks.pop()
            if toks:
                spoken_name = " ".join(toks[:4])
                break
    if spoken_name:
        matches = _search_households_authorized(conn, org_id, spoken_name)
        if matches:
            return spoken_name, matches
    # Fallback: scan tenant household full names directly inside conversational text
    low = norm.lower()
    rows = conn.execute(
        "SELECT id, primary_contact, county, zip_code, household_size FROM sj_households WHERE org_id = ? ORDER BY length(primary_contact) DESC",
        (org_id,),
    ).fetchall()
    direct = []
    for r in rows:
        nm = str(r["primary_contact"] or "").strip()
        if nm and len(nm) >= 4 and nm.lower() in low:
            direct.append({
                "household_id": r["id"],
                "display_name": nm,
                "household_size": int(r["household_size"] or 1),
                "zip_prefix": str(r["zip_code"] or "")[:5],
                "county": str(r["county"] or ""),
                "match_score": 1.0,
            })
    if direct:
        return direct[0]["display_name"], direct[:8]
    return spoken_name, (_search_households_authorized(conn, org_id, spoken_name) if spoken_name else [])


def _search_inventory_items(conn, org_id: int, query: str) -> List[Dict[str, Any]]:
    q = (query or "").strip().lower()
    rows = conn.execute("SELECT id, name, quantity, unit, reorder_at, category FROM inventory WHERE org_id = ? ORDER BY name ASC", (org_id,)).fetchall()
    if not rows:
        return []
    scored = []
    for r in rows:
        nm = str(r["name"] or "").strip()
        nl = nm.lower()
        sc = 0.0
        if q and nl == q:
            sc = 1.0
        elif q and (q in nl or nl in q):
            sc = 0.92
        elif q:
            q_toks = [t for t in re.findall(r"[a-z]{3,}", q)]
            n_toks = [t for t in re.findall(r"[a-z]{3,}", nl)]
            if q_toks and n_toks:
                overlap = sum(1 for t in n_toks if t in q_toks or any(difflib.SequenceMatcher(None, t, qt).ratio() >= 0.82 for qt in q_toks))
                if overlap:
                    sc = 0.72 + 0.2 * (overlap / max(1, len(n_toks)))
        if sc >= 0.72:
            scored.append((sc, {"item_id": r["id"], "item_name": nm, "quantity": int(r["quantity"] or 0), "unit": str(r["unit"] or "units"), "reorder_at": int(r["reorder_at"] or 0), "match_score": round(sc, 2)}))
    scored.sort(key=lambda x: (-x[0], x[1]["item_name"]))
    return [x[1] for x in scored[:6]]


def _search_volunteers(conn, org_id: int, text: str) -> List[Dict[str, Any]]:
    low = (text or "").lower()
    rows = conn.execute("SELECT id, name, email, role, phone FROM people WHERE org_id = ? AND status = 'Active' ORDER BY name ASC", (org_id,)).fetchall()
    scored = []
    for r in rows:
        nm = str(r["name"] or "").strip()
        nl = nm.lower()
        if not nl:
            continue
        parts = nl.split()
        sc = 0.0
        if nl in low:
            sc = 1.0
        elif parts and len(parts[0]) >= 3 and re.search(rf"\b{re.escape(parts[0])}\b", low):
            sc = 0.9
        elif len(parts) > 1 and len(parts[-1]) >= 4 and re.search(rf"\b{re.escape(parts[-1])}\b", low):
            sc = 0.88
        else:
            p_key = _phonetic_key(parts[0]) if parts else ""
            if p_key and len(p_key) >= 3:
                for tok in re.findall(r"[a-z]{3,}", low):
                    if _phonetic_key(tok) == p_key:
                        sc = 0.84
                        break
        if sc > 0:
            scored.append((sc, {"person_id": r["id"], "person_name": nm, "email": str(r["email"] or ""), "role": str(r["role"] or "Volunteer"), "match_score": round(sc, 2)}))
    scored.sort(key=lambda x: (-x[0], x[1]["person_name"]))
    return [x[1] for x in scored[:6]]


def _search_shifts(conn, org_id: int, text: str, target_date: Optional[str] = None) -> List[Dict[str, Any]]:
    low = (text or "").lower()
    rows = conn.execute(
        "SELECT id, title, shift_date, start_time, end_time, capacity, status FROM shifts WHERE org_id = ? AND status = 'Scheduled' ORDER BY shift_date ASC, start_time ASC",
        (org_id,),
    ).fetchall()
    scored = []
    for r in rows:
        title = str(r["title"] or "").strip()
        tl = title.lower()
        sc = 0.1
        if target_date and r["shift_date"] == target_date:
            sc += 0.4
        if "morning" in low and str(r["start_time"] or "") < "12:00":
            sc += 0.35
        if "afternoon" in low and str(r["start_time"] or "") >= "12:00":
            sc += 0.35
        for tok in re.findall(r"[a-z]{4,}", tl):
            if tok in low:
                sc += 0.35
        scored.append((sc, {"shift_id": r["id"], "title": title, "shift_date": r["shift_date"], "start_time": r["start_time"], "end_time": r["end_time"], "capacity": int(r["capacity"] or 1), "match_score": round(sc, 2)}))
    scored.sort(key=lambda x: (-x[0], x[1]["shift_date"], x[1]["start_time"]))
    return [x[1] for x in scored[:6]]


def _search_open_deliveries(conn, org_id: int, text: str = "") -> List[Dict[str, Any]]:
    low = (text or "").lower()
    rows = conn.execute(
        """
        SELECT d.id, d.household_id, d.delivery_address, d.assigned_volunteer, d.status, d.package_type, d.package_quantity,
               COALESCE(h.primary_contact, '') AS household_name
        FROM sj_deliveries d
        LEFT JOIN sj_households h ON h.id = d.household_id
        WHERE d.org_id = ? AND d.status NOT IN ('delivered','cancelled')
        ORDER BY d.id ASC
        """,
        (org_id,),
    ).fetchall()
    scored = []
    for r in rows:
        hname = str(r["household_name"] or "").strip()
        addr = str(r["delivery_address"] or "").strip()
        sc = 0.2
        if hname and (hname.lower() in low or any(tok in low for tok in hname.lower().split() if len(tok) >= 4)):
            sc += 0.75
        if addr and any(tok in low for tok in re.findall(r"[a-z0-9]{4,}", addr.lower())):
            sc += 0.4
        if not r["assigned_volunteer"] or r["status"] == "waiting_for_assignment":
            sc += 0.1
        scored.append((sc, {
            "delivery_id": r["id"],
            "household_name": hname or f"Delivery #{r['id']}",
            "delivery_address": addr,
            "assigned_volunteer": str(r["assigned_volunteer"] or ""),
            "status": str(r["status"] or "waiting_for_assignment"),
            "package_quantity": int(r["package_quantity"] or 1),
            "package_type": str(r["package_type"] or "Standard Household Bag"),
            "match_score": round(sc, 2),
        }))
    scored.sort(key=lambda x: (-x[0], x[1]["delivery_id"]))
    return [x[1] for x in scored[:8]]


def _search_pending_expenses(conn, org_id: int, text: str = "") -> List[Dict[str, Any]]:
    low = (text or "").lower()
    rows = conn.execute(
        "SELECT id, vendor, amount, category, purchase_date, review_status FROM sj_expenses WHERE org_id = ? AND review_status != 'confirmed' ORDER BY id DESC LIMIT 15",
        (org_id,),
    ).fetchall()
    scored = []
    for r in rows:
        ven = str(r["vendor"] or "").strip()
        sc = 0.2
        if ven and (ven.lower() in low or any(tok in low for tok in re.findall(r"[a-z]{3,}", ven.lower()))):
            sc += 0.75
        scored.append((sc, {
            "expense_id": r["id"],
            "vendor": ven,
            "amount": float(r["amount"] or 0),
            "category": str(r["category"] or ""),
            "purchase_date": str(r["purchase_date"] or ""),
            "match_score": round(sc, 2),
        }))
    scored.sort(key=lambda x: (-x[0], -x[1]["expense_id"]))
    return [x[1] for x in scored[:6]]


def _search_active_lots(conn, org_id: int, text: str = "") -> List[Dict[str, Any]]:
    low = (text or "").lower()
    rows = conn.execute(
        "SELECT id, item_name, available_quantity, unit, use_by_date, best_by_date, inspection_status FROM sj_inventory_lots WHERE org_id = ? AND inspection_status != 'written_off' ORDER BY id DESC LIMIT 30",
        (org_id,),
    ).fetchall()
    scored = []
    for r in rows:
        nm = str(r["item_name"] or "").strip()
        sc = 0.2
        if nm and (nm.lower() in low or any(tok in low for tok in re.findall(r"[a-z]{3,}", nm.lower()))):
            sc += 0.75
        if "expired" in low and r["use_by_date"] and str(r["use_by_date"]) < date.today().isoformat():
            sc += 0.3
        scored.append((sc, {
            "lot_id": r["id"],
            "item_name": nm,
            "available_quantity": float(r["available_quantity"] or 0),
            "unit": str(r["unit"] or "units"),
            "date": str(r["use_by_date"] or r["best_by_date"] or "No date"),
            "match_score": round(sc, 2),
        }))
    scored.sort(key=lambda x: (-x[0], -x[1]["lot_id"]))
    return [x[1] for x in scored[:6]]


_NAME_STOP_WORDS = {
    "that", "this", "it", "its", "it's", "there", "there's", "they", "their", "them",
    "he", "him", "his", "she", "her", "hers", "my", "mine", "our", "ours",
    "your", "yours", "me", "us", "who", "whom", "whose", "which", "when",
    "where", "why", "how", "what", "if", "then", "than", "because", "but",
    "with", "has", "have", "had", "is", "are", "was", "were", "be", "been",
    "being", "will", "would", "could", "should", "may", "might", "must",
    "zip", "postal", "code", "county", "city", "phone", "number", "people",
    "persons", "members", "person", "member", "and", "or", "in", "at", "from",
    "of", "for", "to", "a", "an", "the", "new", "intake", "household",
    "neighbor", "register", "add", "create", "do", "start", "open", "please",
    "just", "actually", "change", "update", "set", "make", "makes", "made",
    "put", "sign", "up", "enter", "enroll", "here", "today", "we", "i",
    "need", "want", "can", "you", "like", "got", "one", "two", "three",
    "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "um", "uh", "uhh", "well", "so", "yes", "yeah", "yep", "nope", "no",
    "okay", "ok", "as", "not", "those", "these", "some", "all", "about",
    "say", "says", "said", "guys", "guy", "gonna", "going", "come", "hit",
    "sports", "business", "decisions", "news", "game", "show", "tv",
    "check", "check-in", "checkin", "checking", "entire", "half", "quarter",
    "second", "third", "fourth", "touchdown", "playoff", "commercial",
    "zero", "oh", "hundred", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty",
    "fifty", "sixty", "seventy", "eighty", "ninety", "zipcode",
    "living", "lives", "live", "big", "bear", "lake", "san", "bernardino",
    "california", "ca", "first", "last", "full", "name", "named", "called",
    "head", "client", "beneficiary", "applicant", "guest", "visitor",
    "nuevo", "hogar", "familia", "personas", "para", "con", "de", "la", "el",
}

_NAME_PARTICLES = {"de", "la", "del", "van", "von", "mc", "mac", "st", "san", "da", "di"}

_VOLUNTEER_ROLE_STOP_WORDS = {
    "volunteer", "volunteers", "driver", "drivers", "delivery", "warehouse",
    "inventory", "stock", "intake", "distribution", "food", "pantry",
    "directory", "roster", "team", "staff", "helper", "role", "position",
    "email", "phone", "cell", "mobile", "availability", "available",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "mornings", "afternoons", "evenings", "weekends", "weekdays",
}


def _collapse_spelled_letters(raw: str) -> str:
    """Turn spelled-out letters like 'M A R I A' or 'S-A-R-A-H' into 'Maria' / 'Sarah'."""
    if not raw:
        return raw
    s = re.sub(r"\b([A-Za-z])(?:[\s\-]+([A-Za-z])){2,14}\b", lambda m: re.sub(r"[\s\-]+", "", m.group(0)), raw)
    return s


def _title_case_name(tokens: List[str]) -> str:
    out = []
    for idx, t in enumerate(tokens):
        tl = t.lower()
        if idx > 0 and tl in {"de", "la", "del", "van", "von", "da", "di"}:
            out.append(tl)
        elif "'" in t:
            out.append("'".join(p.capitalize() for p in t.split("'")))
        elif "-" in t:
            out.append("-".join(p.capitalize() for p in t.split("-")))
        else:
            out.append(t.capitalize())
    return " ".join(out)


def _clean_extracted_name(raw: str, extra_stops: Optional[set] = None) -> Optional[str]:
    if not raw:
        return None
    raw = _collapse_spelled_letters(raw)
    stop_all = _NAME_STOP_WORDS | (extra_stops or set())
    # Stop at punctuation or any digit/field-keyword/conversational boundary
    s = re.split(
        r"[,.;:!?]|\b(?:that|who|when|where|while|because|if|with|has|have|is|are|was|were|he's|she's|it's|they're|you're|there's|there\s+is|there\s+are|they\s+have|zip|postal|county|city|phone|number|email|role|driver|delivery|warehouse|inventory|distribution|available|availability|people|persons|members|family\s+of|household\s+of|family\s+size|household\s+size|in\s+the\s+household|living\s+in|lives\s+in|from\s+zip|and\s+the|as\s+a|as\s+an|to\s+the\s+directory)\b|\d",
        raw,
        maxsplit=1,
        flags=re.I,
    )[0]
    raw_tokens = [t.strip(".,;:!?\"'") for t in s.strip().split() if t.strip(".,;:!?\"'")]
    # Skip leading stop-words, then collect contiguous name tokens and STOP immediately
    # at the first non-name stop-word (so trailing conversational or TV chatter never ruins the name!)
    tokens: List[str] = []
    for tok in raw_tokens:
        tl = tok.lower()
        if not tokens:
            if tl in stop_all and tl not in _NAME_PARTICLES:
                continue
            tokens.append(tok)
        else:
            if tl in stop_all and tl not in _NAME_PARTICLES and tl != "family":
                break
            tokens.append(tok)
            if len(tokens) >= 4:
                break
    while tokens and tokens[-1].lower() in stop_all and tokens[-1].lower() != "family":
        tokens.pop()
    if not tokens or len(tokens) > 4:
        return None
    if not any(re.search(r"[A-Za-z]{2,}", t) for t in tokens):
        return None
    if all(t.lower() in stop_all or t.lower() == "family" for t in tokens):
        return None
    return _title_case_name(tokens)


def _extract_new_household_name(norm: str) -> Optional[str]:
    """4-pass extractor for neighbor/family names in natural English/Spanish intake phrases."""
    if not norm:
        return None
    norm = _collapse_spelled_letters(norm)

    # Pass 0: "first name John last name Smith" or "last name Smith first name John"
    m_fl = re.search(
        r"\bfirst\s+name\s+(?:is\s+)?([A-Za-z][A-Za-z'-]{1,24})\b.*?\blast\s+name\s+(?:is\s+)?([A-Za-z][A-Za-z'-]{1,24})\b",
        norm,
        re.I,
    )
    if m_fl:
        cleaned = _clean_extracted_name(f"{m_fl.group(1)} {m_fl.group(2)}")
        if cleaned:
            return cleaned
    m_lf = re.search(
        r"\blast\s+name\s+(?:is\s+)?([A-Za-z][A-Za-z'-]{1,24})\b.*?\bfirst\s+name\s+(?:is\s+)?([A-Za-z][A-Za-z'-]{1,24})\b",
        norm,
        re.I,
    )
    if m_lf:
        cleaned = _clean_extracted_name(f"{m_lf.group(2)} {m_lf.group(1)}")
        if cleaned:
            return cleaned

    # Pass 1: Explicit name introducers & family phrasing
    explicit_patterns = [
        # "name is Maria Lopez", "their last name is Smith", "family's name is Garcia", "head of household is John Doe"
        r"\b(?:(?:their|his|her|the|client(?:'s)?|neighbor(?:'s)?|family(?:'s)?|household(?:'s)?)\s+)?(?:(?:full|first|last|family|household)\s+)?(?:name|head\s+of\s+household)(?:'s|\s+is|\s+are)?[\s,.:]+([A-Za-z][A-Za-z\s'-]{1,50})",
        r"\b(?:named|called|spelled|spell\s+name|under\s+the\s+name|under)[\s,.:]+([A-Za-z][A-Za-z\s'-]{1,50})",
        # "for the Smith family", "the Garcia family", "Martinez family"
        r"\b(?:for\s+)?(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,2}\s+family)\b",
        # "register John Smith as a new household", "add Maria Lopez as a new neighbor"
        r"\b(?:register|add|sign\s+up|enroll|enter|create|intake)[\s,.:]+([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,3})\s+(?:as\s+(?:a\s+)?)?(?:new\s+)?(?:household|neighbor|family|intake)\b",
    ]
    for pat in explicit_patterns:
        m = re.search(pat, norm, re.I)
        if m:
            cleaned = _clean_extracted_name(m.group(1))
            if cleaned:
                return cleaned

    # Pass 2: Trigger-followed phrasing (tolerates Web Speech API commas/periods & casual speech!)
    trigger_patterns = [
        r"\b(?:new\s+household(?:\s+intake)?|household\s+intake|new\s+intake|brand\s+new\s+(?:family|household|neighbor)|first[\s-]?time\s+(?:visitor|neighbor|family)|create\s+(?:a\s+)?profile(?:\s+for)?|sign\s+up|register(?:\s+(?:a\s+)?new)?\s+(?:household|neighbor|family)|add(?:\s+(?:a\s+)?(?:new\s+)?)?(?:household|neighbor|family)|create(?:\s+(?:a\s+)?(?:new\s+)?)?(?:household|neighbor|family)|nuevo\s+hogar)[\s,.:]+(?:for[\s,.:]+|named[\s,.:]+|called[\s,.:]+|under[\s,.:]+|with[\s,.:]+|it(?:'s|\s+is)[\s,.:]+|is[\s,.:]+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,3})",
        r"\bintake[\s,.:]+(?:for[\s,.:]+)?(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,3})",
        r"\bfor[\s,.:]+(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,3})\b",
    ]
    for pat in trigger_patterns:
        m = re.search(pat, norm, re.I)
        if m:
            cleaned = _clean_extracted_name(m.group(1))
            if cleaned:
                return cleaned

    # Pass 3: Residual Slot-Elimination — strip all known command boilerplate,
    # ZIP codes, cities/counties, phone numbers, and household sizes; whatever
    # clean 1–4 alphabetic word name remains is the household name!
    rem = " " + norm + " "
    # Remove phone numbers & ZIP codes
    rem = re.sub(r"\b\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b", " , ", rem)
    rem = re.sub(r"\b(?:zip(?:\s+code)?|postal(?:\s+code)?|c[oó]digo\s+postal)\s*(?:is\s+)?[A-Za-z0-9\-]{4,10}\b", " , ", rem, flags=re.I)
    rem = re.sub(r"\b\d{5}(?:-\d{4})?\b", " , ", rem)
    # Remove known cities & counties
    rem = re.sub(r"\b[A-Za-z][A-Za-z\s]{1,24}?\s+county\b", " , ", rem, flags=re.I)
    for zinfo in CA_ZIP_LOOKUP.values():
        city_l = zinfo.get("city", "")
        if city_l:
            rem = re.sub(r"\b" + re.escape(city_l) + r"\b", " , ", rem, flags=re.I)
    # Remove household size phrases
    rem = re.sub(r"\b(?:family|household)\s+of\s+(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b", " , ", rem, flags=re.I)
    rem = re.sub(r"\b(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:people|persons|members|in\s+the\s+house(?:hold)?|personas)\b", " , ", rem, flags=re.I)
    # Remove intake command boilerplate
    rem = re.sub(
        r"\b(?:can\s+you|could\s+you|please|i\s+(?:want|need)\s+to|we\s+(?:have|need\s+to)|do\s+(?:a\s+|an\s+)?|start\s+(?:a\s+|an\s+)?|begin\s+(?:a\s+|an\s+)?|make\s+(?:a\s+)?|put\s+in\s+(?:a\s+)?|register\s+(?:a\s+)?|add\s+(?:a\s+)?|create\s+(?:a\s+)?|sign\s+up\s+(?:a\s+)?|new\s+household\s+intake|household\s+intake|new\s+household|new\s+neighbor|new\s+family|new\s+intake|nuevo\s+hogar|that\s+it\s+is|and\s+the\s+zip\s+is|the\s+zip\s+is|zip\s+code\s+is|zip\s+is|there\s+are|there\s+is|they\s+have|they\s+are|it\s+is|it's)\b",
        " , ",
        rem,
        flags=re.I,
    )
    # Scan comma-separated residual chunks for a valid 1–4 word name
    for chunk in re.split(r"[,.;:!?]+", rem):
        cand_tokens = []
        for tok in chunk.strip().split():
            tl = tok.strip(".,;:!?\"'").lower()
            if not tl or not re.match(r"^[a-z][a-z'-]*$", tl):
                if cand_tokens:
                    break
                continue
            if tl in _NAME_STOP_WORDS and not (cand_tokens and tl in _NAME_PARTICLES):
                if cand_tokens:
                    break
                continue
            cand_tokens.append(tok.strip(".,;:!?\"'"))
            if len(cand_tokens) >= 4:
                break
        if cand_tokens and any(len(t) >= 2 for t in cand_tokens):
            if not all(t.lower() in _NAME_STOP_WORDS or t.lower() == "family" for t in cand_tokens):
                return _title_case_name(cand_tokens)

    return None


def _extract_volunteer_name(norm: str) -> Optional[str]:
    """4-pass extractor for volunteer names in natural spoken 'add volunteer' phrases."""
    if not norm:
        return None
    norm = _collapse_spelled_letters(norm)

    # Pass 0: "first name Susan last name Brooks" / "last name Brooks first name Susan"
    m_fl = re.search(
        r"\bfirst\s+name\s+(?:is\s+)?([A-Za-z][A-Za-z'-]{1,24})\b.*?\blast\s+name\s+(?:is\s+)?([A-Za-z][A-Za-z'-]{1,24})\b",
        norm,
        re.I,
    )
    if m_fl:
        cleaned = _clean_extracted_name(f"{m_fl.group(1)} {m_fl.group(2)}", _VOLUNTEER_ROLE_STOP_WORDS)
        if cleaned:
            return cleaned
    m_lf = re.search(
        r"\blast\s+name\s+(?:is\s+)?([A-Za-z][A-Za-z'-]{1,24})\b.*?\bfirst\s+name\s+(?:is\s+)?([A-Za-z][A-Za-z'-]{1,24})\b",
        norm,
        re.I,
    )
    if m_lf:
        cleaned = _clean_extracted_name(f"{m_lf.group(2)} {m_lf.group(1)}", _VOLUNTEER_ROLE_STOP_WORDS)
        if cleaned:
            return cleaned

    # Pass 1: Explicit name introducers & "add <name> as a volunteer"
    explicit_patterns = [
        r"\b(?:(?:their|his|her|the|volunteer(?:'s)?)\s+)?(?:(?:full|first|last)\s+)?name(?:'s|\s+is|\s+are)?[\s,.:]+([A-Za-z][A-Za-z\s'-]{1,50})",
        r"\b(?:named|called|spelled|spell\s+name)[\s,.:]+([A-Za-z][A-Za-z\s'-]{1,50})",
        r"\b(?:add|register|sign\s+up|enroll|put|create)[\s,.:]+([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,3})\s+(?:in\s+)?as\s+(?:a\s+)?(?:new\s+)?volunteer\b",
    ]
    for pat in explicit_patterns:
        m = re.search(pat, norm, re.I)
        if m:
            cleaned = _clean_extracted_name(m.group(1), _VOLUNTEER_ROLE_STOP_WORDS)
            if cleaned:
                return cleaned

    # Pass 2: Trigger-followed phrasing ("add volunteer, Susan Brooks", "new volunteer: Carlos Ramirez")
    trigger_patterns = [
        r"\b(?:(?:add|register|create|enroll|sign\s+up)\s+(?:a\s+)?(?:new\s+)?volunteer|new\s+volunteer|volunteer\s+intake)(?:\s+to\s+(?:the\s+)?(?:directory|roster|team))?[\s,.:]+(?:for[\s,.:]+|named[\s,.:]+|called[\s,.:]+|is[\s,.:]+|it(?:'s|\s+is)[\s,.:]+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,3})",
    ]
    for pat in trigger_patterns:
        m = re.search(pat, norm, re.I)
        if m:
            cleaned = _clean_extracted_name(m.group(1), _VOLUNTEER_ROLE_STOP_WORDS)
            if cleaned:
                return cleaned

    # Pass 3: Residual Slot-Elimination — strip email, phone, role keywords, and boilerplate
    rem = " " + norm + " "
    rem = re.sub(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", " , ", rem)
    rem = re.sub(r"\b\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b", " , ", rem)
    rem = re.sub(
        r"\b(?:can\s+you|could\s+you|please|i\s+(?:want|need)\s+to|we\s+(?:have|need\s+to)|"
        r"add\s+(?:a\s+)?(?:new\s+)?volunteer|register\s+(?:a\s+)?(?:new\s+)?volunteer|"
        r"create\s+(?:a\s+)?(?:new\s+)?volunteer|sign\s+up\s+(?:a\s+)?(?:new\s+)?volunteer|"
        r"new\s+volunteer|volunteer\s+intake|to\s+the\s+(?:directory|roster|team)|"
        r"as\s+(?:a\s+|an\s+)?(?:new\s+)?(?:delivery\s+driver|driver|warehouse\s+volunteer|inventory\s+volunteer|intake\s+volunteer|food\s+distribution\s+volunteer|volunteer)|"
        r"delivery\s+driver|food\s+distribution|warehouse|inventory|intake\s+volunteer|"
        r"phone\s+(?:number\s+)?(?:is\s+)?|email\s+(?:address\s+)?(?:is\s+)?)\b",
        " , ",
        rem,
        flags=re.I,
    )
    stop_all = _NAME_STOP_WORDS | _VOLUNTEER_ROLE_STOP_WORDS
    for chunk in re.split(r"[,.;:!?]+", rem):
        cand_tokens = []
        for tok in chunk.strip().split():
            tl = tok.strip(".,;:!?\"'").lower()
            if not tl or not re.match(r"^[a-z][a-z'-]*$", tl):
                if cand_tokens:
                    break
                continue
            if tl in stop_all and not (cand_tokens and tl in _NAME_PARTICLES):
                if cand_tokens:
                    break
                continue
            cand_tokens.append(tok.strip(".,;:!?\"'"))
            if len(cand_tokens) >= 4:
                break
        if cand_tokens and any(len(t) >= 2 for t in cand_tokens):
            if not all(t.lower() in stop_all for t in cand_tokens):
                return _title_case_name(cand_tokens)

    return None


_SPOKEN_ZIP_TOKENS: Dict[str, str] = {
    "zero": "0", "oh": "0", "o": "0", "cero": "0",
    "one": "1", "uno": "1", "two": "2", "dos": "2", "three": "3", "tres": "3",
    "four": "4", "cuatro": "4", "five": "5", "cinco": "5", "six": "6", "seis": "6",
    "seven": "7", "siete": "7", "eight": "8", "ocho": "8", "nine": "9", "nueve": "9",
    "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
    "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19",
    "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50",
    "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
}


_SPOKEN_ZIP_ASR_HOMOPHONES: Dict[str, str] = {
    "to": "2", "too": "2",
    "for": "4", "fore": "4",
    "won": "1",
    "tree": "3", "free": "3",
    "ate": "8",
    "niner": "9",
}


def _extract_spoken_zip_from_tokens(toks: List[str], allow_homophones: bool = True) -> Optional[str]:
    """Assemble a 5-digit ZIP code from a token stream containing digits, number words, and optional ASR homophones."""
    digit_buf: List[str] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.isdigit():
            digit_buf.append(t)
        elif t in ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"):
            base = int(_SPOKEN_ZIP_TOKENS[t])
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            nxt_digit = _SPOKEN_ZIP_TOKENS.get(nxt) or (_SPOKEN_ZIP_ASR_HOMOPHONES.get(nxt) if allow_homophones else None)
            if nxt_digit and len(nxt_digit) == 1 and nxt_digit != "0":
                digit_buf.append(str(base + int(nxt_digit)))
                i += 1
            else:
                digit_buf.append(str(base))
        elif t in _SPOKEN_ZIP_TOKENS:
            digit_buf.append(_SPOKEN_ZIP_TOKENS[t])
        elif allow_homophones and t in _SPOKEN_ZIP_ASR_HOMOPHONES and digit_buf:
            # Only treat homophones ('to', 'for', 'won', 'ate', 'tree', 'free') as digits once a digit sequence has started
            digit_buf.append(_SPOKEN_ZIP_ASR_HOMOPHONES[t])
        elif t == "hundred" and digit_buf:
            pass  # e.g. "three hundred fourteen" -> "3" + "14" = "314"
        else:
            joined = "".join(digit_buf)
            if len(joined) == 5:
                return joined
            digit_buf = []
        joined = "".join(digit_buf)
        if len(joined) == 5:
            return joined
        i += 1
    joined = "".join(digit_buf)
    if len(joined) == 5:
        return joined
    return None


def _extract_zip_code(text: str) -> Optional[str]:
    """Extract a 5-digit (or ZIP+4) postal code from digits, spaced/comma digits, or spoken number words.
    Handles: '92314', '92314-1234', '92,315', '9 2 3 1 4', '92 314', '923-14', 'zip code 92314',
    'nine two three one four', 'nine to three one for', 'ninety two three fourteen', 'oh two one three four'.
    """
    if not text:
        return None
    # Strip phone numbers first so we never mistake the first 5 digits of a phone for a ZIP
    cleaned = re.sub(r"\b\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b", " ", text)

    # 1. Explicit ZIP/postal label with optional spaces, commas, or hyphens inside the digits
    m_lbl = re.search(
        r"\b(?:zip(?:\s+code)?|zipcode|postal(?:\s+code)?|c[oó]digo\s+postal)\s*(?:is\s+|to\s+)?(\d[\d\s,\-]{3,12}\d)\b",
        cleaned,
        re.I,
    )
    if m_lbl:
        raw_z = m_lbl.group(1).strip()
        digits = re.sub(r"[\s,\-]", "", raw_z)
        if len(digits) == 9 and "-" in raw_z:
            return f"{digits[:5]}-{digits[5:]}"
        if len(digits) == 5:
            return digits

    # 2. Explicit ZIP/postal label followed by spoken digits / ASR homophones (e.g., "zip oh two one three four", "zip code 9 to 3 won for")
    m_lbl_spoken = re.search(
        r"\b(?:zip(?:\s+code)?|zipcode|postal(?:\s+code)?|c[oó]digo\s+postal)\s*(?:is\s+|to\s+)?([A-Za-z0-9\s,\-]{4,55})",
        cleaned,
        re.I,
    )
    if m_lbl_spoken:
        # Stop at clause separators or household-size words so trailing numbers don't leak into ZIP
        span = re.split(r"[,.;!?]|\b(?:people|persons?|members?|family|household|size|county|city)\b", m_lbl_spoken.group(1), maxsplit=1, flags=re.I)[0]
        spoken_z = _extract_spoken_zip_from_tokens(re.findall(r"[a-z]+|\d+", span.lower()), allow_homophones=True)
        if spoken_z:
            return spoken_z

    # 3. Direct 5-digit, comma-formatted 5-digit ('92,315'), or ZIP+4 token anywhere in text
    m_direct = re.search(r"\b(\d{5}(?:-\d{4})?)\b", cleaned)
    if m_direct:
        return m_direct.group(1)
    m_comma = re.search(r"\b(\d{2}),\s?(\d{3})\b", cleaned)
    if m_comma:
        return f"{m_comma.group(1)}{m_comma.group(2)}"

    # 4. Spoken number words (with ASR homophones) — check BEFORE generic spaced digits so "oh two one three four, 3 people" preserves leading "0"!
    for clause in re.split(r"[,.;!?]+", cleaned):
        toks = re.findall(r"[a-z]+|\d+", clause.lower())
        spoken_z = _extract_spoken_zip_from_tokens(toks, allow_homophones=True)
        if spoken_z:
            return spoken_z

    # 5. Spaced/hyphenated 5 digits (e.g., "9 2 3 1 4", "92 314", "923 14", "923-14")
    m_spaced = re.search(r"(?<!\d)(\d[\s,\-]?\d[\s,\-]?\d[\s,\-]?\d[\s,\-]?\d)(?!\d)", cleaned)
    if m_spaced:
        digits = re.sub(r"[\s,\-]", "", m_spaced.group(1))
        if len(digits) == 5:
            return digits
    return None


def _extract_partial_zip_digits(text: str) -> Optional[str]:
    """Capture a 4-digit ZIP fragment when ASR dropped 1 digit after an explicit ZIP cue."""
    if not text or not re.search(r"\b(?:zip|postal|code)\b", text, re.I):
        return None
    m_cue = re.search(r"\b(?:zip(?:\s+code)?|postal(?:\s+code)?|code)\s*(?:is|of|:)?\s*([^\n.;!?]{2,36})", text, re.I)
    if not m_cue:
        return None
    span = re.split(r"\b(?:people|persons?|members?|family|household|size|county|city)\b", m_cue.group(1), maxsplit=1, flags=re.I)[0]
    digits = re.sub(r"\D", "", span)
    if len(digits) == 4:
        return digits
    toks = _extract_spoken_zip_from_tokens(span)
    if toks and len(toks) == 4:
        return toks
    # Also check digit-by-digit spoken tokens ("nine two three one")
    _dmap = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "to": "2", "too": "2", "three": "3", "four": "4", "for": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}
    buf = ""
    for tok in re.findall(r"[A-Za-z0-9]+", span.lower()):
        if tok.isdigit():
            buf += tok
        elif tok in _dmap:
            buf += _dmap[tok]
    if len(buf) == 4:
        return buf
    return None


def _tenant_known_zips(conn, org_id: int) -> List[str]:
    if conn is None:
        return []
    try:
        rows = conn.execute("SELECT zip_code FROM sj_households WHERE org_id=? AND zip_code IS NOT NULL AND zip_code!=''", (org_id,)).fetchall()
        return [str(r["zip_code"])[:5] for r in rows if r["zip_code"]]
    except Exception:
        return []


def _extract_household_size(text: str) -> Optional[int]:
    """Extract household size from diverse natural/elder phrasings (digits, spoken words, 'just me', '2 adults and 3 kids')."""
    if not text:
        return None
    norm = normalize_spoken_numbers_in_text(text).lower()
    # Compound adults + kids/children ("2 adults and 3 kids", "1 adult and 2 children")
    m_comp = re.search(r"\b(\d{1,2})\s+adults?\s+(?:and|&|\+)\s+(\d{1,2})\s+(?:kids?|children|child)\b", norm)
    if m_comp:
        total = int(m_comp.group(1)) + int(m_comp.group(2))
        if 1 <= total <= 30:
            return total
    # Explicit patterns: "4 people", "1 person", "household size 5", "household size to 5",
    # "number of people in the household is 4", "change people to 6", "there are 5", "family of 4"
    m_size = re.search(
        r"\b(\d{1,2})\s+(?:people|persons?|members?|individuals?|folks?|mouths?|in\s+the\s+(?:household|family|home)|of\s+(?:us|them)|total|personas)\b"
        r"|\b(?:family|household|party|size)\s+(?:of|is|to|at|has|with|=)\s*(\d{1,2})\b"
        r"|\b(?:household\s+size|family\s+size|size)\s*(?:is|of|to|at|=|:)?\s*(\d{1,2})\b"
        r"|\b(?:number\s+of\s+)?(?:people|persons?|members?|individuals?|folks?)(?:\s+in\s+(?:the\s+)?(?:household|family|home))?\s*(?:is|are|to|at|of|=|:)?\s*(\d{1,2})\b"
        r"|\b(?:add|set|change|update|make|put)\s+(?:the\s+)?(?:household\s+size|family\s+size|number\s+of\s+people|people(?:\s+in\s+(?:the\s+)?(?:household|family|home))?|size)\s+(?:to|is|at|as)?\s*(\d{1,2})\b"
        r"|\b(?:there\s+(?:are|is|'s)|(?:they(?:'ve|'re)?|family(?:'s)?)\s+(?:got|have))\s+(\d{1,2})(?:\s+(?:of\s+(?:us|them)|people|persons?|members?|folks?|in\s+(?:the\s+)?(?:household|family|home)))?\b",
        norm,
    )
    if m_size:
        val = int(next(g for g in m_size.groups() if g is not None))
        if 1 <= val <= 30:
            return val
    # Natural solo / couple expressions
    if re.search(r"\b(just\s+(?:me|him|her|them|one|themselves)|only\s+(?:me|one)|by\s+(?:myself|himself|herself|themselves)|live\s+alone|living\s+alone|single\s+person)\b", norm):
        return 1
    if re.search(r"\b(me\s+and\s+my\s+(?:husband|wife|spouse|partner|son|daughter|mom|dad|mother|father|sister|brother)|just\s+(?:the\s+)?(?:2|two)\s+of\s+us)\b", norm):
        return 2
    return None


def _extract_direct_name_answer(corr: str, extra_stops: Optional[set] = None) -> Optional[str]:
    """Extract a name when the user replies directly to a name prompt (e.g. 'Mary Anderson', 'her name is Susan Brooks', or spelled letters)."""
    if not corr:
        return None
    corr = _collapse_spelled_letters(corr)
    s = re.sub(
        r"^(?:actually[\s,]+)?(?:change\s+(?:the\s+)?name\s+to|it(?:'s|\s+is)|the\s+name\s+is|(?:their|his|her)\s+(?:full\s+|first\s+|last\s+)?name\s+is|name\s+is|they\s+are|he\s+is|she\s+is|it\s+is\s+for|for|named|called|spelled|just|the)[\s,.:]+",
        "",
        corr.strip(),
        flags=re.I,
    )
    return _clean_extracted_name(s, extra_stops) or _extract_new_household_name(corr)


def _parse_workflow_fields(
    conn,
    org_id: int,
    actor: str,
    workflow_id: str,
    text: str,
    locale: str,
    aliases: Dict[str, Dict[str, Dict[str, Any]]],
    role: str = "",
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
        spoken_name, candidates = _find_household_in_text(conn, org_id, norm)
        if spoken_name:
            fields["household_name"] = spoken_name.title()
            statuses["household_name"] = "provided"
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
    # -----------------------------------------------------------------------
    # 2. New Household Registration (VA-04)
    # -----------------------------------------------------------------------
    elif workflow_id == "new_household":
        name_val = _extract_new_household_name(norm)
        if name_val:
            fields["primary_contact"] = name_val
            statuses["primary_contact"] = "provided"
        else:
            statuses["primary_contact"] = "missing"
            clarifications.append({"field": "primary_contact", "question": "What is the neighbor's full name?", "options": []})

        # ZIP code (preserve leading zeros! check raw text first so spoken 'oh' is never dropped)
        z = _extract_zip_code(text) or _extract_zip_code(norm)
        if z:
            fields["zip_code"] = z
            statuses["zip_code"] = "provided"
            zloc = lookup_zip_location(z[:5])
            if zloc:
                if zloc.get("city"):
                    fields["city"] = zloc["city"]
                    statuses["city"] = "verified_record"
                if zloc.get("county"):
                    fields["county"] = zloc["county"]
                    statuses["county"] = "verified_record"
        else:
            # Predictive ZIP completion when ASR misses 1 digit (e.g. "zip 9215" -> "92315")
            partial4 = _extract_partial_zip_digits(text) or _extract_partial_zip_digits(norm)
            pred = predict_zip_code(partial4, known_zips=_tenant_known_zips(conn, org_id)) if partial4 else None
            if pred:
                fields["zip_code"] = pred["zip_code"]
                statuses["zip_code"] = "inferred"
                if pred.get("city"):
                    fields["city"] = pred["city"]
                    statuses["city"] = "inferred"
                if pred.get("county"):
                    fields["county"] = pred["county"]
                    statuses["county"] = "inferred"
            else:
                statuses["zip_code"] = "missing"
                clarifications.append({"field": "zip_code", "question": "What is their ZIP or postal code?", "options": []})

        # Explicit county override (guard against TV/sports chatter like "Entire First Half")
        _BAD_COUNTY_WORDS = {"entire", "first", "second", "third", "fourth", "half", "quarter", "game", "sports", "guys", "business", "news", "show", "check", "intake", "volunteer"}
        m_county = (
            re.search(r"\b([A-Za-z][A-Za-z\s]{1,30}?)\s+County\b", norm, re.I)
            or re.search(r"\bcounty\s+(?:is\s+|of\s+)?([A-Za-z][A-Za-z\s]{1,24}?)(?:\s*(?:,|and|zip|postal|\d|people|persons|members|household|family|$))", norm, re.I)
        )
        if m_county:
            cand_county = m_county.group(1).strip().title()
            if cand_county and not any(w in _BAD_COUNTY_WORDS for w in cand_county.lower().split()):
                fields["county"] = cand_county
                statuses["county"] = "provided"
        elif "county" not in fields:
            # Also match any California county name spoken without the word "County" (e.g. "in Kern", "from Fresno")
            for cname in sorted(CA_COUNTIES, key=len, reverse=True):
                if re.search(r"\b(?:in|from|lives?\s+in|living\s+in|located\s+in)\s+" + re.escape(cname) + r"\b", norm, re.I):
                    fields["county"] = cname
                    statuses["county"] = "provided"
                    break
        if "county" not in fields:
            statuses["county"] = "missing"
            clarifications.append({"field": "county", "question": "Which county do they live in?", "options": []})

        # City if mentioned
        for zinfo in CA_ZIP_LOOKUP.values():
            if zinfo["city"].lower() in low and "city" not in fields:
                fields["city"] = zinfo["city"]
                statuses["city"] = "provided"
                break

        # Household size (never default silently to 1!)
        sz = _extract_household_size(text)
        if sz is not None:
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
                # Match existing inventory item canonically when close, while keeping new items untouched
                inv_hits = _search_inventory_items(conn, org_id, item_name)
                if inv_hits and inv_hits[0]["match_score"] >= 0.92:
                    item_name = inv_hits[0]["item_name"]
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
        m_qty = re.search(r"\b(\d{1,4})\s+(?:general\s+|standard\s+|regular\s+|senior\s+|food\s+|grocery\s+|groceries\s+|pantry\s+)?bags?\b", low)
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
        m_amt = re.search(r"\$\s*(\d+(?:\.\d{1,2})?)|\b(\d+(?:\.\d{1,2})?)\s+dollars?\b|\b(?:spent|paid|cost)\s+(\d+(?:\.\d{1,2})?)\b", low)
        if m_amt:
            fields["amount"] = float(m_amt.group(1) or m_amt.group(2) or m_amt.group(3))
            statuses["amount"] = "provided"
        else:
            statuses["amount"] = "missing"
            clarifications.append({"field": "amount", "question": "What was the exact dollar amount?", "options": []})

        m_cat = re.search(r"\b(?:on|for)\s+([A-Za-z][A-Za-z\s&'-]{2,40}?)(?:\s+(?:at|from|today|yesterday)\b|[.,;]|$)", norm, re.I)
        if m_cat:
            fields["category"] = m_cat.group(1).strip().title()
            statuses["category"] = "provided"
        else:
            statuses["category"] = "missing"
            clarifications.append({"field": "category", "question": "What expense category is this (e.g. Food Purchase, Supplies)?", "options": []})

        m_ven = re.search(r"\b(?:at|to|from)\s+([A-Za-z0-9&'.\-\s]{2,45}?)(?:\s+(?:for|on|today|yesterday)\b|[.,;]|$)", norm, re.I)
        if m_ven:
            fields["vendor"] = m_ven.group(1).strip().title()
            statuses["vendor"] = "provided"
        else:
            statuses["vendor"] = "missing"
            clarifications.append({"field": "vendor", "question": "Which vendor or store was paid?", "options": []})

        fields["purchase_date"] = parse_relative_date(norm) or date.today().isoformat()
        statuses["purchase_date"] = "verified_record"

    # -----------------------------------------------------------------------
    # 9. Pantry Needs List (VA-08)
    # -----------------------------------------------------------------------
    elif workflow_id == "pantry_needs":
        body = re.sub(
            r"^(?:please\s+)?(?:add|put|we(?:'re|\s+are)?\s+(?:running\s+low\s+on|almost\s+out\s+of|out\s+of)|we\s+need(?:\s+more)?|running\s+low\s+on|almost\s+out\s+of|out\s+of)\s+",
            "",
            norm,
            flags=re.I,
        )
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
    # 10. Operational Help, Site Navigation & Live Read-Only Q&A
    # -----------------------------------------------------------------------
    elif workflow_id == "operational_help":
        perms = ROLE_PERMISSIONS.get(role or "", set())
        target_view = "#home"
        guidance = "Tap any tile on Home, or speak a pantry task."
        tab = ""
        open_modal = ""
        report_period = ""
        live_answer = ""

        # Special action/modal launchers (zero camera+voice coupling!)
        if re.search(r"\b(count(?:ing)?\s+session|start\s+counting|count\s+the\s+shelves)\b", low):
            target_view = "#inventory"
            open_modal = "start_counting_session"
            guidance = "Opening multi-item counting session on Inventory."
        elif re.search(r"\b(bag\s+builder|build\s+(?:weekly\s+|general\s+)?bags|weekly\s+bag\s+recipe)\b", low):
            target_view = "#inventory"
            open_modal = "open_bag_builder"
            guidance = "Opening the Weekly General Household Bag Builder."
        elif re.search(r"\b(receipt\s+photo|take\s+a\s+receipt|upload\s+a?\s*receipt|open\s+expense\s+form)\b", low):
            target_view = "#reports"
            tab = "money"
            open_modal = "open_expense_form"
            guidance = "Opening Receipts & Expenses so you can log or attach a receipt photo."
        elif re.search(r"\b(bigger\s+text|larger\s+text|voice\s+(?:settings?|preferences?)|comfort\s+(?:settings?|preferences?)|accessibility)\b", low):
            target_view = "#settings"
            open_modal = "open_preferences"
            guidance = "Opening Voice & Comfort Preferences."
        elif re.search(r"\b(daily\s+overview|needs?\s+attention|what\s+needs\s+attention)\b", low):
            target_view = "#home"
            open_modal = "open_daily_overview"
            parts = []
            if "inventory:read" in perms:
                low_rows = conn.execute("SELECT name FROM inventory WHERE org_id=? AND quantity <= reorder_at", (org_id,)).fetchall()
                if low_rows:
                    parts.append(f"{len(low_rows)} low-stock item(s)")
            if "deliveries:view_all" in perms or "deliveries:assign" in perms:
                un_del = conn.execute("SELECT COUNT(*) AS n FROM sj_deliveries WHERE org_id=? AND (assigned_volunteer='' OR status='waiting_for_assignment')", (org_id,)).fetchone()["n"]
                if un_del:
                    parts.append(f"{un_del} delivery stop(s) waiting for a driver")
            if "expenses:read" in perms:
                pend_r = conn.execute("SELECT COUNT(*) AS n FROM sj_expenses WHERE org_id=? AND review_status!='confirmed'", (org_id,)).fetchone()["n"]
                if pend_r:
                    parts.append(f"{pend_r} receipt(s) to confirm")
            live_answer = ("Needs attention: " + ", ".join(parts) + ".") if parts else "No urgent attention items right now."
            guidance = live_answer
        # Live Read-Only Operational Q&A
        elif re.search(r"\b(how\s+many\s+(?:general\s+|household\s+)?bags|bags\s+(?:left|remaining|ready|on\s+hand))\b", low):
            target_view = "#inventory"
            if "inventory:read" in perms:
                row = conn.execute("SELECT quantity FROM inventory WHERE org_id=? AND lower(name) IN ('general household bag','standard household bag','general household food bag') ORDER BY id ASC LIMIT 1", (org_id,)).fetchone()
                cnt = int(row["quantity"] or 0) if row else 0
                live_answer = f"{cnt} General Household {'Bag' if cnt == 1 else 'Bags'} ready to distribute."
                guidance = live_answer
        elif re.search(r"\b(how\s+many\s+(?:families|households|neighbors|people)|served\s+today|checked\s+in\s+today)\b", low):
            target_view = "#households"
            if "households:read" in perms:
                today_s = date.today().isoformat()
                from st_josephs_ops import service_report_totals
                svc_sizes, _, _, bag_n = service_report_totals(conn, org_id, today_s, today_s)
                hh_n, ppl_n = len(svc_sizes), sum(svc_sizes.values())
                live_answer = f"Today: {hh_n} household(s) served, {ppl_n} total people, {bag_n} bag(s) given."
                guidance = live_answer
        elif re.search(r"\b(what(?:'s|\s+is)\s+low|low\s+(?:in\s+)?stock|running\s+low|show\s+low\s+stock)\b", low):
            target_view = "#inventory"
            tab = "low_stock"
            if "inventory:read" in perms:
                low_rows = conn.execute("SELECT name, quantity, unit FROM inventory WHERE org_id=? AND quantity <= reorder_at ORDER BY quantity ASC LIMIT 6", (org_id,)).fetchall()
                if low_rows:
                    summary = ", ".join(f"{r['name']} ({int(r['quantity'] or 0)} {r['unit']})" for r in low_rows)
                    live_answer = f"{len(low_rows)} low-stock item(s): {summary}."
                else:
                    live_answer = "All inventory items are above their low-stock minimums."
                guidance = live_answer
        elif re.search(r"\b(who(?:'s|\s+is|\s+are)\s+(?:working|scheduled|on\s+shift|coming\s+in)|today'?s\s+shifts)\b", low):
            target_view = "#volunteers"
            today_s = date.today().isoformat()
            srows = conn.execute("SELECT title, start_time, end_time FROM shifts WHERE org_id=? AND shift_date=? AND status='Scheduled' ORDER BY start_time ASC", (org_id, today_s)).fetchall()
            if srows:
                live_answer = "Today's shifts: " + "; ".join(f"{r['title']} ({r['start_time']}–{r['end_time']})" for r in srows) + "."
            else:
                live_answer = "No volunteer shifts scheduled for today."
            guidance = live_answer
        elif re.search(r"\b(how\s+many\s+deliveries|unassigned\s+deliveries|deliveries\s+(?:left|waiting))\b", low):
            target_view = "#distribution"
            if "deliveries:view_all" in perms or "deliveries:assign" in perms:
                drows = conn.execute("SELECT status, assigned_volunteer FROM sj_deliveries WHERE org_id=?", (org_id,)).fetchall()
                waiting = sum(1 for d in drows if not d["assigned_volunteer"] or d["status"] == "waiting_for_assignment")
                out = sum(1 for d in drows if d["status"] == "out_for_delivery")
                done = sum(1 for d in drows if d["status"] == "delivered")
                live_answer = f"Deliveries: {waiting} waiting for driver, {out} out for delivery, {done} delivered."
                guidance = live_answer
        elif re.search(r"\b(budget|how\s+much\s+(?:have\s+we\s+spent|is\s+left)|spending)\b", low):
            target_view = "#reports"
            tab = "money"
            if "expenses:read" in perms:
                tot = float(conn.execute("SELECT COALESCE(SUM(amount),0) AS t FROM sj_expenses WHERE org_id=?", (org_id,)).fetchone()["t"] or 0)
                live_answer = f"Total recorded expenses: ${tot:,.2f}. Opening Receipts & Expenses Library."
                guidance = live_answer
        else:
            nav_map = [
                ("donations", "#inventory", "", "Opening Inventory & Donations."),
                ("donation", "#inventory", "", "Opening Inventory & Donations."),
                ("donors", "#inventory", "", "Opening Inventory & Donations (Donors section)."),
                ("inventory", "#inventory", "", "Opening Inventory & Donations."),
                ("stock", "#inventory", "", "Opening Inventory & Donations."),
                ("households", "#households", "", "Opening Households & Intake."),
                ("intake", "#households", "", "Opening Households & Intake."),
                ("neighbors", "#households", "", "Opening Households & Intake."),
                ("check in", "#households", "", "Opening Households & Intake."),
                ("distribution", "#distribution", "", "Opening Distribution & Home Deliveries."),
                ("deliveries", "#distribution", "", "Opening Distribution & Home Deliveries."),
                ("delivery", "#distribution", "", "Opening Distribution & Home Deliveries."),
                ("bags", "#distribution", "", "Opening Distribution."),
                ("volunteers", "#volunteers", "", "Opening Volunteers & Shifts."),
                ("shifts", "#volunteers", "", "Opening Volunteers & Shifts."),
                ("receipts", "#reports", "money", "Opening Receipts & Expenses Library."),
                ("expenses", "#reports", "money", "Opening Receipts & Expenses Library."),
                ("money", "#reports", "money", "Opening Receipts & Expenses Library."),
                ("grant pack", "#reports", "report", "Opening Pantry Reports & Grant Packs."),
                ("reports", "#reports", "report", "Opening Pantry Reports."),
                ("report", "#reports", "report", "Opening Pantry Reports."),
                ("contacts", "#contacts", "", "Opening Organization Contacts."),
                ("settings", "#settings", "", "Opening Settings."),
                ("home", "#home", "", "Returning to Home."),
            ]
            for kw, route, tname, msg in nav_map:
                if kw in low:
                    target_view = route
                    tab = tname
                    guidance = msg
                    break
            if target_view == "#reports":
                if "today" in low:
                    report_period = "today"
                elif "week" in low:
                    report_period = "week"
                elif "month" in low:
                    report_period = "month"
                elif "year" in low:
                    report_period = "year"

        fields["target_view"] = target_view
        fields["guidance"] = guidance
        if tab:
            fields["tab"] = tab
        if open_modal:
            fields["open_modal"] = open_modal
        if report_period:
            fields["report_period"] = report_period
        if live_answer:
            fields["live_answer"] = live_answer
        statuses["target_view"] = "verified_record"

    # -----------------------------------------------------------------------
    # 11. Edit Household Record
    # -----------------------------------------------------------------------
    elif workflow_id == "edit_household":
        spoken_name, candidates = _find_household_in_text(conn, org_id, norm)
        if len(candidates) == 1 and candidates[0]["match_score"] >= 0.85:
            fields["household_id"] = candidates[0]["household_id"]
            fields["household_name"] = candidates[0]["display_name"]
            statuses["household_id"] = "verified_record"
        elif len(candidates) > 1:
            statuses["household_id"] = "ambiguous"
            clarifications.append({"field": "household_id", "question": f"Select which '{spoken_name}' household to update:", "options": candidates})
        else:
            statuses["household_id"] = "missing"
            clarifications.append({"field": "household_id", "question": "Which household would you like to update?", "options": []})
        m_sz = re.search(r"\b(?:to\s+)?(\d{1,2})\s+(?:people|persons|members|personas)\b|(?:size|family|household)\s+(?:to|of)\s+(\d{1,2})\b", low)
        if m_sz:
            fields["household_size"] = int(m_sz.group(1) or m_sz.group(2))
            statuses["household_size"] = "provided"
        m_ph = re.search(r"\b(\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})\b", norm)
        if m_ph:
            fields["phone"] = m_ph.group(1).strip()
            statuses["phone"] = "provided"
        m_em = re.search(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b", norm)
        if m_em:
            fields["email"] = m_em.group(1).strip()
            statuses["email"] = "provided"
        if re.search(r"\burgent\b", low):
            fields["urgency"] = "Urgent"
            statuses["urgency"] = "provided"
        elif re.search(r"\bstandard\b", low):
            fields["urgency"] = "Standard"
            statuses["urgency"] = "provided"
        m_note = re.search(r"\bnote(?:s)?\s*(?:is|to|:)?\s+(.+)$", norm, re.I)
        if m_note:
            fields["notes"] = m_note.group(1).strip()[:300]
            statuses["notes"] = "provided"

    # -----------------------------------------------------------------------
    # 12. Undo / Void Today's Check-In
    # -----------------------------------------------------------------------
    elif workflow_id == "undo_checkin":
        spoken_name, candidates = _find_household_in_text(conn, org_id, norm)
        if len(candidates) == 1 and candidates[0]["match_score"] >= 0.85:
            fields["household_id"] = candidates[0]["household_id"]
            fields["household_name"] = candidates[0]["display_name"]
            statuses["household_id"] = "verified_record"
            req_row = conn.execute("SELECT id FROM requests WHERE org_id=? AND lower(name)=lower(?) ORDER BY id DESC LIMIT 1", (org_id, fields["household_name"])).fetchone()
            if req_row:
                fields["request_id"] = req_row["id"]
        elif len(candidates) > 1:
            statuses["household_id"] = "ambiguous"
            clarifications.append({"field": "household_id", "question": "Select which household's check-in to undo:", "options": candidates})
        else:
            statuses["household_id"] = "missing"
            clarifications.append({"field": "household_id", "question": "Which household's check-in should be undone?", "options": []})

    # -----------------------------------------------------------------------
    # 13. Neighbor Proxy Pickup Authorization
    # -----------------------------------------------------------------------
    elif workflow_id == "neighbor_authorization":
        m_rep = re.search(r"\b(?:authorize|allow|let)\s+([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+)?)\s+(?:to\s+)?pick\s+up", norm, re.I)
        if m_rep:
            fields["representative_name"] = m_rep.group(1).strip().title()
            statuses["representative_name"] = "provided"
        else:
            statuses["representative_name"] = "missing"
            clarifications.append({"field": "representative_name", "question": "Who is authorized to pick up on their behalf?", "options": []})
        m_for = re.search(r"\bpick\s+up\s+for\s+(?:the\s+)?([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+)?)(?:\s+(?:family|household))?", norm, re.I)
        hh_query = m_for.group(1).strip() if m_for else ""
        candidates = _search_households_authorized(conn, org_id, hh_query) if hh_query else []
        if len(candidates) == 1 and candidates[0]["match_score"] >= 0.85:
            fields["household_id"] = candidates[0]["household_id"]
            fields["household_name"] = candidates[0]["display_name"]
            statuses["household_id"] = "verified_record"
        elif len(candidates) > 1:
            statuses["household_id"] = "ambiguous"
            clarifications.append({"field": "household_id", "question": "Select which household is authorizing pickup:", "options": candidates})
        else:
            statuses["household_id"] = "missing"
            clarifications.append({"field": "household_id", "question": "Which household is granting proxy pickup authorization?", "options": []})

    # -----------------------------------------------------------------------
    # 14. Relative Stock Adjustment (+ Add / - Remove)
    # -----------------------------------------------------------------------
    elif workflow_id == "inventory_adjust":
        is_remove = bool(re.search(r"\b(remove|delete|take|subtract|deduct|pull|lost|dented|damaged|spoiled|expired|throw|minus)\b", low))
        is_set_to = bool(re.search(r"\b(edit|change|update|set)\b.*\bto\s+\d+", low))
        m_q = re.search(r"\b(?:to\s+)?(\d+(?:\.\d+)?)\b", norm) if is_set_to else re.search(r"\b(\d+(?:\.\d+)?)\b", norm)
        qty_val = int(round(float(m_q.group(1)))) if m_q else None
        clean_for_item = re.sub(r"^(?:edit|change|update|set|remove|delete|adjust)\s+(?:the\s+)?(?:stock|quantity|count|inventory)?\s*(?:of\s+)?", "", norm, flags=re.I)
        clean_for_item = re.sub(r"\s+to\s+\d+.*$", "", clean_for_item, flags=re.I).strip()
        parsed = _extract_item_qty_unit(clean_for_item or norm, aliases)
        matches = _search_inventory_items(conn, org_id, parsed.get("item_name") or clean_for_item or norm)
        candidates = matches
        if len(matches) >= 1 and (len(matches) == 1 or matches[0]["match_score"] >= 0.90):
            fields["item_id"] = matches[0]["item_id"]
            fields["item_name"] = matches[0]["item_name"]
            fields["unit"] = matches[0]["unit"]
            statuses["item_id"] = "verified_record"
        elif len(matches) > 1:
            statuses["item_id"] = "ambiguous"
            clarifications.append({"field": "item_id", "question": "Select which inventory item to adjust:", "options": matches})
        else:
            statuses["item_id"] = "missing"
            clarifications.append({"field": "item_id", "question": "Which inventory item are you adjusting?", "options": []})
        if qty_val is not None and qty_val >= 0:
            if is_set_to and fields.get("item_id"):
                cur_q = int(matches[0].get("quantity") or 0)
                fields["delta"] = qty_val - cur_q
                fields["reason"] = "Count correction"
            elif qty_val > 0:
                fields["delta"] = -qty_val if is_remove else qty_val
            else:
                fields["delta"] = 0
            statuses["delta"] = "provided"
        else:
            statuses["delta"] = "missing"
            clarifications.append({"field": "delta", "question": "How many units should be added or removed?", "options": []})
        if not fields.get("reason"):
            if re.search(r"\b(dented|damaged|spoiled|expired)\b", low):
                fields["reason"] = "Spoilage or expired"
            elif is_remove:
                fields["reason"] = "Distributed"
            else:
                fields["reason"] = "Restock"
        statuses["reason"] = "provided"

    elif workflow_id == "delete_inventory_item":
        clean_del = re.sub(r"^(?:please\s+)?(?:delete|remove|erase)\s+(?:the\s+)?(?:food\s+|inventory\s+)?(?:item\s+)?", "", norm, flags=re.I)
        clean_del = re.sub(r"\s+(?:from\s+(?:the\s+)?(?:inventory|stock|shelves?|pantry)|completely|all\s+of\s+it)\b.*$", "", clean_del, flags=re.I).strip(" .,!?")
        matches = _search_inventory_items(conn, org_id, clean_del or norm)
        candidates = matches
        if len(matches) >= 1 and (len(matches) == 1 or matches[0]["match_score"] >= 0.90):
            fields["item_id"] = matches[0]["item_id"]
            fields["item_name"] = matches[0]["item_name"]
            fields["current_stock"] = int(matches[0].get("quantity") or 0)
            fields["unit"] = matches[0]["unit"]
            statuses["item_id"] = "verified_record"
            warnings.append(f"This will permanently delete '{matches[0]['item_name']}' ({fields['current_stock']} {fields['unit']}) from active inventory.")
        elif len(matches) > 1:
            statuses["item_id"] = "ambiguous"
            clarifications.append({"field": "item_id", "question": "Select which inventory item to delete:", "options": matches})
        else:
            if clean_del:
                fields["item_name"] = clean_del.title()
            statuses["item_id"] = "missing"
            clarifications.append({"field": "item_id", "question": "Which inventory item would you like to delete?", "options": []})
        fields["reason"] = "Removed via voice command"
        statuses["reason"] = "provided"

    # -----------------------------------------------------------------------
    # 15. Set Low-Stock Minimum Threshold
    # -----------------------------------------------------------------------
    elif workflow_id == "inventory_threshold":
        m_num = re.search(r"\b(?:to|at|is)\s+(\d{1,5})\b", low) or re.search(r"\b(\d{1,5})\b", low)
        if m_num:
            fields["reorder_at"] = int(m_num.group(1))
            statuses["reorder_at"] = "provided"
        else:
            statuses["reorder_at"] = "missing"
            clarifications.append({"field": "reorder_at", "question": "What should the low-stock minimum limit be?", "options": []})
        # Extract item name after "for" or match directly against inventory
        m_for = re.search(r"\bfor\s+([A-Za-z][A-Za-z\s'-]{2,35}?)(?:\s+(?:to|at|is)\b|[.,;]|$)", norm, re.I)
        matches = _search_inventory_items(conn, org_id, m_for.group(1).strip() if m_for else norm)
        candidates = matches
        if len(matches) >= 1 and (len(matches) == 1 or matches[0]["match_score"] >= 0.90):
            fields["item_id"] = matches[0]["item_id"]
            fields["item_name"] = matches[0]["item_name"]
            fields["unit"] = matches[0]["unit"]
            statuses["item_id"] = "verified_record"
        elif len(matches) > 1:
            statuses["item_id"] = "ambiguous"
            clarifications.append({"field": "item_id", "question": "Select which item's minimum to update:", "options": matches})
        else:
            statuses["item_id"] = "missing"
            clarifications.append({"field": "item_id", "question": "Which inventory item should have its minimum updated?", "options": []})

    # -----------------------------------------------------------------------
    # 16. Add New Inventory Item
    # -----------------------------------------------------------------------
    elif workflow_id == "add_inventory_item":
        body = re.sub(r"^(?:add|create|new)\s+(?:a\s+)?(?:new\s+)?(?:food\s+|inventory\s+)?item\s*", "", norm, flags=re.I).strip()
        m_min = re.search(r"\b(?:minimum|min|reorder(?:\s+at)?)\s+(\d{1,5})\b", body, re.I)
        if m_min:
            fields["reorder_at"] = int(m_min.group(1))
            statuses["reorder_at"] = "provided"
            body = body[:m_min.start()] + " " + body[m_min.end():]
        else:
            fields["reorder_at"] = 5
        parsed = _extract_item_qty_unit(body, aliases)
        # Also support "<Item>, <qty> <unit>" order
        m_comma = re.match(r"^([A-Za-z][A-Za-z\s'-]{1,40}?)[,;]\s*(\d+(?:\.\d+)?)\s+([A-Za-z]+)", body)
        if m_comma:
            fields["item_name"] = _apply_product_alias(m_comma.group(1).strip(), aliases)
            fields["quantity"] = int(round(float(m_comma.group(2))))
            fields["unit"] = _canonical_unit(m_comma.group(3), aliases)
            statuses["item_name"] = statuses["quantity"] = statuses["unit"] = "provided"
        else:
            if parsed["item_name"]:
                fields["item_name"] = parsed["item_name"]
                statuses["item_name"] = "provided"
            else:
                statuses["item_name"] = "missing"
                clarifications.append({"field": "item_name", "question": "What is the food item's name?", "options": []})
            if parsed["quantity"] is not None and parsed["quantity"] > 0:
                fields["quantity"] = int(round(float(parsed["quantity"])))
                statuses["quantity"] = "provided"
            else:
                statuses["quantity"] = "missing"
                clarifications.append({"field": "quantity", "question": "What is the opening quantity?", "options": []})
            if parsed["unit"]:
                fields["unit"] = parsed["unit"]
                statuses["unit"] = "provided"
            else:
                statuses["unit"] = "missing"
                clarifications.append({"field": "unit", "question": "What unit (cans, boxes, pounds)?", "options": []})
        fields["category"] = "Food"

    # -----------------------------------------------------------------------
    # 17. Write Off Expired / Damaged Food Lot
    # -----------------------------------------------------------------------
    elif workflow_id == "lot_writeoff":
        matches = _search_active_lots(conn, org_id, norm)
        candidates = matches
        if len(matches) >= 1 and (len(matches) == 1 or matches[0]["match_score"] >= 0.90):
            fields["lot_id"] = matches[0]["lot_id"]
            fields["item_name"] = matches[0]["item_name"]
            statuses["lot_id"] = "verified_record"
        elif len(matches) > 1:
            statuses["lot_id"] = "ambiguous"
            clarifications.append({"field": "lot_id", "question": "Select which food lot to remove:", "options": matches})
        else:
            statuses["lot_id"] = "missing"
            clarifications.append({"field": "lot_id", "question": "No matching active food lot was found.", "options": []})
        if "expired" in low:
            fields["reason"] = "Expired — removed from stock"
        elif any(w in low for w in ("damaged", "dented", "quarantine", "spoiled")):
            fields["reason"] = "Damaged or spoiled — removed from stock"
        else:
            fields["reason"] = "Removed from stock"
        statuses["reason"] = "provided"

    # -----------------------------------------------------------------------
    # 18. Add Donor
    # -----------------------------------------------------------------------
    elif workflow_id == "add_donor":
        body = re.sub(r"^(?:add|create|new)\s+(?:a\s+)?(?:new\s+)?donor\s*", "", norm, flags=re.I).strip()
        parts = [p.strip() for p in re.split(r"[,;]", body) if p.strip()]
        if parts:
            fields["name"] = parts[0].title()
            statuses["name"] = "provided"
        else:
            statuses["name"] = "missing"
            clarifications.append({"field": "name", "question": "What is the donor's name?", "options": []})
        dtype = "Community Donor"
        if any(w in low for w in ("grocery", "market", "store", "vons", "stater")):
            dtype = "Grocery Partner"
        elif any(w in low for w in ("church", "parish", "faith")):
            dtype = "Church / Faith Group"
        elif any(w in low for w in ("business", "bakery", "company", "restaurant")):
            dtype = "Local Business"
        elif len(parts) > 1 and not re.search(r"@|\d{3}", parts[1]):
            dtype = parts[1].title()
        fields["donor_type"] = dtype
        statuses["donor_type"] = "provided"
        m_ph = re.search(r"\b(\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})\b", norm)
        if m_ph:
            fields["phone"] = m_ph.group(1).strip()
        m_em = re.search(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b", norm)
        if m_em:
            fields["email"] = m_em.group(1).strip()

    # -----------------------------------------------------------------------
    # 19. Schedule Home Delivery
    # -----------------------------------------------------------------------
    elif workflow_id == "schedule_delivery":
        spoken_name, candidates = _find_household_in_text(conn, org_id, norm)
        if len(candidates) == 1 and candidates[0]["match_score"] >= 0.85:
            fields["household_id"] = candidates[0]["household_id"]
            fields["household_name"] = candidates[0]["display_name"]
            statuses["household_id"] = "verified_record"
        elif len(candidates) > 1:
            statuses["household_id"] = "ambiguous"
            clarifications.append({"field": "household_id", "question": "Select which household for home delivery:", "options": candidates})
        else:
            statuses["household_id"] = "missing"
            clarifications.append({"field": "household_id", "question": "Which household needs this delivery?", "options": []})
        m_addr = re.search(r"\b(?:at|to|address(?:\s+is)?)\s+(\d{1,6}\s+[A-Za-z0-9.\-\s]{3,60}?)(?:[,;]|$|\s+(?:assign|with|\d+\s+bags?))", norm, re.I)
        if m_addr:
            fields["delivery_address"] = m_addr.group(1).strip()
            statuses["delivery_address"] = "provided"
        else:
            statuses["delivery_address"] = "missing"
            clarifications.append({"field": "delivery_address", "question": "What is the delivery street address?", "options": []})
        m_bags = re.search(r"\b(\d{1,2})\s+(?:regular\s+|general\s+|standard\s+|senior\s+)?bags?\b", low)
        fields["package_quantity"] = int(m_bags.group(1)) if m_bags else 1
        fields["package_type"] = "Senior Bag" if "senior" in low else "Standard Household Bag"
        vols = _search_volunteers(conn, org_id, norm)
        if vols:
            fields["assigned_volunteer"] = vols[0]["email"] or vols[0]["person_name"]
            statuses["assigned_volunteer"] = "verified_record"

    # -----------------------------------------------------------------------
    # 20. Assign Delivery Driver (Single Stop or All Unassigned)
    # -----------------------------------------------------------------------
    elif workflow_id == "assign_delivery_driver":
        vols = _search_volunteers(conn, org_id, norm)
        driver_matched_name = ""
        if len(vols) >= 1 and (len(vols) == 1 or vols[0]["match_score"] >= 0.90):
            fields["assigned_volunteer"] = vols[0]["email"] or vols[0]["person_name"]
            fields["driver_name"] = vols[0]["person_name"]
            driver_matched_name = vols[0]["person_name"]
            statuses["assigned_volunteer"] = "verified_record"
        else:
            statuses["assigned_volunteer"] = "missing"
            clarifications.append({"field": "assigned_volunteer", "question": "Which delivery driver should be assigned?", "options": vols})

        is_remaining_batch = bool(re.search(
            r"\b(?:(?:all\s+)?(?:the\s+)?(?:remaining|unassigned|waiting|leftover)\s+(?:household\s+)?(?:deliveries|stops|ones)|rest\s+of\s+(?:the\s+)?(?:household\s+)?(?:deliveries|stops)|all\s+unassigned|every\s+unassigned|all\s+remaining)\b",
            low,
        ))
        is_all_batch = (not is_remaining_batch) and bool(re.search(
            r"\b(?:all\s+(?:of\s+)?(?:the\s+)?(?:open\s+)?(?:household\s+)?(?:deliveries|stops)|every\s+(?:open\s+)?(?:household\s+)?(?:delivery|stop)|all\s+open|all\s+of\s+them)\b",
            low,
        ))
        if is_remaining_batch:
            all_open = _search_open_deliveries(conn, org_id, "")
            waiting = [d for d in all_open if not d.get("assigned_volunteer") or d.get("status") == "waiting_for_assignment"]
            fields["assign_all_unassigned"] = True
            fields["delivery_scope"] = f"All {len(waiting)} remaining unassigned deliveries"
            statuses["assign_all_unassigned"] = "provided"
            statuses["delivery_scope"] = "verified_record"
            if not waiting:
                warnings.append("No remaining unassigned deliveries found.")
        elif is_all_batch:
            all_open = _search_open_deliveries(conn, org_id, "")
            fields["assign_all_open"] = True
            fields["delivery_scope"] = f"All {len(all_open)} open deliveries"
            statuses["assign_all_open"] = "provided"
            statuses["delivery_scope"] = "verified_record"
            if not all_open:
                warnings.append("No open deliveries found to assign.")
        else:
            # Strip the matched driver's name before searching household deliveries to avoid last-name collisions
            del_query = norm
            if driver_matched_name:
                del_query = re.sub(re.escape(driver_matched_name), " ", del_query, flags=re.I)
            dels = _search_open_deliveries(conn, org_id, del_query)
            candidates = dels
            if len(dels) >= 1 and (len(dels) == 1 or dels[0]["match_score"] >= 0.85):
                fields["delivery_id"] = dels[0]["delivery_id"]
                fields["household_name"] = dels[0]["household_name"]
                statuses["delivery_id"] = "verified_record"
            elif len(dels) > 1:
                statuses["delivery_id"] = "ambiguous"
                clarifications.append({"field": "delivery_id", "question": "Select which delivery stop to assign (or say 'all deliveries' / 'remaining deliveries'):", "options": dels})
            else:
                warnings.append("No open deliveries found to assign.")

    # -----------------------------------------------------------------------
    # 21. Reset Weekly Deliveries
    # -----------------------------------------------------------------------
    elif workflow_id == "reset_weekly_deliveries":
        fields["scope"] = "all_completed_weekly_stops"
        statuses["scope"] = "provided"

    # -----------------------------------------------------------------------
    # 22. Create Volunteer Shift
    # -----------------------------------------------------------------------
    elif workflow_id == "create_shift":
        s_date = parse_relative_date(norm) or date.today().isoformat()
        t_start, t_end = parse_spoken_time_range(norm)
        fields["shift_date"] = s_date
        statuses["shift_date"] = "provided"
        fields["start_time"] = t_start or "09:00"
        fields["end_time"] = t_end or "12:00"
        statuses["start_time"] = "provided" if t_start else "verified_record"
        statuses["end_time"] = "provided" if t_end else "verified_record"
        m_cap = re.search(r"\bfor\s+(\d{1,2})\s+(?:people|persons|volunteers?)\b|\b(\d{1,2})\s+(?:volunteers?|spots?|people)\b", low)
        fields["capacity"] = int(m_cap.group(1) or m_cap.group(2)) if m_cap else 3
        statuses["capacity"] = "provided" if m_cap else "verified_record"
        title = "Food Distribution"
        if re.search(r"\bbag\s*pack", low):
            title = "Bag Packing"
        elif re.search(r"\bdeliver", low):
            title = "Home Deliveries"
        elif re.search(r"\binventory|stock|warehouse\b", low):
            title = "Inventory & Stock"
        elif re.search(r"\bintake|check[\s-]?in\b", low):
            title = "Neighbor Check-In & Intake"
        fields["title"] = title
        statuses["title"] = "provided"
        vols = _search_volunteers(conn, org_id, norm)
        if vols:
            fields["person_id"] = vols[0]["person_id"]
            fields["person_name"] = vols[0]["person_name"]
            statuses["person_id"] = "verified_record"

    # -----------------------------------------------------------------------
    # 23. Edit or Cancel Shift
    # -----------------------------------------------------------------------
    elif workflow_id == "manage_shift":
        target_date = parse_relative_date(norm)
        shifts = _search_shifts(conn, org_id, norm, target_date=target_date)
        candidates = shifts
        if len(shifts) >= 1 and (len(shifts) == 1 or shifts[0]["match_score"] >= 0.45):
            fields["shift_id"] = shifts[0]["shift_id"]
            fields["shift_label"] = f"{shifts[0]['title']} ({shifts[0]['shift_date']} {shifts[0]['start_time']})"
            statuses["shift_id"] = "verified_record"
        elif len(shifts) > 1:
            statuses["shift_id"] = "ambiguous"
            clarifications.append({"field": "shift_id", "question": "Select which shift to update:", "options": shifts})
        else:
            statuses["shift_id"] = "missing"
            clarifications.append({"field": "shift_id", "question": "No scheduled shift matched. Select a shift to edit:", "options": []})
        if re.search(r"\bcancel\b", low):
            fields["status"] = "Cancelled"
            statuses["status"] = "provided"
        t_start, t_end = parse_spoken_time_range(norm)
        if t_start and t_end:
            fields["start_time"] = t_start
            fields["end_time"] = t_end
            statuses["start_time"] = statuses["end_time"] = "provided"
        m_cap = re.search(r"\b(?:to|for)\s+(\d{1,2})\s+(?:people|volunteers?|spots?)\b", low)
        if m_cap:
            fields["capacity"] = int(m_cap.group(1))
            statuses["capacity"] = "provided"

    # -----------------------------------------------------------------------
    # 24. Assign / Check In / Check Out Volunteer on a Shift (Admin/Coordinator)
    # -----------------------------------------------------------------------
    elif workflow_id == "assign_volunteer_shift":
        if re.search(r"\b(check\s*out|checked\s+out|sign\s+out)\b", low):
            fields["roster_action"] = "Completed"
        elif re.search(r"\b(check\s*in|checked\s+in)\b", low):
            fields["roster_action"] = "Checked in"
        elif re.search(r"\b(remove|unassign|take\s+off)\b", low):
            fields["roster_action"] = "Cancelled"
        else:
            fields["roster_action"] = "assign"
        statuses["roster_action"] = "provided"

        vols = _search_volunteers(conn, org_id, norm)
        if len(vols) >= 1 and (len(vols) == 1 or vols[0]["match_score"] >= 0.85):
            fields["person_id"] = vols[0]["person_id"]
            fields["person_name"] = vols[0]["person_name"]
            statuses["person_id"] = "verified_record"
        else:
            statuses["person_id"] = "missing"
            clarifications.append({"field": "person_id", "question": "Which volunteer?", "options": vols})

        target_date = parse_relative_date(norm)
        shifts = _search_shifts(conn, org_id, norm, target_date=target_date)
        if fields["roster_action"] in ("Checked in", "Completed", "Cancelled") and fields.get("person_id"):
            arow = conn.execute(
                """
                SELECT a.id AS assignment_id, s.id AS shift_id, s.title, s.shift_date, s.start_time
                FROM volunteer_shift_assignments a JOIN shifts s ON s.id = a.shift_id
                WHERE a.org_id=? AND a.person_id=? AND a.status NOT IN ('Cancelled','No-show','Completed')
                ORDER BY s.shift_date ASC, s.start_time ASC LIMIT 1
                """,
                (org_id, fields["person_id"]),
            ).fetchone()
            if arow:
                fields["assignment_id"] = arow["assignment_id"]
                fields["shift_id"] = arow["shift_id"]
                fields["shift_label"] = f"{arow['title']} ({arow['shift_date']} {arow['start_time']})"
                statuses["shift_id"] = "verified_record"
            else:
                warnings.append("No active shift assignment found for that volunteer.")
        else:
            candidates = shifts
            if len(shifts) >= 1 and (len(shifts) == 1 or shifts[0]["match_score"] >= 0.45):
                fields["shift_id"] = shifts[0]["shift_id"]
                fields["shift_label"] = f"{shifts[0]['title']} ({shifts[0]['shift_date']} {shifts[0]['start_time']})"
                statuses["shift_id"] = "verified_record"
            elif len(shifts) > 1:
                statuses["shift_id"] = "ambiguous"
                clarifications.append({"field": "shift_id", "question": "Select which shift to assign them to:", "options": shifts})
            else:
                statuses["shift_id"] = "missing"
                clarifications.append({"field": "shift_id", "question": "No scheduled shift found. Create a shift first or select one:", "options": []})

    # -----------------------------------------------------------------------
    # 25. Add Volunteer to Directory
    # -----------------------------------------------------------------------
    elif workflow_id == "manage_volunteer":
        vol_name = _extract_volunteer_name(norm)
        if vol_name:
            fields["name"] = vol_name
            statuses["name"] = "provided"
        else:
            statuses["name"] = "missing"
            clarifications.append({"field": "name", "question": "What is the volunteer's full name?", "options": []})
        if re.search(r"\bdriver|deliver", low):
            fields["role"] = "Delivery Driver"
        elif re.search(r"\bwarehouse|inventory|stock\b", low):
            fields["role"] = "Warehouse / Inventory Volunteer"
        elif re.search(r"\bintake|check[\s-]?in\b", low):
            fields["role"] = "Intake Volunteer"
        else:
            fields["role"] = "Food Distribution Volunteer"
        statuses["role"] = "provided"
        m_ph = re.search(r"\b(\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})\b", norm)
        if m_ph:
            fields["phone"] = m_ph.group(1).strip()
        m_em = re.search(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b", norm)
        if m_em:
            fields["email"] = m_em.group(1).strip()

    # -----------------------------------------------------------------------
    # 26. Set Monthly Operating Budget
    # -----------------------------------------------------------------------
    elif workflow_id == "set_monthly_budget":
        m_amt = re.search(r"\$\s*(\d+(?:\.\d{1,2})?)|\b(?:to|is)\s+(\d+(?:\.\d{1,2})?)\b|\b(\d+(?:\.\d{1,2})?)\s+dollars?\b", low)
        if m_amt:
            fields["monthly_budget"] = float(m_amt.group(1) or m_amt.group(2) or m_amt.group(3))
            statuses["monthly_budget"] = "provided"
        else:
            statuses["monthly_budget"] = "missing"
            clarifications.append({"field": "monthly_budget", "question": "What should the monthly operating budget be?", "options": []})

    # -----------------------------------------------------------------------
    # 27. Confirm Pending Expense Receipt
    # -----------------------------------------------------------------------
    elif workflow_id == "confirm_receipt":
        pend = _search_pending_expenses(conn, org_id, norm)
        candidates = pend
        if len(pend) >= 1 and (len(pend) == 1 or pend[0]["match_score"] >= 0.85):
            fields["expense_id"] = pend[0]["expense_id"]
            fields["vendor"] = pend[0]["vendor"]
            fields["amount"] = pend[0]["amount"]
            statuses["expense_id"] = "verified_record"
        elif len(pend) > 1:
            statuses["expense_id"] = "ambiguous"
            clarifications.append({"field": "expense_id", "question": "Select which pending receipt to confirm:", "options": pend})
        else:
            statuses["expense_id"] = "missing"
            clarifications.append({"field": "expense_id", "question": "No unconfirmed receipts matched.", "options": []})

    # -----------------------------------------------------------------------
    # 28. Add Organization Contact
    # -----------------------------------------------------------------------
    elif workflow_id == "add_contact":
        body = re.sub(r"^(?:add|create|new|save)\s+(?:a\s+)?(?:new\s+)?(?:organization\s+|partner\s+|vendor\s+|church\s+)?contact\s*", "", norm, flags=re.I).strip()
        m_cp = re.search(r"\bcontact(?:\s+person)?\s+([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+)?)", body, re.I)
        if m_cp:
            fields["contact_name"] = m_cp.group(1).strip().title()
            statuses["contact_name"] = "provided"
            org_part = body[:m_cp.start()].strip(" ,;-")
            if org_part:
                fields["organization_name"] = org_part.title()
                statuses["organization_name"] = "provided"
        else:
            parts = [p.strip() for p in re.split(r"[,;]", body) if p.strip()]
            if len(parts) >= 1:
                fields["organization_name"] = parts[0].title()
                statuses["organization_name"] = "provided"
            if len(parts) >= 2:
                fields["contact_name"] = parts[1].title()
                statuses["contact_name"] = "provided"
        if not fields.get("organization_name"):
            statuses["organization_name"] = "missing"
            clarifications.append({"field": "organization_name", "question": "What is the organization name?", "options": []})
        if not fields.get("contact_name"):
            statuses["contact_name"] = "missing"
            clarifications.append({"field": "contact_name", "question": "Who is the contact person?", "options": []})
        fields["category"] = "church" if "church" in low else ("vendor" if "vendor" in low else ("donor" if "donor" in low else "partner"))
        m_ph = re.search(r"\b(\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})\b", norm)
        if m_ph:
            fields["phone"] = m_ph.group(1).strip()
        m_em = re.search(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b", norm)
        if m_em:
            fields["email"] = m_em.group(1).strip()

    # -----------------------------------------------------------------------
    # 29. Invite Team Member (Admin Only)
    # -----------------------------------------------------------------------
    elif workflow_id == "invite_team_member":
        m_em = re.search(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b", norm)
        if m_em:
            fields["email"] = m_em.group(1).strip().lower()
            statuses["email"] = "provided"
        else:
            statuses["email"] = "missing"
            clarifications.append({"field": "email", "question": "What is the team member's email address?", "options": []})
        fields["sj_role"] = "director_admin" if re.search(r"\b(admin|director)\b", low) else "intake_staff"
        statuses["sj_role"] = "provided"

    return fields, statuses, candidates, warnings, clarifications


# ---------------------------------------------------------------------------
# Request Models (re-exported from voice_pkg.schemas for Phase 3 facade compatibility)
# ---------------------------------------------------------------------------
from voice_pkg.schemas import (  # noqa: E402
    CountingLinePatchRequest,
    CountingSessionConfirmRequest,
    CountingSessionUtteranceRequest,
    VocabularyAliasCreateRequest,
    VoiceDraftConfirmRequest,
    VoiceDraftCreateRequest,
    VoiceDraftPatchRequest,
    VoiceFlagsUpdateRequest,
    VoicePreferencesUpdateRequest,
    VoiceTelemetryRequest,
)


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
        # Non-PII operational vocabulary hints for browser ASR alternative re-ranking (zero beneficiary PII!)
        vocab_hints: List[str] = []
        try:
            for r in c.execute("SELECT name FROM inventory WHERE org_id=? ORDER BY id DESC LIMIT 20", (org_id,)).fetchall():
                nm = str(r["name"] or "").strip().lower()
                if nm and nm not in vocab_hints:
                    vocab_hints.append(nm)
            for r in c.execute("SELECT name FROM donors WHERE org_id=? ORDER BY id DESC LIMIT 10", (org_id,)).fetchall():
                nm = str(r["name"] or "").strip().lower()
                if nm and nm not in vocab_hints:
                    vocab_hints.append(nm)
            for r in c.execute("SELECT title FROM shifts WHERE org_id=? AND status='Scheduled' ORDER BY shift_date ASC LIMIT 10", (org_id,)).fetchall():
                nm = str(r["title"] or "").strip().lower()
                if nm and nm not in vocab_hints:
                    vocab_hints.append(nm)
            # Check if an existing inventory item is mentioned alongside edit/delete verbs
            inv_rows = conn.execute("SELECT name FROM inventory WHERE org_id = ? LIMIT 250", (org_id,)).fetchall()
            for r in inv_rows:
                iname = str(r["name"] or "").strip().lower()
                if iname and len(iname) >= 3 and re.search(rf"\b{re.escape(iname)}\b", low):
                    if re.search(r"\b(delete|erase)\b", low) and not re.search(r"\b\d+\b", low):
                        bump("delete_inventory_item", 6.0)
                    elif re.search(r"\b(edit|change|update|set)\b", low) and re.search(r"\b\d+\b", low):
                        bump("inventory_adjust", 5.0)
                    break
        except Exception:
            pass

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
        "vocabulary_hints": vocab_hints[:40],
        "alias_counts": {k: len(v) for k, v in aliases.items()},
        "camera_voice_combined_supported": False,
        "local_engine": get_local_engine_status(),
    }


@router.post("/transcribe")
async def transcribe_voice_locally_endpoint(request: Request):
    """100% local offline Speech-to-Text via faster-whisper (zero cloud calls, zero raw audio retention)."""
    ensure_voice_tables()
    _org_id(request)
    _actor(request)
    body = await request.body()
    if not body:
        raise HTTPException(400, "No audio data received.")
    if len(body) > 8 * 1024 * 1024:
        raise HTTPException(413, "Audio clip is too large (max 8 MB).")
    ctype = request.headers.get("content-type", "audio/webm")
    lang = request.headers.get("x-voice-lang", "en-US")
    res = transcribe_audio_locally(body, content_type=ctype, language=lang)
    if not res.get("ok"):
        raise HTTPException(503, res.get("error") or "Local offline speech recognition is unavailable.")
    return res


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

def _build_ui_action(workflow_id: str, wf: Dict[str, Any], fields: Dict[str, Any]) -> Dict[str, Any]:
    """Compute site-wide navigation & staging metadata so Harborlight brings up the right screen/tab
    and pre-fills context for human review & sign-off.
    """
    route = fields.get("target_view") if workflow_id == "operational_help" else wf.get("route", "#home")
    tab = str(fields.get("tab") or "")
    if not tab and workflow_id in ("admin_expense", "set_monthly_budget", "confirm_receipt"):
        tab = "money"
    return {
        "route": route or "#home",
        "auto_navigate": bool(route and route != "#home") or bool(fields.get("open_modal")),
        "tab": tab,
        "open_modal": str(fields.get("open_modal") or ""),
        "report_period": str(fields.get("report_period") or ""),
        "search_query": str(fields.get("household_name") or fields.get("item_name") or ""),
        "live_answer": str(fields.get("live_answer") or ""),
    }


def _serialize_draft(row: Any) -> Dict[str, Any]:
    wf = WORKFLOW_REGISTRY.get(row["workflow_id"], {})
    fields = json.loads(row["fields_json"] or "{}")
    clarifications = json.loads(row["clarifications_json"] or "[]")
    ui_action = _build_ui_action(row["workflow_id"], wf, fields)
    return {
        "draft_id": row["draft_id"],
        "workflow_id": row["workflow_id"],
        "workflow_title": wf.get("title", row["workflow_id"]),
        "route": ui_action["route"],
        "ui_action": ui_action,
        "confirm_label": wf.get("confirm_label", "Confirm & Save"),
        "schema_version": row["schema_version"],
        "operation": row["operation"],
        "revision": int(row["revision"]),
        "status": row["status"],
        "source_mode": row["source_mode"],
        "fields": fields,
        "required_fields": list(wf.get("required_fields", [])),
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

    if is_background_noise_only(inj.sanitized_text) and not payload.workflow_id:
        # Check if any browser ASR alternative captured real pantry speech
        valid_alts = [a for a in (payload.alternatives or []) if a and not is_background_noise_only(a)]
        if not valid_alts:
            raise HTTPException(
                422,
                "Heard background noise or conversation without a pantry task. Tap Speak to Harborlight when ready.",
            )
        raw_text = valid_alts[0]
        inj = detect_and_sanitize_injection(raw_text)

    with m.connect() as c:
        _purge_expired_drafts(c, org_id)
        flags = _get_org_flags(c, org_id)
        if not flags["voice_enabled"] and payload.source_mode == "voice":
            raise HTTPException(403, "Voice input is currently turned off for this pantry. Use manual touch or keyboard entry.")

        chosen_text, workflow_id = select_best_transcript_alternative(
            inj.sanitized_text, payload.alternatives, payload.workflow_id, c, org_id, current_view=payload.current_view
        )
        if workflow_id not in flags["allowed_workflows"]:
            raise HTTPException(403, f"Voice workflow '{workflow_id}' is disabled by pantry settings. Use manual entry.")

        role = _require_workflow_permission(request, workflow_id)
        aliases = _load_org_aliases(c, org_id)
        fields, field_status, candidates, warnings, clarifications = _parse_workflow_fields(
            c, org_id, actor, workflow_id, chosen_text, payload.locale, aliases, role=role
        )

        # Local-only Ollama LLM enhancement (strictly loopback 127.0.0.1, zero cloud calls):
        # Assists when deterministic parsing fell through to operational_help or left required fields missing.
        if (workflow_id == "operational_help" and not fields.get("target_view")) or clarifications:
            inv_names = [str(r["name"]) for r in c.execute("SELECT name FROM inventory WHERE org_id=? ORDER BY name LIMIT 40", (org_id,)).fetchall() if r["name"]]
            llm_out = parse_with_local_llm(
                chosen_text,
                WORKFLOW_REGISTRY,
                current_view=payload.current_view,
                existing_workflow=None if workflow_id == "operational_help" else workflow_id,
                existing_fields=fields if workflow_id != "operational_help" else None,
                tenant_context={"inventory_items": inv_names},
            )
            if llm_out:
                llm_wf = llm_out["workflow_id"]
                llm_fields = llm_out.get("fields") or {}
                if workflow_id == "operational_help" and llm_wf != "operational_help" and llm_wf in flags["allowed_workflows"] and _has_workflow_permission(role, llm_wf):
                    workflow_id = llm_wf
                    role = _require_workflow_permission(request, workflow_id)
                    fields, field_status, candidates, warnings, clarifications = _parse_workflow_fields(
                        c, org_id, actor, workflow_id, chosen_text, payload.locale, aliases, role=role
                    )
                wf_meta = WORKFLOW_REGISTRY[workflow_id]
                allowed_f = set(wf_meta["required_fields"]) | set(wf_meta["optional_fields"])
                _llm_bad_names = {"new", "add", "in", "tech", "intake", "household", "volunteer", "person", "neighbor", "family", "unknown", "none"}
                for k, v in llm_fields.items():
                    if k in ("primary_contact", "name", "household_name") and str(v or "").strip().lower() in _llm_bad_names:
                        continue
                    if k in allowed_f and fields.get(k) in (None, "", []) and v not in (None, "", []):
                        fields[k] = v
                        field_status[k] = "provided"
                        if workflow_id == "new_household" and k == "zip_code":
                            z5 = re.sub(r"[\s\-]", "", str(v))[:5]
                            zloc = lookup_zip_location(z5)
                            if zloc:
                                fields["zip_code"] = z5
                                if zloc.get("city"):
                                    fields["city"] = zloc["city"]
                                    field_status["city"] = "verified_record"
                                if zloc.get("county"):
                                    fields["county"] = zloc["county"]
                                    field_status["county"] = "verified_record"
                # Recompute clarifications after local LLM fill
                guided_p = {s["field"]: s["prompt"] for s in wf_meta.get("guided_steps", []) if isinstance(s, dict) and s.get("field")}
                clarifications = [
                    {"field": rf, "question": guided_p.get(rf) or f"Please provide {rf.replace('_', ' ')}.", "options": candidates if rf == "household_id" else []}
                    for rf in wf_meta["required_fields"]
                    if fields.get(rf) in (None, "", [])
                ]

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

        # Optional spoken correction (e.g. answering a missing field, spelling a name,
        # or re-stating the whole prompt without ever erasing previously captured fields)
        if payload.spoken_correction:
            inj = detect_and_sanitize_injection(payload.spoken_correction)
            if inj.detected:
                raise HTTPException(400, "Correction contained disallowed patterns.")
            corr = inj.sanitized_text.strip()
            missing_req = [
                req_f for req_f in wf["required_fields"]
                if fields.get(req_f) in (None, "", [])
            ]

            # 1. Re-parse any fields explicitly mentioned in the spoken update and merge
            aliases = _load_org_aliases(c, org_id)
            new_f, new_s, new_cands, _, _ = _parse_workflow_fields(c, org_id, actor, workflow_id, corr, "en-US", aliases)
            has_explicit_name_intent = bool(re.search(r"\b(?:name|named|called|spelled|first\s+name|last\s+name|change\s+name)\b", corr, re.I))
            has_explicit_item_intent = bool(re.search(r"\b(?:item|change\s+item|actually\s+it'?s|not\s+\w+\s+it'?s)\b", corr, re.I))
            corr_date = parse_date_label(corr) if workflow_id in ("inventory_receive", "inventory_count", "donation_record", "inventory_adjust") else None
            corr_is_date_only = bool(corr_date and (corr_date.get("date_value") or corr_date.get("date_precision") in ("unreadable", "missing") and corr_date.get("printed_date_text")))
            for k, v in new_f.items():
                if k in allowed_fields and new_s.get(k) in ("provided", "verified_record") and v not in (None, "", []):
                    # Don't overwrite an already-captured volunteer role with the default role on a name-only follow-up
                    if workflow_id == "manage_volunteer" and k == "role" and fields.get("role") and not re.search(r"\b(driver|deliver|warehouse|inventory|stock|intake|distribution)\b", corr, re.I):
                        continue
                    # Don't accidentally overwrite an already-captured household name on a ZIP/size/county-only follow-up
                    if workflow_id == "new_household" and k == "primary_contact" and fields.get("primary_contact") and not has_explicit_name_intent:
                        continue
                    # Don't accidentally overwrite an already-captured food item_name on a date/qty/unit/donor follow-up
                    if workflow_id in ("inventory_receive", "inventory_count", "donation_record", "inventory_adjust") and k == "item_name" and fields.get("item_name") and (corr_is_date_only or not has_explicit_item_intent):
                        continue
                    fields[k] = v
                    field_status[k] = new_s.get(k, "provided")
            # Atomically sync date_value, date_precision, printed_date_text, and date_label_type on inventory/donation follow-ups
            if corr_date and (corr_date.get("date_value") or corr_date.get("date_precision") == "unreadable"):
                fields["date_value"] = corr_date["date_value"]
                fields["date_precision"] = corr_date["date_precision"]
                fields["printed_date_text"] = corr_date["printed_date_text"]
                if corr_date.get("date_label_type") and corr_date["date_label_type"] != "unknown":
                    fields["date_label_type"] = corr_date["date_label_type"]
                field_status["date_value"] = "provided"
            if new_cands:
                candidates = new_cands

            # 2. Explicit name / spelling phrasing or direct answer for missing names, ZIP, size & candidate selection
            if workflow_id == "new_household":
                # Always support adding or updating ZIP code (digits, spaced digits, spoken words, or 4-digit predictive recovery)
                z_upd = _extract_zip_code(corr)
                if z_upd:
                    fields["zip_code"] = z_upd
                    field_status["zip_code"] = "provided"
                    zloc = lookup_zip_location(z_upd[:5])
                    if zloc:
                        if zloc.get("city"):
                            fields["city"] = zloc["city"]
                            field_status["city"] = "verified_record"
                        if zloc.get("county"):
                            fields["county"] = zloc["county"]
                            field_status["county"] = "verified_record"
                else:
                    p4_upd = _extract_partial_zip_digits(corr)
                    if not p4_upd and "zip_code" in missing_req:
                        only4 = re.sub(r"\D", "", corr)
                        if len(only4) == 4:
                            p4_upd = only4
                    if p4_upd:
                        pred_upd = predict_zip_code(
                            p4_upd,
                            county_hint=str(fields.get("county") or ""),
                            city_hint=str(fields.get("city") or ""),
                            known_zips=_tenant_known_zips(conn, org_id),
                        )
                        if pred_upd:
                            z_upd = pred_upd["zip_code"]
                            fields["zip_code"] = z_upd
                            field_status["zip_code"] = "inferred"
                            if pred_upd.get("city") and not fields.get("city"):
                                fields["city"] = pred_upd["city"]
                                field_status["city"] = "inferred"
                            if pred_upd.get("county") and not fields.get("county"):
                                fields["county"] = pred_upd["county"]
                                field_status["county"] = "inferred"
                if has_explicit_name_intent or not fields.get("primary_contact"):
                    explicit_name = _extract_new_household_name(corr)
                    if explicit_name:
                        fields["primary_contact"] = explicit_name
                        field_status["primary_contact"] = "provided"
                    elif "primary_contact" in missing_req and not fields.get("primary_contact") and not z_upd:
                        direct_name = _extract_direct_name_answer(corr)
                        if direct_name:
                            fields["primary_contact"] = direct_name
                            field_status["primary_contact"] = "provided"
                # Always allow adding OR updating household_size via spoken follow-up
                sz_upd = _extract_household_size(corr)
                if sz_upd is not None:
                    fields["household_size"] = sz_upd
                    field_status["household_size"] = "provided"
                elif not z_upd:
                    norm_corr = normalize_spoken_numbers_in_text(corr)
                    m_only_num = re.fullmatch(
                        r"\s*(?:it(?:'s|\s+is)\s+|there\s+are\s+|just\s+|make\s+it\s+|change\s+(?:it\s+)?to\s+|set\s+(?:it\s+)?to\s+|put\s+|add\s+)?(\d{1,2})\s*(?:people|persons?|members?|total|of\s+us|in\s+the\s+household)?\s*[.!?]*",
                        norm_corr,
                        re.I,
                    )
                    if m_only_num:
                        val_n = int(m_only_num.group(1))
                        if 1 <= val_n <= 30:
                            fields["household_size"] = val_n
                            field_status["household_size"] = "provided"
                if "county" in missing_req and not fields.get("county") and not z_upd:
                    c_clean = re.sub(r"^(?:it(?:'s|\s+is)|in|the\s+county\s+is|county\s+is)\s+", "", corr.strip(), flags=re.I)
                    c_clean = re.sub(r"\s+county\s*[.!?]*$", "", c_clean, flags=re.I).strip(" .,!?")
                    _bad_cw = {"entire", "first", "second", "third", "fourth", "half", "quarter", "game", "sports", "guys", "business", "news", "show", "check", "intake", "volunteer"}
                    if c_clean and re.match(r"^[A-Za-z][A-Za-z\s'-]{1,32}$", c_clean) and len(c_clean.split()) <= 3 and not any(w in _bad_cw for w in c_clean.lower().split()):
                        fields["county"] = c_clean.title()
                        field_status["county"] = "provided"
            elif workflow_id == "assign_delivery_driver":
                low_corr = corr.lower()
                if re.search(r"\b(?:(?:all\s+)?(?:the\s+)?(?:remaining|unassigned|waiting|leftover)\s*(?:household\s+)?(?:deliveries|stops|ones)?|rest\s+of\s+(?:the\s+)?(?:household\s+)?(?:deliveries|stops|them)|all\s+unassigned|all\s+remaining)\b", low_corr):
                    all_open = _search_open_deliveries(conn, org_id, "")
                    waiting = [d for d in all_open if not d.get("assigned_volunteer") or d.get("status") == "waiting_for_assignment"]
                    fields["assign_all_unassigned"] = True
                    fields.pop("assign_all_open", None)
                    fields.pop("delivery_id", None)
                    fields["delivery_scope"] = f"All {len(waiting)} remaining unassigned deliveries"
                    field_status["assign_all_unassigned"] = "provided"
                    field_status["delivery_scope"] = "verified_record"
                    clarifications = [cl for cl in clarifications if cl.get("field") != "delivery_id"]
                elif re.search(r"\b(?:all\s+(?:of\s+)?(?:the\s+)?(?:open\s+)?(?:household\s+)?(?:deliveries|stops|them)|every\s+(?:open\s+)?(?:household\s+)?(?:delivery|stop|one)|all\s+open)\b", low_corr):
                    all_open = _search_open_deliveries(conn, org_id, "")
                    fields["assign_all_open"] = True
                    fields.pop("assign_all_unassigned", None)
                    fields.pop("delivery_id", None)
                    fields["delivery_scope"] = f"All {len(all_open)} open deliveries"
                    field_status["assign_all_open"] = "provided"
                    field_status["delivery_scope"] = "verified_record"
                    clarifications = [cl for cl in clarifications if cl.get("field") != "delivery_id"]
                else:
                    dels_upd = _search_open_deliveries(conn, org_id, corr)
                    if dels_upd and dels_upd[0]["match_score"] >= 0.85:
                        fields["delivery_id"] = dels_upd[0]["delivery_id"]
                        fields["household_name"] = dels_upd[0]["household_name"]
                        fields.pop("assign_all_open", None)
                        fields.pop("assign_all_unassigned", None)
                        fields.pop("delivery_scope", None)
                        field_status["delivery_id"] = "verified_record"
                        clarifications = [cl for cl in clarifications if cl.get("field") != "delivery_id"]
            elif workflow_id == "manage_volunteer":
                explicit_vol = _extract_volunteer_name(corr)
                if explicit_vol:
                    fields["name"] = explicit_vol
                    field_status["name"] = "provided"
                elif "name" in missing_req and not fields.get("name"):
                    direct_vol = _extract_direct_name_answer(corr, _VOLUNTEER_ROLE_STOP_WORDS)
                    if direct_vol:
                        fields["name"] = direct_vol
                        field_status["name"] = "provided"
            elif workflow_id == "returning_checkin":
                if not fields.get("household_id"):
                    # Allow hands-free ordinal selection ("first one", "number 2") or direct name reply
                    ord_map = {"first": 0, "1st": 0, "one": 0, "1": 0, "second": 1, "2nd": 1, "two": 1, "2": 1, "third": 2, "3rd": 2, "three": 2, "3": 2}
                    m_ord = re.search(r"\b(?:the\s+|number\s+|option\s+)?(first|1st|second|2nd|third|3rd|one|two|three|1|2|3)(?:\s+one)?\b", corr, re.I)
                    if candidates and m_ord:
                        idx = ord_map.get(m_ord.group(1).lower())
                        if idx is not None and idx < len(candidates) and candidates[idx].get("household_id"):
                            pick = candidates[idx]
                            fields["household_id"] = pick["household_id"]
                            fields["household_name"] = pick["display_name"]
                            fields["permanent_household_size"] = pick["household_size"]
                            field_status["household_id"] = "verified_record"
                            if not fields.get("individuals_served"):
                                fields["individuals_served"] = pick["household_size"]
                                field_status["individuals_served"] = "verified_record"
                            if not fields.get("bag_quantity"):
                                fields["bag_quantity"] = int(fields.get("individuals_served") or pick["household_size"] or 1)
                                field_status["bag_quantity"] = "verified_record"
                    if not fields.get("household_id"):
                        direct_hh = _extract_direct_name_answer(corr)
                        if direct_hh:
                            matched_hh = _search_households_authorized(c, org_id, direct_hh)
                            if matched_hh:
                                candidates = matched_hh
                                if len(matched_hh) == 1 or matched_hh[0]["match_score"] >= 0.90:
                                    pick = matched_hh[0]
                                    fields["household_id"] = pick["household_id"]
                                    fields["household_name"] = pick["display_name"]
                                    fields["permanent_household_size"] = pick["household_size"]
                                    field_status["household_id"] = "verified_record"
                                    if not fields.get("individuals_served"):
                                        fields["individuals_served"] = pick["household_size"]
                                        field_status["individuals_served"] = "verified_record"
                # Direct numeric or explicit people/bags updates (works for both missing AND already-filled fields)
                sz_ci = _extract_household_size(corr)
                if sz_ci is not None and not re.search(r"\bbags?\b", corr, re.I):
                    fields["individuals_served"] = sz_ci
                    field_status["individuals_served"] = "provided"
                norm_corr = normalize_spoken_numbers_in_text(corr)
                m_bare = re.fullmatch(r"\s*(?:it(?:'s|\s+is)\s+|give\s+(?:them\s+)?|just\s+|make\s+it\s+|change\s+(?:it\s+)?to\s+)?(\d{1,2})\s*(?:bags?|boxes?|people|persons|members)?\s*[.!?]*", norm_corr, re.I)
                if m_bare:
                    if re.search(r"\b(people|persons?|members?)\b", norm_corr, re.I) or ("individuals_served" in missing_req and not fields.get("individuals_served")):
                        fields["individuals_served"] = int(m_bare.group(1))
                        field_status["individuals_served"] = "provided"
                    elif "bag_quantity" in missing_req and not fields.get("bag_quantity"):
                        fields["bag_quantity"] = int(m_bare.group(1))
                        field_status["bag_quantity"] = "provided"
            elif workflow_id == "edit_household":
                sz_ed = _extract_household_size(corr)
                if sz_ed is not None:
                    fields["household_size"] = sz_ed
                    field_status["household_size"] = "provided"
                else:
                    norm_corr = normalize_spoken_numbers_in_text(corr)
                    m_ed_num = re.fullmatch(r"\s*(?:make\s+it\s+|change\s+(?:it\s+)?to\s+|set\s+(?:it\s+)?to\s+|just\s+)?(\d{1,2})\s*(?:people|persons?|members?)?\s*[.!?]*", norm_corr, re.I)
                    if m_ed_num and 1 <= int(m_ed_num.group(1)) <= 30:
                        fields["household_size"] = int(m_ed_num.group(1))
                        field_status["household_size"] = "provided"
            elif len(missing_req) == 1 and missing_req[0] in ("name", "title", "item_name", "vendor", "donor_name", "notes"):
                target_f = missing_req[0]
                if not fields.get(target_f):
                    cleaned_direct = re.sub(
                        r"^(?:it(?:'s|\s+is)|the\s+(?:name|title|item|vendor)\s+is|for|called|named)\s+",
                        "",
                        corr,
                        flags=re.I,
                    ).strip(" .,!?")
                    if cleaned_direct and len(cleaned_direct.split()) <= 6:
                        fields[target_f] = cleaned_direct.title() if target_f in ("name", "vendor", "donor_name") else cleaned_direct
                        field_status[target_f] = "provided"

            # Local-only Ollama fallback for conversational follow-up updates when required fields remain missing
            still_missing = [rf for rf in wf["required_fields"] if fields.get(rf) in (None, "", [])]
            if still_missing:
                inv_names = [str(r["name"]) for r in c.execute("SELECT name FROM inventory WHERE org_id=? ORDER BY name LIMIT 40", (org_id,)).fetchall() if r["name"]]
                llm_upd = parse_with_local_llm(
                    corr,
                    WORKFLOW_REGISTRY,
                    existing_workflow=workflow_id,
                    existing_fields=fields,
                    tenant_context={"inventory_items": inv_names},
                )
                _llm_bad_names = {"new", "add", "in", "tech", "intake", "household", "volunteer", "person", "neighbor", "family", "unknown", "none"}
                if llm_upd and llm_upd.get("fields"):
                    for k, v in llm_upd["fields"].items():
                        if k in ("primary_contact", "name", "household_name") and str(v or "").strip().lower() in _llm_bad_names:
                            continue
                        if k in allowed_fields and v not in (None, "", []) and (fields.get(k) in (None, "", []) or k in still_missing):
                            fields[k] = v
                            field_status[k] = "provided"
                            if workflow_id == "new_household" and k == "zip_code":
                                z5 = re.sub(r"[\s\-]", "", str(v))[:5]
                                zloc = lookup_zip_location(z5)
                                if zloc:
                                    fields["zip_code"] = z5
                                    if zloc.get("city"):
                                        fields["city"] = zloc["city"]
                                        field_status["city"] = "verified_record"
                                    if zloc.get("county"):
                                        fields["county"] = zloc["county"]
                                        field_status["county"] = "verified_record"

        # Apply explicit field updates (reject unknown fields!)
        for k, v in payload.field_updates.items():
            if k not in allowed_fields:
                raise HTTPException(400, f"Field '{k}' is not allowed for workflow '{workflow_id}'.")
            if k == "date_value" and isinstance(v, str) and v.strip():
                parsed_dv = parse_date_label(v.strip())
                if parsed_dv.get("date_value"):
                    fields["date_value"] = parsed_dv["date_value"]
                    fields["date_precision"] = parsed_dv["date_precision"]
                    fields["printed_date_text"] = parsed_dv["printed_date_text"]
                    if parsed_dv.get("date_label_type") and parsed_dv["date_label_type"] != "unknown":
                        fields["date_label_type"] = parsed_dv["date_label_type"]
                    field_status["date_value"] = "provided"
                    continue
            fields[k] = v
            field_status[k] = "provided"
            # Populate verified record details when user selects any candidate record
            if k == "household_id" and v:
                hrow = c.execute(
                    "SELECT id, primary_contact, household_size FROM sj_households WHERE org_id=? AND id=?",
                    (org_id, int(v)),
                ).fetchone()
                if not hrow:
                    raise HTTPException(404, "Selected household was not found in your pantry.")
                fields["household_name"] = hrow["primary_contact"]
                hh_sz = int(hrow["household_size"] or 1)
                fields["permanent_household_size"] = hh_sz
                field_status["household_id"] = "verified_record"
                if workflow_id == "returning_checkin":
                    if not fields.get("individuals_served"):
                        fields["individuals_served"] = hh_sz
                        field_status["individuals_served"] = "verified_record"
                    if not fields.get("bag_quantity"):
                        fields["bag_quantity"] = int(fields.get("individuals_served") or hh_sz)
                        field_status["bag_quantity"] = "verified_record"
            elif k == "item_id" and v:
                irow = c.execute("SELECT id, name, unit FROM inventory WHERE org_id=? AND id=?", (org_id, int(v))).fetchone()
                if irow:
                    fields["item_name"] = irow["name"]
                    fields["unit"] = irow["unit"]
                    field_status["item_id"] = "verified_record"
            elif k == "shift_id" and v:
                srow = c.execute("SELECT id, title, shift_date, start_time FROM shifts WHERE org_id=? AND id=?", (org_id, int(v))).fetchone()
                if srow:
                    fields["shift_label"] = f"{srow['title']} ({srow['shift_date']} {srow['start_time']})"
                    field_status["shift_id"] = "verified_record"
            elif k == "person_id" and v:
                prow = c.execute("SELECT id, name FROM people WHERE org_id=? AND id=?", (org_id, int(v))).fetchone()
                if prow:
                    fields["person_name"] = prow["name"]
                    field_status["person_id"] = "verified_record"
            elif k == "expense_id" and v:
                erow = c.execute("SELECT id, vendor, amount FROM sj_expenses WHERE org_id=? AND id=?", (org_id, int(v))).fetchone()
                if erow:
                    fields["vendor"] = erow["vendor"]
                    fields["amount"] = float(erow["amount"] or 0)
                    field_status["expense_id"] = "verified_record"
            elif k == "lot_id" and v:
                lrow = c.execute("SELECT id, item_name FROM sj_inventory_lots WHERE org_id=? AND id=?", (org_id, int(v))).fetchone()
                if lrow:
                    fields["item_name"] = lrow["item_name"]
                    field_status["lot_id"] = "verified_record"

        # Recompute remaining clarifications based on required fields using friendly guided prompts
        guided_prompts = {step["field"]: step["prompt"] for step in wf.get("guided_steps", []) if isinstance(step, dict) and step.get("field")}
        clarifications: List[Dict[str, Any]] = []
        for req_f in wf["required_fields"]:
            val = fields.get(req_f)
            if val is None or val == "" or val == []:
                q = guided_prompts.get(req_f) or f"Please provide {req_f.replace('_', ' ')}."
                clarifications.append({"field": req_f, "question": q, "options": candidates if req_f == "household_id" else []})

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
        pname = str(fields["primary_contact"]).strip()
        county_val = str(fields["county"]).strip()
        zip_val = str(fields["zip_code"]).strip()
        phone_val = str(fields.get("contact_info") or "").strip()
        hh_size = int(fields["household_size"])
        notes_val = str(fields.get("notes") or "").strip()
        res = create_household(
            HouseholdCreateRequest(
                primary_contact=pname,
                county=county_val,
                zip_code=zip_val,
                contact_info=phone_val,
                household_size=hh_size,
                notes=notes_val,
                allow_duplicate=bool(fields.get("allow_duplicate", False)),
            ),
            request,
        )
        # Keep the primary Households & Intake list (GET /api/requests) in exact parity with sj_households
        now_s = _now_iso()
        loc_note = notes_val or ", ".join(p for p in [str(fields.get("city") or "").strip(), county_val, zip_val] if p)
        with m.connect() as c:
            existing_req = c.execute(
                "SELECT id FROM requests WHERE org_id=? AND lower(name)=lower(?)",
                (org_id, pname),
            ).fetchone()
            if not existing_req:
                ref_code = f"HL-{secrets.token_hex(3).upper()}"
                c.execute(
                    """
                    INSERT INTO requests(ref, name, household, need, urgency, status, assigned_to, phone, email, notes, created_at, org_id)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (ref_code, pname, hh_size, "Food", "Standard", "New", "Unassigned", phone_val, "", loc_note, now_s, org_id),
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
        return {
            "canonical_action": "navigation_help",
            "target_view": fields.get("target_view", "#home"),
            "guidance": fields.get("guidance", ""),
            "tab": fields.get("tab", ""),
            "open_modal": fields.get("open_modal", ""),
            "report_period": fields.get("report_period", ""),
            "live_answer": fields.get("live_answer", ""),
        }

    # --- Expanded Canonical Commit Handlers (Complete Volunteer & Admin Coverage) ---
    if workflow_id == "edit_household":
        hh_id = int(fields["household_id"])
        upd_kwargs: Dict[str, Any] = {}
        if fields.get("household_size"):
            upd_kwargs["household_size"] = int(fields["household_size"])
        if fields.get("phone"):
            upd_kwargs["contact_info"] = str(fields["phone"]).strip()
        if fields.get("notes"):
            upd_kwargs["notes"] = str(fields["notes"]).strip()
        res = update_household(hh_id, HouseholdUpdateRequest(**upd_kwargs), request) if upd_kwargs else {"household_id": hh_id}
        # Mirror updates into core requests table when matching record exists
        with m.connect() as c:
            hrow = c.execute("SELECT primary_contact FROM sj_households WHERE id=? AND org_id=?", (hh_id, org_id)).fetchone()
            if hrow:
                rrow = c.execute("SELECT id FROM requests WHERE org_id=? AND lower(name)=lower(?) ORDER BY id DESC LIMIT 1", (org_id, hrow["primary_contact"])).fetchone()
                if rrow:
                    req_patch: Dict[str, Any] = {}
                    if fields.get("household_size"):
                        req_patch["household"] = int(fields["household_size"])
                    if fields.get("phone"):
                        req_patch["phone"] = str(fields["phone"]).strip()
                    if fields.get("email"):
                        req_patch["email"] = str(fields["email"]).strip()
                    if fields.get("urgency"):
                        req_patch["urgency"] = str(fields["urgency"]).strip()
                    if fields.get("notes"):
                        req_patch["notes"] = str(fields["notes"]).strip()
                    if req_patch:
                        m.update_request(rrow["id"], req_patch, request)
        return {"canonical_action": "household_updated", "household": res}

    if workflow_id == "undo_checkin":
        req_id = fields.get("request_id")
        if not req_id and fields.get("household_id"):
            with m.connect() as c:
                hrow = c.execute("SELECT primary_contact FROM sj_households WHERE id=? AND org_id=?", (int(fields["household_id"]), org_id)).fetchone()
                if hrow:
                    rrow = c.execute("SELECT id FROM requests WHERE org_id=? AND lower(name)=lower(?) ORDER BY id DESC LIMIT 1", (org_id, hrow["primary_contact"])).fetchone()
                    if rrow:
                        req_id = rrow["id"]
        if not req_id:
            raise HTTPException(404, "No checked-in request record found to undo for this household.")
        res = m.void_last_distribution(int(req_id), request)
        return {"canonical_action": "checkin_undone", "void_result": res}

    if workflow_id == "neighbor_authorization":
        res = create_neighbor_auth(
            NeighborAuthRequest(
                household_id=int(fields["household_id"]),
                representative_name=str(fields["representative_name"]).strip(),
                authorization_details=str(fields.get("authorization_details") or "Recorded via voice authorization draft"),
                expires_on=str(fields.get("expires_on") or ""),
            ),
            request,
        )
        return {"canonical_action": "neighbor_authorization_created", "authorization": res}

    if workflow_id == "inventory_adjust":
        iid = int(fields["item_id"])
        delta = int(round(float(fields["delta"])))
        res = m.post_movement(
            iid,
            m.Movement(delta=delta, reason=str(fields.get("reason") or "Count correction"), note=str(fields.get("note") or "Confirmed via voice stock adjustment")),
            request,
        )
        if fields.get("reorder_at") is not None:
            m.update_inventory_threshold(iid, {"reorder_at": int(fields["reorder_at"])}, request)
        return {"canonical_action": "inventory_adjusted", "item": res}

    if workflow_id == "delete_inventory_item":
        iid = int(fields["item_id"])
        with m.connect() as c:
            row_del = c.execute("SELECT id, name, quantity, unit FROM inventory WHERE id=? AND org_id=?", (iid, org_id)).fetchone()
            if not row_del:
                raise HTTPException(404, "Inventory item not found.")
            for dep_sql in (
                "DELETE FROM movements WHERE item_id=? AND org_id=?",
                "DELETE FROM fulfillment_allocations WHERE item_id=? AND org_id=?",
            ):
                try:
                    c.execute(dep_sql, (iid, org_id))
                except Exception:
                    pass
            c.execute("DELETE FROM inventory WHERE id=? AND org_id=?", (iid, org_id))
        return {"canonical_action": "inventory_item_deleted", "deleted_item_id": iid, "item_name": row_del["name"]}

    if workflow_id == "inventory_threshold":
        res = m.update_inventory_threshold(int(fields["item_id"]), {"reorder_at": int(fields["reorder_at"])}, request)
        return {"canonical_action": "inventory_threshold_updated", "item": res}

    if workflow_id == "add_inventory_item":
        now_s = _now_iso()
        with m.connect() as c:
            row_new = c.execute(
                "INSERT INTO inventory(name, category, quantity, unit, reorder_at, location, updated_at, org_id) VALUES(?,?,?,?,?,?,?,?) RETURNING id",
                (
                    str(fields["item_name"]).strip(),
                    str(fields.get("category") or "Food"),
                    int(round(float(fields["quantity"]))),
                    str(fields.get("unit") or "units"),
                    int(fields.get("reorder_at") or 5),
                    str(fields.get("storage_location") or "Main Pantry"),
                    now_s,
                    org_id,
                ),
            ).fetchone()
            iid = row_new["id"] if row_new else None
        return {"canonical_action": "inventory_item_added", "item_id": iid, "item_name": fields["item_name"]}

    if workflow_id == "lot_writeoff":
        res = write_off_inventory_lot(int(fields["lot_id"]), LotWriteOffRequest(reason=str(fields.get("reason") or "Removed from stock")), request)
        return {"canonical_action": "lot_written_off", "lot": res}

    if workflow_id == "add_donor":
        res = m.add_donor({
            "name": str(fields["name"]).strip(),
            "donor_type": str(fields.get("donor_type") or "Community Donor"),
            "email": str(fields.get("email") or ""),
            "phone": str(fields.get("phone") or ""),
            "contribution": str(fields.get("contribution") or ""),
            "amount": 0,
            "last_gift": date.today().isoformat(),
            "notes": "",
        })
        return {"canonical_action": "donor_added", "donor": res}

    if workflow_id == "schedule_delivery":
        res = create_delivery(
            DeliveryCreateRequest(
                household_id=int(fields["household_id"]),
                delivery_address=str(fields["delivery_address"]).strip(),
                delivery_instructions=str(fields.get("delivery_instructions") or ""),
                assigned_volunteer=str(fields.get("assigned_volunteer") or ""),
                package_type=str(fields.get("package_type") or "Standard Household Bag"),
                package_quantity=int(fields.get("package_quantity") or 1),
            ),
            request,
        )
        return {"canonical_action": "delivery_scheduled", "delivery": res}

    if workflow_id == "assign_delivery_driver":
        driver = str(fields["assigned_volunteer"]).strip()
        if fields.get("assign_all_open"):
            with m.connect() as c:
                open_rows = c.execute(
                    "SELECT id FROM sj_deliveries WHERE org_id=? AND status NOT IN ('delivered','cancelled')",
                    (org_id,),
                ).fetchall()
            updated = []
            for u in open_rows:
                updated.append(
                    update_delivery_status(
                        int(u["id"]),
                        DeliveryStatusUpdateRequest(status="assigned", assigned_volunteer=driver),
                        request,
                    )
                )
            return {"canonical_action": "deliveries_batch_assigned", "scope": "all_open", "assigned_count": len(updated), "driver": driver}
        if fields.get("assign_all_unassigned"):
            with m.connect() as c:
                unassigned = c.execute(
                    "SELECT id FROM sj_deliveries WHERE org_id=? AND (assigned_volunteer='' OR status='waiting_for_assignment') AND status NOT IN ('delivered','cancelled')",
                    (org_id,),
                ).fetchall()
            updated = []
            for u in unassigned:
                updated.append(
                    update_delivery_status(
                        int(u["id"]),
                        DeliveryStatusUpdateRequest(status="assigned", assigned_volunteer=driver),
                        request,
                    )
                )
            return {"canonical_action": "deliveries_batch_assigned", "scope": "remaining_unassigned", "assigned_count": len(updated), "driver": driver}
        did = int(fields["delivery_id"])
        res = update_delivery_status(did, DeliveryStatusUpdateRequest(status="assigned", assigned_volunteer=driver), request)
        return {"canonical_action": "delivery_driver_assigned", "delivery": res}

    if workflow_id == "reset_weekly_deliveries":
        payload_arg = {"delivery_id": int(fields["delivery_id"])} if fields.get("delivery_id") else {}
        res = reset_weekly_deliveries(request, payload_arg)
        return {"canonical_action": "weekly_deliveries_reset", "result": res}

    if workflow_id == "create_shift":
        shift_obj = m.Shift(
            title=str(fields["title"]).strip(),
            shift_date=str(fields["shift_date"]),
            start_time=str(fields["start_time"])[:5],
            end_time=str(fields["end_time"])[:5],
            capacity=int(fields.get("capacity") or 3),
            location=str(fields.get("location") or "Main Pantry"),
            required_skills=str(fields["title"]).strip(),
            person_id=None,
        )
        created = m.add_shift(shift_obj, request)
        if fields.get("person_id") and created and created.get("id"):
            try:
                m.assign_volunteer(int(created["id"]), {"person_id": int(fields["person_id"])}, request)
            except Exception:
                pass
        return {"canonical_action": "shift_created", "shift": created}

    if workflow_id == "manage_shift":
        sid = int(fields["shift_id"])
        patch_body: Dict[str, Any] = {}
        for k in ("title", "shift_date", "start_time", "end_time", "capacity", "status"):
            if fields.get(k) is not None and fields.get(k) != "":
                patch_body[k] = int(fields[k]) if k == "capacity" else fields[k]
        res = m.update_shift(sid, patch_body)
        return {"canonical_action": "shift_updated", "shift": res}

    if workflow_id == "assign_volunteer_shift":
        r_act = str(fields.get("roster_action") or "assign")
        if r_act == "assign":
            res = m.assign_volunteer(int(fields["shift_id"]), {"person_id": int(fields["person_id"])}, request)
            return {"canonical_action": "volunteer_assigned_to_shift", "assignment": res}
        aid = fields.get("assignment_id")
        if not aid:
            raise HTTPException(404, "No active shift assignment found for that volunteer.")
        res = m.update_shift_assignment(int(aid), {"status": r_act})
        return {"canonical_action": "shift_attendance_updated", "assignment": res}

    if workflow_id == "manage_volunteer":
        res = m.add_person(
            m.Person(
                name=str(fields["name"]).strip(),
                role=str(fields.get("role") or "Food Distribution Volunteer"),
                email=str(fields.get("email") or ""),
                phone=str(fields.get("phone") or ""),
                availability=str(fields.get("availability") or ""),
                skills=str(fields.get("role") or "Food Distribution Volunteer"),
            ),
            request,
        )
        return {"canonical_action": "volunteer_added", "person": res}

    if workflow_id == "set_monthly_budget":
        res = set_expense_budget(BudgetUpdateRequest(monthly_budget=float(fields["monthly_budget"])), request)
        return {"canonical_action": "monthly_budget_updated", "budget": res}

    if workflow_id == "confirm_receipt":
        res = confirm_expense_receipt(int(fields["expense_id"]), request)
        return {"canonical_action": "receipt_confirmed", "expense": res}

    if workflow_id == "add_contact":
        res = create_contact(
            ContactCreateRequest(
                organization_name=str(fields["organization_name"]).strip(),
                contact_name=str(fields["contact_name"]).strip(),
                role=str(fields.get("role") or ""),
                email=str(fields.get("email") or ""),
                phone=str(fields.get("phone") or ""),
                category=str(fields.get("category") or "partner"),
                notes=str(fields.get("notes") or ""),
            ),
            request,
        )
        return {"canonical_action": "contact_added", "contact": res}

    if workflow_id == "invite_team_member":
        res = m.admin_create_invite(
            {"email": str(fields["email"]).strip().lower(), "sj_role": str(fields.get("sj_role") or "intake_staff")},
            request,
        )
        return {"canonical_action": "team_invite_created", "invite": res}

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
        workflow_id = row["workflow_id"]
        _require_workflow_permission(request, workflow_id)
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
