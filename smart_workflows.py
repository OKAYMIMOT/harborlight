"""Harborlight Smart Workflows: Assist Engine & Guided Task APIs (SM-00 through SM-14).

Implements explainable, offline-capable, role-checked suggestions and flow telemetry
on top of Harborlight's canonical database (SQLite + PostgreSQL compatible).

Guardrails enforced in code:
- Suggest, never decide: never decides eligibility, never merges households, never sends messages.
- Always explain: every suggestion includes a one-line plain-English reason.
- No scoring of neighbors: patterns are purely operational (usual size, weekday, helper).
- Privacy first: role-checked against St. Joseph's RBAC; event logs never store PII.
- Shadow mode & per-rule kill switches: every rule can be run in shadow or turned off live.
"""
from __future__ import annotations

import difflib
import json
import math
import re
import secrets
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from st_josephs_ops import (
    ROLE_PERMISSIONS,
    _actor,
    _audit,
    _m,
    _now_iso,
    _org_id,
    _resolve_role,
    ensure_st_josephs_tables,
)

router = APIRouter(tags=["smart-workflows"])

# ---------------------------------------------------------------------------
# Tap Budgets (Section 4) & California ZIP Lookup (Tier 1 Rule)
# ---------------------------------------------------------------------------

TAP_BUDGETS: Dict[str, Dict[str, Any]] = {
    "returning_checkin": {"label": "Check in a returning neighbor", "baseline_taps": 5, "target_taps": 3, "target_seconds": 45},
    "new_neighbor": {"label": "Add a new neighbor", "baseline_taps": 8, "target_taps": 4, "target_seconds": 90},
    "receive_donation": {"label": "Receive a donation", "baseline_taps": 7, "target_taps": 4, "target_seconds": 90},
    "record_receipt": {"label": "Record a receipt", "baseline_taps": 5, "target_taps": 3, "target_seconds": 60},
    "monthly_report": {"label": "Make the monthly partner report", "baseline_taps": 6, "target_taps": 3, "target_seconds": 60},
    "use_first_list": {"label": "See what to put out first", "baseline_taps": 3, "target_taps": 2, "target_seconds": 30},
    "build_bags": {"label": "Build bags at the bag station", "baseline_taps": 4, "target_taps": 3, "target_seconds": 45},
    "contact_outreach": {"label": "Find a contact and call or message", "baseline_taps": 4, "target_taps": 3, "target_seconds": 45},
}

CA_ZIP_LOOKUP: Dict[str, Dict[str, str]] = {
    "92314": {"city": "Big Bear City", "county": "San Bernardino"},
    "92315": {"city": "Big Bear Lake", "county": "San Bernardino"},
    "92333": {"city": "Fawnskin", "county": "San Bernardino"},
    "92386": {"city": "Sugarloaf", "county": "San Bernardino"},
    "92352": {"city": "Lake Arrowhead", "county": "San Bernardino"},
    "92382": {"city": "Running Springs", "county": "San Bernardino"},
    "92325": {"city": "Crestline", "county": "San Bernardino"},
    "92373": {"city": "Redlands", "county": "San Bernardino"},
    "92374": {"city": "Redlands", "county": "San Bernardino"},
    "92399": {"city": "Yucaipa", "county": "San Bernardino"},
    "92346": {"city": "Highland", "county": "San Bernardino"},
    "92401": {"city": "San Bernardino", "county": "San Bernardino"},
    "92404": {"city": "San Bernardino", "county": "San Bernardino"},
    "92407": {"city": "San Bernardino", "county": "San Bernardino"},
    "92284": {"city": "Yucca Valley", "county": "San Bernardino"},
    "92252": {"city": "Joshua Tree", "county": "San Bernardino"},
    "92307": {"city": "Apple Valley", "county": "San Bernardino"},
    "92345": {"city": "Hesperia", "county": "San Bernardino"},
    "92392": {"city": "Victorville", "county": "San Bernardino"},
    "92501": {"city": "Riverside", "county": "Riverside"},
    "92507": {"city": "Riverside", "county": "Riverside"},
    "90001": {"city": "Los Angeles", "county": "Los Angeles"},
    "92801": {"city": "Anaheim", "county": "Orange"},
    "92101": {"city": "San Diego", "county": "San Diego"},
    # Additional California exact ZIPs (Central Valley, Eastern Sierra, SoCal, Bay Area)
    "93215": {"city": "Delano", "county": "Kern"},
    "93216": {"city": "Delano", "county": "Kern"},
    "93203": {"city": "Arvin", "county": "Kern"},
    "93206": {"city": "Buttonwillow", "county": "Kern"},
    "93220": {"city": "Edison", "county": "Kern"},
    "93224": {"city": "Fellows", "county": "Kern"},
    "93225": {"city": "Frazier Park", "county": "Kern"},
    "93238": {"city": "Kernville", "county": "Kern"},
    "93240": {"city": "Lake Isabella", "county": "Kern"},
    "93241": {"city": "Lamont", "county": "Kern"},
    "93249": {"city": "Lost Hills", "county": "Kern"},
    "93250": {"city": "McFarland", "county": "Kern"},
    "93251": {"city": "McKittrick", "county": "Kern"},
    "93252": {"city": "Maricopa", "county": "Kern"},
    "93255": {"city": "Onyx", "county": "Kern"},
    "93263": {"city": "Shafter", "county": "Kern"},
    "93268": {"city": "Taft", "county": "Kern"},
    "93280": {"city": "Wasco", "county": "Kern"},
    "93283": {"city": "Weldon", "county": "Kern"},
    "93285": {"city": "Wofford Heights", "county": "Kern"},
    "93301": {"city": "Bakersfield", "county": "Kern"},
    "93304": {"city": "Bakersfield", "county": "Kern"},
    "93305": {"city": "Bakersfield", "county": "Kern"},
    "93306": {"city": "Bakersfield", "county": "Kern"},
    "93307": {"city": "Bakersfield", "county": "Kern"},
    "93308": {"city": "Bakersfield", "county": "Kern"},
    "93309": {"city": "Bakersfield", "county": "Kern"},
    "93311": {"city": "Bakersfield", "county": "Kern"},
    "93312": {"city": "Bakersfield", "county": "Kern"},
    "93313": {"city": "Bakersfield", "county": "Kern"},
    "93314": {"city": "Bakersfield", "county": "Kern"},
    "93501": {"city": "Mojave", "county": "Kern"},
    "93505": {"city": "California City", "county": "Kern"},
    "93527": {"city": "Inyokern", "county": "Kern"},
    "93555": {"city": "Ridgecrest", "county": "Kern"},
    "93561": {"city": "Tehachapi", "county": "Kern"},
    "93514": {"city": "Bishop", "county": "Inyo"},
    "93513": {"city": "Big Pine", "county": "Inyo"},
    "93526": {"city": "Independence", "county": "Inyo"},
    "93545": {"city": "Lone Pine", "county": "Inyo"},
    "93546": {"city": "Mammoth Lakes", "county": "Mono"},
    "93517": {"city": "Bridgeport", "county": "Mono"},
    "93541": {"city": "Lee Vining", "county": "Mono"},
    "93230": {"city": "Hanford", "county": "Kings"},
    "93245": {"city": "Lemoore", "county": "Kings"},
    "93212": {"city": "Corcoran", "county": "Kings"},
    "93257": {"city": "Porterville", "county": "Tulare"},
    "93274": {"city": "Tulare", "county": "Tulare"},
    "93277": {"city": "Visalia", "county": "Tulare"},
    "93291": {"city": "Visalia", "county": "Tulare"},
    "93292": {"city": "Visalia", "county": "Tulare"},
    "93219": {"city": "Earlimart", "county": "Tulare"},
    "93247": {"city": "Lindsay", "county": "Tulare"},
    "93221": {"city": "Exeter", "county": "Tulare"},
    "93210": {"city": "Coalinga", "county": "Fresno"},
    "93701": {"city": "Fresno", "county": "Fresno"},
    "93720": {"city": "Fresno", "county": "Fresno"},
    "93612": {"city": "Clovis", "county": "Fresno"},
    "93534": {"city": "Lancaster", "county": "Los Angeles"},
    "93550": {"city": "Palmdale", "county": "Los Angeles"},
}

# 3-digit ZIP prefix fallback covering all California regions & major US metros
# so any valid ZIP code automatically resolves its county even outside local service areas.
ZIP3_COUNTY_LOOKUP: Dict[str, str] = {
    **{str(p): "Los Angeles" for p in range(900, 919)},
    "919": "San Diego", "920": "San Diego", "921": "San Diego",
    "922": "Riverside",
    "923": "San Bernardino", "924": "San Bernardino",
    "925": "Riverside",
    "926": "Orange", "927": "Orange", "928": "Orange",
    "930": "Ventura", "931": "Santa Barbara",
    "932": "Tulare", "933": "Kern", "934": "San Luis Obispo",
    "935": "Kern", "936": "Fresno", "937": "Fresno", "938": "Fresno",
    "939": "Monterey", "940": "San Mateo", "941": "San Francisco",
    "942": "Sacramento", "943": "Santa Clara", "944": "San Mateo",
    "945": "Alameda", "946": "Alameda", "947": "Alameda",
    "948": "Contra Costa", "949": "Marin",
    "950": "Santa Clara", "951": "Santa Clara",
    "952": "San Joaquin", "953": "Stanislaus", "954": "Sonoma",
    "955": "Humboldt", "956": "Sacramento", "957": "Sacramento", "958": "Sacramento",
    "959": "Butte", "960": "Shasta", "961": "Placer",
    # Neighboring & major US metros
    "890": "Clark", "891": "Clark", "894": "Washoe", "895": "Washoe",
    "850": "Maricopa", "851": "Pinal", "852": "Maricopa", "853": "Maricopa", "857": "Pima",
    "972": "Multnomah", "981": "King", "841": "Salt Lake", "802": "Denver",
    "770": "Harris", "752": "Dallas", "787": "Travis", "606": "Cook",
    "100": "New York", "101": "New York", "102": "New York", "112": "Kings",
    "331": "Miami-Dade", "303": "Fulton", "021": "Suffolk", "191": "Philadelphia",
}

CA_COUNTIES: Tuple[str, ...] = (
    "Alameda", "Alpine", "Amador", "Butte", "Calaveras", "Colusa", "Contra Costa",
    "Del Norte", "El Dorado", "Fresno", "Glenn", "Humboldt", "Imperial", "Inyo",
    "Kern", "Kings", "Lake", "Lassen", "Los Angeles", "Madera", "Marin", "Mariposa",
    "Mendocino", "Merced", "Modoc", "Mono", "Monterey", "Napa", "Nevada", "Orange",
    "Placer", "Plumas", "Riverside", "Sacramento", "San Benito", "San Bernardino",
    "San Diego", "San Francisco", "San Joaquin", "San Luis Obispo", "San Mateo",
    "Santa Barbara", "Santa Clara", "Santa Cruz", "Shasta", "Sierra", "Siskiyou",
    "Solano", "Sonoma", "Stanislaus", "Sutter", "Tehama", "Trinity", "Tulare",
    "Tuolumne", "Ventura", "Yolo", "Yuba",
)


def lookup_zip_location(zip_code: str) -> Optional[Dict[str, str]]:
    """Resolve city/county for a 5-digit ZIP code, including counties outside local service area."""
    z5 = re.sub(r"[\s\-]", "", str(zip_code or ""))[:5]
    if len(z5) != 5 or not z5.isdigit():
        return None
    if z5 in CA_ZIP_LOOKUP:
        return dict(CA_ZIP_LOOKUP[z5])
    county = ZIP3_COUNTY_LOOKUP.get(z5[:3])
    if county:
        return {"city": "", "county": county}
    return None


def _is_one_digit_subsequence(short4: str, full5: str) -> bool:
    """Return True if full5 can be formed by inserting exactly 1 digit into short4."""
    if len(short4) != 4 or len(full5) != 5:
        return False
    i = 0
    for ch in full5:
        if i < 4 and short4[i] == ch:
            i += 1
    return i == 4


