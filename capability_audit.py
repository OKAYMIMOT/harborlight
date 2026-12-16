"""PR 1.15 (PR A2) — Repository capability and regression audit.

Provides evidence-backed live introspection of Harborlight's capability matrix,
known limitations / duplicate implementations, and demo readiness.

Mounted endpoints (all require an authenticated session):
- GET /api/audit/capabilities
- GET /api/audit/limitations
- GET /api/audit/demo-readiness
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/audit", tags=["capability-audit"])

REPO_ROOT = Path(__file__).resolve().parent

AUDIT_STATUSES = frozenset({"verified", "partial", "broken", "missing", "not_applicable"})

REQUIRED_AUDIT_DOMAINS = (
    "intake_households",
    "assessment_case_lifecycle",
    "inventory_stock",
    "donations_receiving",
    "distribution_fulfillment",
    "volunteers",
    "referrals_partners",
    "communications_consent",
    "ai_functions",
    "reports_dashboard",
    "auth_mfa_roles_tenant_audit",
    "database_migrations_backup_storage",
    "browser_responsive_ui",
)


def _require_auth(request: Request) -> dict[str, Any]:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def _mounted_route_paths(request: Request) -> set[str]:
    return {
        getattr(route, "path", "")
        for route in request.app.routes
        if getattr(route, "path", "").startswith("/api/")
    }


def _email_mode() -> str:
    if any(os.getenv(k, "").strip() for k in ("SMTP_HOST", "RESEND_API_KEY", "POSTMARK_API_TOKEN")):
        return "configured"
    return "simulated"


def _sms_mode() -> str:
    if all(
        os.getenv(k, "").strip()
        for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER")
    ):
        return "configured"
    return "simulated"


def _ai_mode() -> str:
    if any(os.getenv(k, "").strip() for k in ("GEMINI_API_KEY", "OPENAI_API_KEY")):
        return "configured"
    return "deterministic_fallback"


def _database_backend() -> str:
    db_url = os.getenv("DATABASE_URL", "").strip().lower()
    if db_url.startswith("postgres"):
        return "postgresql"
    return "sqlite"


def build_capability_matrix(mounted_routes: set[str]) -> list[dict[str, Any]]:
    """Build the evidence-backed capability matrix for PR A2."""
    email_mode = _email_mode()
    sms_mode = _sms_mode()
    ai_mode = _ai_mode()
    db_backend = _database_backend()

    comms_status = "verified" if (email_mode == "configured" and sms_mode == "configured") else "partial"
    ai_status = "verified" if ai_mode == "configured" else "partial"
    db_status = "verified" if db_backend == "postgresql" else "partial"

    entries: list[dict[str, Any]] = [
        {
            "id": "intake_households",
            "name": "Intake & Household Records",
            "workflow": "Staff or public applicants submit household intake, detect duplicates, manage consents, and transition intake drafts.",
            "ui_route": "/, /intake/{org_slug} (static/index.html, static/app.js)",
            "api_routes": ["/api/public/intake/{org_slug}", "/api/requests"],
            "db_tables": ["requests", "people", "households", "household_consents"],
            "roles": ["public (org-slug intake)", "staff", "case_worker", "admin"],
            "integrations": ["Optional AI extraction (deterministic fallback when unset)"],
            "automated_tests": ["qa/test_household_intake.py", "qa/end_to_end_operational_test.py"],
            "manual_steps": [
                "Open /intake/harborlight and submit a household intake form.",
                "Verify the record appears in the staff queue and duplicate detection flags repeat contact info.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["household_intake.py", "main.py", "smart_intake.py"],
                "tests": ["qa/test_household_intake.py"],
                "pr": "PR 1.1",
            },
        },
        {
            "id": "assessment_case_lifecycle",
            "name": "Request Assessment & Case Lifecycle",
            "workflow": "Case workers assign requests, record assessments, advance case states via state machine, and auditably reopen closed cases.",
            "ui_route": "/ (Requests & Case Queue)",
            "api_routes": [
                "/api/requests/{rid}/workflow",
                "/api/requests/{rid}/assign",
                "/api/requests/{rid}/assessment",
            ],
            "db_tables": ["requests", "request_assessments", "case_transitions", "audit_log"],
            "roles": ["case_worker", "supervisor", "admin"],
            "integrations": ["None (internal state machine; AI triage guardrail enforced)"],
            "automated_tests": ["qa/test_assessment_case_workflow.py", "qa/fulfillment_workflow_test.py"],
            "manual_steps": [
                "Assign a pending request and submit an assessment.",
                "Verify invalid state transitions are rejected.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["assessment_case_workflow.py", "main.py"],
                "tests": ["qa/test_assessment_case_workflow.py"],
                "pr": "PR 1.2",
            },
        },
        {
            "id": "inventory_stock",
            "name": "Inventory & Stock Transactions",
            "workflow": "Track canonical food quantities, lot/expiry FEFO, stock movements, reservations, and quarantine/recall allocation guards.",
            "ui_route": "/ (Inventory tab)",
            "api_routes": ["/api/inventory", "/api/inventory/{iid}/movement", "/api/inventory/{iid}/movements"],
            "db_tables": ["inventory", "inventory_movements", "food_lots", "food_recalls", "food_inspections"],
            "roles": ["inventory_manager", "staff", "admin"],
            "integrations": ["None"],
            "automated_tests": [
                "qa/test_food_inventory.py",
                "qa/test_food_safety_recalls.py",
                "qa/test_donation_inventory_rules.py",
            ],
            "manual_steps": [
                "Create an inventory item and lot with expiry date.",
                "Post a stock movement and confirm non-negative quantity guard.",
                "Quarantine a lot and confirm allocation is blocked.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["food_inventory.py", "food_safety_recalls.py", "main.py"],
                "tests": ["qa/test_food_inventory.py", "qa/test_food_safety_recalls.py"],
                "pr": "PR 1.3, PR 1.4",
            },
        },
        {
            "id": "donations_receiving",
            "name": "Donation Records & Receiving",
            "workflow": "Register donors, receive in-kind/monetary donations, inspect (full/partial/rejected), post traceable inventory, and record acknowledgements.",
            "ui_route": "/ (Donors tab)",
            "api_routes": [
                "/api/donors",
                "/api/donors/{donor_id}/donations",
                "/api/donations/{donation_id}/acknowledgement",
            ],
            "db_tables": ["donors", "donations", "donation_inspections", "inventory_movements"],
            "roles": ["staff", "inventory_manager", "admin"],
            "integrations": ["Optional MovingOn signed webhook gateway (movingon_integration.py)"],
            "automated_tests": [
                "qa/test_donation_receiving.py",
                "qa/test_donation_inventory_rules.py",
                "qa/test_movingon_integration.py",
            ],
            "manual_steps": [
                "Create a donor and record an in-kind donation.",
                "Run inspection and confirm accepted items post to the inventory ledger.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["donation_receiving.py", "donation_inventory_rules.py", "main.py"],
                "tests": ["qa/test_donation_receiving.py"],
                "pr": "PR 1.5, PR 1.16",
            },
        },
        {
            "id": "distribution_fulfillment",
            "name": "Distribution & Fulfillment",
            "workflow": "Manage distribution sessions, capacity, walk-ins, packages, allocations/reservations, and idempotent fulfillment.",
            "ui_route": "/ (Fulfillment & Distribution)",
            "api_routes": ["/api/requests/{rid}/allocations", "/api/requests/{rid}/fulfill"],
            "db_tables": ["request_allocations", "distribution_sessions", "distribution_packages", "inventory_movements"],
            "roles": ["staff", "volunteer_lead", "admin"],
            "integrations": ["None"],
            "automated_tests": ["qa/test_distribution_fulfillment.py", "qa/fulfillment_workflow_test.py"],
            "manual_steps": [
                "Allocate stock to an approved request.",
                "Fulfill twice with the same idempotency key and confirm stock decrements once.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["distribution_fulfillment.py", "smart_fulfillment.py", "main.py"],
                "tests": ["qa/test_distribution_fulfillment.py"],
                "pr": "PR 1.6",
            },
        },
        {
            "id": "volunteers",
            "name": "Volunteers",
            "workflow": "Manage volunteer profiles, skills/availability, shifts, assignments, attendance, hours, and PII-restricted rosters.",
            "ui_route": "/ (Shifts & People)",
            "api_routes": ["/api/people", "/api/shifts", "/api/shifts/{shift_id}/assignments"],
            "db_tables": ["people", "shifts", "shift_assignments", "volunteer_profiles", "volunteer_hours"],
            "roles": ["volunteer_coordinator", "staff", "admin"],
            "integrations": ["None"],
            "automated_tests": ["qa/test_volunteer_operations.py"],
            "manual_steps": [
                "Create a volunteer profile and shift.",
                "Assign volunteer, record attendance/hours, and verify non-admin roster redacts PII.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["volunteer_operations.py", "main.py"],
                "tests": ["qa/test_volunteer_operations.py"],
                "pr": "PR 1.7",
            },
        },
        {
            "id": "referrals_partners",
            "name": "Referrals & Partner Network",
            "workflow": "Maintain partner directory, stale partner reminders, consent-gated referrals, and confirmed service tracking.",
            "ui_route": "/ (Referrals / Network)",
            "api_routes": ["/api/referrals/partners", "/api/network/partners"],
            "db_tables": ["partner_organizations", "referrals", "referral_outcomes", "household_consents"],
            "roles": ["case_worker", "staff", "admin"],
            "integrations": ["Partner directory (no live external push required)"],
            "automated_tests": ["qa/test_referrals_partner_network.py", "qa/test_resource_network.py"],
            "manual_steps": [
                "Register a partner org and attempt a referral without consent (expect block).",
                "Record consent, create referral, and confirm external service outcome.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["referrals_partner_network.py", "resource_network.py", "resource_coordination.py"],
                "tests": ["qa/test_referrals_partner_network.py"],
                "pr": "PR 1.8",
            },
        },
        {
            "id": "communications_consent",
            "name": "Communications & Consent",
            "workflow": "Enforce per-channel/purpose consent, staff-reviewed templates, AI draft approval guardrail, delivery failure handling, and opt-out audit.",
            "ui_route": "/ (Messages)",
            "api_routes": [
                "/api/messages/drafts",
                "/api/messages/{mid}/approve",
                "/api/messages/{mid}/send",
                "/api/admin/communications/consent",
            ],
            "db_tables": ["messages", "communication_consents", "communication_templates", "delivery_attempts"],
            "roles": ["staff", "admin"],
            "integrations": [f"Email ({email_mode})", f"SMS ({sms_mode})"],
            "automated_tests": ["qa/test_communications_consent.py", "qa/communications_delivery_test.py"],
            "manual_steps": [
                "Record opt-in consent, draft and approve a message, and send.",
                "Verify simulated delivery log when SMTP/Twilio credentials are unset.",
            ],
            "status": comms_status,
            "evidence": {
                "files": ["communications_consent.py", "sms_notifications.py", "main.py"],
                "tests": ["qa/test_communications_consent.py"],
                "pr": "PR 1.9",
            },
        },
        {
            "id": "ai_functions",
            "name": "AI Functions",
            "workflow": "Bounded intake extraction, case summaries, transparent resource matching, permission-aware Q&A, shift briefs, prompt-injection defense, and safe metadata logging.",
            "ui_route": "/ (Assistant & AI Actions)",
            "api_routes": [
                "/api/assistant",
                "/api/ai/weekly-report",
                "/api/ai/triage",
                "/api/ai/resource-matches/{rid}",
                "/api/ai/draft",
            ],
            "db_tables": ["ai_audit_logs", "requests", "inventory"],
            "roles": ["staff", "case_worker", "admin"],
            "integrations": [f"LLM provider ({ai_mode})"],
            "automated_tests": [
                "qa/test_ai_operations.py",
                "qa/test_ai_safety_reliability.py",
                "qa/test_gemini_ai.py",
                "qa/ai_intake_resource_matching_test.py",
            ],
            "manual_steps": [
                "Call /api/ai/triage without an API key and verify deterministic fallback with human-approval guardrail.",
                "Submit a prompt-injection payload and verify rejection/sanitization.",
            ],
            "status": ai_status,
            "evidence": {
                "files": ["ai_operations.py", "ai_safety_reliability.py", "main.py"],
                "tests": ["qa/test_ai_operations.py", "qa/test_ai_safety_reliability.py"],
                "pr": "PR 1.10, PR 1.17",
            },
        },
        {
            "id": "reports_dashboard",
            "name": "Reports & Director Dashboard",
            "workflow": "Documented operational metrics, timezone/date filters, reconciliation checks, impact reporting, and role-gated CSV/JSON exports.",
            "ui_route": "/ (Reports)",
            "api_routes": ["/api/report", "/api/export/requests"],
            "db_tables": ["requests", "inventory_movements", "donations", "volunteer_hours", "audit_log"],
            "roles": ["director", "admin"],
            "integrations": ["None"],
            "automated_tests": ["qa/end_to_end_operational_test.py"],
            "manual_steps": [
                "Login as admin/director and fetch /api/report and /api/export/requests.",
                "Verify non-privileged roles are denied export access.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["director_reporting.py", "impact_reporting.py", "main.py"],
                "tests": ["qa/end_to_end_operational_test.py"],
                "pr": "PR 1.11",
            },
        },
        {
            "id": "auth_mfa_roles_tenant_audit",
            "name": "Authentication, MFA, Roles, Tenant Boundaries & Audit Trail",
            "workflow": "Session auth, CSRF protection, TOTP MFA setup/recovery, password reset, login rate limiting, RBAC, tenant isolation, and hash-chained audit verification.",
            "ui_route": "/ (Login & Admin Modals)",
            "api_routes": [
                "/api/auth/login",
                "/api/auth/me",
                "/api/auth/mfa/setup",
                "/api/admin/users",
                "/api/admin/audit",
                "/api/admin/audit/verify",
            ],
            "db_tables": ["users", "sessions", "organizations", "memberships", "audit_log", "audit_checkpoints"],
            "roles": ["public (login/reset)", "admin (user/audit management)"],
            "integrations": ["Optional S3 off-host audit replication"],
            "automated_tests": [
                "qa/auth_test.py",
                "qa/mfa_test.py",
                "qa/login_rate_limit_test.py",
                "qa/password_recovery_test.py",
                "qa/audit_integrity_test.py",
                "qa/test_tenant_ownership.py",
                "qa/test_security_correctness.py",
            ],
            "manual_steps": [
                "Confirm unauthenticated API call returns 401.",
                "Login, configure MFA, and call GET /api/admin/audit/verify.",
            ],
            "status": "verified",
            "evidence": {
                "files": ["main.py", "security_ops.py", "security_correctness.py", "tenant_ownership.py"],
                "tests": ["qa/auth_test.py", "qa/mfa_test.py", "qa/audit_integrity_test.py"],
                "pr": "Phase 2 / Core Security",
            },
        },
        {
            "id": "database_migrations_backup_storage",
            "name": "Database Migrations, Backup/Restore & Object Storage",
            "workflow": "Schema migration discipline, PostgreSQL RLS startup guard, SQLite/PostgreSQL backup & restore, and S3 backup selection.",
            "ui_route": "CLI / Admin Ops (GET /api/admin/operations/status)",
            "api_routes": ["/api/health", "/api/health/ready", "/api/admin/operations/status"],
            "db_tables": ["all application tables", "PostgreSQL RLS policies"],
            "roles": ["admin", "ops automation"],
            "integrations": [f"Database backend ({db_backend})", "AWS S3 backups (infra/aws/terraform/)"],
            "automated_tests": [
                "qa/test_database_changes.py",
                "qa/backup_test.py",
                "qa/test_pg_backup.py",
                "qa/test_s3_backup.py",
                "qa/test_rls_startup_guard.py",
            ],
            "manual_steps": [
                "Call GET /api/health/ready.",
                "Run backup script and verify restore against a disposable PostgreSQL container.",
            ],
            "status": db_status,
            "evidence": {
                "files": ["database_changes.py", "docs/DATABASE_MIGRATION.md", "docs/AWS_S3_BACKUPS.md"],
                "tests": ["qa/test_database_changes.py", "qa/backup_test.py"],
                "pr": "Phase 1-3 Ops",
            },
        },
        {
            "id": "browser_responsive_ui",
            "name": "Browser Behavior & Responsive UI",
            "workflow": "Single-page operational dashboard, public intake form, Pilot-in-a-Box sandbox UI, and desktop/mobile responsive layout.",
            "ui_route": "/, /intake/{org_slug} (static/index.html, static/app.js, static/pilot_ui.js)",
            "api_routes": ["/api/health"],
            "db_tables": [],
            "roles": ["public (/intake/{org_slug})", "authenticated staff (/)"],
            "integrations": ["Playwright / headless browser for E2E"],
            "automated_tests": ["qa/browser_e2e.py", "qa/test_phase6_intelligence_ux.py"],
            "manual_steps": [
                "Start app with uvicorn main:app and open / at 1280px and 375px viewports.",
                "Verify login, tab navigation, and zero console errors.",
            ],
            "status": "partial",
            "evidence": {
                "files": ["static/index.html", "static/app.js", "static/pilot_ui.js", "DESIGN.md"],
                "tests": ["qa/browser_e2e.py", "qa/test_phase6_intelligence_ux.py"],
                "pr": "Phase 6 UX",
            },
        },
    ]

    for entry in entries:
        assert entry["status"] in AUDIT_STATUSES, f"Invalid status: {entry['status']}"
        files = entry["evidence"]["files"]
        entry["evidence"]["files_present"] = all((REPO_ROOT / f).exists() for f in files)
        entry["evidence"]["routes_mounted"] = [
            r for r in entry["api_routes"] if r in mounted_routes
        ]

    return entries


def build_limitations_register() -> dict[str, Any]:
    """Return known limitations with reproducible steps and duplicate implementations."""
    return {
        "limitations": [
            {
                "id": "LIM-001",
                "capability": "communications_consent",
                "severity": "medium",
                "summary": "Email and SMS delivery run in simulated mode without external provider credentials.",
                "reproducible_steps": [
                    "Unset SMTP_HOST, RESEND_API_KEY, POSTMARK_API_TOKEN, and TWILIO_* env vars.",
                    "Call GET /api/audit/demo-readiness as admin and observe simulated delivery modes.",
                ],
            },
            {
                "id": "LIM-002",
                "capability": "ai_functions",
                "severity": "low",
                "summary": "AI endpoints use deterministic fallback when GEMINI_API_KEY and OPENAI_API_KEY are unset.",
                "reproducible_steps": [
                    "Unset GEMINI_API_KEY and OPENAI_API_KEY.",
                    "Call POST /api/ai/triage as authenticated staff and observe deterministic fallback output.",
                ],
            },
            {
                "id": "LIM-003",
                "capability": "database_migrations_backup_storage",
                "severity": "high",
                "summary": "PostgreSQL forced RLS and live AWS S3 backup/restore drills require live Postgres/AWS infra.",
                "reproducible_steps": [
                    "Run pytest with DATABASE_URL unset (SQLite mode).",
                    "Observe PostgreSQL-only RLS tests require a live PostgreSQL instance.",
                ],
            },
            {
                "id": "LIM-004",
                "capability": "browser_responsive_ui",
                "severity": "low",
                "summary": "Full cross-browser Playwright E2E suite (qa/browser_e2e.py) is not executed during lightweight SQLite pytest runs.",
                "reproducible_steps": [
                    "Start uvicorn main:app and run python qa/browser_e2e.py with Playwright installed.",
                ],
            },
        ],
        "duplicate_implementations": [
            {
                "area": "Intake & Households",
                "modules": ["main.py", "smart_intake.py", "household_intake.py"],
                "consolidation_plan": "Keep main.py routes as compatibility shims; delegate to household_intake.py.",
            },
            {
                "area": "Fulfillment & Distribution",
                "modules": ["main.py", "smart_fulfillment.py", "distribution_fulfillment.py"],
                "consolidation_plan": "Unify stock deduction and idempotency ledger under distribution_fulfillment.py + food_inventory.py.",
            },
            {
                "area": "Communications",
                "modules": ["main.py", "sms_notifications.py", "communications_consent.py"],
                "consolidation_plan": "Route all outbound email/SMS checks through communications_consent.py consent gate.",
            },
            {
                "area": "Referrals & Partner Network",
                "modules": ["resource_coordination.py", "resource_network.py", "referrals_partner_network.py"],
                "consolidation_plan": "Consolidate canonical partner directory and consent-gated referral lifecycle into referrals_partner_network.py.",
            },
            {
                "area": "Reporting",
                "modules": ["main.py", "impact_reporting.py", "director_reporting.py"],
                "consolidation_plan": "Delegate /api/report aggregation to director_reporting.py metric definitions.",
            },
        ],
    }


@router.get("/capabilities")
def get_capability_matrix(request: Request) -> dict[str, Any]:
    _require_auth(request)
    mounted = _mounted_route_paths(request)
    capabilities = build_capability_matrix(mounted)
    status_counts: dict[str, int] = {}
    for cap in capabilities:
        st = cap["status"]
        status_counts[st] = status_counts.get(st, 0) + 1
    return {
        "pr": "PR 1.15 (PR A2)",
        "total_domains": len(capabilities),
        "status_counts": status_counts,
        "mounted_api_route_count": len(mounted),
        "capabilities": capabilities,
    }


@router.get("/limitations")
def get_known_limitations(request: Request) -> dict[str, Any]:
    _require_auth(request)
    data = build_limitations_register()
    return {
        "pr": "PR 1.15 (PR A2)",
        "limitation_count": len(data["limitations"]),
        "duplicate_area_count": len(data["duplicate_implementations"]),
        **data,
    }


@router.get("/demo-readiness")
def get_demo_readiness(request: Request) -> dict[str, Any]:
    _require_auth(request)
    docs_required = [
        "docs/CAPABILITY_MATRIX.md",
        "docs/KNOWN_LIMITATIONS.md",
        "docs/DEMO_READINESS.md",
    ]
    docs_status = {doc: (REPO_ROOT / doc).exists() for doc in docs_required}
    all_docs_present = all(docs_status.values())

    email_mode = _email_mode()
    sms_mode = _sms_mode()
    ai_mode = _ai_mode()
    db_backend = _database_backend()

    simulated_integrations = []
    if email_mode == "simulated":
        simulated_integrations.append("email")
    if sms_mode == "simulated":
        simulated_integrations.append("sms")
    if ai_mode == "deterministic_fallback":
        simulated_integrations.append("ai_llm")

    verdict = "ready_for_local_demo" if all_docs_present else "not_ready"

    return {
        "pr": "PR 1.15 (PR A2)",
        "verdict": verdict,
        "production_certified": False,
        "runtime": {
            "app_env": os.getenv("APP_ENV", "development"),
            "database_backend": db_backend,
            "email_delivery_mode": email_mode,
            "sms_delivery_mode": sms_mode,
            "ai_provider_mode": ai_mode,
        },
        "simulated_integrations": simulated_integrations,
        "docs_present": docs_status,
    }
