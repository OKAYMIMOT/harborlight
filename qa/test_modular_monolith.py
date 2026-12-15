"""PR 1.12 — Modular monolith first unit and API tests."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
from fastapi.testclient import TestClient

import main as m
from modular_monolith import (
    INTERNAL_MODULES,
    InternalModuleSpec,
    ServiceRegistry,
    detect_dependency_cycles,
    service_registry,
    validate_module_boundaries,
)


def test_live_monolith_boundaries_are_healthy():
    """All declared internal modules must be importable, acyclic, mounted, and conflict-free."""
    report = validate_module_boundaries(app=m.app)
    assert report["architecture_style"] == "modular_monolith"
    assert report["circular_dependencies"] == []
    assert report["unknown_dependencies"] == []
    assert report["missing_interfaces"] == []
    assert report["authority_conflicts"] == {}
    assert report["invalid_pillars"] == []
    assert report["unmounted_prefixes"] == []
    assert report["healthy"] is True
    assert report["module_count"] == len(INTERNAL_MODULES)


def test_detect_dependency_cycles_catches_cycle():
    cyclic = {
        "a": InternalModuleSpec("a", "platform_core", "modular_monolith", "/api/a", dependencies=("b",)),
        "b": InternalModuleSpec("b", "platform_core", "modular_monolith", "/api/b", dependencies=("a",)),
    }
    cycles = detect_dependency_cycles(cyclic)
    assert len(cycles) >= 1
    assert any("a" in c and "b" in c for c in cycles)


def test_validate_catches_authority_conflict():
    conflicting = {
        "mod1": InternalModuleSpec(
            "mod1", "platform_core", "modular_monolith", "/api/architecture", owner_authority="shared_security"
        ),
        "mod2": InternalModuleSpec(
            "mod2", "platform_core", "modular_monolith", "/api/architecture", owner_authority="shared_security"
        ),
    }
    report = validate_module_boundaries(app=None, modules=conflicting)
    assert report["healthy"] is False
    assert "shared_security" in report["authority_conflicts"]
    assert sorted(report["authority_conflicts"]["shared_security"]) == ["mod1", "mod2"]


def test_service_registry_resolves_authoritative_services():
    redact = service_registry.resolve("security.redact_text")
    assert "[REDACTED]" in redact("Authorization: Bearer supersecrettoken123")

    listed = {s["name"]: s for s in service_registry.list_services()}
    assert listed["security.redact_text"]["module_id"] == "security_correctness"
    assert listed["platform.require_permission"]["module_id"] == "platform_core"


def test_service_registry_validation():
    reg = ServiceRegistry()
    with pytest.raises(ValueError):
        reg.register("badname", "platform_core", lambda: None)
    with pytest.raises(ValueError):
        reg.register("unknown.fn", "nonexistent_module", lambda: None)
    with pytest.raises(KeyError):
        reg.resolve("missing.service")


def test_architecture_endpoints_require_auth_when_enabled(monkeypatch):
    monkeypatch.setattr(m, "AUTH_DISABLED", False)
    client = TestClient(m.app)
    for path in (
        "/api/architecture/modules",
        "/api/architecture/boundaries/verify",
        "/api/architecture/services",
    ):
        resp = client.get(path)
        assert resp.status_code == 401


def test_architecture_endpoints_return_valid_payloads(monkeypatch):
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    client = TestClient(m.app)

    mods_resp = client.get("/api/architecture/modules")
    assert mods_resp.status_code == 200
    mods_data = mods_resp.json()
    assert mods_data["architecture_style"] == "modular_monolith"
    assert any(mod["module_id"] == "modular_monolith" for mod in mods_data["modules"])

    verify_resp = client.get("/api/architecture/boundaries/verify")
    assert verify_resp.status_code == 200
    assert verify_resp.json()["healthy"] is True

    svc_resp = client.get("/api/architecture/services")
    assert svc_resp.status_code == 200
    assert len(svc_resp.json()["services"]) >= 4
