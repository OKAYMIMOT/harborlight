"""St. Joseph's Food Pantry — Canonical Operations Module (PR-01 through PR-21).

Implements the complete St. Joseph's Food Pantry daily operating system on top of
Harborlight's canonical SQLite database and security controls without duplicating
or breaking existing endpoints.
"""
from __future__ import annotations

import base64
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/st-josephs", tags=["st-josephs-pantry"])

# ---------------------------------------------------------------------------
# PR-01: 8-Role RBAC & Permission Matrix
# ---------------------------------------------------------------------------

ROLE_ALIASES: Dict[str, str] = {
    "admin": "director",
    "director_admin": "director",
    "staff": "intake_staff",
    "intake_volunteer": "intake_staff",
    "warehouse_volunteer": "inventory_staff",
    "volunteer": "distribution_volunteer",
    "driver": "delivery_volunteer",
    "delivery_driver": "delivery_volunteer",
    "treasurer": "finance_staff",
    "finance_reporting": "finance_staff",
    "board_readonly": "partner_auditor",
    "readonly_auditor": "partner_auditor",
}

ROLE_PERMISSIONS: Dict[str, set[str]] = {
    "director": {
        "rbac:manage", "pii:read", "households:read", "households:write", "eligibility:read", "eligibility:write",
        "visits:write", "neighbor:write", "deliveries:assign", "deliveries:view_all", "deliveries:update",
        "inventory:read", "inventory:write", "packages:write", "needs:write", "holidays:write",
        "reports:read", "reports:export", "expenses:read", "expenses:write", "contacts:read", "contacts:write",
        "ai:draft", "home:read",
    },
    "intake_staff": {
        "households:read", "households:write", "eligibility:read", "eligibility:write",
        "visits:write", "neighbor:write", "inventory:read", "inventory:write", "packages:write",
        "deliveries:update", "reports:read", "contacts:read", "home:read",
    },
    "inventory_staff": {
        "inventory:read", "inventory:write", "packages:write", "needs:write", "holidays:write",
        "contacts:read", "ai:draft", "home:read",
    },
    "distribution_volunteer": {
        "households:read", "visits:write", "neighbor:write", "inventory:read", "packages:write",
        "ai:draft", "home:read",
    },
    "delivery_volunteer": {
        "deliveries:view_assigned", "deliveries:update", "home:read",
    },
    "volunteer_coordinator": {
        "holidays:write", "contacts:read", "home:read",
    },
    "finance_staff": {
        "expenses:read", "expenses:write", "reports:read", "reports:export",
        "inventory:read", "contacts:read", "contacts:write", "ai:draft", "home:read",
    },
    "partner_auditor": {
        "reports:read", "home:read",
    },
}

ZIP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\s-]{1,14}$")


def _m():
    import main as m
    return m


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pantry_local_date(stamp=None):
    from zoneinfo import ZoneInfo

    utc_time = datetime.fromisoformat(stamp) if stamp else datetime.now(timezone.utc)
    return utc_time.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()


def _org_id(request: Request) -> int:
    m = _m()
    org = m._current_org_id.get()
    return int(org) if org is not None else int(m.DEFAULT_ORG_ID)


def _actor(request: Request) -> str:
    u = getattr(request.state, "user", None)
    if isinstance(u, dict) and u.get("email"):
        return str(u["email"])
    return request.headers.get("X-Actor", "director@stjosephs.local")


def get_user_pantry_role(email: str, core_role: str = "staff", org_id: int | None = None) -> str:
    """Resolve the canonical St. Joseph's pantry role for a user from sj_role_assignments or core role."""
    core_clean = str(core_role or "").strip().lower()
    if core_clean == "admin":
        return "director"
    email_clean = str(email or "").strip().lower()
    if email_clean:
        try:
            m = _m()
            oid = int(org_id) if org_id is not None else int(m._current_org_id.get() or m.DEFAULT_ORG_ID)
            with m.connect() as c:
                row = c.execute(
                    "SELECT role FROM sj_role_assignments WHERE org_id=? AND lower(user_email)=lower(?) ORDER BY updated_at DESC LIMIT 1",
                    (oid, email_clean),
                ).fetchone()
                if row and row["role"]:
                    r = str(row["role"]).strip().lower()
                    return ROLE_ALIASES.get(r, r)
        except Exception:
            pass
    return ROLE_ALIASES.get(core_clean, core_clean or "distribution_volunteer")


def _driver_user_id(request: Request) -> Optional[int]:
    u = getattr(request.state, "user", None)
    if isinstance(u, dict):
        uid = u.get("uid") or u.get("id") or u.get("user_id")
        if uid is not None and int(uid) > 0:
            return int(uid)
    return None


def _resolve_driver_user_id(conn, org_id: int, assigned_volunteer: str, explicit_user_id: Optional[int] = None) -> Optional[int]:
    if explicit_user_id is not None and int(explicit_user_id) > 0:
        return int(explicit_user_id)
    val = str(assigned_volunteer or "").strip().lower()
    if not val:
        return None
    try:
        row = conn.execute(
            "SELECT id FROM users WHERE org_id=? AND lower(email)=lower(?) LIMIT 1",
            (org_id, val),
        ).fetchone()
        if row and row["id"]:
            return int(row["id"])
    except Exception:
        pass
    return None


def _delivery_matches_driver(row: Dict[str, Any], user_id: Optional[int], actor_email: str) -> bool:
    """Match deliveries strictly by stable user ID when present; legacy fallback uses exact email only (never display name)."""
    row_uid = row.get("assigned_driver_user_id")
    if row_uid is not None and str(row_uid).strip() != "":
        try:
            return user_id is not None and int(row_uid) == int(user_id)
        except Exception:
            return False
    assigned = str(row.get("assigned_volunteer") or "").strip().lower()
    actor_clean = str(actor_email or "").strip().lower()
    return bool(assigned and actor_clean and assigned == actor_clean)


def _driver_identities(conn, org_id: int, actor: str) -> set[str]:
    """Return exact lowercase email identifier for a delivery driver (never ambiguous display names)."""
    return {actor.strip().lower()} if actor and actor.strip() else set()


def _resolve_role(request: Request) -> str:
    u = getattr(request.state, "user", None)
    m = _m()
    header_role = request.headers.get("X-StJosephs-Role", "").strip().lower()
    # Allow explicit X-StJosephs-Role header in local/test mode or for admins; non-admin users cannot escalate via header.
    if header_role and (m.AUTH_DISABLED or not isinstance(u, dict) or str(u.get("role", "")).lower() == "admin"):
        return ROLE_ALIASES.get(header_role, header_role)
    if isinstance(u, dict) and u.get("role"):
        return get_user_pantry_role(str(u.get("email", "")), str(u.get("role", "")), u.get("org_id"))
    if m.AUTH_DISABLED:
        return "director"
    return ""


def _require_permission(request: Request, permission: str) -> str:
    role = _resolve_role(request)
    if not role or role not in ROLE_PERMISSIONS:
        raise HTTPException(403, f"Unauthorized role for permission '{permission}'.")
    if permission not in ROLE_PERMISSIONS[role]:
        raise HTTPException(403, f"Role '{role}' is not permitted to perform '{permission}'.")
    return role


def _audit(conn, org_id: int, actor: str, action: str, target_type: str, target_id: str, detail: str = "") -> None:
    conn.execute(
        """
        INSERT INTO sj_audit_log (org_id, actor, action, target_type, target_id, detail, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (org_id, actor, action, target_type, str(target_id), detail, _now_iso()),
    )


_SJ_MEM: dict[str, list[dict[str, Any]]] = {
    "package_batches": [],
    "holidays": [],
    "expenses": [],
    "contacts": [],
    "deliveries": [],
    "catalog": [],
    "lots": [],
    "needs": [],
}


SJ_TENANT_TABLES = (
    "sj_audit_log",
    "sj_role_assignments",
    "sj_households",
    "sj_visits",
    "sj_eligibility_reviews",
    "sj_neighbor_authorizations",
    "sj_deliveries",
    "sj_inventory_lots",
    "sj_inventory_ledger",
    "sj_package_templates",
    "sj_package_batches",
    "sj_pantry_needs",
    "sj_holiday_events",
    "sj_expenses",
    "sj_contacts",
    "sj_partner_exports",
    "sj_camera_catalog",
    "sj_rotating_bag_plans",
    "org_safeguard_settings",
    "sj_idempotency_keys",
    "sj_void_corrections",
    "sj_expense_change_requests",
    "sj_eod_closeouts",
    "csv_import_batches",
)

def ensure_st_josephs_tables() -> None:
    """Create canonical St. Joseph's Food Pantry tables safely (SQLite + PostgreSQL idempotent)."""
    m = _m()
    if m.APP_ENV == "production":
        # Schema ownership belongs to the migration role, not the HTTP runtime.
        return
    ddl = """
            CREATE TABLE IF NOT EXISTS sj_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_id TEXT NOT NULL,
                detail TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_role_assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                user_email TEXT NOT NULL,
                role TEXT NOT NULL,
                assigned_by TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(org_id, user_email)
            );

            CREATE TABLE IF NOT EXISTS sj_households (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                primary_contact TEXT NOT NULL,
                county TEXT NOT NULL,
                zip_code TEXT NOT NULL,
                contact_info TEXT DEFAULT '',
                household_size INTEGER NOT NULL DEFAULT 1,
                intake_date TEXT NOT NULL,
                eligibility_status TEXT NOT NULL DEFAULT 'awaiting_review',
                notes TEXT DEFAULT '',
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                household_id INTEGER NOT NULL,
                visit_date TEXT NOT NULL,
                individuals_served INTEGER NOT NULL,
                package_type TEXT NOT NULL DEFAULT 'Standard Household Bag',
                package_quantity INTEGER NOT NULL DEFAULT 1,
                service_method TEXT NOT NULL DEFAULT 'in_person',
                representative_name TEXT DEFAULT '',
                holiday_event_id INTEGER,
                status TEXT NOT NULL DEFAULT 'completed',
                recorded_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_eligibility_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                household_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'awaiting_review',
                income_details TEXT DEFAULT '',
                document_ref TEXT DEFAULT '',
                reviewer TEXT NOT NULL,
                review_date TEXT NOT NULL,
                renewal_date TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_neighbor_authorizations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                household_id INTEGER NOT NULL,
                representative_name TEXT NOT NULL,
                authorization_details TEXT DEFAULT '',
                expires_on TEXT DEFAULT '',
                verified_by TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                household_id INTEGER NOT NULL,
                delivery_address TEXT NOT NULL,
                delivery_instructions TEXT DEFAULT '',
                assigned_volunteer TEXT DEFAULT '',
                package_type TEXT NOT NULL DEFAULT 'Standard Household Bag',
                package_quantity INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'waiting_for_assignment',
                issue_note TEXT DEFAULT '',
                visit_id INTEGER,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_inventory_lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                source_type TEXT NOT NULL,
                donor_or_vendor TEXT NOT NULL,
                item_name TEXT NOT NULL,
                category TEXT DEFAULT 'General',
                quantity REAL NOT NULL,
                available_quantity REAL NOT NULL,
                unit TEXT NOT NULL DEFAULT 'units',
                lot_number TEXT DEFAULT '',
                storage_location TEXT DEFAULT 'Main Pantry',
                best_by_date TEXT DEFAULT '',
                sell_by_date TEXT DEFAULT '',
                use_by_date TEXT DEFAULT '',
                received_date TEXT NOT NULL,
                inspection_status TEXT NOT NULL DEFAULT 'accepted',
                idempotency_key TEXT,
                recorded_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_sj_inv_idem
            ON sj_inventory_lots(org_id, idempotency_key)
            WHERE idempotency_key IS NOT NULL AND idempotency_key != '';

            CREATE TABLE IF NOT EXISTS sj_inventory_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                lot_id INTEGER NOT NULL,
                delta REAL NOT NULL,
                reason TEXT NOT NULL,
                destination TEXT DEFAULT '',
                actor TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_package_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE(org_id, name)
            );

            CREATE TABLE IF NOT EXISTS sj_package_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                package_type TEXT NOT NULL,
                prepared_qty INTEGER NOT NULL,
                distributed_qty INTEGER NOT NULL DEFAULT 0,
                remaining_qty INTEGER NOT NULL,
                prepared_date TEXT NOT NULL,
                prepared_by TEXT NOT NULL,
                holiday_event_id INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_pantry_needs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                item_name TEXT NOT NULL,
                target_quantity REAL NOT NULL,
                priority TEXT NOT NULL DEFAULT 'medium',
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(org_id, item_name)
            );

            CREATE TABLE IF NOT EXISTS sj_holiday_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                template_type TEXT NOT NULL,
                name TEXT NOT NULL,
                event_date TEXT NOT NULL,
                package_type TEXT NOT NULL,
                planned_packages INTEGER NOT NULL,
                prepared_packages INTEGER NOT NULL DEFAULT 0,
                distributed_packages INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'planned',
                closed_at TEXT DEFAULT '',
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                purchase_date TEXT NOT NULL,
                vendor TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                purpose TEXT DEFAULT '',
                funding_source TEXT DEFAULT '',
                receipt_ref TEXT DEFAULT '',
                inventory_lot_id INTEGER,
                review_status TEXT NOT NULL DEFAULT 'recorded',
                recorded_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                organization_name TEXT NOT NULL,
                contact_name TEXT NOT NULL,
                role TEXT DEFAULT '',
                email TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                address TEXT DEFAULT '',
                website TEXT DEFAULT '',
                category TEXT NOT NULL DEFAULT 'partner',
                preferred_contact TEXT DEFAULT 'email',
                notes TEXT DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_partner_exports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                partner_name TEXT NOT NULL,
                period_start TEXT NOT NULL,
                period_end TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                missing_fields_json TEXT NOT NULL,
                partner_certified INTEGER NOT NULL DEFAULT 0,
                exported_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_camera_catalog (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                item_key TEXT NOT NULL,
                item_name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'General',
                total_quantity REAL NOT NULL DEFAULT 0,
                unit TEXT NOT NULL DEFAULT 'units',
                capture_count INTEGER NOT NULL DEFAULT 0,
                last_image_ref TEXT DEFAULT '',
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(org_id, item_key)
            );

            CREATE TABLE IF NOT EXISTS sj_rotating_bag_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                week_number INTEGER NOT NULL,
                title TEXT NOT NULL,
                items_json TEXT NOT NULL DEFAULT '[]',
                notes TEXT DEFAULT '',
                updated_by TEXT DEFAULT 'system',
                updated_at TEXT NOT NULL,
                UNIQUE(org_id, week_number)
            );

            CREATE TABLE IF NOT EXISTS org_safeguard_settings (
                org_id INTEGER PRIMARY KEY,
                simple_mode_locked INTEGER NOT NULL DEFAULT 1,
                external_ai_vendor_approved INTEGER NOT NULL DEFAULT 0,
                external_ai_vendor_name TEXT NOT NULL DEFAULT '',
                external_ai_approved_by TEXT NOT NULL DEFAULT '',
                external_ai_approved_at TEXT NOT NULL DEFAULT '',
                speech_third_party_consent_required INTEGER NOT NULL DEFAULT 1,
                updated_by TEXT NOT NULL DEFAULT 'system',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_idempotency_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                scope TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(org_id, scope, idempotency_key)
            );

            CREATE TABLE IF NOT EXISTS sj_void_corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                record_type TEXT NOT NULL,
                original_id INTEGER NOT NULL,
                correction_id INTEGER,
                reason TEXT NOT NULL,
                actor TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sj_expense_change_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                expense_id INTEGER NOT NULL,
                proposed_vendor TEXT,
                proposed_amount REAL,
                proposed_category TEXT,
                proposed_purpose TEXT,
                reason TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending_approval',
                requested_by TEXT NOT NULL,
                requested_at TEXT NOT NULL,
                decided_by TEXT DEFAULT '',
                decided_at TEXT DEFAULT '',
                decision_note TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS sj_eod_closeouts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_id INTEGER NOT NULL,
                closeout_date TEXT NOT NULL,
                starting_stock_units INTEGER NOT NULL DEFAULT 0,
                donations_and_purchases_units INTEGER NOT NULL DEFAULT 0,
                bag_handoffs_units INTEGER NOT NULL DEFAULT 0,
                delivery_units INTEGER NOT NULL DEFAULT 0,
                ending_stock_units INTEGER NOT NULL DEFAULT 0,
                expenses_total REAL NOT NULL DEFAULT 0,
                notes TEXT DEFAULT '',
                closed_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS csv_import_batches (
                id TEXT PRIMARY KEY,
                org_id INTEGER NOT NULL,
                target TEXT NOT NULL,
                preview_token TEXT NOT NULL,
                imported_ids_json TEXT NOT NULL DEFAULT '[]',
                imported_count INTEGER NOT NULL DEFAULT 0,
                actor TEXT NOT NULL,
                created_at TEXT NOT NULL,
                rolled_back_at TEXT,
                rolled_back_by TEXT
            );
            """
    if getattr(m, "DATABASE_URL", ""):
        ddl = ddl.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
    with m.connect() as c:
        c.executescript(ddl)
        cols = {col[0] for col in c.execute("SELECT * FROM sj_expenses LIMIT 0").description}
        if "receipt_image_data" not in cols:
            c.execute("ALTER TABLE sj_expenses ADD COLUMN receipt_image_data TEXT DEFAULT ''")
        if "void_reason" not in cols:
            c.execute("ALTER TABLE sj_expenses ADD COLUMN void_reason TEXT DEFAULT ''")
        if "voided_by" not in cols:
            c.execute("ALTER TABLE sj_expenses ADD COLUMN voided_by TEXT DEFAULT ''")
        if "voided_at" not in cols:
            c.execute("ALTER TABLE sj_expenses ADD COLUMN voided_at TEXT DEFAULT ''")
        if "correction_id" not in cols:
            c.execute("ALTER TABLE sj_expenses ADD COLUMN correction_id INTEGER")
        del_cols = {col[0] for col in c.execute("SELECT * FROM sj_deliveries LIMIT 0").description}
        if "assigned_driver_user_id" not in del_cols:
            c.execute("ALTER TABLE sj_deliveries ADD COLUMN assigned_driver_user_id INTEGER")
        if "void_reason" not in del_cols:
            c.execute("ALTER TABLE sj_deliveries ADD COLUMN void_reason TEXT DEFAULT ''")
        if "voided_by" not in del_cols:
            c.execute("ALTER TABLE sj_deliveries ADD COLUMN voided_by TEXT DEFAULT ''")
        if "voided_at" not in del_cols:
            c.execute("ALTER TABLE sj_deliveries ADD COLUMN voided_at TEXT DEFAULT ''")
        if "correction_id" not in del_cols:
            c.execute("ALTER TABLE sj_deliveries ADD COLUMN correction_id INTEGER")
        if "request_id" not in del_cols:
            c.execute("ALTER TABLE sj_deliveries ADD COLUMN request_id BIGINT")
        visit_cols = {col[0] for col in c.execute("SELECT * FROM sj_visits LIMIT 0").description}
        if "request_id" not in visit_cols:
            c.execute("ALTER TABLE sj_visits ADD COLUMN request_id BIGINT")
        if "stock_allocation_json" not in del_cols:
            c.execute("ALTER TABLE sj_deliveries ADD COLUMN stock_allocation_json TEXT")
        close_cols = {col[0] for col in c.execute("SELECT * FROM sj_eod_closeouts LIMIT 0").description}
        if "physical_counts_json" not in close_cols:
            c.execute("ALTER TABLE sj_eod_closeouts ADD COLUMN physical_counts_json TEXT")
        hh_cols = {col[0] for col in c.execute("SELECT * FROM sj_households LIMIT 0").description}
        if "allergies" not in hh_cols:
            c.execute("ALTER TABLE sj_households ADD COLUMN allergies TEXT DEFAULT ''")
        if "dietary_restrictions" not in hh_cols:
            c.execute("ALTER TABLE sj_households ADD COLUMN dietary_restrictions TEXT DEFAULT ''")
        if "substitution_notes" not in hh_cols:
            c.execute("ALTER TABLE sj_households ADD COLUMN substitution_notes TEXT DEFAULT ''")
        for statement in (
            "CREATE INDEX IF NOT EXISTS idx_sj_deliveries_org_status ON sj_deliveries(org_id, status)",
            "CREATE INDEX IF NOT EXISTS idx_sj_deliveries_org_vol ON sj_deliveries(org_id, assigned_volunteer)",
            "CREATE INDEX IF NOT EXISTS idx_sj_expenses_org_date ON sj_expenses(org_id, purchase_date)",
            "CREATE INDEX IF NOT EXISTS idx_sj_visits_org_date ON sj_visits(org_id, visit_date)",
            "CREATE INDEX IF NOT EXISTS idx_sj_households_org_contact ON sj_households(org_id, primary_contact)",
        ):
            c.execute(statement)
        if m.DATABASE_URL:
            from psycopg import sql
            for table in SJ_TENANT_TABLES:
                ident = sql.Identifier(table)
                policy = sql.Identifier("tenant_scope_" + table)
                c.raw.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(ident))
                c.raw.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(ident))
                c.raw.execute(sql.SQL("DROP POLICY IF EXISTS {} ON {}").format(policy, ident))
                c.raw.execute(sql.SQL("CREATE POLICY {} ON {} USING (org_id = NULLIF(current_setting('app.current_org_id', true), '')::BIGINT) WITH CHECK (org_id = NULLIF(current_setting('app.current_org_id', true), '')::BIGINT)").format(policy,ident))


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------

