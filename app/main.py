"""FastAPI entrypoint for Harborlight — Big Bear Food Bank."""

from __future__ import annotations

import uuid

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.intake_routes import router as intake_router
from app.intake_ui import intake_ui_router
from app.ui import ui_router


def create_app(rate_limit_max: int = 100, rate_limit_window: float = 60.0) -> FastAPI:
    application = FastAPI(
        title="Harborlight — Big Bear Food Bank",
        version="0.25.0",
        description="Harborlight Big Bear Food Bank Operations Platform",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def add_security_headers(request, call_next):
        correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Correlation-ID", correlation_id)
        return response

    application.include_router(intake_router)
    application.include_router(intake_ui_router)
    application.include_router(ui_router)

    try:
        from app.org_routes import org_ui_router, router as org_router

        application.include_router(org_router)
        application.include_router(org_ui_router)
    except Exception:
        pass

    try:
        from app.inventory_routes import router as inventory_router

        application.include_router(inventory_router)
    except Exception:
        pass

    try:
        from app.routes_workflow_discovery import router as workflow_discovery_router
        from app.ui_workflow_discovery import router as workflow_discovery_ui_router

        application.include_router(workflow_discovery_router)
        application.include_router(workflow_discovery_ui_router)
    except Exception:
        pass

    try:
        from app.discovery_routes import router as discovery_router

        application.include_router(discovery_router)
    except Exception:
        pass

    try:
        from app.routes import router as food_safety_router

        application.include_router(food_safety_router)
    except Exception:
        pass

    try:
        from app.referral_routes import router as referral_router
        from app.referral_ui import referral_ui_router

        application.include_router(referral_router)
        application.include_router(referral_ui_router)
    except Exception:
        pass

    try:
        from app.donation_routes import router as donation_router
        from app.donation_ui import donation_ui_router

        application.include_router(donation_router)
        application.include_router(donation_ui_router)
    except Exception:
        pass

    try:
        from app.training_routes import router as training_router
        from app.training_ui import training_ui_router

        application.include_router(training_router)
        application.include_router(training_ui_router)
    except Exception:
        pass

    try:
        from app.distribution_routes import router as distribution_router
        from app.distribution_ui import distribution_ui_router

        application.include_router(distribution_router)
        application.include_router(distribution_ui_router)
    except Exception:
        pass

    try:
        from app.compliance_routes import router as compliance_router
        from app.compliance_ui import compliance_ui_router

        application.include_router(compliance_router)
        application.include_router(compliance_ui_router)
    except Exception:
        pass

    try:
        from app.disaster_recovery_routes import router as disaster_recovery_router
        from app.disaster_recovery_ui import disaster_recovery_ui_router

        application.include_router(disaster_recovery_router)
        application.include_router(disaster_recovery_ui_router)
    except Exception:
        pass

    try:
        from app.monitoring_routes import router as monitoring_router
        from app.monitoring_ui import monitoring_ui_router

        application.include_router(monitoring_router)
        application.include_router(monitoring_ui_router)
    except Exception:
        pass

    try:
        from app.ai_routes import router as ai_router
        from app.ai_ui import ai_ui_router

        application.include_router(ai_router)
        application.include_router(ai_ui_router)
    except Exception:
        pass

    try:
        from app.communication_routes import router as communication_router
        from app.communication_ui import communication_ui_router

        application.include_router(communication_router)
        application.include_router(communication_ui_router)
    except Exception:
        pass

    try:
        from app.reporting_routes import router as reporting_router
        from app.reporting_ui import reporting_ui_router

        application.include_router(reporting_router)
        application.include_router(reporting_ui_router)
    except Exception:
        pass

    try:
        from app.deployment_routes import router as deployment_router
        from app.deployment_ui import deployment_ui_router

        application.include_router(deployment_router)
        application.include_router(deployment_ui_router)
    except Exception:
        pass

    try:
        from app.security_routes import router as security_router
        from app.security_ui import security_ui_router

        application.include_router(security_router)
        application.include_router(security_ui_router)
    except Exception:
        pass

    try:
        from app.staff_ux_routes import router as staff_ux_router
        from app.staff_ux_ui import staff_ux_ui_router

        application.include_router(staff_ux_router)
        application.include_router(staff_ux_ui_router)
    except Exception:
        pass

    try:
        from app.onboarding_routes import router as onboarding_router
        from app.onboarding_ui import onboarding_ui_router

        application.include_router(onboarding_router)
        application.include_router(onboarding_ui_router)
    except Exception:
        pass

    try:
        from app.acceptance_routes import router as acceptance_router
        from app.acceptance_ui import acceptance_ui_router

        application.include_router(acceptance_router)
        application.include_router(acceptance_ui_router)
    except Exception:
        pass

    try:
        from app.pilot_routes import router as pilot_router
        from app.pilot_ui import pilot_ui_router

        application.include_router(pilot_router)
        application.include_router(pilot_ui_router)
    except Exception:
        pass

    try:
        from app.simulation_routes import router as simulation_router
        from app.simulation_ui import simulation_ui_router

        application.include_router(simulation_router)
        application.include_router(simulation_ui_router)
    except Exception:
        pass

    try:
        from app.certification_routes import router as certification_router
        from app.certification_ui import certification_ui_router

        application.include_router(certification_router)
        application.include_router(certification_ui_router)
    except Exception:
        pass

    # Phase 0 routers and UI views
    try:
        from app.ci_security import router as ci_security_router

        application.include_router(ci_security_router)
    except Exception:
        pass

    try:
        from app.routes_audit import router as audit_router, ui_router as audit_ui_router

        application.include_router(audit_router)
        application.include_router(audit_ui_router)
    except Exception:
        pass

    try:
        from app.routes_correctness import create_correctness_router

        correctness_router, correctness_engine = create_correctness_router(
            rate_limit_max=rate_limit_max,
            rate_limit_window=rate_limit_window,
        )
        application.state.correctness_engine = correctness_engine
        application.include_router(correctness_router)
    except Exception:
        pass

    try:
        from app.routes_execution_rules import router as execution_rules_router
        from app.ui_execution_rules import router as execution_rules_ui_router

        application.include_router(execution_rules_router)
        application.include_router(execution_rules_ui_router)
    except Exception:
        pass

    try:
        from app.routes_phase0_discovery import router as phase0_discovery_router
        from app.ui_phase0_discovery import router as phase0_discovery_ui_router

        application.include_router(phase0_discovery_router)
        application.include_router(phase0_discovery_ui_router)
    except Exception:
        pass

    try:
        from app.routes_ci_recovery import router as ci_recovery_router
        from app.ui_ci_recovery import router as ci_recovery_ui_router

        application.include_router(ci_recovery_router)
        application.include_router(ci_recovery_ui_router)
    except Exception:
        pass

    try:
        from app.routes_test_architecture import router as test_architecture_router
        from app.ui_test_architecture import router as test_architecture_ui_router

        application.include_router(test_architecture_router)
        application.include_router(test_architecture_ui_router)
    except Exception:
        pass

    @application.get("/health")
    def root_health() -> dict[str, str]:
        return {"status": "ok", "service": "harborlight-big-bear-food-bank"}

    return application


app = create_app()
