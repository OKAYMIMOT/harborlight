"""Centralized FastAPI router & sub-app registration for Harborlight."""
from __future__ import annotations

from importlib import import_module
from fastapi import FastAPI

_ROUTER_SPECS: list[tuple[str, tuple[str, ...]]] = [
    ("resource_coordination", ("router",)),
    ("pilot_sandbox", ("router",)),
    ("smart_intake", ("router",)),
    ("smart_fulfillment", ("router",)),
    ("impact_reporting", ("router",)),
    ("sms_notifications", ("router",)),
    ("audit_replication", ("router",)),
    ("movingon_integration", ("router",)),
    ("resource_network", ("router",)),
    ("security_ops", ("router",)),
    ("intelligence_ux", ("router",)),
    ("platform_core", ("platform_router",)),
    ("production_certification", ("router",)),
    ("repo_truth", ("router",)),
    ("security_correctness", ("router",)),
    ("compatibility_preservation", ("router",)),
    ("modular_monolith", ("router",)),
    ("evidence_verification", ("router",)),
    ("tenant_ownership", ("router",)),
    ("database_changes", ("router",)),
    ("integration_design", ("router",)),
    ("donation_inventory_rules", ("router",)),
    ("ai_safety_reliability", ("router",)),
    ("household_intake", ("router",)),
    ("food_inventory", ("router",)),
    ("food_safety_recalls", ("router", "ui_router")),
    ("assessment_case_workflow", ("router",)),
    ("donation_receiving", ("router",)),
    ("communications_consent", ("router",)),
    ("referrals_partner_network", ("router", "ui_router")),
    ("ai_operations", ("router",)),
    ("volunteer_operations", ("router", "ui_router")),
    ("distribution_fulfillment", ("router", "ui_router")),
    ("director_reporting", ("router", "ui_router")),
    ("mandatory_first_actions", ("router",)),
    ("execution_contract", ("router",)),
    ("capability_audit", ("router",)),
    ("production_observability", ("router",)),
    ("connectivity_resilience", ("router", "ui_router")),
    ("daily_operations_brief", ("router", "ui_router")),
    ("ui_accessibility", ("router", "ui_router")),
    ("backup_recovery", ("router", "ui_router")),
    ("demo_environment", ("router", "ui_router")),
    ("release_candidate_certification", ("router", "ui_router")),
    ("director_intelligence", ("router",)),
    ("pantry_operations", ("router",)),
    ("st_josephs_ops", ("router",)),
    ("smart_workflows", ("router",)),
    ("smart_importer", ("router",)),
    ("voice_accessibility", ("router",)),
]


def register_all_routers(app: FastAPI):
    """Install log redaction, resilience middleware, all feature routers, and /big-bear."""
    from security_correctness import install_log_redaction

    install_log_redaction()

    for module_name, attr_names in _ROUTER_SPECS:
        mod = import_module(module_name)
        for attr in attr_names:
            app.include_router(getattr(mod, attr))

    # Never mount the unauthenticated in-memory /big-bear prototype in production.
    import os
    if (
        os.getenv("ENABLE_BIG_BEAR_PROTOTYPE", "").strip().lower() == "true"
        and os.getenv("APP_ENV", "development").strip().lower() not in ("production", "prod", "staging")
    ):
        from app.main import app as big_bear_production_app
        app.mount("/big-bear", big_bear_production_app)
        return big_bear_production_app
    return None