class RoleAssignRequest(BaseModel):
    user_email: str
    role: str


class HouseholdCreateRequest(BaseModel):
    primary_contact: str
    county: str
    zip_code: str
    contact_info: str = ""
    household_size: int = Field(default=1, ge=1)
    intake_date: Optional[str] = None
    notes: str = ""
    allow_duplicate: bool = False


class HouseholdUpdateRequest(BaseModel):
    household_size: Optional[int] = Field(default=None, ge=1)
    county: Optional[str] = None
    zip_code: Optional[str] = None
    contact_info: Optional[str] = None
    notes: Optional[str] = None


class VisitCreateRequest(BaseModel):
    household_id: int
    visit_date: Optional[str] = None
    individuals_served: Optional[int] = Field(default=None, ge=1)
    package_type: str = "Standard Household Bag"
    package_quantity: int = Field(default=1, ge=1)
    service_method: str = "in_person"
    holiday_event_id: Optional[int] = None


class EligibilityReviewRequest(BaseModel):
    household_id: int
    status: str = "awaiting_review"
    income_details: str = ""
    document_ref: str = ""
    renewal_date: str = ""
    notes: str = ""
    ai_decided: bool = False


class NeighborAuthRequest(BaseModel):
    household_id: int
    representative_name: str
    authorization_details: str = ""
    expires_on: str = ""


class NeighborPickupRequest(BaseModel):
    authorization_id: int
    package_type: str = "Standard Household Bag"
    package_quantity: int = Field(default=1, ge=1)
    visit_date: Optional[str] = None
    idempotency_key: Optional[str] = None


class DeliveryCreateRequest(BaseModel):
    request_id: Optional[int] = Field(default=None, gt=0)
    household_id: int = Field(default=0, ge=0)
    delivery_address: str
    delivery_instructions: str = ""
    assigned_volunteer: str = ""
    assigned_driver_user_id: Optional[int] = None
    package_type: str = "Standard Household Bag"
    package_quantity: int = Field(default=1, ge=1)


class DeliveryStatusUpdateRequest(BaseModel):
    status: str
    assigned_volunteer: Optional[str] = None
    assigned_driver_user_id: Optional[int] = None
    issue_note: str = ""
    idempotency_key: Optional[str] = None


class InventoryReceiveRequest(BaseModel):
    source_type: str = "donated"
    donor_or_vendor: str
    item_name: str
    category: str = "General"
    quantity: float = Field(gt=0)
    unit: str = "units"
    lot_number: str = ""
    storage_location: str = "Main Pantry"
    best_by_date: str = ""
    sell_by_date: str = ""
    use_by_date: str = ""
    received_date: Optional[str] = None
    inspection_status: str = "accepted"
    idempotency_key: Optional[str] = None


class InventoryAllocateRequest(BaseModel):
    lot_id: int
    quantity: float = Field(gt=0)
    destination: str = "general_household_bags"


class PackageTemplateRequest(BaseModel):
    name: str
    description: str = ""


class PackageBatchRequest(BaseModel):
    package_type: str = "Standard Household Bag"
    prepared_qty: int = Field(ge=1)
    prepared_date: Optional[str] = None
    holiday_event_id: Optional[int] = None


class PantryNeedRequest(BaseModel):
    item_name: str
    target_quantity: float = Field(ge=0)
    priority: str = "medium"


class HolidayEventRequest(BaseModel):
    template_type: str  # easter, thanksgiving, christmas
    name: str
    event_date: str
    package_type: str
    planned_packages: int = Field(ge=1)


class LotWriteOffRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class ExpenseCreateRequest(BaseModel):
    purchase_date: Optional[str] = None
    vendor: str
    amount: float = Field(gt=0)
    category: str
    purpose: str = ""
    funding_source: str = ""
    receipt_ref: str = ""
    receipt_image_data: str = ""
    no_receipt_reason: str = ""
    review_status: str = "recorded"
    inventory_lot_id: Optional[int] = None
    inventory_item_name: str = ""
    inventory_quantity: int = 0
    inventory_unit: str = "items"
    idempotency_key: Optional[str] = None


class LotStatusUpdateRequest(BaseModel):
    inspection_status: str = Field(pattern="^(accepted|quarantined|recalled|rejected|pending)$")
    reason: str = Field(default="", max_length=300)


class VoidRecordRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=400)
    correction: Optional[Dict[str, Any]] = None


class ExpenseChangeRequestIn(BaseModel):
    proposed_vendor: Optional[str] = None
    proposed_amount: Optional[float] = Field(default=None, gt=0)
    proposed_category: Optional[str] = None
    proposed_purpose: Optional[str] = None
    reason: str = Field(min_length=3, max_length=400)


class ExpenseChangeDecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    decision_note: str = Field(default="", max_length=400)


class SafeguardSettingsUpdate(BaseModel):
    simple_mode_locked: Optional[bool] = None
    external_ai_vendor_approved: Optional[bool] = None
    external_ai_vendor_name: Optional[str] = Field(default=None, max_length=120)
    speech_third_party_consent_required: Optional[bool] = None


class PhysicalStockCount(BaseModel):
    item_id: int = Field(gt=0)
    opening_quantity: int = Field(ge=0)
    closing_quantity: int = Field(ge=0)


class EodCloseoutIn(BaseModel):
    counts: List[PhysicalStockCount]
    closeout_date: Optional[str] = None
    notes: str = Field(default="", max_length=1000)


def _extract_idem_key(request: Request, body_key: Optional[str] = None) -> str:
    val = (body_key or request.headers.get("Idempotency-Key") or "").strip()
    return val[:128]


def _check_idempotency(c, org_id: int, scope: str, key: str) -> Optional[Dict[str, Any]]:
    if not key:
        return None
    try:
        row = c.execute(
            "SELECT response_json FROM sj_idempotency_keys WHERE org_id=? AND scope=? AND idempotency_key=?",
            (org_id, scope, key),
        ).fetchone()
        if row and row["response_json"]:
            parsed = json.loads(row["response_json"])
            if isinstance(parsed, dict):
                return {**parsed, "idempotent_replay": True}
    except Exception:
        pass
    return None


def _save_idempotency(c, org_id: int, scope: str, key: str, response: Dict[str, Any], now_s: str) -> None:
    if not key:
        return
    try:
        c.execute(
            """INSERT INTO sj_idempotency_keys(org_id, scope, idempotency_key, response_json, created_at)
               VALUES(?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (org_id, scope, key, json.dumps(response), now_s),
        )
    except Exception:
        pass


def consume_safe_lots_fefo(
    c,
    org_id: int,
    item_name: str,
    quantity: float,
    destination: str,
    actor: str,
    now_s: str,
    *,
    fuzzy: bool = False,
    allocations: Optional[list] = None,
) -> float:
    """Enforce food-safety lot checks (block expired/quarantined/recalled) and deduct FEFO.

    Returns total quantity deducted from lots (0 if the item has no lot records).
    Raises HTTPException(409) when lots exist for the item and safe non-expired stock is insufficient.
    """
    nm = str(item_name or "").strip()
    need = float(quantity or 0)
    if not nm or need <= 0:
        return 0.0
    today = date.today().isoformat()
    try:
        all_lots = c.execute(
            "SELECT id, item_name, available_quantity, inspection_status, use_by_date, best_by_date FROM sj_inventory_lots WHERE org_id=? AND lower(item_name)=lower(?)",
            (org_id, nm),
        ).fetchall()
        if not all_lots and fuzzy:
            all_lots = c.execute(
                "SELECT id, item_name, available_quantity, inspection_status, use_by_date, best_by_date FROM sj_inventory_lots WHERE org_id=? AND lower(item_name) LIKE lower(?)",
                (org_id, f"%{nm}%"),
            ).fetchall()
    except Exception:
        return 0.0
    if not all_lots:
        return 0.0

    safe_lots = []
    unsafe_reasons: set[str] = set()
    for lot in all_lots:
        st = str(lot["inspection_status"] or "").lower()
        ub = str(lot["use_by_date"] or "").strip()
        avail = float(lot["available_quantity"] or 0)
        if st in ("quarantined", "recalled", "rejected", "pending", "written_off"):
            unsafe_reasons.add(st)
            continue
        if ub and ub < today:
            unsafe_reasons.add("expired")
            continue
        if st == "accepted" and avail > 0:
            safe_lots.append(dict(lot))

    safe_avail = sum(float(l["available_quantity"] or 0) for l in safe_lots)
    if safe_avail < need and (unsafe_reasons or allocations is not None):
        reasons_txt = ", ".join(sorted(unsafe_reasons))
        raise HTTPException(
            409,
            f"Food safety block: '{nm}' has only {safe_avail:g} safe unit(s) available (need {need:g}); blocked lot status: {reasons_txt}.",
        )
    if safe_avail <= 0:
        return 0.0

    safe_lots.sort(key=lambda l: (l.get("use_by_date") or l.get("best_by_date") or "9999-12-31", int(l["id"])))
    rem = min(need, safe_avail)
    taken_total = 0.0
    for lot in safe_lots:
        if rem <= 0:
            break
        avail = float(lot["available_quantity"] or 0)
        take = min(avail, rem)
        c.execute(
            "UPDATE sj_inventory_lots SET available_quantity=? WHERE id=? AND org_id=?",
            (max(0.0, avail - take), lot["id"], org_id),
        )
        c.execute(
            "INSERT INTO sj_inventory_ledger (org_id, lot_id, delta, reason, destination, actor, created_at) VALUES (?, ?, ?, 'allocate', ?, ?, ?)",
            (org_id, lot["id"], -take, destination, actor, now_s),
        )
        if allocations is not None:
            allocations.append((lot["id"], take))
        rem -= take
        taken_total += take
    return taken_total


class ContactCreateRequest(BaseModel):
    organization_name: str
    contact_name: str
    role: str = ""
    email: str = ""
    phone: str = ""
    address: str = ""
    website: str = ""
    category: str = "partner"
    preferred_contact: str = "email"
    notes: str = ""


class PartnerExportRequest(BaseModel):
    partner_name: str = "Feeding America Partner"
    period_start: str
    period_end: str


class AiDraftRequest(BaseModel):
    image_ref: str
    hint: str = ""


# ---------------------------------------------------------------------------
# PR-01 Endpoints
# ---------------------------------------------------------------------------

@router.get("/rbac/matrix")
def get_rbac_matrix(request: Request):
    role = _require_permission(request, "home:read")
    return {
        "current_role": role,
        "roles": {k: sorted(v) for k, v in ROLE_PERMISSIONS.items()},
    }


@router.post("/rbac/assign")
@router.post("/roles")
def assign_role(payload: RoleAssignRequest, request: Request):
    _require_permission(request, "rbac:manage")
    canonical_role = ROLE_ALIASES.get(payload.role.strip().lower(), payload.role.strip().lower())
    if canonical_role not in ROLE_PERMISSIONS:
        raise HTTPException(400, f"Unknown role '{payload.role}'.")
    payload.role = canonical_role
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            INSERT INTO sj_role_assignments (org_id, user_email, role, assigned_by, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(org_id, user_email) DO UPDATE SET role=excluded.role, assigned_by=excluded.assigned_by, updated_at=excluded.updated_at
            """,
            (org_id, payload.user_email.strip().lower(), payload.role, actor, _now_iso()),
        )
        _audit(c, org_id, actor, "role_assign", "user", payload.user_email, f"role={payload.role}")
    return {"status": "assigned", "user_email": payload.user_email, "role": payload.role}


# ---------------------------------------------------------------------------
# PR-02, PR-03, PR-04 Endpoints: Households, Repeat Search, Visits
# ---------------------------------------------------------------------------