def predict_zip_code(
    raw_digits: str,
    county_hint: str = "",
    city_hint: str = "",
    known_zips: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Predict the closest 5-digit ZIP when ASR drops a single digit (4 digits heard)."""
    digits = re.sub(r"\D", "", str(raw_digits or ""))
    if len(digits) == 5:
        loc = lookup_zip_location(digits) or {"city": "", "county": ""}
        return {"zip_code": digits, "city": loc.get("city", ""), "county": loc.get("county", ""), "predicted": False}
    if len(digits) != 4:
        return None

    freq: Dict[str, int] = {}
    for kz in (known_zips or []):
        k5 = re.sub(r"\D", "", str(kz or ""))[:5]
        if len(k5) == 5:
            freq[k5] = freq.get(k5, 0) + 1

    pool = set(CA_ZIP_LOOKUP.keys()) | set(freq.keys())
    c_hint = (county_hint or "").strip().lower()
    city_h = (city_hint or "").strip().lower()
    best_zip = None
    best_score = -1

    for cand in pool:
        if not _is_one_digit_subsequence(digits, cand):
            continue
        loc = lookup_zip_location(cand) or {"city": "", "county": ""}
        score = 10
        if cand.startswith(digits):
            score += 6
        elif cand.endswith(digits):
            score += 4
        if cand in freq:
            score += 14 + min(10, freq[cand])
        if c_hint and loc.get("county", "").lower() == c_hint:
            score += 50
        if city_h and loc.get("city", "").lower() == city_h:
            score += 50
        if score > best_score:
            best_score = score
            best_zip = (cand, loc)

    if best_zip:
        cand, loc = best_zip
        return {"zip_code": cand, "city": loc.get("city", ""), "county": loc.get("county", ""), "predicted": True}
    return None

CATEGORY_SHELF_LIFE_DAYS: Dict[str, Optional[int]] = {
    "canned": 365,
    "canned goods": 365,
    "pantry": 180,
    "dry goods": 180,
    "pasta": 365,
    "grains": 180,
    "protein": 365,
    "peanut butter": 270,
    "produce": None,      # Perishables always ask
    "dairy": None,        # Perishables always ask
    "meat": None,         # Perishables always ask
    "bakery": None,       # Perishables always ask
    "frozen": 180,
    "general": 180,
}

DEFAULT_STORAGE_BY_CATEGORY: Dict[str, str] = {
    "canned": "Shelf A1 (Canned Goods)",
    "canned goods": "Shelf A1 (Canned Goods)",
    "pantry": "Shelf B2 (Dry Pantry)",
    "dry goods": "Shelf B2 (Dry Pantry)",
    "pasta": "Shelf B1 (Pasta & Grains)",
    "grains": "Shelf B1 (Pasta & Grains)",
    "protein": "Shelf A2 (Proteins)",
    "produce": "Walk-In Fridge",
    "dairy": "Walk-In Fridge",
    "meat": "Freezer 1",
    "frozen": "Freezer 1",
    "bakery": "Front Bread Rack",
    "general": "Main Pantry Shelf B2",
}

WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# Canonical Named Rules Registry (SM-02)
DEFAULT_RULES: List[Dict[str, Any]] = [
    {
        "rule_id": "intake_expected_today",
        "task": "intake",
        "title": "Expected Today Neighbors",
        "description": "Lists households that usually visit on this weekday above recent visitors.",
        "tier": 0,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "households:read",
    },
    {
        "rule_id": "intake_prefill_household",
        "task": "intake",
        "title": "Usual Size, Bag & Helper Prefill",
        "description": "Pre-fills usual household size, bag size from bag rules, and usual helper.",
        "tier": 0,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "households:read",
    },
    {
        "rule_id": "intake_duplicate_guard",
        "task": "intake",
        "title": "Duplicate Neighbor Check",
        "description": "Flags similar names or phone numbers with 'Same person?' without ever merging.",
        "tier": 3,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "households:read",
    },
    {
        "rule_id": "donation_donor_pattern",
        "task": "donation",
        "title": "Expected Donors & Usually Brings",
        "description": "Suggests donors by weekday pattern and their typical items as one-tap buttons.",
        "tier": 0,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "inventory:write",
    },
    {
        "rule_id": "donation_storage_and_safety",
        "task": "donation",
        "title": "Storage Location, Shelf Life & Recall Check",
        "description": "Suggests where to put items, category shelf life, and stops on recalls.",
        "tier": 1,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "inventory:write",
    },
    {
        "rule_id": "inventory_use_first",
        "task": "inventory",
        "title": "Today's Pull List & Rotating Count",
        "description": "Puts soonest-expiring lots first, flags expired write-offs, and suggests one shelf to count.",
        "tier": 1,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "inventory:read",
    },
    {
        "rule_id": "needs_auto_forecast",
        "task": "needs",
        "title": "Self-Adjusting Targets & Shopping List",
        "description": "Computes target stock from weekly use, ranks shortages, and suggests donors.",
        "tier": 2,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "inventory:read",
    },
    {
        "rule_id": "receipt_vendor_memory",
        "task": "receipt",
        "title": "Vendor Memory & Spend Checks",
        "description": "Remembers vendor categories/funding sources and flags duplicate or unusual spend.",
        "tier": 1,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "expenses:read",
    },
    {
        "rule_id": "report_monthly_guide",
        "task": "report",
        "title": "Monthly Partner Report Guide",
        "description": "Prefills period and partner, checks missing ZIPs, and explains month-over-month change.",
        "tier": 2,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "reports:read",
    },
    {
        "rule_id": "contacts_context_suggest",
        "task": "contacts",
        "title": "Context-Aware Contact Suggestions",
        "description": "Shows donors who gave a needed item and flags duplicate or stale contacts.",
        "tier": 1,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "contacts:read",
    },
    {
        "rule_id": "bags_weekday_forecast",
        "task": "bags",
        "title": "Weekday Bag & Holiday Forecast",
        "description": "Estimates expected households with a range and suggests bag mix.",
        "tier": 2,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "inventory:read",
    },
    {
        "rule_id": "delivery_driver_match",
        "task": "delivery",
        "title": "Delivery Candidate & Driver Matching",
        "description": "Suggests consented delivery households, ranks drivers fairly, and groups routes by ZIP.",
        "tier": 2,
        "enabled": 1,
        "shadow_mode": 0,
        "min_role_permission": "deliveries:assign",
    },
    {
        "rule_id": "generated_drafts_optional",
        "task": "drafts",
        "title": "Optional Generated Drafts (SM-14)",
        "description": "Disabled until vendor approval & privacy review. Local templates only.",
        "tier": 4,
        "enabled": 0,
        "shadow_mode": 1,
        "min_role_permission": "reports:read",
    },
]


# ---------------------------------------------------------------------------
# Database Setup (SQLite + PostgreSQL idempotent)
# ---------------------------------------------------------------------------

SMART_TENANT_TABLES = (
    "assist_rule_config",
    "assist_suggestion",
    "assist_event",
    "household_pattern",
    "donor_pattern",
    "item_usage_rate",
    "item_alias",
    "storage_location",
    "vendor_category_map",
    "flow_telemetry",
    "smart_undo_log",
)

def ensure_smart_workflow_tables() -> None:
    """Create Smart Workflows tables safely on SQLite or PostgreSQL."""
    ensure_st_josephs_tables()
    m = _m()
    if m.APP_ENV == "production":
        return
    ddl = """
    CREATE TABLE IF NOT EXISTS assist_rule_config (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        rule_id TEXT NOT NULL,
        task TEXT NOT NULL,
        title TEXT NOT NULL,
        description TEXT DEFAULT '',
        tier INTEGER NOT NULL DEFAULT 1,
        enabled INTEGER NOT NULL DEFAULT 1,
        shadow_mode INTEGER NOT NULL DEFAULT 0,
        min_role_permission TEXT NOT NULL DEFAULT 'home:read',
        updated_by TEXT DEFAULT 'system',
        updated_at TEXT NOT NULL,
        UNIQUE(org_id, rule_id)
    );

    CREATE TABLE IF NOT EXISTS assist_suggestion (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        suggestion_key TEXT NOT NULL,
        rule_id TEXT NOT NULL,
        task TEXT NOT NULL,
        title TEXT NOT NULL,
        proposed_action_json TEXT NOT NULL DEFAULT '{}',
        reason TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 0.85,
        source TEXT NOT NULL DEFAULT 'rule',
        status TEXT NOT NULL DEFAULT 'shown',
        expires_at TEXT DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS assist_event (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        rule_id TEXT NOT NULL,
        task TEXT NOT NULL,
        action TEXT NOT NULL,
        role TEXT NOT NULL,
        suggestion_id INTEGER,
        taps INTEGER DEFAULT 0,
        duration_ms INTEGER DEFAULT 0,
        detail_json TEXT DEFAULT '{}',
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS household_pattern (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        household_id INTEGER NOT NULL,
        typical_weekday INTEGER,
        usual_household_size INTEGER NOT NULL DEFAULT 1,
        usual_bag_size TEXT NOT NULL DEFAULT 'Standard Household Bag',
        usual_helper TEXT DEFAULT '',
        visit_count INTEGER NOT NULL DEFAULT 0,
        last_visit_date TEXT DEFAULT '',
        updated_at TEXT NOT NULL,
        UNIQUE(org_id, household_id)
    );

    CREATE TABLE IF NOT EXISTS donor_pattern (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        donor_name TEXT NOT NULL,
        typical_weekday INTEGER,
        usual_items_json TEXT NOT NULL DEFAULT '[]',
        donation_count INTEGER NOT NULL DEFAULT 0,
        last_donation_date TEXT DEFAULT '',
        updated_at TEXT NOT NULL,
        UNIQUE(org_id, donor_name)
    );

    CREATE TABLE IF NOT EXISTS item_usage_rate (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        item_name TEXT NOT NULL,
        avg_weekly_use REAL NOT NULL DEFAULT 5.0,
        weeks_of_cover REAL NOT NULL DEFAULT 3.0,
        override_target REAL,
        unit_cost_estimate REAL NOT NULL DEFAULT 2.5,
        updated_at TEXT NOT NULL,
        UNIQUE(org_id, item_name)
    );

    CREATE TABLE IF NOT EXISTS item_alias (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        barcode_or_alias TEXT NOT NULL,
        item_name TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'General',
        default_shelf_life_days INTEGER,
        updated_at TEXT NOT NULL,
        UNIQUE(org_id, barcode_or_alias)
    );

    CREATE TABLE IF NOT EXISTS storage_location (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        category TEXT NOT NULL,
        location_name TEXT NOT NULL,
        usage_count INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        UNIQUE(org_id, category)
    );

    CREATE TABLE IF NOT EXISTS vendor_category_map (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        vendor_name TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'Food Purchases',
        funding_source TEXT NOT NULL DEFAULT 'General Fund',
        usage_count INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        UNIQUE(org_id, vendor_name)
    );

    CREATE TABLE IF NOT EXISTS flow_telemetry (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        flow_name TEXT NOT NULL,
        taps INTEGER NOT NULL DEFAULT 0,
        duration_ms INTEGER NOT NULL DEFAULT 0,
        completed INTEGER NOT NULL DEFAULT 1,
        practiced INTEGER NOT NULL DEFAULT 0,
        role TEXT NOT NULL DEFAULT 'volunteer',
        help_used INTEGER NOT NULL DEFAULT 0,
        screen_name TEXT DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS smart_undo_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id INTEGER NOT NULL,
        undo_token TEXT NOT NULL UNIQUE,
        target_table TEXT NOT NULL,
        target_id TEXT NOT NULL,
        undo_action TEXT NOT NULL,
        previous_state_json TEXT DEFAULT '{}',
        undone INTEGER NOT NULL DEFAULT 0,
        expires_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """
    if getattr(m, "DATABASE_URL", ""):
        ddl = ddl.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
    with m.connect() as c:
        c.executescript(ddl)
        if m.DATABASE_URL:
            from psycopg import sql
            for table in SMART_TENANT_TABLES:
                ident=sql.Identifier(table)
                policy=sql.Identifier("tenant_scope_"+table)
                c.raw.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(ident))
                c.raw.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(ident))
                c.raw.execute(sql.SQL("DROP POLICY IF EXISTS {} ON {}").format(policy,ident))
                c.raw.execute(sql.SQL("CREATE POLICY {} ON {} USING (org_id = NULLIF(current_setting('app.current_org_id', true), '')::BIGINT) WITH CHECK (org_id = NULLIF(current_setting('app.current_org_id', true), '')::BIGINT)").format(policy,ident))


def _seed_default_rules(conn, org_id: int) -> None:
    now = _now_iso()
    for r in DEFAULT_RULES:
        row = conn.execute(
            "SELECT id FROM assist_rule_config WHERE org_id = ? AND rule_id = ?",
            (org_id, r["rule_id"]),
        ).fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO assist_rule_config
                (org_id, rule_id, task, title, description, tier, enabled, shadow_mode, min_role_permission, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    org_id,
                    r["rule_id"],
                    r["task"],
                    r["title"],
                    r["description"],
                    r["tier"],
                    r["enabled"],
                    r["shadow_mode"],
                    r["min_role_permission"],
                    "system",
                    now,
                ),
            )


def _has_permission(role: str, permission: str) -> bool:
    return bool(role and role in ROLE_PERMISSIONS and permission in ROLE_PERMISSIONS[role])


def _require_role_perm(request: Request, permission: str) -> str:
    role = _resolve_role(request)
    if not _has_permission(role, permission):
        raise HTTPException(403, f"Role '{role or 'unknown'}' cannot access '{permission}'.")
    return role


def _sanitize_event_detail(detail: Optional[Dict[str, Any]]) -> str:
    """Strip any personal identifiers so assist_event never stores PII."""
    if not detail:
        return "{}"
    blocked = {"name", "primary_contact", "phone", "email", "address", "delivery_address", "income", "ssn", "notes"}
    safe = {}
    for k, v in detail.items():
        if any(b in str(k).lower() for b in blocked):
            continue
        if isinstance(v, (int, float, bool)):
            safe[k] = v
        elif isinstance(v, str) and len(v) <= 80 and "@" not in v and not re.search(r"\d{3}[-.\s]?\d{3}[-.\s]?\d{4}", v):
            safe[k] = v
    return json.dumps(safe)


def _log_assist_event(
    conn,
    org_id: int,
    rule_id: str,
    task: str,
    action: str,
    role: str,
    suggestion_id: Optional[int] = None,
    taps: int = 0,
    duration_ms: int = 0,
    detail: Optional[Dict[str, Any]] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO assist_event
        (org_id, rule_id, task, action, role, suggestion_id, taps, duration_ms, detail_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            org_id,
            rule_id,
            task,
            action,
            role,
            suggestion_id,
            int(taps or 0),
            int(duration_ms or 0),
            _sanitize_event_detail(detail),
            _now_iso(),
        ),
    )


def _bag_size_for_household(size: int) -> str:
    if size <= 2:
        return "Small Bag (1-2 people)"
    if size <= 4:
        return "Standard Household Bag (3-4 people)"
    return "Large Family Bag (5+ people)"


def _get_rule_config(conn, org_id: int, rule_id: str) -> Dict[str, Any]:
    _seed_default_rules(conn, org_id)
    row = conn.execute(
        "SELECT * FROM assist_rule_config WHERE org_id = ? AND rule_id = ?",
        (org_id, rule_id),
    ).fetchone()
    if not row:
        return {"rule_id": rule_id, "enabled": 1, "shadow_mode": 0, "min_role_permission": "home:read", "tier": 1}
    return dict(row)


def _store_suggestion(
    conn,
    org_id: int,
    role: str,
    rule_id: str,
    task: str,
    title: str,
    proposed_action: Dict[str, Any],
    reason: str,
    confidence: float = 0.85,
    source: str = "rule",
    ttl_hours: int = 24,
) -> Optional[Dict[str, Any]]:
    cfg = _get_rule_config(conn, org_id, rule_id)
    if not cfg.get("enabled"):
        return None
    if not _has_permission(role, cfg.get("min_role_permission", "home:read")):
        return None

    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(hours=ttl_hours)).isoformat()
    skey = f"{rule_id}:{task}:{secrets.token_hex(4)}"
    is_shadow = bool(cfg.get("shadow_mode"))
    status = "shadow" if is_shadow else "shown"

    cur = conn.execute(
        """
        INSERT INTO assist_suggestion
        (org_id, suggestion_key, rule_id, task, title, proposed_action_json, reason, confidence, source, status, expires_at, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
        """,
        (
            org_id,
            skey,
            rule_id,
            task,
            title,
            json.dumps(proposed_action),
            reason,
            round(float(confidence), 2),
            source,
            status,
            expires_at,
            now.isoformat(),
        ),
    )
    row_sid = cur.fetchone()
    sid = row_sid["id"] if row_sid else getattr(cur, "lastrowid", None)
    _log_assist_event(
        conn,
        org_id,
        rule_id,
        task,
        "shadow_shown" if is_shadow else "shown",
        role,
        suggestion_id=sid,
        detail={"source": source, "tier": cfg.get("tier", 1)},
    )
    if is_shadow:
        return None
    return {
        "id": sid,
        "suggestion_key": skey,
        "rule_id": rule_id,
        "task": task,
        "title": title,
        "proposed_action": proposed_action,
        "reason": reason,
        "confidence": round(float(confidence), 2),
        "source": source,
        "tier": cfg.get("tier", 1),
        "expires_at": expires_at,
        "escapable": True,
    }


def _safe_rows(conn, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception:
        return []


def _parse_iso_date(val: Any) -> Optional[date]:
    if not val:
        return None
    s = str(val).strip()[:10]
    try:
        return date.fromisoformat(s)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Request Schemas (re-exported from smart_workflows_pkg.schemas for Phase 3 facade compatibility)
# ---------------------------------------------------------------------------
from smart_workflows_pkg.schemas import (  # noqa: E402
    CommitCodesIn,
    CommitCodesItem,
    ItemAliasIn,
    MonthlyOrderConfirmIn,
    PasteCodesIn,
    ReceiptSuggestIn,
    RuleUpdateIn,
    SuggestionFeedbackIn,
    TargetOverrideIn,
    TelemetryIn,
    UndoRegisterIn,
)


# ---------------------------------------------------------------------------
# SM-00: Baseline Audit & Tap/Time Telemetry
# ---------------------------------------------------------------------------

@router.get("/api/assist/audit")
def sm00_baseline_audit(request: Request):
    """Map existing Harborlight modules and report current tap budgets & baseline telemetry."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "home:read")
    org_id = _org_id(request)
    m = _m()
    existing_modules = [
        {"module": "smart_intake.py", "status": "active", "role_in_smart_workflows": "Free-text/voice intake parser; extended by SM-03 structured returning-neighbor guide."},
        {"module": "st_josephs_ops.py", "status": "active", "role_in_smart_workflows": "Canonical St. Joseph's households, visits, lots, bags, expenses, contacts, RBAC."},
        {"module": "director_reporting.py", "status": "active", "role_in_smart_workflows": "Partner & Feeding America reporting; extended by SM-08 completeness check & change explanation."},
        {"module": "food_safety_recalls.py", "status": "active", "role_in_smart_workflows": "Recall alerts checked live during SM-04 donation receiving."},
        {"module": "referrals_partner_network.py", "status": "active", "role_in_smart_workflows": "Partner pantry network used for SM-04 surplus offers."},
        {"module": "connectivity_resilience.py", "status": "active", "role_in_smart_workflows": "Offline queue & degraded-mode resilience backing offline smart suggestions."},
    ]
    with m.connect() as c:
        rows = _safe_rows(
            c,
            "SELECT flow_name, taps, duration_ms, completed, practiced, help_used FROM flow_telemetry WHERE org_id = ? AND practiced = 0",
            (org_id,),
        )
    by_flow: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_flow[r["flow_name"]].append(r)

    measured = {}
    for flow_key, budget in TAP_BUDGETS.items():
        samples = by_flow.get(flow_key, [])
        taps_list = [int(s["taps"]) for s in samples if s.get("completed")]
        sec_list = [round(int(s["duration_ms"]) / 1000.0, 1) for s in samples if s.get("completed")]
        measured[flow_key] = {
            **budget,
            "sample_count": len(taps_list),
            "median_taps": round(median(taps_list), 1) if taps_list else None,
            "median_seconds": round(median(sec_list), 1) if sec_list else None,
            "within_budget": (median(taps_list) <= budget["target_taps"]) if taps_list else None,
        }
    return {
        "role": role,
        "existing_modules": existing_modules,
        "tap_budgets": measured,
        "privacy_guarantee": "No personal data leaves the system; SM-14 external drafts disabled by default.",
    }


@router.post("/api/assist/telemetry")
def record_flow_telemetry(payload: TelemetryIn, request: Request):
    """Record taps, duration, and help usage for a completed or practiced flow (no PII)."""
    ensure_smart_workflow_tables()
    role = _resolve_role(request) or "volunteer"
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            INSERT INTO flow_telemetry
            (org_id, flow_name, taps, duration_ms, completed, practiced, role, help_used, screen_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                org_id,
                payload.flow_name,
                payload.taps,
                payload.duration_ms,
                1 if payload.completed else 0,
                1 if payload.practiced else 0,
                role,
                1 if payload.help_used else 0,
                payload.screen_name[:64],
                _now_iso(),
            ),
        )
    budget = TAP_BUDGETS.get(payload.flow_name)
    return {
        "recorded": True,
        "flow_name": payload.flow_name,
        "taps": payload.taps,
        "within_tap_budget": (payload.taps <= budget["target_taps"]) if budget else True,
    }


# ---------------------------------------------------------------------------
# SM-01: 10-Second Undo Support
# ---------------------------------------------------------------------------

_UNDO_TABLE_PERMS = {
    "sj_visits": "visits:write",
    "sj_inventory_lots": "inventory:write",
    "sj_expenses": "expenses:write",
    "sj_contacts": "contacts:write",
    "sj_households": "households:write",
    "requests": "households:write",
}


@router.post("/api/assist/undo/register")
def register_undo_action(payload: UndoRegisterIn, request: Request):
    """Register a 10-second reversible action token (SM-01)."""
    ensure_smart_workflow_tables()
    req_perm = _UNDO_TABLE_PERMS.get(payload.target_table)
    if not req_perm:
        raise HTTPException(400, "This table does not support automatic undo.")
    role = _require_role_perm(request, req_perm)
    org_id = _org_id(request)
    actor = _actor(request)
    token = f"undo_{secrets.token_hex(8)}"
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(seconds=30)).isoformat()  # 30s server window for 10s UI bar
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            INSERT INTO smart_undo_log
            (org_id, undo_token, target_table, target_id, undo_action, previous_state_json, undone, expires_at, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (org_id, token, payload.target_table, payload.target_id, payload.undo_action, json.dumps(payload.previous_state), expires, actor, now.isoformat()),
        )
    return {"undo_token": token, "expires_at": expires, "role": role}


@router.post("/api/assist/undo/{undo_token}")
def execute_undo_action(undo_token: str, request: Request):
    """Undo a recently saved reversible action within its undo window."""
    ensure_smart_workflow_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT * FROM smart_undo_log WHERE org_id = ? AND undo_token = ?",
            (org_id, undo_token),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Undo action not found.")
        rec = dict(row)
        tbl = rec["target_table"]
        req_perm = _UNDO_TABLE_PERMS.get(tbl)
        if not req_perm:
            raise HTTPException(400, "This action cannot be undone automatically.")
        role = _require_role_perm(request, req_perm)
        if role != "director" and str(rec.get("created_by") or "") != actor:
            raise HTTPException(403, "You can only undo actions that you created.")
        if rec["undone"]:
            return {"undone": True, "already_undone": True}
        if rec["undo_action"] == "delete":
            c.execute(f"DELETE FROM {tbl} WHERE id = ? AND org_id = ?", (rec["target_id"], org_id))
        c.execute("UPDATE smart_undo_log SET undone = 1 WHERE id = ?", (rec["id"],))
        _audit(c, org_id, actor, "smart_undo", tbl, rec["target_id"], f"Undid {rec['undo_action']} via {role}")
    return {"undone": True, "target_table": tbl, "target_id": rec["target_id"]}


# ---------------------------------------------------------------------------
# SM-02: Assist Engine Core (Rules, Suggestions, Accept/Dismiss, Attention Feed)
# ---------------------------------------------------------------------------

@router.get("/api/assist/rules")
def list_assist_rules(request: Request):
    """List all named rules with enabled/shadow_mode status (for Director Smart Suggestions page)."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "home:read")
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        _seed_default_rules(c, org_id)
        rows = _safe_rows(c, "SELECT * FROM assist_rule_config WHERE org_id = ? ORDER BY tier ASC, rule_id ASC", (org_id,))
    return {
        "role": role,
        "can_manage": _has_permission(role, "rbac:manage"),
        "rules": [
            {
                "rule_id": r["rule_id"],
                "task": r["task"],
                "title": r["title"],
                "description": r["description"],
                "tier": r["tier"],
                "enabled": bool(r["enabled"]),
                "shadow_mode": bool(r["shadow_mode"]),
                "min_role_permission": r["min_role_permission"],
                "updated_by": r["updated_by"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ],
    }


@router.patch("/api/assist/rules/{rule_id}")
@router.post("/api/assist/rules/{rule_id}")
def update_assist_rule(rule_id: str, payload: RuleUpdateIn, request: Request):
    """Director kill switch & shadow-mode toggle — takes effect immediately without a deploy."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "rbac:manage")
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        _seed_default_rules(c, org_id)
        row = c.execute(
            "SELECT * FROM assist_rule_config WHERE org_id = ? AND rule_id = ?",
            (org_id, rule_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, f"Unknown rule '{rule_id}'.")
        new_enabled = int(payload.enabled) if payload.enabled is not None else int(row["enabled"])
        new_shadow = int(payload.shadow_mode) if payload.shadow_mode is not None else int(row["shadow_mode"])
        now = _now_iso()
        c.execute(
            """
            UPDATE assist_rule_config
            SET enabled = ?, shadow_mode = ?, updated_by = ?, updated_at = ?
            WHERE org_id = ? AND rule_id = ?
            """,
            (new_enabled, new_shadow, actor, now, org_id, rule_id),
        )
        _audit(c, org_id, actor, "assist_rule_update", "assist_rule_config", rule_id, f"enabled={new_enabled},shadow={new_shadow}")
    return {
        "rule_id": rule_id,
        "enabled": bool(new_enabled),
        "shadow_mode": bool(new_shadow),
        "updated_by": actor,
        "role": role,
    }


@router.post("/api/assist/rebuild-patterns")
def rebuild_derived_patterns(request: Request):
    """Rebuild all derived pattern tables from existing Harborlight records."""
    ensure_smart_workflow_tables()
    _require_role_perm(request, "home:read")
    org_id = _org_id(request)
    m = _m()
    now = _now_iso()
    rebuilt = {"households": 0, "donors": 0, "storage": 0, "vendors": 0}
    with m.connect() as c:
        # 1. Household patterns
        visits = _safe_rows(c, "SELECT household_id, visit_date, individuals_served, package_type, representative_name FROM sj_visits WHERE org_id = ?", (org_id,))
        by_hh: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
        for v in visits:
            by_hh[int(v["household_id"])].append(v)
        for hh_id, vlist in by_hh.items():
            weekdays = []
            sizes = []
            helpers = []
            last_d = ""
            for v in vlist:
                dt = _parse_iso_date(v.get("visit_date"))
                if dt:
                    weekdays.append(dt.weekday())
                    if str(v.get("visit_date"))[:10] > last_d:
                        last_d = str(v.get("visit_date"))[:10]
                if v.get("individuals_served"):
                    sizes.append(int(v["individuals_served"]))
                if v.get("representative_name"):
                    helpers.append(str(v["representative_name"]).strip())
            typ_wd = Counter(weekdays).most_common(1)[0][0] if weekdays else None
            usual_size = int(round(median(sizes))) if sizes else 1
            usual_helper = Counter(helpers).most_common(1)[0][0] if len(helpers) >= 2 else (helpers[-1] if helpers else "")
            c.execute("DELETE FROM household_pattern WHERE org_id = ? AND household_id = ?", (org_id, hh_id))
            c.execute(
                """
                INSERT INTO household_pattern
                (org_id, household_id, typical_weekday, usual_household_size, usual_bag_size, usual_helper, visit_count, last_visit_date, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (org_id, hh_id, typ_wd, usual_size, _bag_size_for_household(usual_size), usual_helper, len(vlist), last_d, now),
            )
            rebuilt["households"] += 1

        # 2. Donor & storage patterns
        lots = _safe_rows(c, "SELECT donor_or_vendor, item_name, category, quantity, storage_location, received_date FROM sj_inventory_lots WHERE org_id = ?", (org_id,))
        by_donor: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        by_cat_loc: Dict[str, Counter] = defaultdict(Counter)
        for lot in lots:
            donor = str(lot.get("donor_or_vendor") or "").strip()
            if donor:
                by_donor[donor].append(lot)
            cat = str(lot.get("category") or "General").strip().lower()
            loc = str(lot.get("storage_location") or "").strip()
            if loc:
                by_cat_loc[cat][loc] += 1
        for donor, dlist in by_donor.items():
            wds = [dt.weekday() for x in dlist if (dt := _parse_iso_date(x.get("received_date")))]
            typ_wd = Counter(wds).most_common(1)[0][0] if wds else None
            item_counts = Counter(str(x.get("item_name") or "").strip() for x in dlist if x.get("item_name"))
            usual_items = [
                {"item_name": name, "typical_qty": int(round(median([float(x.get("quantity") or 1) for x in dlist if x.get("item_name") == name])))}
                for name, _ in item_counts.most_common(5)
            ]
            last_d = max((str(x.get("received_date") or "")[:10] for x in dlist), default="")
            c.execute("DELETE FROM donor_pattern WHERE org_id = ? AND donor_name = ?", (org_id, donor))
            c.execute(
                """
                INSERT INTO donor_pattern
                (org_id, donor_name, typical_weekday, usual_items_json, donation_count, last_donation_date, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (org_id, donor, typ_wd, json.dumps(usual_items), len(dlist), last_d, now),
            )
            rebuilt["donors"] += 1

        for cat, loc_counter in by_cat_loc.items():
            best_loc, cnt = loc_counter.most_common(1)[0]
            c.execute("DELETE FROM storage_location WHERE org_id = ? AND category = ?", (org_id, cat))
            c.execute(
                "INSERT INTO storage_location (org_id, category, location_name, usage_count, updated_at) VALUES (?, ?, ?, ?, ?)",
                (org_id, cat, best_loc, cnt, now),
            )
            rebuilt["storage"] += 1

        # 3. Vendor category map
        expenses = _safe_rows(c, "SELECT vendor, category, funding_source FROM sj_expenses WHERE org_id = ?", (org_id,))
        by_vendor: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for ex in expenses:
            v = str(ex.get("vendor") or "").strip()
            if v:
                by_vendor[v].append(ex)
        for vendor, exlist in by_vendor.items():
            cat = Counter(str(x.get("category") or "Food Purchases") for x in exlist).most_common(1)[0][0]
            fund = Counter(str(x.get("funding_source") or "General Fund") for x in exlist).most_common(1)[0][0]
            c.execute("DELETE FROM vendor_category_map WHERE org_id = ? AND vendor_name = ?", (org_id, vendor))
            c.execute(
                "INSERT INTO vendor_category_map (org_id, vendor_name, category, funding_source, usage_count, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (org_id, vendor, cat, fund, len(exlist), now),
            )
            rebuilt["vendors"] += 1

    return {"rebuilt": rebuilt, "updated_at": now}


@router.get("/assist/suggestions")
@router.get("/api/assist/suggestions")
def get_assist_suggestions(
    request: Request,
    task: str = Query(default="home", max_length=64),
    context: str = Query(default="", max_length=256),
):
    """Canonical Assist Engine endpoint: returns role-checked, explainable suggestions."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "home:read")
    org_id = _org_id(request)
    m = _m()
    suggestions: List[Dict[str, Any]] = []
    today = date.today()
    weekday_idx = today.weekday()
    weekday_name = WEEKDAY_NAMES[weekday_idx]

    with m.connect() as c:
        _seed_default_rules(c, org_id)

        if task in ("home", "inventory"):
            lots = _safe_rows(
                c,
                "SELECT id, item_name, available_quantity, unit, best_by_date, use_by_date, storage_location FROM sj_inventory_lots WHERE org_id = ? AND available_quantity > 0",
                (org_id,),
            )
            expiring = []
            for lot in lots:
                exp = _parse_iso_date(lot.get("use_by_date") or lot.get("best_by_date"))
                if exp and (exp - today).days <= 14:
                    expiring.append((exp, lot))
            expiring.sort(key=lambda x: x[0])
            if expiring:
                top_exp, top_lot = expiring[0]
                days_left = (top_exp - today).days
                s = _store_suggestion(
                    c,
                    org_id,
                    role,
                    "inventory_use_first",
                    task,
                    f"Put out {top_lot['item_name']} first ({len(expiring)} lot(s) expiring soon)",
                    {"nav_view": "inventory", "lot_id": top_lot["id"], "item_name": top_lot["item_name"]},
                    f"Suggested because {top_lot['item_name']} expires in {max(days_left, 0)} day(s) ({top_exp.isoformat()}).",
                    confidence=0.95,
                    source="rule",
                )
                if s:
                    suggestions.append(s)

        if task in ("home", "intake"):
            hhs = _safe_rows(c, "SELECT id, primary_contact, household_size, zip_code FROM sj_households WHERE org_id = ? ORDER BY updated_at DESC LIMIT 10", (org_id,))
            if hhs:
                first = hhs[0]
                s = _store_suggestion(
                    c,
                    org_id,
                    role,
                    "intake_expected_today",
                    task,
                    f"Quick check-in ready for {len(hhs)} returning neighbor(s)",
                    {"flow": "returning_checkin", "household_id": first["id"]},
                    f"Suggested because {len(hhs)} household(s) are on file for {weekday_name} check-in.",
                    confidence=0.88,
                    source="rule",
                )
                if s:
                    suggestions.append(s)

        if task in ("home", "donation"):
            donors = _safe_rows(c, "SELECT donor_name, typical_weekday, donation_count FROM donor_pattern WHERE org_id = ?", (org_id,))
            todays = [d for d in donors if d.get("typical_weekday") == weekday_idx]
            if todays:
                d0 = todays[0]
                s = _store_suggestion(
                    c,
                    org_id,
                    role,
                    "donation_donor_pattern",
                    task,
                    f"Expecting a delivery from {d0['donor_name']}?",
                    {"flow": "receive_donation", "donor_name": d0["donor_name"]},
                    f"Suggested because {d0['donor_name']} usually delivers on {weekday_name}s ({d0['donation_count']} past deliveries).",
                    confidence=0.84,
                    source="statistic",
                )
                if s:
                    suggestions.append(s)

        if task in ("home", "receipt"):
            missing = _safe_rows(
                c,
                "SELECT id, vendor, amount FROM sj_expenses WHERE org_id = ? AND (receipt_image_data IS NULL OR receipt_image_data = '') AND (no_receipt_reason IS NULL OR no_receipt_reason = '')",
                (org_id,),
            )
            if missing:
                s = _store_suggestion(
                    c,
                    org_id,
                    role,
                    "receipt_vendor_memory",
                    task,
                    f"{len(missing)} expense(s) missing a receipt photo",
                    {"flow": "record_receipt", "expense_id": missing[0]["id"]},
                    "Suggested because adding a receipt photo now keeps monthly reports ready.",
                    confidence=0.92,
                    source="rule",
                )
                if s:
                    suggestions.append(s)

        if task in ("home", "report"):
            month_label = today.strftime("%B")
            s = _store_suggestion(
                c,
                org_id,
                role,
                "report_monthly_guide",
                task,
                f"{month_label} report for Feeding America is ready to make",
                {"flow": "monthly_report", "month": today.strftime("%Y-%m")},
                f"Suggested because St. Joseph's monthly partner report for {month_label} uses your live records.",
                confidence=0.90,
                source="rule",
            )
            if s:
                suggestions.append(s)

    return {
        "task": task,
        "context": context,
        "role": role,
        "offline_capable": True,
        "suggestions": suggestions,
    }


@router.post("/assist/suggestions/{suggestion_id}/accept")
@router.post("/api/assist/suggestions/{suggestion_id}/accept")
def accept_suggestion(suggestion_id: int, payload: SuggestionFeedbackIn, request: Request):
    return _record_suggestion_feedback(suggestion_id, "accepted", payload, request)


@router.post("/assist/suggestions/{suggestion_id}/dismiss")
@router.post("/api/assist/suggestions/{suggestion_id}/dismiss")
def dismiss_suggestion(suggestion_id: int, payload: SuggestionFeedbackIn, request: Request):
    return _record_suggestion_feedback(suggestion_id, "dismissed", payload, request)


@router.post("/assist/suggestions/{suggestion_id}/change")
@router.post("/api/assist/suggestions/{suggestion_id}/change")
def change_suggestion(suggestion_id: int, payload: SuggestionFeedbackIn, request: Request):
    return _record_suggestion_feedback(suggestion_id, "changed", payload, request)


def _record_suggestion_feedback(suggestion_id: int, status: str, payload: SuggestionFeedbackIn, request: Request):
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "home:read")
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        row = c.execute(
            "SELECT id, rule_id, task FROM assist_suggestion WHERE id = ? AND org_id = ?",
            (suggestion_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Suggestion not found.")
        c.execute("UPDATE assist_suggestion SET status = ? WHERE id = ?", (status, suggestion_id))
        _log_assist_event(
            c,
            org_id,
            row["rule_id"],
            row["task"],
            status,
            role,
            suggestion_id=suggestion_id,
            taps=payload.taps,
            duration_ms=payload.duration_ms,
            detail={"override_reason": payload.override_reason} if payload.override_reason else None,
        )
    return {"id": suggestion_id, "status": status, "rule_id": row["rule_id"]}


@router.get("/api/assist/attention-feed")
def get_home_attention_feed(request: Request):
    """Home 'Needs your attention' feed — strictly ranked and limited to 3 items."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "home:read")
    org_id = _org_id(request)
    today = date.today()
    m = _m()
    candidates: List[Dict[str, Any]] = []

    with m.connect() as c:
        if _has_permission(role, "inventory:read"):
            lots = _safe_rows(c, "SELECT id, item_name, best_by_date, use_by_date, available_quantity FROM sj_inventory_lots WHERE org_id = ? AND available_quantity > 0", (org_id,))
            exp_count = sum(1 for l in lots if (d := _parse_iso_date(l.get("use_by_date") or l.get("best_by_date"))) and (d - today).days <= 14)
            if exp_count > 0:
                candidates.append({
                    "priority": 100,
                    "key": "expiring_lots",
                    "title": f"{exp_count} item{'s' if exp_count != 1 else ''} expiring soon",
                    "reason": "Put soonest-expiring food out first today.",
                    "action_label": "See pull list",
                    "flow": "use_first_list",
                    "nav_view": "inventory",
                })

        if _has_permission(role, "expenses:read"):
            missing_rcpt = _safe_rows(
                c,
                "SELECT id FROM sj_expenses WHERE org_id = ? AND (receipt_image_data IS NULL OR receipt_image_data = '') AND (no_receipt_reason IS NULL OR no_receipt_reason = '')",
                (org_id,),
            )
            if missing_rcpt:
                candidates.append({
                    "priority": 90,
                    "key": "missing_receipts",
                    "title": f"{len(missing_rcpt)} receipt{'s' if len(missing_rcpt) != 1 else ''} waiting for a photo",
                    "reason": "Tap to snap a quick photo so monthly expenses are complete.",
                    "action_label": "Add photo",
                    "flow": "record_receipt",
                    "nav_view": "reports",
                })

        if _has_permission(role, "deliveries:view_all") or _has_permission(role, "deliveries:assign"):
            waiting_del = _safe_rows(c, "SELECT id FROM sj_deliveries WHERE org_id = ? AND status = 'waiting_for_assignment'", (org_id,))
            if waiting_del:
                candidates.append({
                    "priority": 85,
                    "key": "unassigned_deliveries",
                    "title": f"{len(waiting_del)} delivery stop{'s' if len(waiting_del) != 1 else ''} need a driver",
                    "reason": "Suggested drivers are ranked by neighborhood and availability.",
                    "action_label": "Assign",
                    "flow": "delivery_match",
                    "nav_view": "volunteers",
                })

        if _has_permission(role, "reports:read"):
            # Partner report deadline reminder if within 7 days of end of month
            next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
            days_to_eom = (next_month - today).days
            if days_to_eom <= 7:
                candidates.append({
                    "priority": 80,
                    "key": "report_deadline",
                    "title": f"{today.strftime('%B')} partner report due in {days_to_eom} day{'s' if days_to_eom != 1 else ''}",
                    "reason": "Ready to review and download in 3 taps.",
                    "action_label": "Make report",
                    "flow": "monthly_report",
                    "nav_view": "reports",
                })

        if _has_permission(role, "inventory:read"):
            needs = _safe_rows(c, "SELECT item_name, target_quantity FROM sj_pantry_needs WHERE org_id = ?", (org_id,))
            if needs:
                candidates.append({
                    "priority": 70,
                    "key": "low_stock_needs",
                    "title": f"{len(needs)} item{'s' if len(needs) != 1 else ''} on the Needs list",
                    "reason": "Review suggested donors or shopping list.",
                    "action_label": "Review",
                    "flow": "needs_list",
                    "nav_view": "inventory",
                })

    candidates.sort(key=lambda x: x["priority"], reverse=True)
    return {
        "role": role,
        "max_items": 3,
        "items": candidates[:3],
    }


# ---------------------------------------------------------------------------
# SM-03: Intake Guide (Expected Today, Typo-Tolerant Search, Duplicate Guard, ZIP->County)
# ---------------------------------------------------------------------------

@router.get("/api/assist/zip/{zip_code}")
def lookup_ca_zip(zip_code: str, request: Request):
    """Preset California ZIP-to-city/county lookup (Tier 1 rule, works offline)."""
    _require_role_perm(request, "home:read")
    clean = re.sub(r"[^0-9]", "", zip_code)[:5]
    info = CA_ZIP_LOOKUP.get(clean)
    if info:
        return {"zip_code": clean, "found": True, "city": info["city"], "county": info["county"], "reason": f"Matched California ZIP {clean} ({info['city']})."}
    # Prefix fallback for San Bernardino / Riverside / LA
    if clean.startswith(("923", "924")):
        return {"zip_code": clean, "found": True, "city": "", "county": "San Bernardino", "reason": f"ZIP {clean} is in San Bernardino County."}
    if clean.startswith("925"):
        return {"zip_code": clean, "found": True, "city": "", "county": "Riverside", "reason": f"ZIP {clean} is in Riverside County."}
    return {"zip_code": clean, "found": False, "city": "", "county": "San Bernardino", "reason": "Using San Bernardino as default county; you can change it."}


def _fuzzy_score(needle: str, candidate: str) -> float:
    n = needle.strip().lower()
    c = candidate.strip().lower()
    if not n or not c:
        return 0.0
    if n in c:
        return 1.0
    # Check each token (supports nicknames / first-name typos)
    best = difflib.SequenceMatcher(None, n, c).ratio()
    for part in c.split():
        best = max(best, difflib.SequenceMatcher(None, n, part).ratio())
    return best


@router.get("/api/assist/intake/suggest")
def sm03_intake_suggest(
    request: Request,
    q: str = Query(default="", max_length=120),
    weekday: Optional[int] = Query(default=None, ge=0, le=6),
):
    """SM-03 Intake Guide: expected today, typo-tolerant & phone-last-4 search, duplicate warning, prefilled bag/helper."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "households:read")
    org_id = _org_id(request)
    wd = weekday if weekday is not None else date.today().weekday()
    wd_name = WEEKDAY_NAMES[wd]
    m = _m()

    with m.connect() as c:
        _seed_default_rules(c, org_id)
        sj_hhs = _safe_rows(
            c,
            "SELECT id, primary_contact, county, zip_code, contact_info, household_size, eligibility_status, updated_at FROM sj_households WHERE org_id = ? ORDER BY updated_at DESC",
            (org_id,),
        )
        # Also include core requests table households if sj_households is sparse
        core_reqs = _safe_rows(
            c,
            "SELECT id, name, household, phone, updated_at, created_at FROM requests WHERE org_id = ? ORDER BY updated_at DESC LIMIT 80",
            (org_id,),
        )
        patterns = {
            int(p["household_id"]): p
            for p in _safe_rows(c, "SELECT * FROM household_pattern WHERE org_id = ?", (org_id,))
        }
        visits = _safe_rows(
            c,
            "SELECT household_id, visit_date, individuals_served, representative_name FROM sj_visits WHERE org_id = ? ORDER BY visit_date DESC",
            (org_id,),
        )
        visits_by_hh: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
        for v in visits:
            visits_by_hh[int(v["household_id"])].append(v)

    # Unify household records (prefer sj_households, supplement with core requests by name)
    seen_names = set()
    unified: List[Dict[str, Any]] = []
    for h in sj_hhs:
        name = str(h.get("primary_contact") or "").strip()
        if not name:
            continue
        seen_names.add(name.lower())
        hh_id = int(h["id"])
        pat = patterns.get(hh_id, {})
        vlist = visits_by_hh.get(hh_id, [])
        v_weekdays = [dt.weekday() for v in vlist if (dt := _parse_iso_date(v.get("visit_date")))]
        typ_wd = pat.get("typical_weekday")
        if typ_wd is None and v_weekdays:
            typ_wd = Counter(v_weekdays).most_common(1)[0][0]
        usual_size = int(pat.get("usual_household_size") or h.get("household_size") or 1)
        usual_helper = str(pat.get("usual_helper") or "")
        if not usual_helper and vlist:
            helpers = [str(v.get("representative_name") or "").strip() for v in vlist[:3] if v.get("representative_name")]
            if helpers:
                usual_helper = Counter(helpers).most_common(1)[0][0]
        last_visit = str(pat.get("last_visit_date") or (vlist[0]["visit_date"] if vlist else h.get("updated_at") or ""))[:10]
        reminders = []
        if str(h.get("eligibility_status") or "") in ("awaiting_review", "renewal_due", ""):
            reminders.append("Gentle reminder for staff: income form can be updated when convenient (never blocks food).")
        unified.append({
            "id": hh_id,
            "source": "sj_households",
            "name": name,
            "phone": str(h.get("contact_info") or ""),
            "zip_code": str(h.get("zip_code") or ""),
            "county": str(h.get("county") or "San Bernardino"),
            "usual_household_size": usual_size,
            "suggested_bag_size": _bag_size_for_household(usual_size),
            "usual_helper": usual_helper,
            "typical_weekday": typ_wd,
            "expected_today": typ_wd == wd,
            "last_visit_date": last_visit,
            "reason": (
                f"Suggested because {name.split()[0]} usually comes on {wd_name}s for {usual_size}."
                if typ_wd == wd
                else f"Suggested because {name.split()[0]} usually picks up for {usual_size}."
            ),
            "staff_reminders": reminders,
        })

    for r in core_reqs:
        name = str(r.get("name") or "").strip()
        if not name or name.lower() in seen_names:
            continue
        seen_names.add(name.lower())
        size = int(r.get("household") or 1)
        unified.append({
            "id": int(r["id"]),
            "source": "requests",
            "name": name,
            "phone": str(r.get("phone") or ""),
            "zip_code": "",
            "county": "San Bernardino",
            "usual_household_size": size,
            "suggested_bag_size": _bag_size_for_household(size),
            "usual_helper": "",
            "typical_weekday": None,
            "expected_today": False,
            "last_visit_date": str(r.get("updated_at") or r.get("created_at") or "")[:10],
            "reason": f"Suggested because {name.split()[0]} usually picks up for {size}.",
            "staff_reminders": [],
        })

    query = q.strip()
    matches: List[Dict[str, Any]] = []
    duplicate_warnings: List[Dict[str, Any]] = []

    if query:
        digits = re.sub(r"[^0-9]", "", query)
        scored = []
        for item in unified:
            phone_digits = re.sub(r"[^0-9]", "", item["phone"])
            score = _fuzzy_score(query, item["name"])
            matched_by = "name"
            if len(digits) >= 4 and phone_digits.endswith(digits[-4:]):
                score = max(score, 0.96)
                matched_by = "phone_last_4"
            if score >= 0.58:
                scored.append((score, matched_by, item))
        scored.sort(key=lambda x: (-x[0], x[2]["name"]))
        for score, matched_by, item in scored[:8]:
            entry = {**item, "match_score": round(score, 2), "matched_by": matched_by}
            matches.append(entry)
            if 0.65 <= score < 1.0 and matched_by == "name":
                duplicate_warnings.append({
                    "household_id": item["id"],
                    "name": item["name"],
                    "zip_code": item["zip_code"],
                    "question": f"Same person as {item['name']}?",
                    "reason": f"Name looks similar to {item['name']} (we never merge automatically).",
                })
        expected_today = [x for x in matches if x["expected_today"]]
        recent_visitors = [x for x in matches if not x["expected_today"]]
    else:
        expected_today = [x for x in unified if x["expected_today"]][:6]
        recent_visitors = [x for x in unified if not x["expected_today"]][:8]
        matches = expected_today + recent_visitors

    return {
        "role": role,
        "weekday": wd_name,
        "query": query,
        "expected_today": expected_today,
        "recent_visitors": recent_visitors,
        "matches": matches,
        "duplicate_warnings": duplicate_warnings,
        "no_neighbor_scoring": True,
    }


# ---------------------------------------------------------------------------
# SM-04: Donation Receiving Guide (Donor Pattern, Usually Brings, Shelf Life, Location, Recall, Surplus)
# ---------------------------------------------------------------------------

@router.get("/api/assist/donations/suggest")
def sm04_donation_suggest(
    request: Request,
    donor: str = Query(default="", max_length=120),
    barcode: str = Query(default="", max_length=120),
    category: str = Query(default="", max_length=80),
    item_name: str = Query(default="", max_length=120),
    quantity: float = Query(default=0, ge=0),
):
    """SM-04 Donation Receiving Guide: who, what, shelf life, where it goes, recall check, surplus offer."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "inventory:read")
    org_id = _org_id(request)
    wd = date.today().weekday()
    wd_name = WEEKDAY_NAMES[wd]
    m = _m()

    with m.connect() as c:
        patterns = _safe_rows(c, "SELECT * FROM donor_pattern WHERE org_id = ? ORDER BY donation_count DESC", (org_id,))
        recent_lots = _safe_rows(c, "SELECT donor_or_vendor, item_name, category, quantity, storage_location, received_date FROM sj_inventory_lots WHERE org_id = ? ORDER BY id DESC LIMIT 60", (org_id,))
        aliases = _safe_rows(c, "SELECT * FROM item_alias WHERE org_id = ?", (org_id,))
        storage_rows = _safe_rows(c, "SELECT * FROM storage_location WHERE org_id = ?", (org_id,))
        partner_contacts = _safe_rows(c, "SELECT id, organization_name, contact_name, phone, email FROM sj_contacts WHERE org_id = ? AND lower(category) LIKE '%partner%' LIMIT 5", (org_id,))
        needs_rows = _safe_rows(c, "SELECT item_name, target_quantity FROM sj_pantry_needs WHERE org_id = ?", (org_id,))

    # 1. Suggested donors (expected on this weekday first, then recent)
    donor_list: List[Dict[str, Any]] = []
    seen_donors = set()
    for p in patterns:
        dname = p["donor_name"]
        seen_donors.add(dname.lower())
        is_today = p.get("typical_weekday") == wd
        usual_items = []
        try:
            usual_items = json.loads(p.get("usual_items_json") or "[]")
        except Exception:
            usual_items = []
        donor_list.append({
            "donor_name": dname,
            "expected_today": is_today,
            "donation_count": int(p.get("donation_count") or 0),
            "usual_items": usual_items,
            "reason": (
                f"Suggested because {dname} usually delivers on {wd_name}s."
                if is_today
                else f"Recent donor ({p.get('donation_count', 1)} past deliveries)."
            ),
        })
    for lot in recent_lots:
        dname = str(lot.get("donor_or_vendor") or "").strip()
        if dname and dname.lower() not in seen_donors:
            seen_donors.add(dname.lower())
            donor_list.append({
                "donor_name": dname,
                "expected_today": False,
                "donation_count": 1,
                "usual_items": [{"item_name": lot["item_name"], "typical_qty": int(lot.get("quantity") or 1)}],
                "reason": f"Recent donor who brought {lot['item_name']}.",
            })
    donor_list.sort(key=lambda x: (not x["expected_today"], -x["donation_count"], x["donor_name"]))

    # 2. Usually brings for selected donor
    usually_brings = []
    if donor.strip():
        dn = donor.strip().lower()
        for d in donor_list:
            if d["donor_name"].lower() == dn:
                usually_brings = d["usual_items"]
                break

    # 3. Barcode / alias lookup
    barcode_match = None
    if barcode.strip():
        bc = barcode.strip().lower()
        for a in aliases:
            if str(a["barcode_or_alias"]).strip().lower() == bc:
                barcode_match = {
                    "barcode": barcode.strip(),
                    "item_name": a["item_name"],
                    "category": a["category"],
                    "default_shelf_life_days": a["default_shelf_life_days"],
                    "reason": f"Remembered barcode {barcode.strip()} as {a['item_name']}.",
                }
                break

    # 4. Shelf-life default (perishables always ask)
    cat_key = (category or (barcode_match["category"] if barcode_match else "") or "general").strip().lower()
    shelf_days = CATEGORY_SHELF_LIFE_DAYS.get(cat_key, 180)
    perishable = shelf_days is None
    suggested_exp_date = "" if perishable else (date.today() + timedelta(days=shelf_days)).isoformat()

    # 5. Learned storage location
    learned_loc = None
    for sr in storage_rows:
        if str(sr["category"]).strip().lower() == cat_key:
            learned_loc = sr["location_name"]
            break
    suggested_location = learned_loc or DEFAULT_STORAGE_BY_CATEGORY.get(cat_key, "Main Pantry Shelf B2")
    location_reason = (
        f"Put it here: {suggested_location} (learned from past {cat_key} donations)."
        if learned_loc
        else f"Put it here: {suggested_location} (standard spot for {cat_key})."
    )

    # 6. Recall safety check against food_safety_recalls
    recall_alert = None
    check_name = (item_name or (barcode_match["item_name"] if barcode_match else "")).strip().lower()
    if check_name:
        try:
            import food_safety_recalls as fsr
            with fsr._conn() as fc:
                recalls = fc.execute("SELECT id, product_name, lot_number, reason, status FROM recall_alerts WHERE status = 'active'").fetchall()
                for rec in recalls:
                    prod = str(rec["product_name"] or "").lower()
                    if prod and (prod in check_name or check_name in prod):
                        recall_alert = {
                            "stop_flow": True,
                            "message": "Do not put out. Set aside.",
                            "product_name": rec["product_name"],
                            "lot_number": rec["lot_number"],
                            "reason": f"Active food safety recall match: {rec['reason'] or rec['product_name']}.",
                        }
                        break
        except Exception:
            pass

    # 7. Surplus offer to partner pantry
    surplus_offer = None
    if check_name and quantity > 0:
        target = next((float(n["target_quantity"]) for n in needs_rows if str(n["item_name"]).strip().lower() == check_name), 30.0)
        if quantity > target * 1.5:
            surplus_offer = {
                "surplus_detected": True,
                "message": "We have plenty. Offer to a partner pantry?",
                "reason": f"Incoming quantity ({int(quantity)}) is above the target stock ({int(target)}).",
                "partners": partner_contacts or [{"organization_name": "Big Bear Valley Partner Pantry", "phone": "", "email": ""}],
            }

    return {
        "role": role,
        "weekday": wd_name,
        "suggested_donors": donor_list[:6],
        "usually_brings": usually_brings,
        "barcode_match": barcode_match,
        "shelf_life": {
            "category": cat_key,
            "perishable_must_ask": perishable,
            "default_days": shelf_days,
            "suggested_expiration_date": suggested_exp_date,
            "reason": "Perishable item — please check and enter the date on the package." if perishable else f"Default {shelf_days}-day shelf life for {cat_key} (you can change it).",
        },
        "storage_suggestion": {
            "location": suggested_location,
            "reason": location_reason,
        },
        "recall_alert": recall_alert,
        "surplus_offer": surplus_offer,
    }


@router.post("/api/assist/items/alias")
def save_item_alias(payload: ItemAliasIn, request: Request):
    """Remember an unknown barcode or item alias once confirmed by a volunteer (SM-04)."""
    ensure_smart_workflow_tables()
    _require_role_perm(request, "inventory:write")
    org_id = _org_id(request)
    m = _m()
    now = _now_iso()
    with m.connect() as c:
        c.execute("DELETE FROM item_alias WHERE org_id = ? AND barcode_or_alias = ?", (org_id, payload.barcode_or_alias.strip()))
        c.execute(
            "INSERT INTO item_alias (org_id, barcode_or_alias, item_name, category, default_shelf_life_days, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (org_id, payload.barcode_or_alias.strip(), payload.item_name.strip(), payload.category.strip(), payload.default_shelf_life_days, now),
        )
    return {"saved": True, "barcode_or_alias": payload.barcode_or_alias.strip(), "item_name": payload.item_name.strip()}


# ---------------------------------------------------------------------------
# SM-05: Inventory & Use-First (Pull List, Expired Write-Off, Rotating Count, Bag Readiness)
# ---------------------------------------------------------------------------

@router.get("/api/assist/inventory/use-first")
def sm05_inventory_use_first(request: Request):
    """SM-05 Inventory & Use-First: today's pull list, expired write-offs, rotating shelf count, bag readiness."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "inventory:read")
    org_id = _org_id(request)
    today = date.today()
    m = _m()

    with m.connect() as c:
        lots = _safe_rows(
            c,
            """SELECT l.id,l.item_name,l.category,l.available_quantity,l.unit,l.storage_location,
                      l.best_by_date,l.use_by_date,l.inspection_status,
                      l.quantity + COALESCE((SELECT SUM(e.delta) FROM sj_inventory_ledger e
                          WHERE e.org_id=l.org_id AND e.lot_id=l.id AND e.reason IN ('allocate','return','write_off')),0) AS remaining_quantity
               FROM sj_inventory_lots l WHERE l.org_id=? AND l.inspection_status!='written_off'""",
            (org_id,),
        )
        core_inv = _safe_rows(c, "SELECT id, name AS item_name, quantity, unit, location FROM inventory WHERE org_id = ?", (org_id,))

    pull_list = []
    expired_items = []
    locations = set()
    stock_by_item: Dict[str, float] = defaultdict(float)

    for lot in lots:
        loc = str(lot.get("storage_location") or "Shelf B").strip()
        locations.add(loc)
        available = float(lot.get("available_quantity") or 0)
        accepted = lot["inspection_status"] == "accepted"
        if accepted and available > 0:
            stock_by_item[str(lot["item_name"]).strip().lower()] += available
        exp = _parse_iso_date(lot.get("use_by_date") or lot.get("best_by_date"))
        if not exp:
            continue
        days_left = (exp - today).days
        if days_left < 0 and float(lot["remaining_quantity"]) > 0:
            expired_items.append({
                "lot_id": lot["id"],
                "item_name": lot["item_name"],
                "available_quantity": 0,
                "remaining_quantity": lot["remaining_quantity"],
                "unit": lot.get("unit") or "units",
                "expired_date": exp.isoformat(),
                "storage_location": loc,
                "write_off_reasons": ["Past use-by date", "Damaged package", "Spoiled / unsafe"],
                "reason": f"Expired {abs(days_left)} day(s) ago — set aside and write off.",
            })
        elif days_left >= 0 and accepted and available > 0:
            put_out_qty = min(int(math.ceil(float(lot["available_quantity"]))), 12)
            pull_list.append({
                "lot_id": lot["id"],
                "item_name": lot["item_name"],
                "available_quantity": lot["available_quantity"],
                "suggested_pull_qty": put_out_qty,
                "unit": lot.get("unit") or "units",
                "expires_on": exp.isoformat(),
                "days_left": days_left,
                "storage_location": loc,
                "reason": f"Expires in {days_left} day(s) — put out {put_out_qty} {lot.get('unit') or 'units'} first.",
            })

    core_stock: Dict[str, float] = defaultdict(float)
    for ci in core_inv:
        core_stock[str(ci.get("item_name") or "").strip().lower()] += float(ci.get("quantity") or 0)
        if ci.get("location"):
            locations.add(str(ci["location"]).strip())
    stock_by_item.update(core_stock)

    pull_list.sort(key=lambda x: x["days_left"])
    sorted_locs = sorted(locations) or ["Shelf A1", "Shelf B2", "Walk-In Fridge", "Freezer 1"]
    week_num = today.isocalendar()[1]
    shelf_to_count = sorted_locs[week_num % len(sorted_locs)]

    # Bag readiness (standard bag staples)
    staples = ["canned soup", "peanut butter", "pasta", "rice", "canned beans"]
    counts = []
    limiting_item = None
    min_bags = 999999
    for st in staples:
        avail = sum(qty for k, qty in stock_by_item.items() if st in k)
        counts.append((st, int(avail)))
        if avail < min_bags:
            min_bags = int(avail)
            limiting_item = st
    if min_bags == 999999 or sum(c for _, c in counts) == 0:
        total_items = int(sum(stock_by_item.values()))
        min_bags = max(0, total_items // 6)
        limiting_item = "peanut butter"

    return {
        "role": role,
        "pull_list": pull_list[:10],
        "expired_items": expired_items,
        "rotating_count": {
            "shelf": shelf_to_count,
            "prompt": f"Count {shelf_to_count} today",
            "reason": f"Weekly stockroom rotation (week {week_num}). Differences ask 'Did this get moved?'",
        },
        "bag_readiness": {
            "standard_bags_possible": min_bags,
            "limiting_item": limiting_item,
            "summary": f"You can build {min_bags} more standard bag{'s' if min_bags != 1 else ''}. You are short on {limiting_item}.",
            "reason": "Calculated from current staple stock on hand.",
        },
    }


# ---------------------------------------------------------------------------
# SM-06: Needs List, Self-Adjusting Targets, Shopping List & Who to Ask
# ---------------------------------------------------------------------------

@router.get("/api/assist/needs/forecast")
def sm06_needs_forecast(request: Request, weeks_of_cover: float = Query(default=3.0, ge=0.5, le=26)):
    """SM-06 Needs List & Buying: self-adjusting targets, sorted shortages, donor suggestions, shopping list."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "inventory:read")
    org_id = _org_id(request)
    m = _m()

    with m.connect() as c:
        needs_rows = _safe_rows(c, "SELECT id, item_name, target_quantity, priority FROM sj_pantry_needs WHERE org_id = ?", (org_id,))
        lots = _safe_rows(c, "SELECT item_name, available_quantity, donor_or_vendor FROM sj_inventory_lots WHERE org_id = ?", (org_id,))
        overrides = {
            str(r["item_name"]).strip().lower(): r
            for r in _safe_rows(c, "SELECT * FROM item_usage_rate WHERE org_id = ?", (org_id,))
        }
        expenses = _safe_rows(c, "SELECT vendor, category, amount, notes FROM sj_expenses WHERE org_id = ?", (org_id,))

    avail_by_item: Dict[str, float] = defaultdict(float)
    donors_by_item: Dict[str, Counter] = defaultdict(Counter)
    for lot in lots:
        iname = str(lot.get("item_name") or "").strip().lower()
        avail_by_item[iname] += float(lot.get("available_quantity") or 0)
        if lot.get("donor_or_vendor"):
            donors_by_item[iname][str(lot["donor_or_vendor"]).strip()] += 1

    avg_unit_cost = 2.50
    if expenses:
        food_ex = [float(e["amount"]) for e in expenses if "food" in str(e.get("category") or "").lower() and float(e.get("amount") or 0) > 0]
        if food_ex:
            avg_unit_cost = round(max(1.25, min(8.0, median(food_ex) / 25.0)), 2)

    needs_out = []
    shopping_list = []
    total_estimated_cost = 0.0

    for n in needs_rows:
        name = str(n["item_name"]).strip()
        key = name.lower()
        ov = overrides.get(key)
        weekly_use = float(ov["avg_weekly_use"]) if ov else max(3.0, round(float(n["target_quantity"] or 15) / 3.0, 1))
        cover = float(ov["weeks_of_cover"]) if ov else weeks_of_cover
        target = float(ov["override_target"]) if (ov and ov.get("override_target") is not None) else round(weekly_use * cover, 1)
        available = round(avail_by_item.get(key, 0.0), 1)
        shortage = max(0.0, round(target - available, 1))
        if shortage <= 0:
            continue  # Items received during the week drop off automatically!
        days_until_out = round((available / max(weekly_use / 7.0, 0.1)), 1)
        top_donors = [
            {"donor_name": dn, "times_given": cnt, "reason": f"{dn} has given {name} {cnt} time{'s' if cnt != 1 else ''}."}
            for dn, cnt in donors_by_item.get(key, Counter()).most_common(3)
        ]
        unit_cost = float(ov["unit_cost_estimate"]) if ov else avg_unit_cost
        est_cost = round(shortage * unit_cost, 2)
        total_estimated_cost = round(total_estimated_cost + est_cost, 2)
        item_entry = {
            "item_name": name,
            "available_quantity": available,
            "target_quantity": target,
            "shortage": shortage,
            "avg_weekly_use": weekly_use,
            "weeks_of_cover": cover,
            "days_until_runout": days_until_out,
            "who_to_ask": top_donors,
            "estimated_cost": est_cost,
            "reason": f"Below {cover:g}-week target ({int(available)} on hand vs {int(target)} target; runs out in ~{int(days_until_out)} days).",
        }
        needs_out.append(item_entry)
        shopping_list.append({
            "item_name": name,
            "qty_to_buy": int(math.ceil(shortage)),
            "estimated_unit_cost": unit_cost,
            "estimated_cost": est_cost,
        })

    needs_out.sort(key=lambda x: x["days_until_runout"])
    return {
        "role": role,
        "weeks_of_cover": weeks_of_cover,
        "needs": needs_out,
        "shopping_list": {
            "items": shopping_list,
            "total_estimated_cost": total_estimated_cost,
            "requires_treasurer_approval": True,
            "reason": "Estimated from past food purchase receipts; treasurer approves before buying.",
        },
    }


@router.post("/api/assist/needs/override")
def sm06_override_target(payload: TargetOverrideIn, request: Request):
    """Director override for weeks of cover or target quantity (SM-06)."""
    ensure_smart_workflow_tables()
    _require_role_perm(request, "needs:write")
    org_id = _org_id(request)
    m = _m()
    now = _now_iso()
    with m.connect() as c:
        existing = c.execute(
            "SELECT * FROM item_usage_rate WHERE org_id = ? AND lower(item_name) = lower(?)",
            (org_id, payload.item_name.strip()),
        ).fetchone()
        if existing:
            c.execute(
                "UPDATE item_usage_rate SET weeks_of_cover = ?, override_target = ?, updated_at = ? WHERE id = ?",
                (
                    payload.weeks_of_cover if payload.weeks_of_cover is not None else existing["weeks_of_cover"],
                    payload.override_target if payload.override_target is not None else existing["override_target"],
                    now,
                    existing["id"],
                ),
            )
        else:
            c.execute(
                "INSERT INTO item_usage_rate (org_id, item_name, avg_weekly_use, weeks_of_cover, override_target, unit_cost_estimate, updated_at) VALUES (?, ?, 5.0, ?, ?, 2.5, ?)",
                (org_id, payload.item_name.strip(), payload.weeks_of_cover or 3.0, payload.override_target, now),
            )
    return {"saved": True, "item_name": payload.item_name.strip()}


# ---------------------------------------------------------------------------
# SM-07: Receipt Guide (Vendor Memory, Funding Default, Duplicate & Unusual-Spend Checks)
# ---------------------------------------------------------------------------

@router.post("/api/assist/receipts/suggest")
def sm07_receipt_suggest(payload: ReceiptSuggestIn, request: Request):
    """SM-07 Receipt Guide: vendor category/funding memory, duplicate check, and unusual-spend check."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "expenses:read")
    org_id = _org_id(request)
    vendor = payload.vendor_name.strip()
    exp_date = (payload.expense_date or date.today().isoformat())[:10]
    m = _m()

    with m.connect() as c:
        vmap = _safe_rows(c, "SELECT * FROM vendor_category_map WHERE org_id = ?", (org_id,))
        expenses = _safe_rows(c, "SELECT id, vendor, category, amount, expense_date, funding_source FROM sj_expenses WHERE org_id = ? ORDER BY id DESC LIMIT 100", (org_id,))

    # 1. Vendor memory
    suggested_category = payload.category.strip() or "Food Purchases"
    suggested_funding = "General Fund"
    memory_reason = "Default category for pantry purchases (you can change it)."
    if vendor:
        hit = next((v for v in vmap if v["vendor_name"].strip().lower() == vendor.lower()), None)
        if not hit:
            past = [e for e in expenses if str(e.get("vendor") or "").strip().lower() == vendor.lower()]
            if past:
                suggested_category = str(past[0].get("category") or "Food Purchases")
                suggested_funding = str(past[0].get("funding_source") or "General Fund")
                memory_reason = f"{vendor} mapped to {suggested_category} because it did last time."
        else:
            suggested_category = hit["category"]
            suggested_funding = hit["funding_source"]
            memory_reason = f"{vendor} mapped to {suggested_category} because it did last time."
        if "fuel" in suggested_category.lower() or "gas" in vendor.lower() or "chevron" in vendor.lower() or "shell" in vendor.lower():
            suggested_category = "Fuel & Delivery"
            suggested_funding = "Delivery Fuel Grant"
            memory_reason = f"Matched {vendor} to Fuel & Delivery (Delivery Fuel Grant)."

    # 2. Checks shown as questions (never blocking)
    checks: List[Dict[str, Any]] = []
    if vendor and payload.amount > 0:
        dup = next(
            (
                e for e in expenses
                if str(e.get("vendor") or "").strip().lower() == vendor.lower()
                and abs(float(e.get("amount") or 0) - float(payload.amount)) < 0.01
                and str(e.get("expense_date") or "")[:10] == exp_date
            ),
            None,
        )
        if dup:
            checks.append({
                "type": "duplicate",
                "question": "This looks like a receipt you already saved. Save anyway?",
                "reason": f"Matches expense #{dup['id']} for ${payload.amount:.2f} at {vendor} on {exp_date}.",
            })

    if payload.amount > 0:
        same_cat = [float(e["amount"]) for e in expenses if str(e.get("category") or "").strip().lower() == suggested_category.lower() and float(e.get("amount") or 0) > 0]
        if len(same_cat) >= 2:
            med = median(same_cat)
            if payload.amount >= med * 1.8:
                checks.append({
                    "type": "unusual_spend",
                    "question": f"{suggested_category} is about double the usual (${med:.2f}). Does ${payload.amount:.2f} look right?",
                    "reason": f"Median past {suggested_category} receipt is ${med:.2f}.",
                })

    return {
        "role": role,
        "vendor_name": vendor,
        "suggested_category": suggested_category,
        "suggested_funding_source": suggested_funding,
        "reason": memory_reason,
        "checks": checks,
    }


# ---------------------------------------------------------------------------
# SM-08: Report Guide (Period/Partner Prefill, Completeness Check, Template Change Explanation)
# ---------------------------------------------------------------------------

@router.get("/api/assist/reports/guide")
def sm08_report_guide(request: Request, partner: str = Query(default="Feeding America", max_length=120)):
    """SM-08 Report Guide: prefilled period, completeness check with fix list, template-only change explanation."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "reports:read")
    org_id = _org_id(request)
    today = date.today()
    this_month_prefix = today.strftime("%Y-%m")
    prev_month_date = (today.replace(day=1) - timedelta(days=1))
    prev_month_prefix = prev_month_date.strftime("%Y-%m")
    m = _m()

    with m.connect() as c:
        hhs = _safe_rows(c, "SELECT id, primary_contact, zip_code, county FROM sj_households WHERE org_id = ?", (org_id,))
        visits = _safe_rows(c, "SELECT household_id, visit_date, individuals_served FROM sj_visits WHERE org_id = ?", (org_id,))

    missing_zip = [
        {"household_id": h["id"], "name": h["primary_contact"], "issue": "Missing 5-digit ZIP code"}
        for h in hhs
        if not re.match(r"^\d{5}", str(h.get("zip_code") or "").strip())
    ]

    this_visits = [v for v in visits if str(v.get("visit_date") or "").startswith(this_month_prefix)]
    prev_visits = [v for v in visits if str(v.get("visit_date") or "").startswith(prev_month_prefix)]
    this_hh_count = len({v["household_id"] for v in this_visits})
    prev_hh_count = len({v["household_id"] for v in prev_visits})
    this_ind_count = sum(int(v.get("individuals_served") or 0) for v in this_visits)

    if prev_hh_count > 0:
        pct = round(((this_hh_count - prev_hh_count) / prev_hh_count) * 100)
        direction = "up" if pct >= 0 else "down"
        change_explanation = f"Households are {direction} {abs(pct)}% from {prev_month_date.strftime('%B')} ({this_hh_count} vs {prev_hh_count})."
    elif this_hh_count > 0:
        change_explanation = f"{this_hh_count} household(s) ({this_ind_count} people) served so far in {today.strftime('%B')}."
    else:
        change_explanation = f"No visits recorded yet for {today.strftime('%B')} — totals match your live records."

    next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    deadline_date = (next_month + timedelta(days=4)).isoformat()

    return {
        "role": role,
        "period": this_month_prefix,
        "month_label": today.strftime("%B %Y"),
        "partner": partner,
        "ready_prompt": f"{today.strftime('%B')} report for {partner} is ready to make.",
        "completeness": {
            "missing_zip_count": len(missing_zip),
            "missing_zip_households": missing_zip[:10],
            "prompt": f"{len(missing_zip)} household{'s are' if len(missing_zip) != 1 else ' is'} missing a ZIP code. Fix now?" if missing_zip else "All households have valid ZIP codes.",
        },
        "change_explanation": change_explanation,
        "template_built_no_external_ai": True,
        "deadline": {
            "partner": partner,
            "due_date": deadline_date,
            "days_remaining": max(0, (date.fromisoformat(deadline_date) - today).days),
        },
        "totals": {
            "households_this_month": this_hh_count,
            "individuals_this_month": this_ind_count,
            "visits_this_month": len(this_visits),
        },
    }


# ---------------------------------------------------------------------------
# SM-09: Contacts Guide (Context-Aware Suggestions, Draft Templates, Housekeeping)
# ---------------------------------------------------------------------------

@router.get("/api/assist/contacts/suggest")
def sm09_contacts_suggest(
    request: Request,
    item: str = Query(default="", max_length=120),
    q: str = Query(default="", max_length=120),
):
    """SM-09 Contacts Guide: context-aware donor/supplier contacts, human-edited draft, housekeeping."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "contacts:read")
    org_id = _org_id(request)
    m = _m()
    today = date.today()

    with m.connect() as c:
        contacts = _safe_rows(c, "SELECT id, organization_name, contact_name, category, phone, email, notes, updated_at FROM sj_contacts WHERE org_id = ? ORDER BY organization_name ASC", (org_id,))
        lots = _safe_rows(c, "SELECT donor_or_vendor, item_name, received_date FROM sj_inventory_lots WHERE org_id = ?", (org_id,))

    item_lower = item.strip().lower()
    donor_hits: Counter = Counter()
    for lot in lots:
        if item_lower and item_lower in str(lot.get("item_name") or "").lower():
            if lot.get("donor_or_vendor"):
                donor_hits[str(lot["donor_or_vendor"]).strip()] += 1

    suggested = []
    for ct in contacts:
        org_name = str(ct.get("organization_name") or "")
        if q.strip() and q.strip().lower() not in (org_name + " " + str(ct.get("contact_name") or "") + " " + str(ct.get("category") or "")).lower():
            continue
        times = sum(cnt for dn, cnt in donor_hits.items() if dn.lower() in org_name.lower() or org_name.lower() in dn.lower())
        draft_msg = (
            f"Hello {ct.get('contact_name') or org_name}, St. Joseph's Food Pantry is running low on {item.strip()} this week. "
            f"If you have any extra to share, we would be grateful!"
            if item.strip()
            else f"Hello {ct.get('contact_name') or org_name}, thank you for supporting St. Joseph's Food Pantry in Big Bear!"
        )
        suggested.append({
            **ct,
            "times_given_item": times,
            "reason": (
                f"{org_name} has given {item.strip()} {times} time{'s' if times != 1 else ''}."
                if times > 0
                else f"Category: {ct.get('category') or 'Community Partner'}."
            ),
            "draft_message": draft_msg,
            "auto_send": False,
        })
    suggested.sort(key=lambda x: (-x["times_given_item"], x["organization_name"]))

    # Housekeeping: duplicate orgs & stale contacts (12+ months)
    duplicate_orgs = []
    for i in range(len(contacts)):
        for j in range(i + 1, len(contacts)):
            a = str(contacts[i].get("organization_name") or "")
            b = str(contacts[j].get("organization_name") or "")
            if a and b and difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.82:
                duplicate_orgs.append({
                    "contact_a_id": contacts[i]["id"],
                    "contact_b_id": contacts[j]["id"],
                    "question": f"'{a}' and '{b}' look the same. Combine?",
                    "auto_merge": False,
                })

    stale_contacts = []
    for ct in contacts:
        dt = _parse_iso_date(ct.get("updated_at"))
        if dt and (today - dt).days >= 365:
            stale_contacts.append({
                "contact_id": ct["id"],
                "organization_name": ct["organization_name"],
                "question": f"No contact with {ct['organization_name']} in 12 months. Still current?",
            })

    return {
        "role": role,
        "item_context": item.strip(),
        "suggested_contacts": suggested[:10],
        "housekeeping": {
            "duplicate_orgs": duplicate_orgs[:5],
            "stale_contacts": stale_contacts[:5],
        },
    }


# ---------------------------------------------------------------------------
# SM-10: Bags & Distribution Planning (Weekday Forecast with Range, Bag Mix, Holiday Countdown)
# ---------------------------------------------------------------------------

@router.get("/api/assist/bags/forecast")
def sm10_bags_forecast(request: Request, target_date: Optional[str] = None):
    """SM-10 Bags & Distribution Planning: weekday median forecast with range, bag mix, holiday countdown."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "inventory:read")
    org_id = _org_id(request)
    tdate = _parse_iso_date(target_date) or (date.today() + timedelta(days=1))
    wd = tdate.weekday()
    wd_name = WEEKDAY_NAMES[wd]
    m = _m()

    with m.connect() as c:
        visits = _safe_rows(c, "SELECT visit_date, individuals_served FROM sj_visits WHERE org_id = ?", (org_id,))
        holidays = _safe_rows(c, "SELECT id, name, event_date, target_packages FROM sj_holiday_events WHERE org_id = ? ORDER BY event_date ASC", (org_id,))
        batches = _safe_rows(c, "SELECT package_type, remaining_qty, holiday_event_id FROM sj_package_batches WHERE org_id = ?", (org_id,))

    by_day: Dict[str, int] = Counter()
    sizes: List[int] = []
    for v in visits:
        dt = _parse_iso_date(v.get("visit_date"))
        if dt and dt.weekday() == wd:
            by_day[dt.isoformat()] += 1
        if v.get("individuals_served"):
            sizes.append(int(v["individuals_served"]))

    counts = list(by_day.values())[-6:]
    if counts:
        expected = int(round(median(counts)))
        low = max(1, int(min(counts)))
        high = max(expected + 2, int(max(counts)))
        sample_note = f"based on the last {len(counts)} similar {wd_name}s"
    else:
        expected = 24
        low, high = 20, 28
        sample_note = "starting estimate (adjusts automatically as visits are logged)"

    recommended_bags = int(math.ceil(expected * 1.1))

    # Bag mix from recent household sizes
    total_s = max(len(sizes), 1)
    small_pct = sum(1 for s in sizes if s <= 2) / total_s if sizes else 0.30
    med_pct = sum(1 for s in sizes if 3 <= s <= 4) / total_s if sizes else 0.50
    large_pct = max(0.0, 1.0 - small_pct - med_pct) if sizes else 0.20
    bag_mix = {
        "small": int(round(recommended_bags * small_pct)),
        "medium": int(round(recommended_bags * med_pct)),
        "large": max(0, recommended_bags - int(round(recommended_bags * small_pct)) - int(round(recommended_bags * med_pct))),
    }

    holiday_forecasts = []
    for h in holidays:
        ed = _parse_iso_date(h.get("event_date"))
        if ed and ed >= date.today():
            built = sum(int(b.get("remaining_qty") or 0) for b in batches if b.get("holiday_event_id") == h["id"])
            target_p = int(h.get("target_packages") or 40)
            holiday_forecasts.append({
                "holiday_id": h["id"],
                "name": h["name"],
                "event_date": h["event_date"],
                "days_until": (ed - date.today()).days,
                "target_packages": target_p,
                "built_packages": built,
                "still_needed": max(0, target_p - built),
            })

    return {
        "role": role,
        "target_date": tdate.isoformat(),
        "weekday": wd_name,
        "expected_households": expected,
        "range": {"low": low, "high": high},
        "recommended_bags": recommended_bags,
        "headline": f"For {wd_name}, expect about {expected} households ({low}–{high}), {sample_note}. Build {recommended_bags} bags.",
        "bag_mix": bag_mix,
        "holiday_forecasts": holiday_forecasts,
    }


# ---------------------------------------------------------------------------
# SM-12: Delivery & Volunteer Matching (Consented Candidates, Fair Driver Ranking, Route Grouping)
# ---------------------------------------------------------------------------

@router.get("/api/assist/deliveries/match")
def sm12_delivery_match(request: Request):
    """SM-12 Delivery & Volunteer Matching: consented candidates, driver ranking, ZIP/street route groups."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "deliveries:assign")
    org_id = _org_id(request)
    m = _m()

    with m.connect() as c:
        deliveries = _safe_rows(c, "SELECT id, household_id, delivery_address, assigned_volunteer, package_quantity, status FROM sj_deliveries WHERE org_id = ?", (org_id,))
        auths = _safe_rows(c, "SELECT household_id, representative_name FROM sj_neighbor_authorizations WHERE org_id = ? AND active = 1", (org_id,))
        hhs = {int(h["id"]): h for h in _safe_rows(c, "SELECT id, primary_contact, zip_code FROM sj_households WHERE org_id = ?", (org_id,))}
        volunteers = _safe_rows(c, "SELECT id, name, role, phone, availability FROM volunteers WHERE org_id = ?", (org_id,))

    # Fair driver ranking by least-recent / fewest deliveries
    driver_loads: Counter = Counter(str(d.get("assigned_volunteer") or "").strip() for d in deliveries if d.get("assigned_volunteer"))
    ranked_drivers = []
    for v in volunteers:
        vname = str(v.get("name") or "").strip()
        if not vname:
            continue
        load = driver_loads.get(vname, 0)
        ranked_drivers.append({
            "volunteer_id": v["id"],
            "name": vname,
            "availability": v.get("availability") or "Available",
            "recent_deliveries": load,
            "reason": f"Available; {load} recent delivery stop(s) (ranked to share driving fairly).",
        })
    ranked_drivers.sort(key=lambda x: (x["recent_deliveries"], x["name"]))

    # Route grouping by ZIP / street for unassigned deliveries
    routes: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for d in deliveries:
        if d.get("status") != "waiting_for_assignment":
            continue
        hh = hhs.get(int(d["household_id"]), {})
        z = str(hh.get("zip_code") or "92315")
        routes[z].append({
            "delivery_id": d["id"],
            "household_id": d["household_id"],
            "delivery_address": d["delivery_address"],
            "package_quantity": d["package_quantity"],
            "zip_code": z,
        })

    route_groups = [
        {
            "zip_code": z,
            "stop_count": len(stops),
            "stops": stops,
            "suggested_driver": ranked_drivers[idx % len(ranked_drivers)]["name"] if ranked_drivers else "Assign driver",
            "requires_director_confirmation": True,
        }
        for idx, (z, stops) in enumerate(sorted(routes.items()))
    ]

    # Delivery candidates: ONLY households with prior helper authorization/consent
    candidates = []
    for a in auths:
        hh = hhs.get(int(a["household_id"]))
        if hh:
            candidates.append({
                "household_id": hh["id"],
                "name": hh["primary_contact"],
                "zip_code": hh["zip_code"],
                "usual_helper": a["representative_name"],
                "reason": "Offered as delivery candidate because household has an active helper authorization on file.",
            })

    return {
        "role": role,
        "delivery_candidates": candidates,
        "ranked_drivers": ranked_drivers[:8],
        "route_groups": route_groups,
    }


# ---------------------------------------------------------------------------
# SM-13: Suggestion Quality Dashboard (Acceptance/Change/Dismiss Rates, Tap Budget, Help Use)
# ---------------------------------------------------------------------------

@router.get("/api/assist/quality")
def sm13_quality_dashboard(request: Request):
    """SM-13 Suggestion Quality Dashboard: per-rule acceptance/change/dismiss rates & tap budget tracking."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "home:read")
    org_id = _org_id(request)
    m = _m()

    with m.connect() as c:
        _seed_default_rules(c, org_id)
        rules = _safe_rows(c, "SELECT rule_id, title, task, tier, enabled, shadow_mode FROM assist_rule_config WHERE org_id = ?", (org_id,))
        events = _safe_rows(c, "SELECT rule_id, action FROM assist_event WHERE org_id = ?", (org_id,))
        telemetry = _safe_rows(c, "SELECT flow_name, taps, duration_ms, completed, practiced, help_used, screen_name FROM flow_telemetry WHERE org_id = ?", (org_id,))

    counts: Dict[str, Counter] = defaultdict(Counter)
    for ev in events:
        counts[ev["rule_id"]][ev["action"]] += 1

    rule_metrics = []
    for r in rules:
        rid = r["rule_id"]
        c_map = counts.get(rid, Counter())
        shown = c_map.get("shown", 0) + c_map.get("shadow_shown", 0)
        accepted = c_map.get("accepted", 0)
        changed = c_map.get("changed", 0)
        dismissed = c_map.get("dismissed", 0)
        decided = accepted + changed + dismissed
        accept_rate = round((accepted / decided) * 100, 1) if decided > 0 else None
        change_rate = round((changed / decided) * 100, 1) if decided > 0 else None
        needs_tuning = bool(decided >= 5 and accept_rate is not None and accept_rate < 80.0)
        rule_metrics.append({
            "rule_id": rid,
            "title": r["title"],
            "task": r["task"],
            "tier": r["tier"],
            "enabled": bool(r["enabled"]),
            "shadow_mode": bool(r["shadow_mode"]),
            "shown": shown,
            "accepted": accepted,
            "changed": changed,
            "dismissed": dismissed,
            "acceptance_rate_pct": accept_rate,
            "change_rate_pct": change_rate,
            "flagged_for_tuning": needs_tuning,
        })

    # Flow telemetry vs tap budget
    by_flow: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    help_by_screen: Counter = Counter()
    for t in telemetry:
        if not t.get("practiced"):
            by_flow[t["flow_name"]].append(t)
        if t.get("help_used"):
            help_by_screen[t.get("screen_name") or t["flow_name"]] += 1

    flow_summary = []
    for fkey, budget in TAP_BUDGETS.items():
        samples = [s for s in by_flow.get(fkey, []) if s.get("completed")]
        med_taps = round(median([int(s["taps"]) for s in samples]), 1) if samples else None
        med_sec = round(median([int(s["duration_ms"]) / 1000.0 for s in samples]), 1) if samples else None
        flow_summary.append({
            "flow_name": fkey,
            "label": budget["label"],
            "target_taps": budget["target_taps"],
            "target_seconds": budget["target_seconds"],
            "samples": len(samples),
            "median_taps": med_taps,
            "median_seconds": med_sec,
            "meets_budget": (med_taps <= budget["target_taps"]) if med_taps is not None else None,
        })

    return {
        "role": role,
        "shadow_promotion_threshold_pct": 80.0,
        "rules": rule_metrics,
        "flows": flow_summary,
        "help_button_use_by_screen": dict(help_by_screen),
    }


# ---------------------------------------------------------------------------
# Bulk Copy/Paste Serial & Barcode Codes from Shop Donations (e.g., Stater Bros.)
# ---------------------------------------------------------------------------


@router.post("/api/assist/donations/parse-codes")
def parse_pasted_shop_codes(payload: PasteCodesIn, request: Request):
    """Parse pasted serial/UPC/SKU codes from store donations (e.g., Stater Bros.) and match remembered aliases."""
    ensure_smart_workflow_tables()
    _require_role_perm(request, "inventory:write")
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        aliases = {
            str(r["barcode_or_alias"]).strip().lower(): dict(r)
            for r in _safe_rows(c, "SELECT barcode_or_alias, item_name, category, default_shelf_life_days FROM item_alias WHERE org_id = ?", (org_id,))
        }

    parsed = []
    for raw_line in payload.raw_codes.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Support: "012345678905", "012345678905 x 6", "012345678905, Cheerios Cereal, 4", or tab-separated
        parts = [p.strip() for p in re.split(r"[\t,;|]+", line) if p.strip()]
        code = ""
        item_name = ""
        qty = 1
        if len(parts) == 1:
            m_qty = re.match(r"^([A-Za-z0-9\-_.]+)\s*(?:x|\*|\s+)\s*(\d+)$", parts[0], re.I)
            if m_qty:
                code = m_qty.group(1)
                qty = max(1, int(m_qty.group(2)))
            else:
                code = parts[0]
        elif len(parts) == 2:
            code = parts[0]
            if parts[1].isdigit():
                qty = max(1, int(parts[1]))
            else:
                item_name = parts[1]
        else:
            code = parts[0]
            if parts[1].isdigit():
                qty = max(1, int(parts[1]))
                item_name = parts[2]
            else:
                item_name = parts[1]
                if parts[2].isdigit():
                    qty = max(1, int(parts[2]))

        hit = aliases.get(code.lower())
        matched = bool(hit)
        resolved_name = item_name or (hit["item_name"] if hit else "")
        category = hit["category"] if hit else "General"
        parsed.append({
            "code": code,
            "matched": matched,
            "item_name": resolved_name,
            "category": category,
            "quantity": qty,
            "unit": "units",
            "storage_location": DEFAULT_STORAGE_BY_CATEGORY.get(category.lower(), "Main Pantry"),
        })

    return {
        "donor_name": payload.donor_name.strip() or "Stater Bros.",
        "total_lines": len(parsed),
        "matched_count": sum(1 for x in parsed if x["matched"]),
        "unknown_count": sum(1 for x in parsed if not x["matched"]),
        "items": parsed,
    }


@router.post("/api/assist/donations/commit-codes")
def commit_pasted_shop_codes(payload: CommitCodesIn, request: Request):
    """Save confirmed shop-code donation items to inventory & lots and remember every code for next time."""
    ensure_smart_workflow_tables()
    _require_role_perm(request, "inventory:write")
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    today_str = date.today().isoformat()
    donor = payload.donor_name.strip() or "Stater Bros."
    m = _m()
    saved_count = 0
    remembered_codes = 0

    with m.connect() as c:
        for it in payload.items:
            nm = it.item_name.strip()
            cat = it.category.strip() or "General"
            loc = it.storage_location.strip() or "Main Pantry"
            qty = float(it.quantity)
            unit = it.unit.strip() or "units"
            code = it.code.strip()

            c.execute(
                """
                INSERT INTO sj_inventory_lots
                (org_id, source_type, donor_or_vendor, item_name, category, quantity, available_quantity, unit, lot_number, storage_location, received_date, inspection_status, recorded_by, created_at)
                VALUES (?, 'donated', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'accepted', ?, ?)
                """,
                (org_id, donor, nm, cat, qty, qty, unit, code, loc, today_str, actor, now),
            )
            existing_inv = c.execute(
                "SELECT id, quantity FROM inventory WHERE org_id = ? AND lower(name) = lower(?)",
                (org_id, nm),
            ).fetchone()
            if existing_inv:
                c.execute(
                    "UPDATE inventory SET quantity = quantity + ?, updated_at = ? WHERE id = ?",
                    (qty, now, existing_inv["id"]),
                )
            else:
                c.execute(
                    "INSERT INTO inventory(name, category, quantity, unit, reorder_at, location, updated_at, org_id) VALUES (?, ?, ?, ?, 5, ?, ?, ?)",
                    (nm, cat, qty, unit, loc, now, org_id),
                )
            saved_count += 1

            if code:
                c.execute("DELETE FROM item_alias WHERE org_id = ? AND barcode_or_alias = ?", (org_id, code))
                c.execute(
                    "INSERT INTO item_alias (org_id, barcode_or_alias, item_name, category, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (org_id, code, nm, cat, now),
                )
                remembered_codes += 1

        _audit(c, org_id, actor, "commit_shop_codes", "sj_inventory_lots", donor, f"Saved {saved_count} items ({remembered_codes} codes remembered)")

    return {
        "saved_items": saved_count,
        "remembered_codes": remembered_codes,
        "donor_name": donor,
    }


# ---------------------------------------------------------------------------
# Monthly Restock Order (Always-In-Stock Staples, Ordered Once a Month)
# ---------------------------------------------------------------------------


@router.get("/api/assist/inventory/monthly-order")
def get_monthly_restock_order(request: Request):
    """Build the once-a-month restock order for items St. Joseph's always keeps in stock."""
    ensure_smart_workflow_tables()
    role = _require_role_perm(request, "inventory:read")
    org_id = _org_id(request)
    month_str = date.today().strftime("%Y-%m")
    m = _m()
    with m.connect() as c:
        inv = _safe_rows(c, "SELECT id, name, category, quantity, unit, reorder_at FROM inventory WHERE org_id = ? ORDER BY name ASC", (org_id,))
        needs = _safe_rows(c, "SELECT item_name, target_quantity, priority FROM sj_pantry_needs WHERE org_id = ?", (org_id,))

    by_name: Dict[str, Dict[str, Any]] = {}
    for row in inv:
        key = str(row["name"]).strip().lower()
        qty = float(row.get("quantity") or 0)
        reord = float(row.get("reorder_at") or 10)
        monthly_target = max(reord * 2.0, 20.0)
        by_name[key] = {
            "item_name": row["name"],
            "category": row.get("category") or "General",
            "on_hand": qty,
            "monthly_target": monthly_target,
            "order_qty": max(0, int(math.ceil(monthly_target - qty))),
            "unit": row.get("unit") or "units",
        }
    for n in needs:
        key = str(n["item_name"]).strip().lower()
        target = float(n.get("target_quantity") or 20)
        if key in by_name:
            by_name[key]["monthly_target"] = max(by_name[key]["monthly_target"], target)
            by_name[key]["order_qty"] = max(0, int(math.ceil(by_name[key]["monthly_target"] - by_name[key]["on_hand"])))
        else:
            by_name[key] = {
                "item_name": n["item_name"],
                "category": "Staple",
                "on_hand": 0,
                "monthly_target": target,
                "order_qty": max(1, int(math.ceil(target))),
                "unit": "units",
            }

    order_items = [v for v in by_name.values() if v["order_qty"] > 0]
    order_items.sort(key=lambda x: (-x["order_qty"], x["item_name"]))
    return {
        "role": role,
        "order_month": month_str,
        "month_label": date.today().strftime("%B %Y"),
        "items": order_items,
    }


@router.post("/api/assist/inventory/monthly-order")
def confirm_monthly_restock_order(payload: MonthlyOrderConfirmIn, request: Request):
    """Log the confirmed monthly restock order for St. Joseph's staples."""
    ensure_smart_workflow_tables()
    _require_role_perm(request, "inventory:write")
    org_id = _org_id(request)
    actor = _actor(request)
    month_str = (payload.order_month or date.today().strftime("%Y-%m"))[:7]
    m = _m()
    with m.connect() as c:
        _audit(
            c,
            org_id,
            actor,
            "monthly_restock_order",
            "inventory",
            month_str,
            f"Vendor: {payload.vendor_name}; {len(payload.items)} item(s) ordered",
        )
    return {
        "confirmed": True,
        "order_month": month_str,
        "vendor_name": payload.vendor_name,
        "item_count": len(payload.items),
    }