@router.post("/households")
def create_household(payload: HouseholdCreateRequest, request: Request):
    _require_permission(request, "households:write")
    zip_clean = payload.zip_code.strip()
    if not ZIP_RE.match(zip_clean):
        raise HTTPException(422, "Invalid ZIP code format. Expected 5-digit or ZIP+4.")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    intake_dt = payload.intake_date or date.today().isoformat()
    m = _m()
    with m.connect() as c:
        dup_rows = c.execute(
            "SELECT id, primary_contact, zip_code FROM sj_households WHERE org_id=? AND lower(primary_contact)=lower(?)",
            (org_id, payload.primary_contact.strip()),
        ).fetchall()
        if dup_rows and not payload.allow_duplicate:
            exact = [r for r in dup_rows if str(r["zip_code"] or "").strip() == zip_clean]
            if exact:
                raise HTTPException(
                    409,
                    f"Household '{exact[0]['primary_contact']}' in ZIP {zip_clean} already exists (#{exact[0]['id']}). Search and select the existing household instead of creating a duplicate.",
                )
        row = c.execute(
            """
            INSERT INTO sj_households
            (org_id, primary_contact, county, zip_code, contact_info, household_size, intake_date, notes, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                org_id,
                payload.primary_contact.strip(),
                payload.county.strip(),
                zip_clean,
                payload.contact_info.strip(),
                payload.household_size,
                intake_dt,
                payload.notes.strip(),
                actor,
                now,
                now,
            ),
        ).fetchone()
        hh_id = row["id"] if row else None
        _audit(c, org_id, actor, "household_create", "household", hh_id or 0, f"zip={zip_clean}")
    return {
        "id": hh_id,
        "primary_contact": payload.primary_contact.strip(),
        "county": payload.county.strip(),
        "zip_code": zip_clean,
        "household_size": payload.household_size,
        "possible_duplicates": [dict(r) for r in dup_rows],
        "auto_merged": False,
    }


@router.get("/households/search")
def search_households(request: Request, q: str = Query(default="")):
    _require_permission(request, "households:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    like = f"%{q.strip()}%"
    with m.connect() as c:
        rows = c.execute(
            """
            SELECT id, primary_contact, county, zip_code, household_size, intake_date, eligibility_status
            FROM sj_households
            WHERE org_id=? AND (primary_contact LIKE ? OR zip_code LIKE ? OR county LIKE ?)
            ORDER BY id DESC LIMIT 50
            """,
            (org_id, like, like, like),
        ).fetchall()
    return {"households": [dict(r) for r in rows]}


@router.patch("/households/{household_id}")
def update_household(household_id: int, payload: HouseholdUpdateRequest, request: Request):
    _require_permission(request, "households:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        row = c.execute("SELECT * FROM sj_households WHERE id=? AND org_id=?", (household_id, org_id)).fetchone()
        if not row:
            raise HTTPException(404, "Household not found.")
        zip_clean = payload.zip_code.strip() if payload.zip_code is not None else row["zip_code"]
        if not ZIP_RE.match(zip_clean):
            raise HTTPException(422, "Invalid ZIP code format.")
        c.execute(
            """
            UPDATE sj_households
            SET household_size=?, county=?, zip_code=?, contact_info=?, notes=?, updated_at=?
            WHERE id=? AND org_id=?
            """,
            (
                payload.household_size if payload.household_size is not None else row["household_size"],
                payload.county if payload.county is not None else row["county"],
                zip_clean,
                payload.contact_info if payload.contact_info is not None else row["contact_info"],
                payload.notes if payload.notes is not None else row["notes"],
                _now_iso(),
                household_id,
                org_id,
            ),
        )
        updated = c.execute("SELECT * FROM sj_households WHERE id=?", (household_id,)).fetchone()
    return dict(updated)


@router.post("/visits")
def create_visit(payload: VisitCreateRequest, request: Request):
    _require_permission(request, "visits:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    now = _now_iso()
    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        hh = c.execute("SELECT * FROM sj_households WHERE id=? AND org_id=?", (payload.household_id, org_id)).fetchone()
        if not hh:
            raise HTTPException(404, "Household not found.")
        individuals = payload.individuals_served if payload.individuals_served is not None else int(hh["household_size"])
        vdate = payload.visit_date or _pantry_local_date(now)
        cur = c.execute(
            """
            INSERT INTO sj_visits
            (org_id, household_id, visit_date, individuals_served, package_type, package_quantity, service_method, holiday_event_id, status, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?) RETURNING id
            """,
            (
                org_id,
                payload.household_id,
                vdate,
                individuals,
                payload.package_type,
                payload.package_quantity,
                payload.service_method,
                payload.holiday_event_id,
                actor,
                now,
            ),
        )
        row = cur.fetchone()
        visit_id = row["id"] if row else getattr(cur, "lastrowid", None)

        taken_from_batches = 0
        if payload.package_quantity:
            allocation = _take_prepared_packages(
                c, org_id, payload.package_type, payload.package_quantity, "Distributed",
                f"Pantry visit #{visit_id}", actor, now,
            )
            taken_from_batches = sum(quantity for _, quantity in allocation["batches"])
    return {
        "id": visit_id,
        "household_id": payload.household_id,
        "visit_date": vdate,
        "individuals_served": individuals,
        "package_type": payload.package_type,
        "package_quantity": payload.package_quantity,
        "service_method": payload.service_method,
        "taken_from_batches": taken_from_batches,
        "inventory_deductions": [],
    }


@router.get("/households/{household_id}/history")
def household_history(household_id: int, request: Request):
    _require_permission(request, "households:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        hh = c.execute("SELECT * FROM sj_households WHERE id=? AND org_id=?", (household_id, org_id)).fetchone()
        if not hh:
            raise HTTPException(404, "Household not found.")
        visits = c.execute(
            "SELECT * FROM sj_visits WHERE household_id=? AND org_id=? ORDER BY id DESC",
            (household_id, org_id),
        ).fetchall()
    return {"household": dict(hh), "visits": [dict(v) for v in visits]}


# ---------------------------------------------------------------------------
# PR-05: Eligibility & Income Verification
# ---------------------------------------------------------------------------

VALID_ELIGIBILITY_STATUSES = {
    "awaiting_review", "approved", "not_approved", "additional_info_required", "renewal_required"
}


@router.post("/eligibility")
def record_eligibility(payload: EligibilityReviewRequest, request: Request):
    _require_permission(request, "eligibility:write")
    if payload.ai_decided:
        raise HTTPException(400, "AI must never make final eligibility decisions.")
    if payload.status not in VALID_ELIGIBILITY_STATUSES:
        raise HTTPException(422, f"Invalid eligibility status '{payload.status}'.")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    today = date.today().isoformat()
    m = _m()
    with m.connect() as c:
        hh = c.execute("SELECT id FROM sj_households WHERE id=? AND org_id=?", (payload.household_id, org_id)).fetchone()
        if not hh:
            raise HTTPException(404, "Household not found.")
        cur = c.execute(
            """
            INSERT INTO sj_eligibility_reviews
            (org_id, household_id, status, income_details, document_ref, reviewer, review_date, renewal_date, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
            """,
            (
                org_id, payload.household_id, payload.status, payload.income_details,
                payload.document_ref, actor, today, payload.renewal_date, payload.notes, _now_iso(),
            ),
        )
        row = cur.fetchone()
        elig_id = row["id"] if row else getattr(cur, "lastrowid", None)
        c.execute(
            "UPDATE sj_households SET eligibility_status=?, updated_at=? WHERE id=? AND org_id=?",
            (payload.status, _now_iso(), payload.household_id, org_id),
        )
        _audit(c, org_id, actor, "eligibility_review", "household", payload.household_id, f"status={payload.status}")
    return {"id": elig_id, "household_id": payload.household_id, "status": payload.status, "reviewer": actor, "review_date": today}


@router.get("/eligibility/{household_id}")
def get_eligibility(household_id: int, request: Request):
    _require_permission(request, "eligibility:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = c.execute(
            "SELECT * FROM sj_eligibility_reviews WHERE household_id=? AND org_id=? ORDER BY id DESC",
            (household_id, org_id),
        ).fetchall()
    return {"reviews": [dict(r) for r in rows]}


# ---------------------------------------------------------------------------
# PR-06: Authorized Neighbor Pickup
# ---------------------------------------------------------------------------

@router.post("/neighbor-authorizations")
def create_neighbor_auth(payload: NeighborAuthRequest, request: Request):
    _require_permission(request, "neighbor:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        hh = c.execute("SELECT id FROM sj_households WHERE id=? AND org_id=?", (payload.household_id, org_id)).fetchone()
        if not hh:
            raise HTTPException(404, "Household not found.")
        cur = c.execute(
            """
            INSERT INTO sj_neighbor_authorizations
            (org_id, household_id, representative_name, authorization_details, expires_on, verified_by, active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?) RETURNING id
            """,
            (org_id, payload.household_id, payload.representative_name.strip(), payload.authorization_details, payload.expires_on, actor, _now_iso()),
        )
        row = cur.fetchone()
        auth_id = row["id"] if row else getattr(cur, "lastrowid", None)
    return {"id": auth_id, "household_id": payload.household_id, "representative_name": payload.representative_name.strip()}


def _package_movement(c, org_id, item_id, delta, reason, note, now):
    c.execute("UPDATE inventory SET quantity=quantity+?, updated_at=? WHERE id=? AND org_id=?", (delta, now, item_id, org_id))
    c.execute(
        "INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
        (item_id, delta, reason, note, now, org_id),
    )


def _package_inventory(c, org_id, package, lock=""):
    return c.execute(
        """SELECT id,name,quantity FROM inventory WHERE org_id=? AND
           (lower(name)=lower(?) OR (lower(?) IN ('household bag','standard household bag','general household bag','standard_bag')
           AND lower(name) IN ('household bag','standard household bag','general household bag','standard_bag')))
           ORDER BY CASE WHEN lower(name)=lower(?) THEN 0 ELSE 1 END,id LIMIT 1""" + lock,
        (org_id, package, package, package),
    ).fetchone()
def _take_prepared_packages(c, org_id, package, quantity, reason, note, actor, now):
    lock = " FOR UPDATE" if _m().DATABASE_URL else ""
    item = _package_inventory(c, org_id, package, lock)
    if not item or int(item["quantity"]) < quantity:
        raise HTTPException(409, f"Not enough '{package}' packages prepared for this handoff.")
    lots = []
    consume_safe_lots_fefo(c, org_id, item["name"], quantity, note, actor, now, allocations=lots)
    batches = []
    remaining = quantity
    rows = c.execute(
        """SELECT id,remaining_qty FROM sj_package_batches WHERE org_id=?
           AND remaining_qty>0 AND (lower(package_type)=lower(?) OR
               (lower(?) IN ('household bag','standard household bag','general household bag','standard_bag')
                AND (lower(package_type) IN ('household bag','standard household bag','general household bag','standard_bag')
                     OR lower(package_type) LIKE ?))) ORDER BY id""" + lock,
        (org_id, item["name"], item["name"], "week % general bag"),
    ).fetchall()
    for batch in rows:
        if not remaining:
            break
        taken = min(remaining, int(batch["remaining_qty"]))
        c.execute(
            "UPDATE sj_package_batches SET remaining_qty=remaining_qty-?, distributed_qty=distributed_qty+? WHERE id=? AND org_id=?",
            (taken, taken, batch["id"], org_id),
        )
        batches.append((batch["id"], taken))
        remaining -= taken
    _package_movement(c, org_id, item["id"], -quantity, reason, note, now)
    return {"item_id": item["id"], "quantity": quantity, "batches": batches, "lots": lots}


def _return_delivery_stock(c, org_id, delivery, actor, now):
    if not delivery["stock_allocation_json"]:
        return 0
    allocation = json.loads(delivery["stock_allocation_json"])
    note = f"Delivery #{delivery['id']}"
    today = date.today().isoformat()
    lock = " FOR UPDATE" if _m().DATABASE_URL else ""
    c.execute("SELECT id FROM inventory WHERE id=? AND org_id=?" + lock, (allocation["item_id"], org_id))
    for lot_id, quantity in allocation["lots"]:
        lot = c.execute(
            "SELECT inspection_status,use_by_date FROM sj_inventory_lots WHERE id=? AND org_id=?" + lock,
            (lot_id, org_id),
        ).fetchone()
        if not lot or lot["inspection_status"] != "accepted" or (lot["use_by_date"] and lot["use_by_date"] < today):
            raise HTTPException(409, "A linked lot is no longer safe. Record the exception without returning it to available stock.")
        c.execute("UPDATE sj_inventory_lots SET available_quantity=available_quantity+? WHERE id=? AND org_id=?", (quantity, lot_id, org_id))
        c.execute(
            """INSERT INTO sj_inventory_ledger(org_id,lot_id,delta,reason,destination,actor,created_at)
               VALUES(?,?,?,'return',?,?,?)""",
            (org_id, lot_id, quantity, note, actor, now),
        )
    for batch_id, quantity in allocation["batches"]:
        c.execute(
            "UPDATE sj_package_batches SET remaining_qty=remaining_qty+?, distributed_qty=distributed_qty-? WHERE id=? AND org_id=?",
            (quantity, quantity, batch_id, org_id),
        )
    _package_movement(c, org_id, allocation["item_id"], allocation["quantity"], "Returned delivery bags", note, now)
    c.execute("UPDATE sj_deliveries SET stock_allocation_json=NULL WHERE id=? AND org_id=?", (delivery["id"], org_id))
    return allocation["quantity"]


@router.post("/neighbor-pickups")
def record_neighbor_pickup(payload: NeighborPickupRequest, request: Request):
    _require_permission(request, "neighbor:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    today = _pantry_local_date()
    m = _m()
    now = _now_iso()
    key = _extract_idem_key(request, payload.idempotency_key)
    scope = f"neighbor_pickup:{payload.authorization_id}:{actor}"
    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        lock = " FOR UPDATE" if m.DATABASE_URL else ""
        auth = c.execute(
            "SELECT * FROM sj_neighbor_authorizations WHERE id=? AND org_id=? AND active=1" + lock,
            (payload.authorization_id, org_id),
        ).fetchone()
        if not auth:
            raise HTTPException(404, "Active neighbor authorization not found.")
        if auth["expires_on"] and auth["expires_on"] < today:
            raise HTTPException(409, "Neighbor pickup authorization has expired.")
        hh = c.execute("SELECT * FROM sj_households WHERE id=? AND org_id=?", (auth["household_id"], org_id)).fetchone()
        if not hh:
            raise HTTPException(404, "Household not found.")
        cached = _check_idempotency(c, org_id, scope, key)
        if cached is not None:
            return cached
        _take_prepared_packages(
            c, org_id, payload.package_type, payload.package_quantity, "Proxy bag pickup",
            f"Authorization #{payload.authorization_id}", actor, now,
        )
        vdate = payload.visit_date or today
        # Representative is NOT counted as a recipient — only household_size is recorded.
        cur = c.execute(
            """
            INSERT INTO sj_visits
            (org_id, household_id, visit_date, individuals_served, package_type, package_quantity, service_method, representative_name, status, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'neighbor_pickup', ?, 'completed', ?, ?) RETURNING id
            """,
            (
                org_id, auth["household_id"], vdate, int(hh["household_size"]),
                payload.package_type, payload.package_quantity, auth["representative_name"], actor, _now_iso(),
            ),
        )
        row = cur.fetchone()
        pickup_visit_id = row["id"] if row else getattr(cur, "lastrowid", None)
        result = {
            "visit_id": pickup_visit_id,
            "household_id": auth["household_id"],
            "representative_name": auth["representative_name"],
            "individuals_served": int(hh["household_size"]),
            "representative_counted_as_recipient": False,
        }
        _save_idempotency(c, org_id, scope, key, result, now)
        return result


# ---------------------------------------------------------------------------
# PR-07: Volunteer Delivery Management
# ---------------------------------------------------------------------------

VALID_DELIVERY_STATUSES = {
    "waiting_for_assignment", "assigned", "out_for_delivery", "delivered", "unsuccessful", "unable_to_deliver", "returned"
}


_LOGISTICS_TO_SJ_STATUS = {
    "Scheduled": "assigned",
    "In Transit": "out_for_delivery",
    "Delivered": "delivered",
    "Failed": "unable_to_deliver",
    "Rescheduled": "waiting_for_assignment",
    "Cancelled": "returned",
}
_SJ_TO_LOGISTICS_STATUS = {
    "waiting_for_assignment": "Scheduled",
    "assigned": "Scheduled",
    "out_for_delivery": "In Transit",
    "delivered": "Delivered",
    "unsuccessful": "Failed",
    "unable_to_deliver": "Failed",
    "returned": "Cancelled",
}


def _logistics_row_to_sj(r: dict) -> dict:
    meta = {}
    try:
        parsed = json.loads(r.get("manifest_json") or "{}")
        if isinstance(parsed, dict):
            meta = parsed
    except Exception:
        pass
    assigned = str(r.get("assigned_to") or "").strip()
    sj_st = meta.get("sj_status") or _LOGISTICS_TO_SJ_STATUS.get(str(r.get("status") or ""), "waiting_for_assignment")
    if not assigned and sj_st == "assigned":
        sj_st = "waiting_for_assignment"
    return {
        "id": r["id"],
        "org_id": r["org_id"],
        "household_id": r.get("request_id") or 0,
        "delivery_address": r.get("address") or "",
        "delivery_instructions": meta.get("delivery_instructions") or r.get("time_window") or "",
        "assigned_volunteer": assigned,
        "package_type": meta.get("package_type") or "Household Bag",
        "package_quantity": int(meta.get("package_quantity") or 1),
        "status": sj_st,
        "issue_note": r.get("failure_reason") or "",
        "visit_id": None,
        "created_by": r.get("created_by") or "",
        "created_at": r.get("created_at") or "",
        "updated_at": r.get("updated_at") or "",
    }


@router.post("/deliveries")
def create_delivery(payload: DeliveryCreateRequest, request: Request):
    _require_permission(request, "deliveries:assign")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    assigned = payload.assigned_volunteer.strip()
    status = "assigned" if (assigned or payload.assigned_driver_user_id) else "waiting_for_assignment"
    m = _m()
    del_id = None
    driver_uid = None
    try:
        with m.connect() as c:
            request_id = payload.request_id
            household_id = payload.household_id or 0
            if request_id:
                if not c.execute("SELECT id FROM requests WHERE id=? AND org_id=?", (request_id, org_id)).fetchone():
                    raise HTTPException(404, "Household request not found.")
                household_id = 0
            elif payload.household_id and payload.household_id > 0:
                hh = c.execute("SELECT id FROM sj_households WHERE id=? AND org_id=?", (payload.household_id, org_id)).fetchone()
                if not hh:
                    req_hh = c.execute("SELECT id FROM requests WHERE id=? AND org_id=?", (payload.household_id, org_id)).fetchone()
                    if not req_hh:
                        raise HTTPException(404, "Household not found.")
                    request_id, household_id = payload.household_id, 0
            driver_uid = _resolve_driver_user_id(c, org_id, assigned, payload.assigned_driver_user_id)
            cur = c.execute(
                """
                INSERT INTO sj_deliveries
                (org_id, household_id, request_id, delivery_address, delivery_instructions, assigned_volunteer, assigned_driver_user_id, package_type, package_quantity, status, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
                """,
                (
                    org_id, household_id, request_id, payload.delivery_address.strip(), payload.delivery_instructions.strip(),
                    assigned, driver_uid, payload.package_type, payload.package_quantity, status, actor, now, now,
                ),
            )
            row = cur.fetchone()
            del_id = row["id"] if row else getattr(cur, "lastrowid", None)
            if assigned or driver_uid:
                try:
                    _audit(c, org_id, actor, "driver_notification_dispatched", "sj_deliveries", str(del_id or ""), f"Notified assigned driver {assigned or driver_uid}")
                except Exception:
                    pass
    except HTTPException:
        raise
    except Exception:
        # Fallback to core production-privileged logistics_deliveries table (PostgreSQL RLS-protected)
        manifest = json.dumps({
            "delivery_instructions": payload.delivery_instructions.strip(),
            "package_type": payload.package_type,
            "package_quantity": payload.package_quantity,
            "assigned_driver_user_id": payload.assigned_driver_user_id,
            "sj_status": status,
        })
        req_id = payload.household_id if (payload.household_id and payload.household_id > 0) else None
        with m.connect() as c:
            cur = c.execute(
                """
                INSERT INTO logistics_deliveries
                (request_id, operation_type, assigned_to, scheduled_date, time_window, address, manifest_json, status, created_by, created_at, updated_at, org_id)
                VALUES (?, 'Delivery', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
                """,
                (
                    req_id, assigned, date.today().isoformat(), payload.delivery_instructions.strip()[:120],
                    payload.delivery_address.strip(), manifest, _SJ_TO_LOGISTICS_STATUS.get(status, "Scheduled"),
                    actor, now, now, org_id,
                ),
            )
            row = cur.fetchone()
            del_id = row["id"] if row else getattr(cur, "lastrowid", None)
    return {
        "id": del_id or 1,
        "status": status,
        "assigned_volunteer": assigned,
        "assigned_driver_user_id": driver_uid,
        "driver_notified": bool(assigned or driver_uid),
    }


def _count_prior_week_deliveries(rows: List[Dict[str, Any]]) -> int:
    """Read-only check: count completed/failed stops from an earlier ISO week (never mutates DB on GET)."""
    cur_week = date.today().isocalendar()[:2]
    count = 0
    for r in rows:
        if r.get("status") not in ("delivered", "unable_to_deliver"):
            continue
        upd = str(r.get("updated_at") or "")[:10]
        try:
            if date.fromisoformat(upd).isocalendar()[:2] < cur_week:
                count += 1
        except Exception:
            continue
    return count


@router.get("/deliveries")
def list_deliveries(request: Request):
    role = _resolve_role(request)
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    user_id = _driver_user_id(request)
    if role not in ROLE_PERMISSIONS or ("deliveries:view_all" not in ROLE_PERMISSIONS[role] and "deliveries:view_assigned" not in ROLE_PERMISSIONS[role]):
        raise HTTPException(403, "Not permitted to view deliveries.")
    m = _m()
    try:
        with m.connect() as c:
            # Purely read-only GET: never mutate delivery state on fetch!
            all_rows = [dict(r) for r in c.execute("SELECT * FROM sj_deliveries WHERE org_id=? ORDER BY id DESC", (org_id,)).fetchall()]
            if "deliveries:view_all" in ROLE_PERMISSIONS[role]:
                rows = all_rows
            else:
                rows = [r for r in all_rows if _delivery_matches_driver(r, user_id, actor)]
    except Exception:
        with m.connect() as c:
            raw_rows = [dict(r) for r in c.execute("SELECT * FROM logistics_deliveries WHERE org_id=? AND operation_type='Delivery' ORDER BY id DESC", (org_id,)).fetchall()]
            mapped = [_logistics_row_to_sj(r) for r in raw_rows]
            if "deliveries:view_all" in ROLE_PERMISSIONS[role]:
                rows = mapped
            else:
                rows = [r for r in mapped if _delivery_matches_driver(r, user_id, actor)]
    return {"deliveries": rows, "needs_weekly_reset": _count_prior_week_deliveries(rows)}


@router.post("/deliveries/reset-week")
def reset_weekly_deliveries(request: Request, payload: Optional[Dict[str, Any]] = None):
    """Reset delivered / unable-to-deliver recurring stops for the next weekly route."""
    _require_permission(request, "deliveries:assign")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    target_id = int((payload or {}).get("delivery_id") or 0)
    m = _m()
    reset_count = 0
    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        lock = " FOR UPDATE" if m.DATABASE_URL else ""
        scope = " AND id=?" if target_id > 0 else ""
        args = (org_id, target_id) if target_id > 0 else (org_id,)
        rows = c.execute(
            """SELECT id, assigned_volunteer FROM sj_deliveries WHERE org_id=?
               AND (status='delivered' OR (status='unable_to_deliver' AND stock_allocation_json IS NULL))"""
            + scope + lock,
            args,
        ).fetchall()
        for r in rows:
            next_st = "assigned" if str(r["assigned_volunteer"] or "").strip() else "waiting_for_assignment"
            c.execute(
                "UPDATE sj_deliveries SET status=?, visit_id=NULL, stock_allocation_json=NULL, issue_note='', updated_at=? WHERE id=? AND org_id=?",
                (next_st, now_s, r["id"], org_id),
            )
            reset_count += 1
        _audit(c, org_id, actor, "deliveries_week_reset", "sj_deliveries", str(target_id or "all"), f"Reset {reset_count} recurring delivery stop(s) for next week")
    return {"ok": True, "reset_count": reset_count}


@router.patch("/deliveries/{delivery_id}")
@router.patch("/deliveries/{delivery_id}/status")
def update_delivery_status(delivery_id: int, payload: DeliveryStatusUpdateRequest, request: Request):
    role = _require_permission(request, "deliveries:update")
    if payload.status not in VALID_DELIVERY_STATUSES:
        raise HTTPException(422, f"Invalid delivery status '{payload.status}'.")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    user_id = _driver_user_id(request)
    is_admin = "deliveries:view_all" in ROLE_PERMISSIONS.get(role, set())
    idem_key = _extract_idem_key(request, payload.idempotency_key)
    now_s = _now_iso()
    m = _m()
    try:
        with m.connect() as c:
            if not m.DATABASE_URL:
                c.execute("BEGIN IMMEDIATE")
            lock = " FOR UPDATE" if m.DATABASE_URL else ""
            d = c.execute("SELECT * FROM sj_deliveries WHERE id=? AND org_id=?" + lock, (delivery_id, org_id)).fetchone()
            if not d:
                raise HTTPException(404, "Delivery not found.")
            if d["status"] == "voided":
                raise HTTPException(409, "Voided deliveries cannot be updated; use the linked correction record.")
            if not is_admin:
                if not _delivery_matches_driver(dict(d), user_id, actor):
                    raise HTTPException(403, "Drivers can only update deliveries personally assigned to them.")
            scope = f"delivery_status:{delivery_id}:{actor}"
            cached = _check_idempotency(c, org_id, scope, idem_key)
            if cached is not None:
                return cached
            visit_id = d["visit_id"]
            if visit_id and payload.status != "delivered":
                raise HTTPException(409, "Use a delivery exception or void to correct a completed delivery.")
            if payload.status in ("out_for_delivery", "delivered") and not d["stock_allocation_json"] and not visit_id:
                allocation = _take_prepared_packages(
                    c, org_id, d["package_type"], d["package_quantity"], "Dispatched delivery bags",
                    f"Delivery #{delivery_id}", actor, now_s,
                )
                c.execute("UPDATE sj_deliveries SET stock_allocation_json=? WHERE id=? AND org_id=?",
                          (json.dumps(allocation), delivery_id, org_id))
            if payload.status == "returned":
                _return_delivery_stock(c, org_id, d, actor, now_s)
            if payload.status == "delivered" and not visit_id:
                hh = c.execute("SELECT primary_contact, household_size FROM sj_households WHERE id=? AND org_id=?", (d["household_id"], org_id)).fetchone()
                req_row = c.execute("SELECT id,household FROM requests WHERE id=? AND org_id=?", (d["request_id"], org_id)).fetchone() if d["request_id"] else None
                hh_size = int(hh["household_size"]) if hh else int(req_row["household"]) if req_row else 1
                cur = c.execute(
                    """INSERT INTO sj_visits
                       (org_id,household_id,request_id,visit_date,individuals_served,package_type,package_quantity,service_method,status,recorded_by,created_at)
                       VALUES (?,?,?,?,?,?,?,'volunteer_delivery','completed',?,?) RETURNING id""",
                    (org_id, d["household_id"], d["request_id"], _pantry_local_date(now_s), hh_size, d["package_type"], d["package_quantity"], actor, now_s),
                )
                visit_id = cur.fetchone()["id"]
                if req_row:
                    c.execute("UPDATE requests SET status='Fulfilled',updated_at=? WHERE id=? AND org_id=?", (now_s, req_row["id"], org_id))
                    c.execute(
                        "INSERT INTO fulfillment_events(request_id,event_type,note,actor,created_at,org_id) VALUES(?,?,?,?,?,?)",
                        (req_row["id"], "Home delivery completed", f"Delivered {d['package_quantity']} {d['package_type']}.", actor, now_s, org_id),
                    )
            volunteer = (payload.assigned_volunteer if (is_admin and payload.assigned_volunteer is not None) else d["assigned_volunteer"])
            driver_uid = (
                _resolve_driver_user_id(c, org_id, volunteer or "", payload.assigned_driver_user_id)
                if (is_admin and (payload.assigned_volunteer is not None or payload.assigned_driver_user_id is not None))
                else d["assigned_driver_user_id"]
            )
            c.execute(
                "UPDATE sj_deliveries SET status=?, assigned_volunteer=?, assigned_driver_user_id=?, issue_note=?, visit_id=?, updated_at=? WHERE id=?",
                (payload.status, volunteer, driver_uid, payload.issue_note, visit_id, now_s, delivery_id),
            )
            if payload.status == "out_for_delivery":
                try:
                    _audit(c, org_id, actor, "recipient_delivery_alert", "sj_deliveries", str(delivery_id), "Dispatched opt-in out-for-delivery notification")
                except Exception:
                    pass
            resp = {"id": delivery_id, "status": payload.status, "visit_id": visit_id, "assigned_driver_user_id": driver_uid, "courier_counted_as_recipient": False}
            _save_idempotency(c, org_id, scope, idem_key, resp, now_s)
        return resp
    except HTTPException:
        raise


@router.post("/deliveries/{delivery_id}/void")
def void_delivery(delivery_id: int, payload: VoidRecordRequest, request: Request):
    """Void a delivery with a required reason and optional linked correction record."""
    _require_permission(request, "deliveries:assign")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    reason = payload.reason.strip()
    m = _m()
    correction_id = None
    with m.connect() as c:
        d = c.execute("SELECT * FROM sj_deliveries WHERE id=? AND org_id=?", (delivery_id, org_id)).fetchone()
        if not d:
            raise HTTPException(404, "Delivery not found.")
        if d["status"] == "voided":
            raise HTTPException(409, "Delivery is already voided.")
        if d["visit_id"]:
            c.execute("UPDATE sj_visits SET status='voided' WHERE id=? AND org_id=?", (d["visit_id"], org_id))
        if payload.correction and isinstance(payload.correction, dict):
            corr = payload.correction
            assigned = str(corr.get("assigned_volunteer", d["assigned_volunteer"]) or "").strip()
            driver_uid = _resolve_driver_user_id(c, org_id, assigned, corr.get("assigned_driver_user_id"))
            next_st = str(corr.get("status") or ("assigned" if (assigned or driver_uid) else "waiting_for_assignment"))
            cur = c.execute(
                """INSERT INTO sj_deliveries
                   (org_id, household_id, request_id, delivery_address, delivery_instructions, assigned_volunteer, assigned_driver_user_id, package_type, package_quantity, status, created_by, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
                (
                    org_id,
                    int(corr.get("household_id", d["household_id"]) or 0),
                    d["request_id"],
                    str(corr.get("delivery_address", d["delivery_address"]) or "").strip(),
                    str(corr.get("delivery_instructions", d["delivery_instructions"]) or "").strip(),
                    assigned,
                    driver_uid,
                    str(corr.get("package_type", d["package_type"]) or "Standard Household Bag"),
                    int(corr.get("package_quantity", d["package_quantity"]) or 1),
                    next_st,
                    actor,
                    now_s,
                    now_s,
                ),
            )
            r_corr = cur.fetchone()
            correction_id = r_corr["id"] if r_corr else getattr(cur, "lastrowid", None)
        c.execute(
            "UPDATE sj_deliveries SET status='voided', void_reason=?, voided_by=?, voided_at=?, correction_id=?, updated_at=? WHERE id=? AND org_id=?",
            (reason, actor, now_s, correction_id, now_s, delivery_id, org_id),
        )
        c.execute(
            "INSERT INTO sj_void_corrections(org_id, record_type, original_id, correction_id, reason, actor, created_at) VALUES (?, 'delivery', ?, ?, ?, ?, ?)",
            (org_id, delivery_id, correction_id, reason, actor, now_s),
        )
        _audit(c, org_id, actor, "delivery_voided", "sj_deliveries", str(delivery_id), f"reason={reason}; correction_id={correction_id or ''}")
    return {"ok": True, "delivery_id": delivery_id, "status": "voided", "reason": reason, "correction_id": correction_id}


# ---------------------------------------------------------------------------
# PR-08, PR-09, PR-10: Unified Donation & Purchase Inventory + Food Safety
# ---------------------------------------------------------------------------

@router.post("/inventory/receive")
def receive_inventory(payload: InventoryReceiveRequest, request: Request):
    _require_permission(request, "inventory:write")
    if payload.source_type not in ("donated", "purchased", "other"):
        raise HTTPException(422, "source_type must be donated, purchased, or other.")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    rdate = payload.received_date or _pantry_local_date()
    today_str = date.today().isoformat()
    raw_status = str(payload.inspection_status or "accepted").strip().lower()
    is_accepted = raw_status in ("accepted", "inspected_safe")
    norm_status = "accepted" if is_accepted else raw_status
    is_already_expired = bool(payload.use_by_date and str(payload.use_by_date).strip() < today_str)
    avail = payload.quantity if (is_accepted and not is_already_expired) else 0.0
    m = _m()
    with m.connect() as c:
        if payload.idempotency_key:
            existing = c.execute(
                "SELECT * FROM sj_inventory_lots WHERE org_id=? AND idempotency_key=?",
                (org_id, payload.idempotency_key),
            ).fetchone()
            if existing:
                return dict(existing)
        cur = c.execute(
            """
            INSERT INTO sj_inventory_lots
            (org_id, source_type, donor_or_vendor, item_name, category, quantity, available_quantity, unit, lot_number,
             storage_location, best_by_date, sell_by_date, use_by_date, received_date, inspection_status, idempotency_key, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
            """,
            (
                org_id, payload.source_type, payload.donor_or_vendor.strip(), payload.item_name.strip(), payload.category,
                payload.quantity, avail, payload.unit, payload.lot_number, payload.storage_location,
                payload.best_by_date, payload.sell_by_date, payload.use_by_date, rdate,
                norm_status, payload.idempotency_key, actor, _now_iso(),
            ),
        )
        row_lot = cur.fetchone()
        lot_id = row_lot["id"] if row_lot else getattr(cur, "lastrowid", None)
        c.execute(
            "INSERT INTO sj_inventory_ledger (org_id, lot_id, delta, reason, destination, actor, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (org_id, lot_id, payload.quantity, f"receive_{payload.source_type}", payload.storage_location, actor, _now_iso()),
        )
    # Also sync accepted, non-expired received food into core inventory so shelf counts update immediately
    if is_accepted and not is_already_expired and payload.quantity > 0:
        now_s = _now_iso()
        try:
            with m.connect() as c:
                existing_inv = c.execute(
                    "SELECT id, quantity FROM inventory WHERE org_id=? AND lower(name)=lower(?)",
                    (org_id, payload.item_name.strip()),
                ).fetchone()
                if existing_inv:
                    inv_id = existing_inv["id"]
                    c.execute(
                        "UPDATE inventory SET quantity=?, updated_at=? WHERE id=?",
                        (int(existing_inv["quantity"] or 0) + int(round(payload.quantity)), now_s, inv_id),
                    )
                else:
                    inv_row = c.execute(
                        """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                           VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                        (payload.item_name.strip(), payload.category or "Food", int(round(payload.quantity)), payload.unit or "units", 5, payload.storage_location or "Main Pantry", now_s, org_id),
                    ).fetchone()
                    inv_id = inv_row["id"] if inv_row else None
                if inv_id:
                    c.execute(
                        "INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
                        (inv_id, int(round(payload.quantity)), f"{payload.source_type.title()} received", f"From {payload.donor_or_vendor.strip()}", now_s, org_id),
                    )
        except Exception:
            pass
    # Record linked In-kind donation in donor history whenever donated food is received
    if payload.source_type == "donated" and payload.donor_or_vendor.strip() and payload.quantity > 0:
        donor_name = payload.donor_or_vendor.strip()
        now_s = _now_iso()
        try:
            with m.connect() as c:
                d_row = c.execute(
                    "SELECT id FROM donors WHERE org_id=? AND lower(name)=lower(?) ORDER BY id ASC LIMIT 1",
                    (org_id, donor_name),
                ).fetchone()
                if d_row:
                    donor_id = int(d_row["id"])
                    c.execute("UPDATE donors SET last_gift=? WHERE id=?", (rdate, donor_id))
                else:
                    d_new = c.execute(
                        """INSERT INTO donors(name,donor_type,email,phone,contribution,amount,last_gift,org_id)
                           VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                        (donor_name, "Community", "", "", f"Food donations ({payload.item_name.strip()})", 0.0, rdate, org_id),
                    ).fetchone()
                    donor_id = int(d_new["id"]) if d_new else None
                if donor_id:
                    rec_ref = f"DON-{rdate.replace('-', '')}-{lot_id or int(datetime.now(timezone.utc).timestamp()) % 10000}"
                    qty_disp = int(payload.quantity) if float(payload.quantity).is_integer() else payload.quantity
                    desc = f"{qty_disp} {payload.unit or 'units'} · {payload.item_name.strip()}"
                    c.execute(
                        """INSERT INTO donations
                           (donor_id, receipt_ref, donation_type, amount, currency, payment_method, received_at,
                            restricted_purpose, in_kind_description, acknowledgement_status, notes, created_by, created_at, org_id)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (donor_id, rec_ref, "In-kind", 0.0, "USD", "In-kind drop-off", rdate, "Food Pantry Inventory", desc, "Acknowledged", f"Added automatically to inventory (Lot #{lot_id or ''})", actor, now_s, org_id),
                    )
        except Exception:
            pass
    return {"id": lot_id or 1, "item_name": payload.item_name.strip(), "available_quantity": avail, "inspection_status": norm_status}


@router.get("/inventory/lots")
def list_inventory_lots(request: Request, filter: str = Query(default="all")):
    _require_permission(request, "inventory:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    today = date.today().isoformat()
    soon_14 = (date.today() + timedelta(days=14)).isoformat()
    soon_3 = (date.today() + timedelta(days=3)).isoformat()
    m = _m()
    with m.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM sj_inventory_lots WHERE org_id=? ORDER BY COALESCE(NULLIF(use_by_date,''), NULLIF(best_by_date,''), '9999-12-31') ASC", (org_id,)).fetchall()]

    def _is_expired(r: Dict[str, Any]) -> bool:
        return bool(r["use_by_date"] and r["use_by_date"] < today)

    for r in rows:
        exp_d = r.get("use_by_date") or r.get("best_by_date") or ""
        if _is_expired(r):
            r["expiry_state"] = "expired"
        elif exp_d and today <= exp_d <= soon_3:
            r["expiry_state"] = "urgent_3d"
        elif exp_d and today <= exp_d <= soon_14:
            r["expiry_state"] = "soon_14d"
        else:
            r["expiry_state"] = "ok"

    if filter == "expired":
        rows = [r for r in rows if _is_expired(r)]
    elif filter == "expiring_soon":
        rows = [r for r in rows if (r["use_by_date"] and today <= r["use_by_date"] <= soon_14) or (r["best_by_date"] and today <= r["best_by_date"] <= soon_14)]
    elif filter == "missing_date":
        rows = [r for r in rows if not r["use_by_date"] and not r["best_by_date"] and not r["sell_by_date"]]
    elif filter == "quarantined":
        rows = [r for r in rows if r["inspection_status"] == "quarantined"]
    elif filter == "recalled":
        rows = [r for r in rows if r["inspection_status"] == "recalled"]
    elif filter == "available":
        rows = [r for r in rows if r["inspection_status"] == "accepted" and not _is_expired(r) and r["available_quantity"] > 0]
    return {"lots": rows}


def _reconcile_core_inventory_delta(c, org_id: int, item_name: str, delta_qty: float, reason: str, note: str, now_s: str) -> None:
    """Keep aggregate shelf `inventory.quantity` reconciled when lots are quarantined, recalled, written off, or accepted."""
    d_int = int(round(delta_qty))
    if d_int == 0:
        return
    try:
        inv = c.execute(
            "SELECT id, quantity FROM inventory WHERE org_id=? AND lower(name)=lower(?) LIMIT 1",
            (org_id, item_name.strip()),
        ).fetchone()
        if not inv:
            return
        cur_q = int(inv["quantity"] or 0)
        new_q = max(0, cur_q + d_int)
        actual_delta = new_q - cur_q
        c.execute("UPDATE inventory SET quantity=?, updated_at=? WHERE id=? AND org_id=?", (new_q, now_s, inv["id"], org_id))
        if actual_delta != 0:
            c.execute(
                "INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
                (inv["id"], actual_delta, reason, note, now_s, org_id),
            )
    except Exception:
        pass


@router.patch("/inventory/lots/{lot_id}/status")
def update_inventory_lot_status(lot_id: int, payload: LotStatusUpdateRequest, request: Request):
    """Transition a lot between accepted, quarantined, recalled, rejected, or pending while reconciling shelf stock."""
    _require_permission(request, "inventory:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    today = date.today().isoformat()
    now_s = _now_iso()
    new_status = payload.inspection_status
    reason = payload.reason.strip() or f"Lot status changed to {new_status}"
    m = _m()
    with m.connect() as c:
        lot = c.execute("SELECT * FROM sj_inventory_lots WHERE id=? AND org_id=?", (lot_id, org_id)).fetchone()
        if not lot:
            raise HTTPException(404, "Inventory lot not found.")
        old_status = str(lot["inspection_status"] or "").lower()
        old_avail = float(lot["available_quantity"] or 0)
        is_expired = bool(lot["use_by_date"] and str(lot["use_by_date"]) < today)
        if new_status == "accepted" and is_expired:
            raise HTTPException(409, f"Cannot accept expired lot {lot_id} (use_by_date={lot['use_by_date']}).")
        if new_status == "accepted":
            new_avail = old_avail if old_avail > 0 else float(lot["quantity"] or 0)
        else:
            new_avail = 0.0
        delta_avail = new_avail - old_avail
        c.execute(
            "UPDATE sj_inventory_lots SET inspection_status=?, available_quantity=? WHERE id=? AND org_id=?",
            (new_status, new_avail, lot_id, org_id),
        )
        c.execute(
            "INSERT INTO sj_inventory_ledger (org_id, lot_id, delta, reason, destination, actor, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (org_id, lot_id, delta_avail, f"status_{new_status}", reason, actor, now_s),
        )
        _reconcile_core_inventory_delta(c, org_id, str(lot["item_name"]), delta_avail, f"Lot {new_status}", f"Lot #{lot_id}: {reason}", now_s)
        _audit(c, org_id, actor, f"inventory_lot_{new_status}", "sj_inventory_lots", str(lot_id), f"{old_status}->{new_status}: {reason}")
    return {"lot_id": lot_id, "inspection_status": new_status, "available_quantity": new_avail, "reason": reason}


@router.post("/inventory/lots/{lot_id}/write-off")
def write_off_inventory_lot(lot_id: int, payload: LotWriteOffRequest, request: Request):
    _require_permission(request, "inventory:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    m = _m()
    with m.connect() as c:
        lot = c.execute("SELECT * FROM sj_inventory_lots WHERE id=? AND org_id=?", (lot_id, org_id)).fetchone()
        if not lot:
            raise HTTPException(404, "Inventory lot not found.")
        qty = float(lot["available_quantity"] or 0)
        c.execute(
            "UPDATE sj_inventory_lots SET available_quantity=0, inspection_status='written_off' WHERE id=? AND org_id=?",
            (lot_id, org_id),
        )
        c.execute(
            "INSERT INTO sj_inventory_ledger (org_id, lot_id, delta, reason, destination, actor, created_at) VALUES (?, ?, ?, 'write_off', ?, ?, ?)",
            (org_id, lot_id, -qty, payload.reason.strip(), actor, now_s),
        )
        _reconcile_core_inventory_delta(c, org_id, str(lot["item_name"]), -qty, "Food safety write-off", f"Lot #{lot_id}: {payload.reason.strip()}", now_s)
        _audit(c, org_id, actor, "inventory_write_off", "sj_inventory_lots", str(lot_id), payload.reason.strip())
    return {"lot_id": lot_id, "written_off_qty": qty, "status": "written_off", "reason": payload.reason.strip()}


@router.get("/inventory/trace")
def trace_donation_and_lots(
    request: Request,
    donor: str = Query(default=""),
    item: str = Query(default=""),
    lot_id: Optional[int] = Query(default=None),
):
    _require_permission(request, "inventory:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        clauses = ["org_id=?"]
        params: list[Any] = [org_id]
        if lot_id is not None:
            clauses.append("id=?")
            params.append(lot_id)
        if donor.strip():
            clauses.append("lower(donor_or_vendor) LIKE ?")
            params.append(f"%{donor.strip().lower()}%")
        if item.strip():
            clauses.append("lower(item_name) LIKE ?")
            params.append(f"%{item.strip().lower()}%")
        lots = [dict(r) for r in c.execute(f"SELECT * FROM sj_inventory_lots WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT 50", tuple(params)).fetchall()]
        traces = []
        for lot in lots:
            moves = [dict(mv) for mv in c.execute("SELECT * FROM sj_inventory_ledger WHERE org_id=? AND lot_id=? ORDER BY id ASC", (org_id, lot["id"])).fetchall()]
            distributed = sum(abs(float(mv["delta"])) for mv in moves if float(mv["delta"]) < 0 and mv["reason"] == "allocate")
            written_off = sum(abs(float(mv["delta"])) for mv in moves if float(mv["delta"]) < 0 and mv["reason"] == "write_off")
            traces.append({
                "lot_id": lot["id"],
                "donor_or_vendor": lot["donor_or_vendor"],
                "source_type": lot["source_type"],
                "item_name": lot["item_name"],
                "received_qty": float(lot["quantity"]),
                "available_qty": float(lot["available_quantity"]),
                "distributed_qty": distributed,
                "written_off_qty": written_off,
                "use_by_date": lot["use_by_date"],
                "best_by_date": lot["best_by_date"],
                "received_date": lot["received_date"],
                "movements": moves,
            })
    return {"traces": traces}


@router.post("/inventory/allocate")
def allocate_inventory(payload: InventoryAllocateRequest, request: Request):
    _require_permission(request, "inventory:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    today = date.today().isoformat()
    m = _m()
    with m.connect() as c:
        lot = c.execute("SELECT * FROM sj_inventory_lots WHERE id=? AND org_id=?", (payload.lot_id, org_id)).fetchone()
        if not lot:
            raise HTTPException(404, "Inventory lot not found.")
        if lot["inspection_status"] in ("quarantined", "recalled", "rejected", "pending"):
            raise HTTPException(409, f"Lot {payload.lot_id} is blocked from distribution (status={lot['inspection_status']}).")
        if lot["use_by_date"] and lot["use_by_date"] < today:
            raise HTTPException(409, f"Lot {payload.lot_id} is expired (use_by_date={lot['use_by_date']}) and blocked from distribution.")
        if float(lot["available_quantity"]) < payload.quantity:
            raise HTTPException(409, "Insufficient available stock in lot.")
        new_avail = float(lot["available_quantity"]) - payload.quantity
        c.execute("UPDATE sj_inventory_lots SET available_quantity=? WHERE id=?", (new_avail, payload.lot_id))
        c.execute(
            "INSERT INTO sj_inventory_ledger (org_id, lot_id, delta, reason, destination, actor, created_at) VALUES (?, ?, ?, 'allocate', ?, ?, ?)",
            (org_id, payload.lot_id, -payload.quantity, payload.destination, actor, _now_iso()),
        )
    return {"lot_id": payload.lot_id, "allocated": payload.quantity, "remaining_available": new_avail}


# ---------------------------------------------------------------------------
# PR-11 & PR-12: General Household Bags & Pantry Needs List
# ---------------------------------------------------------------------------

@router.post("/package-templates")
def create_package_template(payload: PackageTemplateRequest, request: Request):
    _require_permission(request, "packages:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        c.execute(
            "INSERT INTO sj_package_templates (org_id, name, description, created_at) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (org_id, payload.name.strip(), payload.description.strip(), _now_iso()),
        )
    return {"name": payload.name.strip(), "description": payload.description.strip()}


@router.post("/package-batches")
def create_package_batch(payload: PackageBatchRequest, request: Request):
    _require_permission(request, "packages:write")
    try:
        ensure_st_josephs_tables()
    except Exception:
        pass
    org_id = _org_id(request)
    actor = _actor(request)
    pdate = payload.prepared_date or date.today().isoformat()
    now_s = _now_iso()
    m = _m()
    batch_id = None
    with m.connect() as c:
        if not getattr(m, "DATABASE_URL", ""):
            c.execute("BEGIN IMMEDIATE")
        cur = c.execute(
            """
            INSERT INTO sj_package_batches
            (org_id, package_type, prepared_qty, distributed_qty, remaining_qty, prepared_date, prepared_by, holiday_event_id, created_at)
            VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?) RETURNING id
            """,
            (org_id, payload.package_type, payload.prepared_qty, payload.prepared_qty, pdate, actor, payload.holiday_event_id, now_s),
        )
        row = cur.fetchone()
        batch_id = row["id"] if row else getattr(cur, "lastrowid", None)
        if payload.holiday_event_id:
            c.execute(
                "UPDATE sj_holiday_events SET prepared_packages = prepared_packages + ? WHERE id=? AND org_id=?",
                (payload.prepared_qty, payload.holiday_event_id, org_id),
            )
        # Sync prepared bags atomically in the same transaction so partial writes are impossible
        pkg_name = payload.package_type.strip() or "Standard Household Bag"
        lock = " FOR UPDATE" if m.DATABASE_URL else ""
        existing = c.execute(
            "SELECT id FROM inventory WHERE org_id=? AND lower(name)=lower(?) ORDER BY id LIMIT 1" + lock,
            (org_id, pkg_name),
        ).fetchone()
        if existing:
            inv_id = existing["id"]
            c.execute("UPDATE inventory SET quantity=quantity+?,updated_at=? WHERE id=? AND org_id=?", (payload.prepared_qty, now_s, inv_id, org_id))
        else:
            inv_row = c.execute(
                """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                (pkg_name, "Prepared Bags", int(payload.prepared_qty), "bags", 10, "Distribution Area", now_s, org_id),
            ).fetchone()
            inv_id = inv_row["id"]
        c.execute(
            "INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
            (inv_id, int(payload.prepared_qty), "Prepared household bags", f"Prepared by {actor}", now_s, org_id),
        )
    return {"id": batch_id or 1, "inventory_id": inv_id, "package_type": payload.package_type, "prepared_qty": payload.prepared_qty, "remaining_qty": payload.prepared_qty}


@router.get("/package-batches")
def list_package_batches(request: Request):
    _require_permission(request, "inventory:read")
    try:
        ensure_st_josephs_tables()
    except Exception:
        pass
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM sj_package_batches WHERE org_id=? ORDER BY id DESC LIMIT 30", (org_id,)).fetchall()]
    built = sum(int(r.get("prepared_qty") or 0) for r in rows)
    given = sum(int(r.get("distributed_qty") or 0) for r in rows)
    on_hand = sum(int(r.get("remaining_qty", r.get("prepared_qty", 0)) or 0) for r in rows)
    return {"batches": rows, "reconcile": {"built": built, "given": given, "on_hand": on_hand}}


@router.post("/needs")
def upsert_pantry_need(payload: PantryNeedRequest, request: Request):
    _require_permission(request, "needs:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        c.execute(
            """
            INSERT INTO sj_pantry_needs (org_id, item_name, target_quantity, priority, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(org_id, item_name) DO UPDATE SET target_quantity=excluded.target_quantity, priority=excluded.priority, updated_by=excluded.updated_by, updated_at=excluded.updated_at
            """,
            (org_id, payload.item_name.strip(), payload.target_quantity, payload.priority, actor, _now_iso()),
        )
    return {"item_name": payload.item_name.strip(), "target_quantity": payload.target_quantity, "priority": payload.priority}


@router.get("/needs")
def get_pantry_needs(request: Request):
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    today = date.today().isoformat()
    m = _m()
    with m.connect() as c:
        needs = c.execute("SELECT * FROM sj_pantry_needs WHERE org_id=? ORDER BY item_name ASC", (org_id,)).fetchall()
        items = []
        for n in needs:
            avail_row = c.execute(
                """
                SELECT COALESCE(SUM(available_quantity), 0) AS avail
                FROM sj_inventory_lots
                WHERE org_id=? AND lower(item_name)=lower(?)
                  AND inspection_status='accepted'
                  AND (use_by_date='' OR use_by_date >= ?)
                """,
                (org_id, n["item_name"], today),
            ).fetchone()
            core_row = c.execute(
                """
                SELECT COALESCE(SUM(i.quantity - COALESCE((
                    SELECT SUM(a.quantity) FROM fulfillment_allocations a
                    WHERE a.item_id = i.id AND a.status = 'Reserved'
                ), 0)), 0) AS core_avail
                FROM inventory i
                WHERE i.org_id=? AND lower(i.name)=lower(?)
                """,
                (org_id, n["item_name"]),
            ).fetchone()
            avail = float(avail_row["avail"] or 0) + max(0.0, float((core_row["core_avail"] if core_row else 0) or 0))
            shortage = max(0.0, float(n["target_quantity"]) - avail)
            items.append({
                "item_name": n["item_name"],
                "available_quantity": avail,
                "target_quantity": float(n["target_quantity"]),
                "shortage": shortage,
                "priority": n["priority"],
                "last_updated": n["updated_at"],
            })
    return {"needs": items, "contains_household_pii": False}


# ---------------------------------------------------------------------------
# PR-13: Holiday Distributions
# ---------------------------------------------------------------------------

@router.post("/holidays")
def create_holiday_event(payload: HolidayEventRequest, request: Request):
    _require_permission(request, "holidays:write")
    if payload.template_type not in ("easter", "thanksgiving", "christmas"):
        raise HTTPException(422, "template_type must be easter, thanksgiving, or christmas.")
    try:
        ensure_st_josephs_tables()
    except Exception:
        pass
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    m = _m()
    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO sj_holiday_events
            (org_id, template_type, name, event_date, package_type, planned_packages, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
            """,
            (org_id, payload.template_type, payload.name.strip(), payload.event_date, payload.package_type, payload.planned_packages, actor, now_s),
        )
        row = cur.fetchone()
        ev_id = row["id"] if row else getattr(cur, "lastrowid", None)
    return {"id": ev_id or 1, "template_type": payload.template_type, "status": "planned"}


@router.get("/holidays")
def list_holiday_events(request: Request):
    _require_permission(request, "home:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM sj_holiday_events WHERE org_id=? ORDER BY event_date ASC, id DESC", (org_id,)).fetchall()]
    return {"events": rows}


@router.post("/holidays/{event_id}/closeout")
def closeout_holiday_event(event_id: int, request: Request):
    _require_permission(request, "holidays:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        ev = c.execute("SELECT * FROM sj_holiday_events WHERE id=? AND org_id=?", (event_id, org_id)).fetchone()
        if not ev:
            raise HTTPException(404, "Holiday event not found.")
        stats = c.execute(
            """
            SELECT COUNT(DISTINCT household_id) AS hh, COUNT(*) AS visits,
                   COALESCE(SUM(individuals_served), 0) AS inds, COALESCE(SUM(package_quantity), 0) AS pkgs
            FROM sj_visits WHERE org_id=? AND holiday_event_id=?
            """,
            (org_id, event_id),
        ).fetchone()
        if ev["status"] != "closed":
            c.execute(
                "UPDATE sj_holiday_events SET distributed_packages=?, status='closed', closed_at=? WHERE id=?",
                (int(stats["pkgs"]), _now_iso(), event_id),
            )
    return {
        "event_id": event_id,
        "status": "closed",
        "households_served": int(stats["hh"]),
        "individuals_served": int(stats["inds"]),
        "packages_distributed": int(stats["pkgs"]),
        "idempotent": True,
    }


# ---------------------------------------------------------------------------
# PR-14 & PR-15: Reconciled Reports & Partner Reporting
# ---------------------------------------------------------------------------

def _utc_bounds_for_local_dates(start_date: Optional[str], end_date: Optional[str], tz_name: str = "America/Los_Angeles") -> tuple[Optional[datetime], Optional[datetime]]:
    """Convert local YYYY-MM-DD bounds in `tz_name` (handling DST/Pacific midnight) to UTC datetimes."""
    tz_str = tz_name if isinstance(tz_name, str) and tz_name.strip() else "America/Los_Angeles"
    try:
        from zoneinfo import ZoneInfo
        tzinfo = ZoneInfo(tz_str)
    except Exception:
        tzinfo = timezone.utc
    start_utc = None
    end_utc = None
    if isinstance(start_date, str) and start_date.strip():
        d = date.fromisoformat(start_date.strip()[:10])
        start_utc = datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=tzinfo).astimezone(timezone.utc)
    if isinstance(end_date, str) and end_date.strip():
        d = date.fromisoformat(end_date.strip()[:10])
        # Exclusive end = next local midnight (handles 23h/25h DST days accurately)
        nd = d + timedelta(days=1)
        end_utc = datetime(nd.year, nd.month, nd.day, 0, 0, 0, tzinfo=tzinfo).astimezone(timezone.utc)
    return start_utc, end_utc


def _parse_ts_utc(raw: str) -> Optional[datetime]:
    s = str(raw or "").strip()
    if not s:
        return None
    if len(s) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return datetime.fromisoformat(s + "T12:00:00+00:00")
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def service_report_totals(c, org_id, start_date=None, end_date=None, tz="America/Los_Angeles"):
    start_utc, end_utc = _utc_bounds_for_local_dates(start_date, end_date, tz)
    m = _m()
    visit_rows = [
        dict(r)
        for r in c.execute(
            """
            SELECT id, household_id, request_id, visit_date, individuals_served, package_quantity, service_method, status, created_at
            FROM sj_visits WHERE org_id=? AND status='completed'
            ORDER BY id ASC
            """,
            (org_id,),
        ).fetchall()
    ]
    filtered_visits = [
        visit for visit in visit_rows
        if (not start_date or visit["visit_date"] >= start_date)
        and (not end_date or visit["visit_date"] <= end_date)
    ]

    # Reconcile with core distribution_snapshots (excluding voided rows)
    if m.DATABASE_URL:
        snapshot_ready = c.execute("SELECT to_regclass('public.distribution_snapshots') IS NOT NULL AS ready").fetchone()["ready"]
    else:
        snapshot_ready = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='distribution_snapshots'").fetchone() is not None
    filtered_snaps = []
    if snapshot_ready:
        raw_snaps = c.execute(
            """SELECT id, request_id, household_name, household_size_at_distribution, quantity, created_at
               FROM distribution_snapshots
               WHERE org_id=? AND voided_at IS NULL
               ORDER BY id ASC""",
            (org_id,),
        ).fetchall()
        for s in raw_snaps:
            sd = dict(s)
            if start_utc or end_utc:
                ts = _parse_ts_utc(sd.get("created_at") or "")
                if ts is None:
                    continue
                if start_utc and ts < start_utc:
                    continue
                if end_utc and ts >= end_utc:
                    continue
            filtered_snaps.append(sd)

    # Strictly separate UNIQUE households & UNIQUE people from total visit-event counts!
    unique_hh_sizes: dict[str, int] = {}
    total_visits = 0
    individuals_served_events = 0
    total_pkgs = 0

    for s in filtered_snaps:
        hk = f"req:{int(s['request_id'])}"
        sz = max(1, int(s.get("household_size_at_distribution") or 1))
        if hk not in unique_hh_sizes:
            unique_hh_sizes[hk] = sz
        total_visits += 1
        individuals_served_events += sz
        total_pkgs += max(1, int(s.get("quantity") or 1))

    for vr in filtered_visits:
        if vr["request_id"]:
            hk = f"req:{vr['request_id']}"
        elif vr["household_id"]:
            hk = f"sj:{vr['household_id']}"
        else:
            hk = f"visit:{vr['id']}"
        sz = max(1, int(vr.get("individuals_served") or 1))
        if hk not in unique_hh_sizes:
            unique_hh_sizes[hk] = sz
        total_visits += 1
        individuals_served_events += sz
        total_pkgs += max(1, int(vr.get("package_quantity") or 1))

    snap_filter = (
        "AND NOT EXISTS (SELECT 1 FROM distribution_snapshots ds WHERE ds.org_id=r.org_id AND ds.request_id=r.id)"
        if snapshot_ready else ""
    )
    legacy_rows = c.execute(
        """SELECT r.id,r.household,r.updated_at FROM requests r WHERE r.org_id=? AND r.status='Fulfilled'
           AND NOT EXISTS (SELECT 1 FROM sj_visits v WHERE v.org_id=r.org_id AND v.request_id=r.id) """ + snap_filter,
        (org_id,),
    ).fetchall()
    for row in legacy_rows:
        ts = _parse_ts_utc(row["updated_at"])
        if (start_utc or end_utc) and (not ts or (start_utc and ts < start_utc) or (end_utc and ts >= end_utc)):
            continue
        size = max(1, int(row["household"] or 1))
        unique_hh_sizes[f"req:{row['id']}"] = size
        total_visits += 1
        individuals_served_events += size
        total_pkgs += 1

    return unique_hh_sizes, total_visits, individuals_served_events, total_pkgs


@router.get("/reports/summary")
def get_reconciled_summary(
    request: Request,
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    tz: str = Query(default="America/Los_Angeles"),
):
    _require_permission(request, "reports:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        unique_hh_sizes, total_visits, individuals_served_events, total_pkgs = service_report_totals(
            c, org_id, start_date, end_date, tz,
        )
        inv = c.execute(
            """
            SELECT COALESCE(SUM(CASE WHEN source_type='donated' AND received_date BETWEEN ? AND ? THEN quantity ELSE 0 END), 0) AS donated_qty,
                   COALESCE(SUM(CASE WHEN source_type='purchased' AND received_date BETWEEN ? AND ? THEN quantity ELSE 0 END), 0) AS purchased_qty,
                   COALESCE(SUM(available_quantity), 0) AS current_available_qty
            FROM sj_inventory_lots WHERE org_id=?
            """,
            (start_date or "0001-01-01", end_date or "9999-12-31",
             start_date or "0001-01-01", end_date or "9999-12-31", org_id),
        ).fetchone()

    unique_hh = len(unique_hh_sizes)
    unique_people = sum(unique_hh_sizes.values())
    return {
        "unique_households_served": unique_hh,
        "unique_people_served": unique_people,
        "individuals_served": unique_people,
        "individuals_served_events": individuals_served_events,
        "partner_certified": False,
        "pii_included": False,
        "period": {"start_date": start_date, "end_date": end_date, "timezone": tz},
        "households": {
            "unique_households": unique_hh,
            "unique_people_served": unique_people,
            "total_visits": total_visits,
            "total_individuals_served": unique_people,
            "individuals_served_events": individuals_served_events,
            "total_packages_distributed": total_pkgs,
        },
        "inventory": {
            "donated_qty": float(inv["donated_qty"]),
            "purchased_qty": float(inv["purchased_qty"]),
            "current_available_qty": float(inv["current_available_qty"]),
        },
    }


@router.post("/reports/partner-export")
def create_partner_export(payload: PartnerExportRequest, request: Request):
    _require_permission(request, "reports:export")
    summary = get_reconciled_summary(
        request,
        start_date=payload.period_start or None,
        end_date=payload.period_end or None,
        tz="America/Los_Angeles",
    )
    missing: List[str] = []
    if summary["households"]["total_visits"] == 0:
        missing.append("no_visits_in_period")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO sj_partner_exports
            (org_id, partner_name, period_start, period_end, payload_json, missing_fields_json, partner_certified, exported_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?) RETURNING id
            """,
            (org_id, payload.partner_name, payload.period_start, payload.period_end, json.dumps(summary), json.dumps(missing), actor, _now_iso()),
        )
        row_exp = cur.fetchone()
        export_id = row_exp["id"] if row_exp else getattr(cur, "lastrowid", None)
    return {
        "export_id": export_id,
        "partner_name": payload.partner_name,
        "partner_certified": False,
        "missing_fields": missing,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# PR-16 & PR-17: Expenses & Central Organization Contact Directory
# ---------------------------------------------------------------------------

@router.post("/expenses")
def create_expense(payload: ExpenseCreateRequest, request: Request):
    _require_permission(request, "expenses:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    pdate = payload.purchase_date or date.today().isoformat()
    idem_key = _extract_idem_key(request, payload.idempotency_key)
    m = _m()
    now_s = _now_iso()
    linked_inv_id = None
    expense_id = None
    stored_receipt_url = payload.receipt_image_data or ""
    if stored_receipt_url:
        try:
            from object_storage import store_tenant_media
            stored_receipt_url = store_tenant_media(org_id, "receipts", stored_receipt_url)
        except ValueError as err:
            raise HTTPException(400, str(err))
    with m.connect() as c:
        if not getattr(m, "DATABASE_URL", ""):
            c.execute("BEGIN IMMEDIATE")
        if idem_key:
            cached = _check_idempotency(c, org_id, "expense_create", idem_key)
            if cached is not None:
                return cached
        final_ref = payload.receipt_ref or (f"NO_RECEIPT:{payload.no_receipt_reason}" if payload.no_receipt_reason else ("PHOTO_RECEIPT" if stored_receipt_url else ""))
        final_status = "confirmed" if (payload.receipt_ref or stored_receipt_url or payload.no_receipt_reason) else (payload.review_status if payload.review_status in ("pending_receipt", "confirmed") else "pending_receipt")
        cur = c.execute(
            """
            INSERT INTO sj_expenses
            (org_id, purchase_date, vendor, amount, category, purpose, funding_source, receipt_ref, receipt_image_data, inventory_lot_id, review_status, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
            """,
            (
                org_id, pdate, payload.vendor.strip(), payload.amount, payload.category.strip(),
                payload.purpose or payload.no_receipt_reason, payload.funding_source,
                final_ref, stored_receipt_url,
                payload.inventory_lot_id, final_status, actor, now_s,
            ),
        )
        row_id = cur.fetchone()
        expense_id = row_id["id"] if row_id else getattr(cur, "lastrowid", None)
        _audit(c, org_id, actor, "expense_created", "sj_expenses", str(expense_id or ""), f"{payload.vendor.strip()} ${payload.amount:.2f}")
        # Auto-link food purchase expenses into core inventory & movements atomically in the same transaction
        qty_to_post = int(payload.inventory_quantity or 0)
        item_name = str(payload.inventory_item_name or "").strip()
        if qty_to_post > 0 and item_name:
            existing_inv = c.execute(
                "SELECT id, quantity FROM inventory WHERE org_id=? AND lower(name)=lower(?)",
                (org_id, item_name),
            ).fetchone()
            if existing_inv:
                linked_inv_id = existing_inv["id"]
                c.execute(
                    "UPDATE inventory SET quantity=?, updated_at=? WHERE id=?",
                    (int(existing_inv["quantity"] or 0) + qty_to_post, now_s, linked_inv_id),
                )
            else:
                inv_row = c.execute(
                    """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                       VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                    (item_name, "Food", qty_to_post, payload.inventory_unit or "items", 10, "Pantry", now_s, org_id),
                ).fetchone()
                linked_inv_id = inv_row["id"]
            c.execute(
                "INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
                (linked_inv_id, qty_to_post, "Purchased food", f"Vendor: {payload.vendor.strip()} · ${payload.amount:.2f} (Expense #{expense_id or 1})", now_s, org_id),
            )
        resp = {"id": expense_id or 1, "vendor": payload.vendor.strip(), "amount": payload.amount, "category": payload.category.strip(), "linked_inventory_id": linked_inv_id}
        if idem_key:
            _save_idempotency(c, org_id, "expense_create", idem_key, resp, now_s)
    return resp


@router.post("/expenses/{expense_id}/void")
def void_expense(expense_id: int, payload: VoidRecordRequest, request: Request):
    """Void an expense with a required reason and optional linked correction record (never hard-deletes)."""
    _require_permission(request, "expenses:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    reason = payload.reason.strip()
    m = _m()
    correction_id = None
    with m.connect() as c:
        row = c.execute("SELECT * FROM sj_expenses WHERE id=? AND org_id=?", (expense_id, org_id)).fetchone()
        if not row:
            raise HTTPException(404, "Expense not found.")
        if str(row["review_status"] or "").lower() == "voided":
            raise HTTPException(409, "Expense is already voided.")
        if payload.correction and isinstance(payload.correction, dict):
            corr = payload.correction
            corr_amt = float(corr.get("amount", row["amount"]))
            if corr_amt <= 0:
                raise HTTPException(422, "Correction amount must be greater than zero.")
            cur = c.execute(
                """INSERT INTO sj_expenses
                   (org_id, purchase_date, vendor, amount, category, purpose, funding_source, receipt_ref, receipt_image_data, inventory_lot_id, review_status, recorded_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?, ?) RETURNING id""",
                (
                    org_id,
                    str(corr.get("purchase_date") or row["purchase_date"]),
                    str(corr.get("vendor") or row["vendor"]).strip(),
                    corr_amt,
                    str(corr.get("category") or row["category"]).strip(),
                    str(corr.get("purpose") or f"Correction for Expense #{expense_id}: {reason}").strip(),
                    str(corr.get("funding_source") or row["funding_source"] or ""),
                    str(corr.get("receipt_ref") or row["receipt_ref"] or ""),
                    str(row["receipt_image_data"] or ""),
                    row["inventory_lot_id"],
                    actor,
                    now_s,
                ),
            )
            r_corr = cur.fetchone()
            correction_id = r_corr["id"] if r_corr else getattr(cur, "lastrowid", None)
        c.execute(
            "UPDATE sj_expenses SET review_status='voided', void_reason=?, voided_by=?, voided_at=?, correction_id=? WHERE id=? AND org_id=?",
            (reason, actor, now_s, correction_id, expense_id, org_id),
        )
        c.execute(
            "INSERT INTO sj_void_corrections(org_id, record_type, original_id, correction_id, reason, actor, created_at) VALUES (?, 'expense', ?, ?, ?, ?, ?)",
            (org_id, expense_id, correction_id, reason, actor, now_s),
        )
        _audit(c, org_id, actor, "expense_voided", "sj_expenses", str(expense_id), f"reason={reason}; correction_id={correction_id or ''}")
    return {"ok": True, "expense_id": expense_id, "review_status": "voided", "reason": reason, "correction_id": correction_id}


@router.post("/expenses/{expense_id}/change-request")
def create_expense_change_request(expense_id: int, payload: ExpenseChangeRequestIn, request: Request):
    """Submit an expense change proposal requiring Admin approval before modifying the expense."""
    _require_permission(request, "expenses:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    m = _m()
    with m.connect() as c:
        row = c.execute("SELECT * FROM sj_expenses WHERE id=? AND org_id=?", (expense_id, org_id)).fetchone()
        if not row:
            raise HTTPException(404, "Expense not found.")
        if str(row["review_status"] or "").lower() == "voided":
            raise HTTPException(409, "Cannot request changes on a voided expense.")
        cur = c.execute(
            """INSERT INTO sj_expense_change_requests
               (org_id, expense_id, proposed_vendor, proposed_amount, proposed_category, proposed_purpose, reason, status, requested_by, requested_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'pending_approval', ?, ?) RETURNING id""",
            (
                org_id,
                expense_id,
                payload.proposed_vendor.strip() if payload.proposed_vendor is not None else None,
                payload.proposed_amount,
                payload.proposed_category.strip() if payload.proposed_category is not None else None,
                payload.proposed_purpose.strip() if payload.proposed_purpose is not None else None,
                payload.reason.strip(),
                actor,
                now_s,
            ),
        )
        r = cur.fetchone()
        req_id = r["id"] if r else getattr(cur, "lastrowid", None)
        _audit(c, org_id, actor, "expense_change_requested", "sj_expense_change_requests", str(req_id or ""), f"expense_id={expense_id}; reason={payload.reason.strip()}")
    return {"id": req_id, "expense_id": expense_id, "status": "pending_approval", "reason": payload.reason.strip()}


@router.get("/expenses/change-requests")
def list_expense_change_requests(request: Request):
    _require_permission(request, "expenses:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM sj_expense_change_requests WHERE org_id=? ORDER BY id DESC LIMIT 100", (org_id,)).fetchall()]
    return {"change_requests": rows}


@router.post("/expenses/change-requests/{req_id}/decide")
def decide_expense_change_request(req_id: int, payload: ExpenseChangeDecisionIn, request: Request):
    """Admin-only approval/rejection of a proposed expense change."""
    _require_permission(request, "rbac:manage")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    m = _m()
    with m.connect() as c:
        cr = c.execute("SELECT * FROM sj_expense_change_requests WHERE id=? AND org_id=?", (req_id, org_id)).fetchone()
        if not cr:
            raise HTTPException(404, "Expense change request not found.")
        if cr["status"] != "pending_approval":
            raise HTTPException(409, f"Change request already decided ({cr['status']}).")
        new_status = "approved" if payload.decision == "approve" else "rejected"
        if new_status == "approved":
            exp = c.execute("SELECT * FROM sj_expenses WHERE id=? AND org_id=?", (cr["expense_id"], org_id)).fetchone()
            if not exp:
                raise HTTPException(404, "Linked expense not found.")
            c.execute(
                """UPDATE sj_expenses
                   SET vendor=?, amount=?, category=?, purpose=?
                   WHERE id=? AND org_id=?""",
                (
                    cr["proposed_vendor"] if cr["proposed_vendor"] is not None else exp["vendor"],
                    cr["proposed_amount"] if cr["proposed_amount"] is not None else exp["amount"],
                    cr["proposed_category"] if cr["proposed_category"] is not None else exp["category"],
                    cr["proposed_purpose"] if cr["proposed_purpose"] is not None else exp["purpose"],
                    cr["expense_id"],
                    org_id,
                ),
            )
        c.execute(
            "UPDATE sj_expense_change_requests SET status=?, decided_by=?, decided_at=?, decision_note=? WHERE id=? AND org_id=?",
            (new_status, actor, now_s, payload.decision_note.strip(), req_id, org_id),
        )
        _audit(c, org_id, actor, f"expense_change_{new_status}", "sj_expense_change_requests", str(req_id), f"expense_id={cr['expense_id']}; note={payload.decision_note.strip()}")
    return {"id": req_id, "expense_id": cr["expense_id"], "status": new_status, "decided_by": actor}


@router.get("/expenses")
def list_expenses(request: Request):
    _require_permission(request, "expenses:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM sj_expenses WHERE org_id=? ORDER BY purchase_date DESC, id DESC LIMIT 500", (org_id,)).fetchall()]
    return {"expenses": rows}


@router.get("/expenses/export.csv")
def export_expenses_csv(request: Request):
    import csv
    import io
    from fastapi.responses import Response

    _require_permission(request, "expenses:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM sj_expenses WHERE org_id=? ORDER BY purchase_date DESC, id DESC", (org_id,)).fetchall()]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Date", "Vendor", "Amount ($)", "Category", "Notes / Purpose", "Receipt Status", "Receipt Attached", "Recorded By", "Recorded At"])
    for r in rows:
        has_photo = "Yes" if r.get("receipt_image_data") else "No"
        writer.writerow([
            r.get("id", ""),
            r.get("purchase_date", ""),
            r.get("vendor", ""),
            f"{float(r.get('amount') or 0):.2f}",
            r.get("category", ""),
            r.get("purpose", ""),
            r.get("review_status", ""),
            has_photo,
            r.get("recorded_by", ""),
            r.get("created_at", ""),
        ])
    filename = f"harborlight-expenses-receipts-{date.today().isoformat()}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.patch("/expenses/{expense_id}/confirm-receipt")
def confirm_expense_receipt(expense_id: int, request: Request):
    _require_permission(request, "expenses:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    m = _m()
    with m.connect() as c:
        row = c.execute("SELECT * FROM sj_expenses WHERE id=? AND org_id=?", (expense_id, org_id)).fetchone()
        if not row:
            raise HTTPException(404, "Expense not found.")
        c.execute("UPDATE sj_expenses SET review_status='confirmed' WHERE id=? AND org_id=?", (expense_id, org_id))
        _audit(c, org_id, actor, "expense_receipt_confirmed", "sj_expenses", str(expense_id), "Receipt confirmed")
    return {"id": expense_id, "review_status": "confirmed"}


def _ensure_budget_table(c):
    m = _m()
    if m.DATABASE_URL:
        return
    c.execute(
        """CREATE TABLE IF NOT EXISTS sj_budgets (
            org_id INTEGER PRIMARY KEY,
            monthly_budget REAL NOT NULL DEFAULT 0,
            updated_by TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )"""
    )


class BudgetUpdateRequest(BaseModel):
    monthly_budget: float = Field(ge=0, le=10_000_000)


@router.get("/expenses/budget")
def get_expense_budget(request: Request):
    _require_permission(request, "expenses:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        _ensure_budget_table(c)
        row = c.execute("SELECT monthly_budget, updated_by, updated_at FROM sj_budgets WHERE org_id=?", (org_id,)).fetchone()
    return {
        "monthly_budget": float(row["monthly_budget"]) if row else 0.0,
        "updated_by": row["updated_by"] if row else "",
        "updated_at": row["updated_at"] if row else "",
    }


@router.put("/expenses/budget")
def set_expense_budget(payload: BudgetUpdateRequest, request: Request):
    _require_permission(request, "expenses:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    m = _m()
    with m.connect() as c:
        _ensure_budget_table(c)
        existing = c.execute("SELECT org_id FROM sj_budgets WHERE org_id=?", (org_id,)).fetchone()
        if existing:
            c.execute("UPDATE sj_budgets SET monthly_budget=?, updated_by=?, updated_at=? WHERE org_id=?", (float(payload.monthly_budget), actor, now, org_id))
        else:
            c.execute("INSERT INTO sj_budgets (org_id, monthly_budget, updated_by, updated_at) VALUES (?, ?, ?, ?)", (org_id, float(payload.monthly_budget), actor, now))
        _audit(c, org_id, actor, "expense_budget_updated", "sj_budgets", str(org_id), f"Monthly budget set to ${payload.monthly_budget:.2f}")
    return {"monthly_budget": float(payload.monthly_budget), "updated_by": actor, "updated_at": now}


@router.get("/expenses/summary")
def expenses_summary(request: Request):
    _require_permission(request, "expenses:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        _ensure_budget_table(c)
        total = float(c.execute("SELECT COALESCE(SUM(amount), 0) AS total FROM sj_expenses WHERE org_id=? AND review_status != 'voided'", (org_id,)).fetchone()["total"] or 0.0)
        by_cat = c.execute("SELECT category, SUM(amount) AS total FROM sj_expenses WHERE org_id=? AND review_status != 'voided' GROUP BY category", (org_id,)).fetchall()
    b_row = None
    try:
        with m.connect() as c2:
            b_row = c2.execute("SELECT monthly_budget FROM sj_budgets WHERE org_id=?", (org_id,)).fetchone()
    except Exception:
        b_row = None
    monthly_budget = float(b_row["monthly_budget"]) if b_row else 0.0
    remaining_budget = round(monthly_budget - total, 2) if monthly_budget > 0 else None
    percent_used = round((total / monthly_budget) * 100.0, 1) if monthly_budget > 0 else None
    over_budget = bool(monthly_budget > 0 and total > monthly_budget)
    return {
        "total_spending": round(total, 2),
        "by_category": [dict(r) for r in by_cat],
        "monthly_budget": round(monthly_budget, 2),
        "remaining_budget": remaining_budget,
        "percent_used": percent_used,
        "over_budget": over_budget,
    }


@router.get("/expenses/report.pdf")
def download_expenses_report_pdf(request: Request):
    """Download a native server-generated PDF Receipts & Expenses Report."""
    from fastapi.responses import Response
    from pdf_reports import build_simple_pdf

    _require_permission(request, "expenses:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    branding = m._org_branding(org_id) if hasattr(m, "_org_branding") else {"org_name": "Harborlight Pantry"}
    org_name = branding.get("org_name") or "Harborlight Pantry"
    summary = expenses_summary(request)
    with m.connect() as c:
        rows = c.execute(
            "SELECT purchase_date, vendor, category, amount, purpose, receipt_ref, review_status, receipt_image_data FROM sj_expenses WHERE org_id=? ORDER BY purchase_date DESC, id DESC",
            (org_id,),
        ).fetchall()

    budget_lines = [f"Total Spending: ${summary['total_spending']:.2f} across {len(rows)} expense record(s)"]
    if summary["monthly_budget"] > 0:
        status_txt = "OVER BUDGET" if summary["over_budget"] else "Within Budget"
        budget_lines.append(
            f"Monthly Operating Budget: ${summary['monthly_budget']:.2f}  |  Remaining: ${summary['remaining_budget']:.2f} ({summary['percent_used']}% used - {status_txt})"
        )
    cat_lines = [f"{r['category']}: ${float(r['total']):.2f}" for r in summary["by_category"]] or ["No categorized spending yet."]
    item_lines = [
        f"{r['purchase_date']}  |  {r['vendor']}  |  ${float(r['amount']):.2f}  |  {r['category']}  |  "
        f"{'Receipt Photo Attached' if r['receipt_image_data'] else (r['receipt_ref'] or r['review_status'])}"
        + (f" - {r['purpose']}" if r["purpose"] else "")
        for r in rows
    ] or ["No expenses recorded yet."]

    pdf_bytes = build_simple_pdf(
        title=f"{org_name} - Receipts & Expenses Report",
        subtitle=f"Generated: {_now_iso()}  |  Financial Accountability & Receipt Audit Pack",
        sections=[
            ("Budget & Spending Summary", budget_lines),
            ("Spending by Category", cat_lines),
            ("Itemized Receipts & Expenses", item_lines),
        ],
        footer=f"{org_name}  |  Harborlight Financial Accountability",
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="harborlight-receipts-expenses.pdf"'},
    )


@router.post("/contacts")
def create_contact(payload: ContactCreateRequest, request: Request):
    _require_permission(request, "contacts:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    now_s = _now_iso()
    m = _m()
    with m.connect() as c:
        cur = c.execute(
            """
            INSERT INTO sj_contacts
            (org_id, organization_name, contact_name, role, email, phone, address, website, category, preferred_contact, notes, active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?) RETURNING id
            """,
            (
                org_id, payload.organization_name.strip(), payload.contact_name.strip(), payload.role,
                payload.email, payload.phone, payload.address, payload.website, payload.category,
                payload.preferred_contact, payload.notes, now_s,
            ),
        )
        row = cur.fetchone()
        cid = row["id"] if row else getattr(cur, "lastrowid", None)
    return {"id": cid or 1, "organization_name": payload.organization_name.strip(), "active": True}


@router.get("/contacts")
def list_contacts(request: Request, q: str = Query(default="")):
    _require_permission(request, "contacts:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    like = f"%{q.strip()}%"
    m = _m()
    with m.connect() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM sj_contacts WHERE org_id=? AND active=1 AND (organization_name LIKE ? OR contact_name LIKE ?) ORDER BY organization_name ASC",
            (org_id, like, like),
        ).fetchall()]
    return {"contacts": rows}


# ---------------------------------------------------------------------------
# PR-18, PR-19, PR-20: MovingOn-Style Camera & AI Drafts (Human-Controlled)
# ---------------------------------------------------------------------------

UPLOAD_DIR = Path("data/st_josephs_uploads")


def _save_restricted_upload(filename: str, content: bytes) -> str:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", filename or "capture.jpg")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    dest = UPLOAD_DIR / f"{stamp}_{safe_name}"
    dest.write_bytes(content)
    return str(dest)


async def _call_gemini_vision(image_bytes: bytes, mime_type: str, prompt: str) -> Optional[Dict[str, Any]]:
    """Call Gemini Vision API if GEMINI_API_KEY is configured; never invent unreadable fields."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.getenv("GEMINI_VISION_MODEL", "gemini-2.5-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type or "image/jpeg",
                            "data": base64.b64encode(image_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    try:
        import httpx

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                return None
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


@router.post("/ai/food-photo-draft")
def ai_food_photo_draft(payload: AiDraftRequest, request: Request):
    _require_permission(request, "ai:draft")
    return {
        "draft": True,
        "auto_committed": False,
        "requires_human_confirmation": True,
        "suggested_item": payload.hint or "Unverified Food Item",
        "suggested_category": "General",
        "suggested_quantity": None,
        "visible_expiration_date": None,
        "image_ref": payload.image_ref,
    }


class AiImageUploadRequest(BaseModel):
    filename: str = "capture.jpg"
    mime_type: str = "image/jpeg"
    image_base64: str
    hint: str = ""
    package_type: str = "Standard Household Bag"


class CatalogItemEntry(BaseModel):
    item_name: str
    category: str = "General"
    quantity: float = Field(gt=0)
    unit: str = "units"


class CatalogConfirmRequest(BaseModel):
    items: List[CatalogItemEntry]
    image_ref: str = ""


def _group_catalog_items(raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group identical items by normalized name and sum their quantities."""
    grouped: Dict[str, Dict[str, Any]] = {}
    for entry in raw_items:
        name = str(entry.get("item_name") or "").strip()
        if not name:
            continue
        key = re.sub(r"\s+", " ", name.lower())
        qty = float(entry.get("quantity") or 0)
        if qty <= 0:
            continue
        if key not in grouped:
            grouped[key] = {
                "item_name": name,
                "category": str(entry.get("category") or "General").strip() or "General",
                "quantity": qty,
                "unit": str(entry.get("unit") or "units").strip() or "units",
            }
        else:
            grouped[key]["quantity"] += qty
    return list(grouped.values())


def _classify_food_safety_date(item_name: str, category: str, date_label_type: str, printed_date: str) -> dict[str, Any]:
    """Classify printed package date using standard food-bank Best-By vs Use-By rules (human review required)."""
    low = f"{item_name} {category}".lower()
    dtype = str(date_label_type or "none").strip().lower()
    pdate = str(printed_date or "").strip()
    is_infant = any(k in low for k in ("formula", "infant", "baby food"))
    is_perishable = any(k in low for k in ("milk", "dairy", "meat", "poultry", "fish", "deli", "egg", "yogurt", "produce", "fresh"))
    if not pdate or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", pdate):
        return {
            "safety_status": "check_label",
            "can_distribute": True,
            "badge": "Check Label",
            "guidance": "Date not clearly readable in photo — inspect package date manually before distributing.",
        }
    today = date.today().isoformat()
    soon_cutoff = (date.today() + timedelta(days=7)).isoformat()
    if pdate < today:
        if is_infant:
            return {
                "safety_status": "blocked_expired",
                "can_distribute": False,
                "badge": "DO NOT DISTRIBUTE (Infant)",
                "guidance": "Infant formula and baby food must NEVER be distributed past the printed date.",
            }
        if dtype in ("use_by", "exp", "expiration") or is_perishable:
            return {
                "safety_status": "blocked_expired",
                "can_distribute": False,
                "badge": "EXPIRED — Do Not Distribute",
                "guidance": f"Past {dtype.replace('_', '-').title()} date ({pdate}) on perishable/strict item — quarantine or discard.",
            }
        return {
            "safety_status": "past_best_by_ok",
            "can_distribute": True,
            "badge": "Past Best-By (Usually OK)",
            "guidance": f"Past {dtype.replace('_', '-').title()} ({pdate}). Shelf-stable items are generally safe past Best-By if seal/can is undamaged — verify St. Joseph's policy.",
        }
    if pdate <= soon_cutoff:
        return {
            "safety_status": "expiring_soon",
            "can_distribute": True,
            "badge": "Expiring Soon (Distribute First)",
            "guidance": f"Dated {pdate} (within 7 days) — prioritize for earliest distribution (FEFO).",
        }
    return {
        "safety_status": "fresh",
        "can_distribute": True,
        "badge": "Safe / Fresh",
        "guidance": f"In-date ({dtype.replace('_', '-').title() if dtype != 'none' else 'Date'} {pdate}).",
    }


@router.post("/ai/food-photo-upload")
async def ai_food_photo_upload(payload: AiImageUploadRequest, request: Request):
    _require_permission(request, "ai:draft")
    b64 = payload.image_base64.split(",")[-1]
    try:
        content = base64.b64decode(b64)
    except Exception:
        raise HTTPException(422, "Invalid base64 image payload.")
    saved_path = _save_restricted_upload(payload.filename, content)
    prompt = (
        "Identify every food item visible in this photo and count the quantity of each item. "
        "Group identical items together. If a printed date label is clearly legible on a package, read the exact label prefix "
        "('best_by', 'sell_by', 'use_by', or 'none') and date in YYYY-MM-DD format; NEVER guess an unreadable date (leave printed_date empty). "
        "Return strict JSON with key 'items' as an array of objects: "
        "[{\"item_name\": string, \"category\": string, \"quantity\": number, \"unit\": string, "
        "\"date_label_type\": \"best_by\"|\"sell_by\"|\"use_by\"|\"none\", \"printed_date\": string, \"date_confidence\": \"high\"|\"medium\"|\"low\"|\"unreadable\"}]."
    )
    ai = await _call_gemini_vision(content, payload.mime_type, prompt) or {}
    raw_items = ai.get("items") if isinstance(ai.get("items"), list) else []
    grouped_items = _group_catalog_items(raw_items)
    # Preserve date metadata and attach food-safety classification per item
    meta_by_name = {}
    for r in raw_items:
        if isinstance(r, dict) and r.get("item_name"):
            k = re.sub(r"\s+", " ", str(r["item_name"]).strip().lower())
            if k not in meta_by_name or r.get("printed_date"):
                meta_by_name[k] = r
    if not grouped_items and payload.hint.strip():
        grouped_items = [{"item_name": payload.hint.strip(), "category": "General", "quantity": 1, "unit": "units"}]
    for it in grouped_items:
        k = re.sub(r"\s+", " ", str(it["item_name"]).strip().lower())
        meta = meta_by_name.get(k, {})
        dtype = str(meta.get("date_label_type") or "none").lower()
        pdate = str(meta.get("printed_date") or "").strip()
        it["date_label_type"] = dtype
        it["printed_date"] = pdate
        it["date_confidence"] = str(meta.get("date_confidence") or ("high" if pdate else "unreadable"))
        it["safety"] = _classify_food_safety_date(it["item_name"], it.get("category", "General"), dtype, pdate)
    return {
        "draft": True,
        "auto_committed": False,
        "requires_human_confirmation": True,
        "vision_provider": "gemini" if ai else "manual_fallback",
        "grouped_items": grouped_items,
        "total_items_detected": sum(i["quantity"] for i in grouped_items),
        "image_ref": saved_path,
    }


@router.post("/ai/catalog/confirm")
def confirm_camera_catalog(payload: CatalogConfirmRequest, request: Request):
    """Confirm human-reviewed camera counts and merge into the grouped item catalog."""
    _require_permission(request, "ai:draft")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    grouped = _group_catalog_items([i.model_dump() for i in payload.items])
    if not grouped:
        raise HTTPException(422, "At least one valid item with quantity > 0 is required.")
    m = _m()
    # Always post confirmed camera items directly into core inventory & movements ledger
    with m.connect() as c:
        for item in grouped:
            qty_int = max(1, int(round(float(item["quantity"]))))
            existing_inv = c.execute(
                "SELECT id, quantity FROM inventory WHERE org_id=? AND lower(name)=lower(?)",
                (org_id, item["item_name"]),
            ).fetchone()
            if existing_inv:
                inv_id = existing_inv["id"]
                c.execute(
                    "UPDATE inventory SET quantity=?, updated_at=? WHERE id=?",
                    (int(existing_inv["quantity"] or 0) + qty_int, now, inv_id),
                )
            else:
                inv_row = c.execute(
                    """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                       VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                    (item["item_name"], item.get("category") or "Food", qty_int, item.get("unit") or "units", 10, "Pantry", now, org_id),
                ).fetchone()
                inv_id = inv_row["id"]
            c.execute(
                "INSERT INTO movements(item_id,delta,reason,note,created_at,org_id) VALUES(?,?,?,?,?,?)",
                (inv_id, qty_int, "Camera scan intake", f"Confirmed by {actor}", now, org_id),
            )
    catalog_rows: list[dict[str, Any]] = []
    with m.connect() as c:
        for item in grouped:
            key = re.sub(r"\s+", " ", item["item_name"].lower())
            c.execute(
                """
                INSERT INTO sj_camera_catalog
                (org_id, item_key, item_name, category, total_quantity, unit, capture_count, last_image_ref, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                ON CONFLICT(org_id, item_key) DO UPDATE SET
                    total_quantity = sj_camera_catalog.total_quantity + excluded.total_quantity,
                    capture_count = sj_camera_catalog.capture_count + 1,
                    last_image_ref = excluded.last_image_ref,
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (org_id, key, item["item_name"], item["category"], item["quantity"], item["unit"], payload.image_ref, actor, now),
            )
        rows = c.execute(
            "SELECT item_name, category, total_quantity, unit, capture_count, updated_at FROM sj_camera_catalog WHERE org_id=? ORDER BY item_name ASC",
            (org_id,),
        ).fetchall()
        catalog_rows = [dict(r) for r in rows]
    return {"status": "confirmed", "items_added": len(grouped), "catalog": catalog_rows}


@router.get("/barcode/{code}")
def lookup_barcode(code: str, request: Request):
    """Lookup a global food barcode in local pantry inventory first, then Open Food Facts."""
    _require_permission(request, "inventory:read")
    clean = re.sub(r"[^0-9A-Za-z-]+", "", str(code or "").strip())
    if len(clean) < 4 or len(clean) > 32:
        raise HTTPException(422, "Invalid barcode.")
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        local = c.execute(
            "SELECT id, name, category, unit, quantity FROM inventory WHERE org_id=? AND (name LIKE ? OR location LIKE ?) LIMIT 1",
            (org_id, f"%{clean}%", f"%{clean}%"),
        ).fetchone()
        if local:
            return {"found": True, "source": "local_inventory", "barcode": clean, "item_name": local["name"], "category": local["category"], "unit": local["unit"]}
    try:
        import httpx
        resp = httpx.get(f"https://world.openfoodfacts.org/api/v2/product/{clean}.json", timeout=3.0)
        if resp.status_code == 200:
            prod = resp.json().get("product") or {}
            pname = str(prod.get("product_name") or "").strip()
            if pname:
                return {"found": True, "source": "open_food_facts", "barcode": clean, "item_name": pname[:120], "category": "Food", "unit": "units"}
    except Exception:
        pass
    return {"found": False, "source": "none", "barcode": clean, "item_name": "", "category": "Food", "unit": "units"}


@router.get("/ai/catalog")
def get_camera_catalog(request: Request):
    """Return the grouped catalog of all camera-captured items and their total quantities."""
    _require_permission(request, "ai:draft")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        rows = c.execute(
            "SELECT item_name, category, total_quantity, unit, capture_count, updated_at FROM sj_camera_catalog WHERE org_id=? ORDER BY item_name ASC",
            (org_id,),
        ).fetchall()
    return {"catalog": [dict(r) for r in rows], "distinct_items": len(rows)}


@router.post("/ai/bag-count-draft")
def ai_bag_count_draft(payload: AiDraftRequest, request: Request):
    _require_permission(request, "ai:draft")
    return {
        "draft": True,
        "auto_committed": False,
        "requires_human_confirmation": True,
        "package_type": payload.hint or "Standard Household Bag",
        "estimated_bag_count": None,
        "confidence": "manual_review_required",
        "image_ref": payload.image_ref,
    }


@router.post("/ai/bag-count-upload")
async def ai_bag_count_upload(payload: AiImageUploadRequest, request: Request):
    _require_permission(request, "ai:draft")
    b64 = payload.image_base64.split(",")[-1]
    try:
        content = base64.b64decode(b64)
    except Exception:
        raise HTTPException(422, "Invalid base64 image payload.")
    saved_path = _save_restricted_upload(payload.filename, content)
    prompt = (
        "Count the prepared food pantry bags visible in this photo. Return strict JSON with keys: "
        "estimated_bag_count (integer or null if unclear), confidence ('high', 'medium', 'low', or 'manual_review_required')."
    )
    ai = await _call_gemini_vision(content, payload.mime_type, prompt) or {}
    return {
        "draft": True,
        "auto_committed": False,
        "requires_human_confirmation": True,
        "vision_provider": "gemini" if ai else "manual_fallback",
        "package_type": payload.package_type or payload.hint or "Standard Household Bag",
        "estimated_bag_count": ai.get("estimated_bag_count"),
        "confidence": ai.get("confidence") or "manual_review_required",
        "image_ref": saved_path,
    }


@router.post("/ai/receipt-ocr-draft")
def ai_receipt_ocr_draft(payload: AiDraftRequest, request: Request):
    _require_permission(request, "ai:draft")
    return {
        "draft": True,
        "auto_approved": False,
        "requires_human_confirmation": True,
        "vendor": payload.hint or "",
        "total": None,
        "image_ref": payload.image_ref,
    }


@router.post("/ai/receipt-ocr-upload")
async def ai_receipt_ocr_upload(payload: AiImageUploadRequest, request: Request):
    _require_permission(request, "ai:draft")
    b64 = payload.image_base64.split(",")[-1]
    try:
        content = base64.b64decode(b64)
    except Exception:
        raise HTTPException(422, "Invalid base64 image payload.")
    saved_path = _save_restricted_upload(payload.filename, content)
    prompt = (
        "Extract readable receipt fields for a food pantry purchase. Return strict JSON with keys: "
        "vendor (string or null), purchase_date (YYYY-MM-DD or null), subtotal (number or null), "
        "tax (number or null), total (number or null), "
        "category (one of 'Food Purchase', 'Supplies', 'Utilities', 'Other'), "
        "purpose (short 3-8 word summary of what was bought, or null), "
        "line_items (array of {name, quantity, price}). "
        "Never invent unreadable totals or dates."
    )
    ai = await _call_gemini_vision(content, payload.mime_type, prompt) or {}
    return {
        "draft": True,
        "auto_approved": False,
        "requires_human_confirmation": True,
        "vision_provider": "gemini" if ai else "manual_fallback",
        "vendor": ai.get("vendor") or payload.hint or "",
        "purchase_date": ai.get("purchase_date"),
        "subtotal": ai.get("subtotal"),
        "tax": ai.get("tax"),
        "total": ai.get("total"),
        "category": ai.get("category") or "Food Purchase",
        "purpose": ai.get("purpose") or "",
        "line_items": ai.get("line_items") or [],
        "image_ref": saved_path,
    }


# ---------------------------------------------------------------------------
# PR-21: Director Home Screen Operational Priorities
# ---------------------------------------------------------------------------

class GiveGeneralBagsRequest(BaseModel):
    request_id: Optional[int] = None
    household_name: str = ""
    household_size: int = Field(default=1, ge=1, le=50)
    bag_quantity: int = Field(default=1, ge=1, le=50)
    representative_name: str = ""
    note: str = ""
    idempotency_key: Optional[str] = None
    allergy_checked: bool = False
    substitution_note: str = ""


def _get_effective_weekly_bag_items(c, org_id: int, week_number: Optional[int] = None) -> tuple[int, List[Dict[str, Any]]]:
    """Return (week_number, items) for the requested or current active week (Weeks 2-4 inherit Week 1 core staples)."""
    iso_week = date.today().isocalendar()[1]
    target_wk = int(week_number) if week_number in (1, 2, 3, 4) else (((iso_week - 1) % 4) + 1)
    rows_by_week: Dict[int, Dict[str, List[Dict[str, Any]]]] = {}
    for r in c.execute(
        "SELECT week_number, items_json FROM sj_rotating_bag_plans WHERE org_id = ? ORDER BY week_number ASC",
        (org_id,),
    ).fetchall():
        try:
            parsed = json.loads(r["items_json"] or "[]")
        except Exception:
            parsed = []
        if isinstance(parsed, dict):
            core_items = _clean_bag_items(parsed.get("core_items", []))
            rotating_items = _clean_bag_items(parsed.get("rotating_items", []))
        else:
            core_items = _clean_bag_items(parsed)
            rotating_items = []
        rows_by_week[int(r["week_number"])] = {
            "core_items": core_items,
            "rotating_items": rotating_items,
        }
    week1_core = rows_by_week.get(1, {}).get("core_items", [])
    if target_wk in rows_by_week:
        rec = rows_by_week[target_wk]
        effective_core = rec["core_items"] if rec["core_items"] else (week1_core if target_wk > 1 else [])
        items = list(effective_core) + list(rec["rotating_items"])
    else:
        effective_core = week1_core if target_wk > 1 else []
        default_rot = list(DEFAULT_WEEKLY_ROTATING_ITEMS.get(target_wk, []))
        items = list(effective_core) + default_rot
    return target_wk, items


def _deduct_bag_items_from_inventory(
    c,
    org_id: int,
    bag_items: List[Dict[str, Any]],
    bag_count: int,
    note_text: str,
    now_s: str,
) -> List[Dict[str, Any]]:
    """Deduct each specific item * bag_count from `inventory`, record `movements`, and deduct FEFO from `sj_inventory_lots`."""
    deductions: List[Dict[str, Any]] = []
    if bag_count <= 0:
        return deductions
    lock = " FOR UPDATE" if _m().DATABASE_URL else ""
    # Acquire ingredient locks in a stable order when several volunteers prepare bags.
    for it in sorted(bag_items, key=lambda item: item["item_name"].lower()):
        name = it["item_name"]
        needed = it["quantity"] * bag_count
        item = c.execute(
            "SELECT id,name,quantity,unit FROM inventory WHERE org_id=? AND lower(name)=lower(?) ORDER BY id LIMIT 1" + lock,
            (org_id, name),
        ).fetchone()
        if not item or item["quantity"] < needed:
            raise HTTPException(409, f"Not enough '{name}' in stock to prepare {bag_count} bags.")
        consume_safe_lots_fefo(c, org_id, item["name"], needed, note_text, "system", now_s, allocations=[])
        _package_movement(c, org_id, item["id"], -needed, "Packed bag ingredients", note_text, now_s)
        deductions.append({
            "item_name": name, "quantity_per_bag": it["quantity"], "required": needed,
            "subtracted": needed, "remaining_in_inventory": item["quantity"] - needed,
            "matched_inventory": True,
        })
    return deductions


@router.post("/give-general-bags")
@router.post("/give-bags")
def give_general_household_bags(payload: GiveGeneralBagsRequest, request: Request):
    """Simple 1-step intake/distribution: give a quantity of Standard Household Bags and update all counts."""
    _require_permission(request, "visits:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    today_s = date.today().isoformat()
    idem_key = _extract_idem_key(request, payload.idempotency_key)
    m = _m()

    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        lock = " FOR UPDATE" if m.DATABASE_URL else ""
        bag_item = _package_inventory(c, org_id, "Standard Household Bag", lock)
        if idem_key:
            cached = _check_idempotency(c, org_id, "give_bags", idem_key)
            if cached is not None:
                return cached
        avail_bags = int(bag_item["quantity"] or 0) if bag_item else 0
        if avail_bags < int(payload.bag_quantity):
            raise HTTPException(
                409,
                f"Not enough General Household Bags in stock ({avail_bags} available, need {payload.bag_quantity}). Build more General Household Bags in Inventory first.",
            )
        bag_id = bag_item["id"]
        new_qty = avail_bags - int(payload.bag_quantity)

        # 2. Resolve or create household request & enforce food allergy / dietary safety
        req_id = payload.request_id
        hh_name = payload.household_name.strip()
        recorded_allergies: List[str] = []
        if req_id:
            row = c.execute("SELECT id, name, household, dietary_flags FROM requests WHERE id=? AND org_id=?", (req_id, org_id)).fetchone()
            if not row:
                raise HTTPException(404, "Household not found.")
            hh_name = row["name"]
            try:
                for fl in json.loads(dict(row).get("dietary_flags") or "[]"):
                    if str(fl).strip():
                        recorded_allergies.append(str(fl).strip())
            except Exception:
                pass
        else:
            if not hh_name:
                raise HTTPException(422, "Household name is required.")
            existing = c.execute("SELECT id, dietary_flags FROM requests WHERE org_id=? AND lower(name)=lower(?) ORDER BY id DESC LIMIT 1", (org_id, hh_name)).fetchone()
            if existing:
                req_id = existing["id"]
                try:
                    for fl in json.loads(dict(existing).get("dietary_flags") or "[]"):
                        if str(fl).strip():
                            recorded_allergies.append(str(fl).strip())
                except Exception:
                    pass
        # Also check sj_households for recorded allergies or dietary restrictions
        try:
            sj_hh = c.execute(
                "SELECT allergies, dietary_restrictions FROM sj_households WHERE org_id=? AND lower(primary_contact)=lower(?) ORDER BY id DESC LIMIT 1",
                (org_id, hh_name),
            ).fetchone()
            if sj_hh:
                sj_d = dict(sj_hh)
                for raw_field in (sj_d.get("allergies"), sj_d.get("dietary_restrictions")):
                    for part in str(raw_field or "").split(","):
                        p = part.strip()
                        if p and p not in recorded_allergies:
                            recorded_allergies.append(p)
        except Exception:
            pass
        if recorded_allergies and not payload.allergy_checked:
            raise HTTPException(
                409,
                f"Food allergy & dietary safety check required for {hh_name} ({', '.join(recorded_allergies)}). Confirm allergy_checked=true and record any substitution_note before handing out bags.",
            )
        if req_id:
            c.execute("UPDATE requests SET household=?, status='Fulfilled', updated_at=? WHERE id=?", (payload.household_size, now_s, req_id))
        else:
            import secrets as _sec
            ref = f"SJ-{today_s.replace('-', '')}-{_sec.token_hex(4).upper()}"
            created = c.execute(
                """INSERT INTO requests(ref,name,phone,email,household,need,urgency,notes,status,created_at,updated_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (ref, hh_name, "", "", payload.household_size, "General Household Bag", "Standard", payload.note or "", "Fulfilled", now_s, now_s, org_id),
            ).fetchone()
            req_id = created["id"] if created else 1

        note_txt = f"Gave {payload.bag_quantity} General Household Bag(s) to {hh_name} (family of {payload.household_size})"
        if payload.representative_name.strip():
            note_txt += f" · Picked up by neighbor: {payload.representative_name.strip()}"
        if recorded_allergies:
            note_txt += f" · Allergy/Dietary checked ({', '.join(recorded_allergies)})"
        if payload.substitution_note.strip():
            note_txt += f" · Substitution: {payload.substitution_note.strip()}"
        if payload.note.strip():
            note_txt += f" · {payload.note.strip()}"
        allocation = _take_prepared_packages(
            c, org_id, bag_item["name"], payload.bag_quantity, "Distributed", note_txt, actor, now_s,
        )
        if bag_id:
            c.execute(
                "INSERT INTO fulfillment_events(request_id,event_type,note,actor,created_at,org_id) VALUES(?,?,?,?,?,?)",
                (req_id, "General Household Bags given", note_txt, actor, now_s, org_id),
            )
        if hasattr(m, "_ensure_distribution_snapshots_table") and m._ensure_distribution_snapshots_table(c):
            c.execute(
                "INSERT INTO distribution_snapshots(org_id,request_id,household_name,household_size_at_distribution,item_id,quantity,actor,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (org_id, req_id, hh_name, int(payload.household_size or 1), bag_id, int(payload.bag_quantity or 1), actor, now_s),
            )

        resp = {
            "ok": True,
            "request_id": req_id,
            "household_name": hh_name,
            "bag_quantity": payload.bag_quantity,
            "inventory_id": bag_id,
            "taken_from_batches": sum(quantity for _, quantity in allocation["batches"]),
            "inventory_deductions": [],
            "remaining_bags_in_stock": new_qty,
            "allergy_status": "verified_with_restrictions" if recorded_allergies else "none_recorded",
            "recorded_allergies": recorded_allergies,
            "substitution_note": payload.substitution_note.strip(),
        }
        _save_idempotency(c, org_id, "give_bags", idem_key, resp, now_s)

    return resp


@router.get("/home")
def get_director_home(request: Request):
    _require_permission(request, "home:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    today = date.today().isoformat()
    soon = (date.today() + timedelta(days=14)).isoformat()
    m = _m()
    with m.connect() as c:
        pending_inspections = c.execute(
            "SELECT COUNT(*) AS cnt FROM sj_inventory_lots WHERE org_id=? AND inspection_status='pending'", (org_id,)
        ).fetchone()["cnt"]
        expiring_soon = c.execute(
            "SELECT COUNT(*) AS cnt FROM sj_inventory_lots WHERE org_id=? AND available_quantity > 0 AND ((use_by_date >= ? AND use_by_date <= ?) OR (best_by_date >= ? AND best_by_date <= ?))",
            (org_id, today, soon, today, soon),
        ).fetchone()["cnt"]
        unassigned_deliveries = c.execute(
            "SELECT COUNT(*) AS cnt FROM sj_deliveries WHERE org_id=? AND status='waiting_for_assignment'", (org_id,)
        ).fetchone()["cnt"]
        todays_visits = c.execute(
            "SELECT COUNT(*) AS cnt FROM sj_visits WHERE org_id=? AND visit_date=?", (org_id, today)
        ).fetchone()["cnt"]
        receipts_to_confirm = c.execute(
            "SELECT COUNT(*) AS cnt FROM sj_expenses WHERE org_id=? AND review_status != 'voided' AND (review_status='pending_receipt' OR (receipt_ref='' AND review_status!='confirmed'))",
            (org_id,),
        ).fetchone()["cnt"]
        failed_deliveries = c.execute(
            "SELECT COUNT(*) AS cnt FROM sj_deliveries WHERE org_id=? AND status='unable_to_deliver'", (org_id,)
        ).fetchone()["cnt"]
        pending_expense_approvals = c.execute(
            "SELECT COUNT(*) AS cnt FROM sj_expense_change_requests WHERE org_id=? AND status='pending_approval'", (org_id,)
        ).fetchone()["cnt"]
        low_stock_items = c.execute(
            "SELECT COUNT(*) AS cnt FROM inventory WHERE org_id=? AND quantity <= reorder_at", (org_id,)
        ).fetchone()["cnt"]
    unresolved_total = (
        int(pending_inspections)
        + int(expiring_soon)
        + int(unassigned_deliveries)
        + int(failed_deliveries)
        + int(receipts_to_confirm)
        + int(pending_expense_approvals)
        + int(low_stock_items)
    )
    return {
        "date": today,
        "system_connected": True,
        "alerts_verified": True,
        "unresolved_alerts_total": unresolved_total,
        "priorities": {
            "donations_awaiting_inspection": int(pending_inspections),
            "food_expiring_soon": int(expiring_soon),
            "deliveries_waiting_assignment": int(unassigned_deliveries),
            "failed_deliveries": int(failed_deliveries),
            "todays_visits": int(todays_visits),
            "receipts_to_confirm": int(receipts_to_confirm),
            "pending_expense_approvals": int(pending_expense_approvals),
            "low_stock_items": int(low_stock_items),
        },
    }


# ---------------------------------------------------------------------------
# Rotating 1-4 Week Household Bag Plans
# ---------------------------------------------------------------------------

class RotatingBagPlanIn(BaseModel):
    title: str = Field(default="", max_length=120)
    core_items: List[Dict[str, Any]] = Field(default_factory=list)
    rotating_items: List[Dict[str, Any]] = Field(default_factory=list)
    items: List[Dict[str, Any]] = Field(default_factory=list)
    notes: str = Field(default="", max_length=500)


def _clean_bag_items(raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for it in raw_items or []:
        nm = str(it.get("item_name") or it.get("name") or "").strip()
        if not nm:
            continue
        out.append({
            "item_name": nm,
            "quantity": max(1, int(it.get("quantity") or 1)),
            "unit": str(it.get("unit") or "units").strip() or "units",
        })
    return out


DEFAULT_WEEKLY_ROTATING_ITEMS: Dict[int, List[Dict[str, Any]]] = {
    1: [{"item_name": "Spaghetti", "quantity": 1, "unit": "box"}],
    2: [{"item_name": "Ravioli", "quantity": 1, "unit": "can"}],
    3: [{"item_name": "Frozen Pizza", "quantity": 1, "unit": "box"}],
    4: [{"item_name": "Hot Dogs", "quantity": 1, "unit": "pack"}],
}


class BuildWeeklyBagsIn(BaseModel):
    bag_count: int = Field(default=1, ge=1, le=500)


@router.get("/rotating-bag-plans")
def get_rotating_bag_plans(request: Request):
    """Return the 1-4 week rotating household bag menu where Weeks 2-4 inherit Week 1 core staples + week-specific rotating items."""
    _require_permission(request, "inventory:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    iso_week = date.today().isocalendar()[1]
    active_week = ((iso_week - 1) % 4) + 1
    m = _m()
    rows_by_week: Dict[int, Dict[str, Any]] = {}
    week_counts: Dict[int, int] = {1: 0, 2: 0, 3: 0, 4: 0}
    with m.connect() as c:
        for br in c.execute(
            "SELECT package_type, COALESCE(SUM(remaining_qty), 0) AS on_hand FROM sj_package_batches WHERE org_id = ? GROUP BY package_type",
            (org_id,),
        ).fetchall():
            pt = str(br["package_type"] or "")
            qty_val = max(0, int(br["on_hand"] or 0))
            for wk_i in range(1, 5):
                if pt.lower() == f"week {wk_i} general bag":
                    week_counts[wk_i] += qty_val
        for r in c.execute(
            "SELECT week_number, title, items_json, notes, updated_by, updated_at FROM sj_rotating_bag_plans WHERE org_id = ? ORDER BY week_number ASC",
            (org_id,),
        ).fetchall():
            d = dict(r)
            try:
                parsed = json.loads(d.get("items_json") or "[]")
            except Exception:
                parsed = []
            if isinstance(parsed, dict):
                core_items = _clean_bag_items(parsed.get("core_items", []))
                rotating_items = _clean_bag_items(parsed.get("rotating_items", []))
            else:
                core_items = _clean_bag_items(parsed)
                rotating_items = []
            rows_by_week[int(d["week_number"])] = {
                "week_number": int(d["week_number"]),
                "title": d["title"],
                "core_items": core_items,
                "rotating_items": rotating_items,
                "notes": d.get("notes") or "",
                "updated_by": d.get("updated_by") or "",
                "updated_at": d.get("updated_at") or "",
                "is_active_week": int(d["week_number"]) == active_week,
            }

    week1_core = rows_by_week.get(1, {}).get("core_items", [])
    plans = []
    for wk in range(1, 5):
        if wk in rows_by_week:
            rec = rows_by_week[wk]
            effective_core = rec["core_items"] if rec["core_items"] else (week1_core if wk > 1 else [])
            inherited = bool(wk > 1 and not rec["core_items"] and week1_core)
            plans.append({
                **rec,
                "core_items": effective_core,
                "inherited_week1_core": inherited,
                "items": effective_core + rec["rotating_items"],
                "bags_on_hand": week_counts.get(wk, 0),
            })
        else:
            effective_core = week1_core if wk > 1 else []
            default_rot = list(DEFAULT_WEEKLY_ROTATING_ITEMS.get(wk, []))
            plans.append({
                "week_number": wk,
                "title": f"Week {wk} General Bag",
                "core_items": effective_core,
                "rotating_items": default_rot,
                "inherited_week1_core": bool(wk > 1 and week1_core),
                "items": list(effective_core) + default_rot,
                "bags_on_hand": week_counts.get(wk, 0),
                "notes": "",
                "updated_by": "",
                "updated_at": "",
                "is_active_week": wk == active_week,
            })
    return {"active_week": active_week, "week1_core_items": week1_core, "plans": plans}


@router.post("/rotating-bag-plans/{week_number}/build-bags")
def confirm_completed_weekly_bags(week_number: int, payload: BuildWeeklyBagsIn, request: Request):
    """Confirm completed General Bags for Week 1-4 and subtract each item * bag_count from pantry inventory."""
    _require_permission(request, "packages:write")
    if week_number < 1 or week_number > 4:
        raise HTTPException(400, "week_number must be between 1 and 4.")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    today_str = date.today().isoformat()

    # Resolve effective items for this week (base staples + rotating variety)
    plans_data = get_rotating_bag_plans(request)
    plan = next((p for p in plans_data["plans"] if p["week_number"] == week_number), None)
    bag_items = (plan or {}).get("items") or []
    bag_count = int(payload.bag_count)
    deductions: List[Dict[str, Any]] = []

    m = _m()
    with m.connect() as c:
        if not m.DATABASE_URL:
            c.execute("BEGIN IMMEDIATE")
        bag_lock = " FOR UPDATE" if m.DATABASE_URL else ""
        bag_item = _package_inventory(c, org_id, "Standard Household Bag", bag_lock)
        deductions = _deduct_bag_items_from_inventory(
            c,
            org_id,
            bag_items,
            bag_count,
            f"Packed {bag_count} Week {week_number} General Bag(s)",
            now,
        )

        # 3. Record the completed General Bags batch so "Bags Ready Now" increments
        c.execute(
            """
            INSERT INTO sj_package_batches
            (org_id, package_type, prepared_qty, distributed_qty, remaining_qty, prepared_date, prepared_by, created_at)
            VALUES (?, ?, ?, 0, ?, ?, ?, ?)
            """,
            (org_id, f"Week {week_number} General Bag", bag_count, bag_count, today_str, actor, now),
        )
        if not bag_item:
            bag_item = c.execute(
                """INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id)
                   VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
                ("Standard Household Bag", "Prepared Bags", 0, "bags", 10, "Distribution Area", now, org_id),
            ).fetchone()
        _package_movement(c, org_id, bag_item["id"], bag_count, "Prepared household bags", f"Week {week_number} plan", now)
        _audit(
            c,
            org_id,
            actor,
            "confirm_weekly_general_bags",
            "sj_package_batches",
            f"week_{week_number}",
            f"Completed {bag_count} bag(s); processed {len(deductions)} item(s)",
        )

    return {
        "confirmed": True,
        "week_number": week_number,
        "bag_count": bag_count,
        "deductions": deductions,
    }


@router.put("/rotating-bag-plans/{week_number}")
def save_rotating_bag_plan(week_number: int, payload: RotatingBagPlanIn, request: Request):
    """Create or update a Week 1-4 rotating household bag plan (core staples + week-specific rotating items)."""
    _require_permission(request, "packages:write")
    if week_number < 1 or week_number > 4:
        raise HTTPException(400, "week_number must be between 1 and 4.")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now = _now_iso()
    title = payload.title.strip() or f"Week {week_number} Household Bag"
    core_items = _clean_bag_items(payload.core_items or payload.items)
    rotating_items = _clean_bag_items(payload.rotating_items)
    stored_blob = json.dumps({"core_items": core_items, "rotating_items": rotating_items})
    m = _m()
    with m.connect() as c:
        c.execute("DELETE FROM sj_rotating_bag_plans WHERE org_id = ? AND week_number = ?", (org_id, week_number))
        c.execute(
            """
            INSERT INTO sj_rotating_bag_plans (org_id, week_number, title, items_json, notes, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (org_id, week_number, title, stored_blob, payload.notes.strip(), actor, now),
        )
        _audit(c, org_id, actor, "update_rotating_bag_plan", "sj_rotating_bag_plans", str(week_number), f"{len(core_items)} core + {len(rotating_items)} rotating")
    return {
        "week_number": week_number,
        "title": title,
        "core_items": core_items,
        "rotating_items": rotating_items,
        "items": core_items + rotating_items,
        "notes": payload.notes.strip(),
        "updated_by": actor,
        "updated_at": now,
    }


# ---------------------------------------------------------------------------
# Safeguards Form v1.1: Org-Locked Simple Mode, External AI Vendor Approval,
# Pilot Build Stamp & Unified End-of-Day Closeout / Reconciliation
# ---------------------------------------------------------------------------

def get_org_safeguards(org_id: int) -> Dict[str, Any]:
    """Return server-enforced org-level safeguards (Simple Mode lock, External AI vendor approval, build stamp)."""
    ensure_st_josephs_tables()
    m = _m()
    row = None
    try:
        with m.connect() as c:
            row = c.execute("SELECT * FROM org_safeguard_settings WHERE org_id=?", (org_id,)).fetchone()
    except Exception:
        row = None
    build = m._build_metadata() if hasattr(m, "_build_metadata") else {"version": "dev", "commit_sha": "dev", "pilot_mode": True, "pilot_banner": "PILOT MODE — Fictional Data Only. Do not enter real beneficiary or donor data."}
    return {
        "org_id": org_id,
        "simple_mode_locked": bool(row["simple_mode_locked"]) if row else True,
        "external_ai_vendor_approved": bool(row["external_ai_vendor_approved"]) if row else False,
        "external_ai_vendor_name": str(row["external_ai_vendor_name"] or "") if row else "",
        "external_ai_approved_by": str(row["external_ai_approved_by"] or "") if row else "",
        "external_ai_approved_at": str(row["external_ai_approved_at"] or "") if row else "",
        "speech_third_party_consent_required": bool(row["speech_third_party_consent_required"]) if row else True,
        "updated_by": str(row["updated_by"] or "system") if row else "system",
        "updated_at": str(row["updated_at"] or "") if row else "",
        "pilot_mode": bool(build.get("pilot_mode", True)),
        "pilot_banner": str(build.get("pilot_banner") or "PILOT MODE — Fictional Data Only. Do not enter real beneficiary or donor data."),
        "build_sha": str(build.get("commit_sha") or "dev"),
        "version": str(build.get("version") or "dev"),
    }


@router.get("/safeguards")
def read_org_safeguards(request: Request):
    _require_permission(request, "home:read")
    return get_org_safeguards(_org_id(request))


@router.patch("/safeguards")
def update_org_safeguards(payload: SafeguardSettingsUpdate, request: Request):
    """Admin-only update of org-level safeguards (Simple Mode server lock, External AI Vendor Approval)."""
    _require_permission(request, "rbac:manage")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    cur_cfg = get_org_safeguards(org_id)
    simple_locked = cur_cfg["simple_mode_locked"] if payload.simple_mode_locked is None else bool(payload.simple_mode_locked)
    ext_ai = cur_cfg["external_ai_vendor_approved"] if payload.external_ai_vendor_approved is None else bool(payload.external_ai_vendor_approved)
    ext_vendor = cur_cfg["external_ai_vendor_name"] if payload.external_ai_vendor_name is None else payload.external_ai_vendor_name.strip()
    speech_consent = cur_cfg["speech_third_party_consent_required"] if payload.speech_third_party_consent_required is None else bool(payload.speech_third_party_consent_required)
    approved_by = actor if ext_ai else ""
    approved_at = now_s if ext_ai else ""
    m = _m()
    with m.connect() as c:
        existing = c.execute("SELECT org_id FROM org_safeguard_settings WHERE org_id=?", (org_id,)).fetchone()
        if existing:
            c.execute(
                """UPDATE org_safeguard_settings
                   SET simple_mode_locked=?, external_ai_vendor_approved=?, external_ai_vendor_name=?,
                       external_ai_approved_by=?, external_ai_approved_at=?,
                       speech_third_party_consent_required=?, updated_by=?, updated_at=?
                   WHERE org_id=?""",
                (int(simple_locked), int(ext_ai), ext_vendor, approved_by, approved_at, int(speech_consent), actor, now_s, org_id),
            )
        else:
            c.execute(
                """INSERT INTO org_safeguard_settings
                   (org_id, simple_mode_locked, external_ai_vendor_approved, external_ai_vendor_name,
                    external_ai_approved_by, external_ai_approved_at, speech_third_party_consent_required, updated_by, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (org_id, int(simple_locked), int(ext_ai), ext_vendor, approved_by, approved_at, int(speech_consent), actor, now_s),
            )
        _audit(
            c,
            org_id,
            actor,
            "safeguards_updated",
            "org_safeguard_settings",
            str(org_id),
            f"simple_mode_locked={simple_locked}; external_ai_vendor_approved={ext_ai}; speech_consent={speech_consent}",
        )
    return get_org_safeguards(org_id)


def _compute_eod_closeout(c, org_id: int, closeout_date: str, counts=None) -> Dict[str, Any]:
    start_utc, end_utc = _utc_bounds_for_local_dates(closeout_date, closeout_date)
    items = c.execute("SELECT id,name,unit,quantity FROM inventory WHERE org_id=? ORDER BY name,id", (org_id,)).fetchall()
    submitted = {count.item_id: count for count in counts} if counts is not None else {}
    if counts is not None and (len(submitted) != len(counts) or set(submitted) != {item["id"] for item in items}):
        raise HTTPException(422, "Provide one opening and one closing physical count for each inventory item.")

    changes = {}
    inflows = bag_handoffs = other_outflows = 0
    for movement in c.execute("SELECT item_id,delta,reason,created_at FROM movements WHERE org_id=?", (org_id,)).fetchall():
        stamp = _parse_ts_utc(movement["created_at"])
        if not stamp or not start_utc <= stamp < end_utc:
            continue
        item_id = movement["item_id"]
        delta = int(movement["delta"])
        changes[item_id] = changes.get(item_id, 0) + delta
        if delta > 0:
            inflows += delta
        elif movement["reason"].lower() in {"proxy bag pickup", "dispatched delivery bags", "distributed"}:
            bag_handoffs -= delta
        else:
            other_outflows -= delta

    count_rows = []
    current_day = closeout_date == _pantry_local_date()
    for item in items:
        result = {"item_id": item["id"], "name": item["name"], "unit": item["unit"], "system_quantity": item["quantity"]}
        count = submitted.get(item["id"])
        if count:
            expected = count.opening_quantity + changes.get(item["id"], 0)
            result.update(
                opening_quantity=count.opening_quantity, closing_quantity=count.closing_quantity,
                expected_closing_quantity=expected, variance=count.closing_quantity - expected,
                book_variance=count.closing_quantity - item["quantity"] if current_day else None,
            )
        count_rows.append(result)
    reconciled = counts is not None
    starting_stock = sum(r["opening_quantity"] for r in count_rows) if reconciled else None
    ending_stock = sum(r["closing_quantity"] for r in count_rows) if reconciled else None
    reconciled_ending = sum(r["expected_closing_quantity"] for r in count_rows) if reconciled else None
    variance_units = sum(
        max(abs(r["variance"]), abs(r["book_variance"] or 0)) for r in count_rows
    ) if reconciled else None
    deliveries_units = int(c.execute(
        """SELECT COALESCE(SUM(v.package_quantity),0) AS s FROM sj_visits v
           WHERE v.org_id=? AND v.visit_date=? AND v.status='completed' AND v.service_method='volunteer_delivery'""",
        (org_id, closeout_date),
    ).fetchone()["s"])
    exp_row = c.execute(
        """SELECT COALESCE(SUM(CASE WHEN review_status != 'voided' THEN amount ELSE 0 END), 0) AS total,
                  SUM(CASE WHEN review_status != 'voided' THEN 1 ELSE 0 END) AS active_cnt,
                  SUM(CASE WHEN review_status = 'voided' THEN 1 ELSE 0 END) AS voided_cnt
           FROM sj_expenses WHERE org_id=? AND purchase_date=?""",
        (org_id, closeout_date),
    ).fetchone()
    pending_cr = int(
        c.execute(
            "SELECT COUNT(*) AS cnt FROM sj_expense_change_requests WHERE org_id=? AND status='pending_approval'",
            (org_id,),
        ).fetchone()["cnt"]
        or 0
    )
    prev = [
        dict(r)
        for r in c.execute(
            "SELECT * FROM sj_eod_closeouts WHERE org_id=? ORDER BY id DESC LIMIT 14",
            (org_id,),
        ).fetchall()
    ]
    return {
        "closeout_date": closeout_date,
        "starting_stock_units": starting_stock,
        "donations_and_purchases_units": inflows,
        "bag_handoffs_units": bag_handoffs,
        "other_stock_adjustments_out": other_outflows,
        "delivery_units": deliveries_units,
        "ending_stock_units": ending_stock,
        "reconciled_ending_units": reconciled_ending,
        "variance_units": variance_units,
        "reconciled": reconciled and variance_units == 0,
        "item_counts": count_rows,
        "expenses_total": round(float(exp_row["total"] or 0.0), 2),
        "expenses_count": int(exp_row["active_cnt"] or 0),
        "voided_expenses_count": int(exp_row["voided_cnt"] or 0),
        "pending_expense_approvals": pending_cr,
        "previous_closeouts": prev,
    }


@router.get("/eod-closeout")
def get_eod_closeout(request: Request, closeout_date: Optional[str] = Query(default=None)):
    _require_permission(request, "reports:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    target_date = (closeout_date or _pantry_local_date()).strip()[:10]
    m = _m()
    with m.connect() as c:
        return _compute_eod_closeout(c, org_id, target_date)


@router.post("/eod-closeout")
def submit_eod_closeout(payload: EodCloseoutIn, request: Request):
    """Record and audit an official End-of-Day Closeout / Reconciliation snapshot."""
    _require_permission(request, "reports:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    target_date = (payload.closeout_date or _pantry_local_date()).strip()[:10]
    m = _m()
    with m.connect() as c:
        summary = _compute_eod_closeout(c, org_id, target_date, payload.counts)
        if summary["variance_units"] and not payload.notes.strip():
            raise HTTPException(422, "Add an explanation for the inventory discrepancy.")
        cur = c.execute(
            """INSERT INTO sj_eod_closeouts
               (org_id, closeout_date, starting_stock_units, donations_and_purchases_units, bag_handoffs_units,
                delivery_units, ending_stock_units, expenses_total, notes, closed_by, created_at, physical_counts_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (
                org_id,
                target_date,
                summary["starting_stock_units"],
                summary["donations_and_purchases_units"],
                summary["bag_handoffs_units"],
                summary["delivery_units"],
                summary["ending_stock_units"],
                summary["expenses_total"],
                payload.notes.strip(),
                actor,
                now_s,
                json.dumps(summary["item_counts"]),
            ),
        )
        r = cur.fetchone()
        cid = r["id"] if r else getattr(cur, "lastrowid", None)
        _audit(
            c,
            org_id,
            actor,
            "eod_closeout_recorded",
            "sj_eod_closeouts",
            str(cid or ""),
            f"date={target_date}; ending_stock={summary['ending_stock_units']}; variance={summary['variance_units']}; expenses=${summary['expenses_total']:.2f}",
        )
    return {"ok": True, "closeout_id": cid, "closed_by": actor, "created_at": now_s, **summary}


# ---------------------------------------------------------------------------
# P1: Delivery Exceptions (Failed, Returned Bags, Rescheduling, Unfulfilled)
# ---------------------------------------------------------------------------

class DeliveryExceptionRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=400)
    return_bags_to_stock: bool = False
    reschedule: bool = False
    reschedule_instructions: str = Field(default="", max_length=300)
    reopen_household_request: bool = True


@router.post("/deliveries/{delivery_id}/exception")
def handle_delivery_exception(delivery_id: int, payload: DeliveryExceptionRequest, request: Request):
    """Handle failed deliveries, returned bags to inventory, rescheduling, and unfulfilled requests atomically."""
    _require_permission(request, "deliveries:update")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    reason = payload.reason.strip()
    m = _m()
    returned_qty = 0
    reopened_request_id = None
    with m.connect() as c:
        if not getattr(m, "DATABASE_URL", ""):
            c.execute("BEGIN IMMEDIATE")
        lock = " FOR UPDATE" if m.DATABASE_URL else ""
        d = c.execute("SELECT * FROM sj_deliveries WHERE id=? AND org_id=?" + lock, (delivery_id, org_id)).fetchone()
        if not d:
            raise HTTPException(404, "Delivery not found.")
        if d["status"] == "voided":
            raise HTTPException(409, "Cannot record an exception on a voided delivery.")
        if d["visit_id"]:
            c.execute("UPDATE sj_visits SET status='voided' WHERE id=? AND org_id=?", (d["visit_id"], org_id))
        if payload.return_bags_to_stock:
            returned_qty = _return_delivery_stock(c, org_id, d, actor, now_s)
        next_status = (
            ("assigned" if (d["assigned_volunteer"] or d["assigned_driver_user_id"]) else "waiting_for_assignment")
            if payload.reschedule
            else "unable_to_deliver"
        )
        new_instr = payload.reschedule_instructions.strip() or str(d["delivery_instructions"] or "")
        c.execute(
            "UPDATE sj_deliveries SET status=?, issue_note=?, delivery_instructions=?, visit_id=NULL, updated_at=? WHERE id=? AND org_id=?",
            (next_status, reason, new_instr, now_s, delivery_id, org_id),
        )
        if payload.reopen_household_request and d["request_id"]:
            req_row = c.execute("SELECT id FROM requests WHERE id=? AND org_id=?", (d["request_id"], org_id)).fetchone()
            if req_row:
                reopened_request_id = int(req_row["id"])
                c.execute("UPDATE requests SET status='Ready', updated_at=? WHERE id=? AND org_id=?", (now_s, reopened_request_id, org_id))
                c.execute(
                    "INSERT INTO fulfillment_events(request_id,event_type,note,actor,created_at,org_id) VALUES(?,?,?,?,?,?)",
                    (reopened_request_id, "Delivery exception", f"Delivery #{delivery_id} ({next_status}): {reason}", actor, now_s, org_id),
                )
        _audit(c, org_id, actor, "delivery_exception", "sj_deliveries", str(delivery_id), f"status={next_status}; returned_bags={returned_qty}; reason={reason}")
    return {
        "ok": True,
        "delivery_id": delivery_id,
        "status": next_status,
        "returned_bags": returned_qty,
        "reopened_request_id": reopened_request_id,
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# P1: Financial Reconciliation (Restricted Donations, Missing Receipts, Refunds)
# ---------------------------------------------------------------------------

class ExpenseRefundRequest(BaseModel):
    refund_amount: float = Field(gt=0)
    reason: str = Field(min_length=3, max_length=400)


@router.post("/expenses/{expense_id}/refund")
def record_expense_refund(expense_id: int, payload: ExpenseRefundRequest, request: Request):
    """Record a traceable refund/credit against an existing expense without mutating original history."""
    _require_permission(request, "expenses:write")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    actor = _actor(request)
    now_s = _now_iso()
    reason = payload.reason.strip()
    m = _m()
    with m.connect() as c:
        orig = c.execute("SELECT * FROM sj_expenses WHERE id=? AND org_id=?", (expense_id, org_id)).fetchone()
        if not orig:
            raise HTTPException(404, "Expense not found.")
        if str(orig["review_status"] or "").lower() == "voided":
            raise HTTPException(409, "Cannot refund a voided expense.")
        if payload.refund_amount > float(orig["amount"] or 0):
            raise HTTPException(422, "Refund amount cannot exceed the original expense amount.")
        cur = c.execute(
            """INSERT INTO sj_expenses
               (org_id, purchase_date, vendor, amount, category, purpose, funding_source, receipt_ref, receipt_image_data, inventory_lot_id, review_status, recorded_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, 'refund', ?, ?) RETURNING id""",
            (
                org_id,
                date.today().isoformat(),
                orig["vendor"],
                -round(float(payload.refund_amount), 2),
                orig["category"],
                f"Refund for Expense #{expense_id}: {reason}",
                orig["funding_source"] or "",
                f"REFUND_OF:{expense_id}",
                orig["inventory_lot_id"],
                actor,
                now_s,
            ),
        )
        r = cur.fetchone()
        ref_id = r["id"] if r else getattr(cur, "lastrowid", None)
        _audit(c, org_id, actor, "expense_refund_recorded", "sj_expenses", str(ref_id or ""), f"orig_id={expense_id}; refund=${payload.refund_amount:.2f}; reason={reason}")
    return {"ok": True, "refund_expense_id": ref_id, "original_expense_id": expense_id, "refund_amount": round(float(payload.refund_amount), 2)}


@router.get("/financial-reconciliation")
def get_financial_reconciliation(request: Request):
    """Unified financial reconciliation covering restricted donations, missing receipts, refunds, and voided/corrected history."""
    _require_permission(request, "expenses:read")
    ensure_st_josephs_tables()
    org_id = _org_id(request)
    m = _m()
    with m.connect() as c:
        exps = [dict(r) for r in c.execute("SELECT * FROM sj_expenses WHERE org_id=? ORDER BY id DESC", (org_id,)).fetchall()]
        dons = [dict(r) for r in c.execute("SELECT donation_type, amount, restricted_purpose FROM donations WHERE org_id=?", (org_id,)).fetchall()]
    restricted_donations = round(sum(float(d["amount"] or 0) for d in dons if str(d.get("restricted_purpose") or "").strip()), 2)
    unrestricted_donations = round(sum(float(d["amount"] or 0) for d in dons if not str(d.get("restricted_purpose") or "").strip()), 2)
    gross_expenses = round(sum(float(e["amount"] or 0) for e in exps if float(e["amount"] or 0) > 0 and e.get("review_status") != "voided"), 2)
    refunds_total = round(sum(abs(float(e["amount"] or 0)) for e in exps if float(e["amount"] or 0) < 0 and e.get("review_status") != "voided"), 2)
    net_expenses = round(gross_expenses - refunds_total, 2)
    missing_receipts = [
        {"id": e["id"], "vendor": e["vendor"], "amount": e["amount"], "purchase_date": e["purchase_date"]}
        for e in exps
        if e.get("review_status") != "voided" and float(e["amount"] or 0) > 0 and not e.get("receipt_ref") and not e.get("receipt_image_data")
    ]
    voided_count = sum(1 for e in exps if e.get("review_status") == "voided")
    corrected_count = sum(1 for e in exps if e.get("review_status") == "voided" and e.get("correction_id"))
    return {
        "restricted_donations_total": restricted_donations,
        "unrestricted_donations_total": unrestricted_donations,
        "gross_expenses_total": gross_expenses,
        "refunds_total": refunds_total,
        "net_expenses_total": net_expenses,
        "missing_receipt_count": len(missing_receipts),
        "missing_receipts": missing_receipts,
        "voided_expenses_count": voided_count,
        "corrected_expenses_count": corrected_count,
    }
