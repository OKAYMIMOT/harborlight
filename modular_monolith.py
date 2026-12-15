"""Harborlight PR 1.12 — Modular monolith first.

Keeps Harborlight deployable as a single coherent application while enforcing:
1. Explicit internal module boundaries across the five architectural pillars.
2. Acyclic dependency direction checks and public interface verification.
3. Single authoritative ownership for shared security and tenant logic.
4. A lightweight in-process ServiceRegistry for stable inter-module interfaces.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix="/api/architecture", tags=["modular-monolith"])

ARCHITECTURAL_PILLARS: Tuple[str, ...] = (
    "platform_core",
    "resource_engine",
    "operations_engine",
    "intelligence_engine",
    "integration_engine",
    "governance",
)


@dataclass(frozen=True)
class InternalModuleSpec:
    """Declarative boundary specification for an internal monolith module."""

    module_id: str
    pillar: str
    python_module: str
    router_prefix: str
    dependencies: Tuple[str, ...] = ()
    public_interface: Tuple[str, ...] = ("router",)
    owner_authority: Optional[str] = None
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "module_id": self.module_id,
            "pillar": self.pillar,
            "python_module": self.python_module,
            "router_prefix": self.router_prefix,
            "dependencies": list(self.dependencies),
            "public_interface": list(self.public_interface),
            "owner_authority": self.owner_authority,
            "description": self.description,
        }


INTERNAL_MODULES: Dict[str, InternalModuleSpec] = {
    "platform_core": InternalModuleSpec(
        module_id="platform_core",
        pillar="platform_core",
        python_module="platform_core",
        router_prefix="/api/platform",
        dependencies=(),
        public_interface=(
            "platform_router",
            "MODULE_REGISTRY",
            "ROLE_PERMISSIONS",
            "get_org_config",
            "get_user_memberships",
            "require_module_enabled",
            "require_permission",
        ),
        owner_authority="tenant_and_module_registry",
        description="Authoritative identity, org config, memberships, and module registry.",
    ),
    "security_correctness": InternalModuleSpec(
        module_id="security_correctness",
        pillar="platform_core",
        python_module="security_correctness",
        router_prefix="/api/security",
        dependencies=(),
        public_interface=(
            "router",
            "install_log_redaction",
            "redact_text",
            "redact_sensitive_data",
            "SecretRedactingFilter",
        ),
        owner_authority="shared_security_invariants",
        description="Authoritative log redaction, cross-tenant guard, and security invariants.",
    ),
    "security_ops": InternalModuleSpec(
        module_id="security_ops",
        pillar="platform_core",
        python_module="security_ops",
        router_prefix="/api/security",
        dependencies=("security_correctness",),
        public_interface=("router",),
        description="External partner handoff tokens, audit checkpoints, and ops readiness.",
    ),
    "resource_network": InternalModuleSpec(
        module_id="resource_network",
        pillar="resource_engine",
        python_module="resource_network",
        router_prefix="/api/network",
        dependencies=("platform_core", "security_correctness"),
        public_interface=("router",),
        description="Universal resource engine, matching, partner network, and logistics.",
    ),
    "resource_coordination": InternalModuleSpec(
        module_id="resource_coordination",
        pillar="resource_engine",
        python_module="resource_coordination",
        router_prefix="/api/providers",
        dependencies=("platform_core",),
        public_interface=("router",),
        description="External resource coordination routes isolated from core.",
    ),
    "smart_intake": InternalModuleSpec(
        module_id="smart_intake",
        pillar="operations_engine",
        python_module="smart_intake",
        router_prefix="/api/intake",
        dependencies=("platform_core",),
        public_interface=("router",),
        description="Zero-friction structured intake parser.",
    ),
    "smart_fulfillment": InternalModuleSpec(
        module_id="smart_fulfillment",
        pillar="operations_engine",
        python_module="smart_fulfillment",
        router_prefix="/api/fulfillment",
        dependencies=("platform_core", "resource_network"),
        public_interface=("router",),
        description="Smart fulfillment bundling and warm-handoff referrals.",
    ),
    "impact_reporting": InternalModuleSpec(
        module_id="impact_reporting",
        pillar="operations_engine",
        python_module="impact_reporting",
        router_prefix="/api/impact",
        dependencies=("platform_core",),
        public_interface=("router",),
        description="Grant-ready impact reporting.",
    ),
    "intelligence_ux": InternalModuleSpec(
        module_id="intelligence_ux",
        pillar="intelligence_engine",
        python_module="intelligence_ux",
        router_prefix="/api/intelligence",
        dependencies=("platform_core",),
        public_interface=("router",),
        description="Provider-independent AI engine and operational command center.",
    ),
    "movingon_integration": InternalModuleSpec(
        module_id="movingon_integration",
        pillar="integration_engine",
        python_module="movingon_integration",
        router_prefix="/api/integrations/movingon",
        dependencies=("platform_core", "security_correctness", "resource_network"),
        public_interface=("router",),
        description="MovingOn integration gateway, event outbox/inbox, and donation lifecycle.",
    ),
    "sms_notifications": InternalModuleSpec(
        module_id="sms_notifications",
        pillar="integration_engine",
        python_module="sms_notifications",
        router_prefix="/api/sms",
        dependencies=("platform_core",),
        public_interface=("router",),
        description="Opt-in SMS notification adapter.",
    ),
    "audit_replication": InternalModuleSpec(
        module_id="audit_replication",
        pillar="governance",
        python_module="audit_replication",
        router_prefix="/api/admin/audit",
        dependencies=("platform_core", "security_correctness"),
        public_interface=("router",),
        description="Off-host audit NDJSON export and replication.",
    ),
    "pilot_sandbox": InternalModuleSpec(
        module_id="pilot_sandbox",
        pillar="governance",
        python_module="pilot_sandbox",
        router_prefix="/api/pilot",
        dependencies=("platform_core",),
        public_interface=("router",),
        description="Fictional pilot sandbox seeding, metrics, and feedback.",
    ),
    "repo_truth": InternalModuleSpec(
        module_id="repo_truth",
        pillar="governance",
        python_module="repo_truth",
        router_prefix="/api/platform/truth",
        dependencies=("platform_core",),
        public_interface=("router", "inspect_runtime_truth"),
        description="Live capability inventory and outstanding-defects register.",
    ),
    "compatibility_preservation": InternalModuleSpec(
        module_id="compatibility_preservation",
        pillar="governance",
        python_module="compatibility_preservation",
        router_prefix="/api/compatibility",
        dependencies=("platform_core",),
        public_interface=("router",),
        owner_authority="api_contract_preservation",
        description="API contract registry, schema guard, and compatibility aliases.",
    ),
    "production_certification": InternalModuleSpec(
        module_id="production_certification",
        pillar="governance",
        python_module="production_certification",
        router_prefix="/api/certification",
        dependencies=("platform_core", "security_correctness"),
        public_interface=("router",),
        description="Production readiness certification, SLO benchmarks, and sign-off.",
    ),
    "modular_monolith": InternalModuleSpec(
        module_id="modular_monolith",
        pillar="governance",
        python_module="modular_monolith",
        router_prefix="/api/architecture",
        dependencies=("platform_core", "security_correctness"),
        public_interface=(
            "router",
            "INTERNAL_MODULES",
            "ServiceRegistry",
            "service_registry",
            "validate_module_boundaries",
        ),
        owner_authority="monolith_boundary_governance",
        description="Modular monolith boundary registry, dependency checker, and service locator.",
    ),
}


@dataclass(frozen=True)
class RegisteredService:
    """Stable in-process service interface descriptor."""

    name: str
    module_id: str
    interface_version: str
    provider: Callable[..., Any]
    description: str = ""

    def metadata(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "module_id": self.module_id,
            "interface_version": self.interface_version,
            "description": self.description,
        }


class ServiceRegistry:
    """In-process service registry for explicit, stable inter-module calls."""

    def __init__(self) -> None:
        self._services: Dict[str, RegisteredService] = {}

    def register(
        self,
        name: str,
        module_id: str,
        provider: Callable[..., Any],
        interface_version: str = "1.0",
        description: str = "",
    ) -> RegisteredService:
        if not name or "." not in name:
            raise ValueError("Service name must be namespaced (e.g. 'security.redact_text').")
        if module_id not in INTERNAL_MODULES:
            raise ValueError(f"Unknown owning module_id: {module_id}")
        entry = RegisteredService(
            name=name,
            module_id=module_id,
            interface_version=interface_version,
            provider=provider,
            description=description,
        )
        self._services[name] = entry
        return entry

    def resolve(self, name: str) -> Callable[..., Any]:
        if name not in self._services:
            raise KeyError(f"Service not registered: {name}")
        return self._services[name].provider

    def list_services(self) -> List[Dict[str, Any]]:
        return [self._services[k].metadata() for k in sorted(self._services)]


service_registry = ServiceRegistry()


def _bootstrap_default_services() -> None:
    """Register authoritative shared security and platform services."""
    from platform_core.modules import is_module_enabled, require_permission
    from security_correctness import redact_sensitive_data, redact_text

    service_registry.register(
        name="security.redact_text",
        module_id="security_correctness",
        provider=redact_text,
        interface_version="1.0",
        description="Authoritative text secret/token redaction.",
    )
    service_registry.register(
        name="security.redact_sensitive_data",
        module_id="security_correctness",
        provider=redact_sensitive_data,
        interface_version="1.0",
        description="Authoritative recursive dict/list secret redaction.",
    )
    service_registry.register(
        name="platform.is_module_enabled",
        module_id="platform_core",
        provider=is_module_enabled,
        interface_version="1.0",
        description="Authoritative per-organization module activation check.",
    )
    service_registry.register(
        name="platform.require_permission",
        module_id="platform_core",
        provider=require_permission,
        interface_version="1.0",
        description="Authoritative role-based permission enforcement.",
    )


_bootstrap_default_services()


def detect_dependency_cycles(
    modules: Dict[str, InternalModuleSpec] = INTERNAL_MODULES,
) -> List[List[str]]:
    """Return any circular dependency chains in the module graph."""
    visited: Dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
    cycles: List[List[str]] = []
    stack: List[str] = []

    def _dfs(node: str) -> None:
        visited[node] = 1
        stack.append(node)
        spec = modules.get(node)
        if spec:
            for dep in spec.dependencies:
                state = visited.get(dep, 0)
                if state == 1:
                    idx = stack.index(dep)
                    cycles.append(stack[idx:] + [dep])
                elif state == 0 and dep in modules:
                    _dfs(dep)
        stack.pop()
        visited[node] = 2

    for mod_id in sorted(modules):
        if visited.get(mod_id, 0) == 0:
            _dfs(mod_id)
    return cycles


def _collect_mounted_paths(app: Any) -> List[str]:
    paths: List[str] = []

    def _walk(routes: Any, prefix: str = "") -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path:
                paths.append(f"{prefix}{path}")
            nested_router = getattr(route, "original_router", None)
            if nested_router is not None:
                ctx = getattr(route, "include_context", None)
                sub_prefix = getattr(ctx, "prefix", "") if ctx is not None else ""
                _walk(getattr(nested_router, "routes", []), prefix=f"{prefix}{sub_prefix}")
            elif hasattr(route, "routes") and route.routes:
                _walk(route.routes, prefix=prefix)

    _walk(getattr(app, "routes", []))
    return sorted(set(paths))


def validate_module_boundaries(
    app: Any = None,
    modules: Dict[str, InternalModuleSpec] = INTERNAL_MODULES,
) -> Dict[str, Any]:
    """Verify modular monolith invariants: acyclic deps, interfaces, single authority, mounted routes."""
    unknown_dependencies: List[Dict[str, str]] = []
    missing_interfaces: List[Dict[str, str]] = []
    authority_owners: Dict[str, List[str]] = {}
    invalid_pillars: List[Dict[str, str]] = []

    for mod_id, spec in sorted(modules.items()):
        if spec.pillar not in ARCHITECTURAL_PILLARS:
            invalid_pillars.append({"module_id": mod_id, "pillar": spec.pillar})

        for dep in spec.dependencies:
            if dep not in modules:
                unknown_dependencies.append({"module_id": mod_id, "dependency": dep})

        if spec.owner_authority:
            authority_owners.setdefault(spec.owner_authority, []).append(mod_id)

        try:
            imported = importlib.import_module(spec.python_module)
        except Exception as exc:
            missing_interfaces.append(
                {"module_id": mod_id, "symbol": "<module_import>", "error": str(exc)}
            )
            continue

        for symbol in spec.public_interface:
            if not hasattr(imported, symbol):
                missing_interfaces.append(
                    {"module_id": mod_id, "symbol": symbol, "error": "missing attribute"}
                )

    cycles = detect_dependency_cycles(modules)
    authority_conflicts = {
        auth: owners for auth, owners in authority_owners.items() if len(owners) > 1
    }

    mounted_prefixes: List[str] = []
    unmounted_prefixes: List[str] = []
    if app is not None:
        all_paths = _collect_mounted_paths(app)
        seen_prefixes = sorted({spec.router_prefix for spec in modules.values()})
        for prefix in seen_prefixes:
            if any(p == prefix or p.startswith(prefix + "/") or p.startswith(prefix) for p in all_paths):
                mounted_prefixes.append(prefix)
            else:
                unmounted_prefixes.append(prefix)

    healthy = (
        not cycles
        and not unknown_dependencies
        and not missing_interfaces
        and not authority_conflicts
        and not invalid_pillars
        and not unmounted_prefixes
    )

    return {
        "architecture_style": "modular_monolith",
        "healthy": healthy,
        "module_count": len(modules),
        "pillar_counts": {
            pillar: sum(1 for s in modules.values() if s.pillar == pillar)
            for pillar in ARCHITECTURAL_PILLARS
        },
        "circular_dependencies": cycles,
        "unknown_dependencies": unknown_dependencies,
        "missing_interfaces": missing_interfaces,
        "authority_conflicts": authority_conflicts,
        "invalid_pillars": invalid_pillars,
        "mounted_prefixes": mounted_prefixes,
        "unmounted_prefixes": unmounted_prefixes,
    }


def _require_authenticated(request: Request) -> Optional[Dict[str, Any]]:
    import main as m

    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and not user:
        raise HTTPException(401, "Authentication required.")
    return user


@router.get("/modules")
def list_internal_modules(request: Request) -> Dict[str, Any]:
    """List declared internal monolith modules, pillars, and boundaries."""
    _require_authenticated(request)
    return {
        "architecture_style": "modular_monolith",
        "pillars": list(ARCHITECTURAL_PILLARS),
        "modules": [INTERNAL_MODULES[k].to_dict() for k in sorted(INTERNAL_MODULES)],
    }


@router.get("/boundaries/verify")
def verify_monolith_boundaries(request: Request) -> Dict[str, Any]:
    """Run live modular monolith boundary, dependency, and authority checks."""
    _require_authenticated(request)
    return validate_module_boundaries(app=request.app)


@router.get("/services")
def list_registered_services(request: Request) -> Dict[str, Any]:
    """List stable in-process service interfaces registered in the monolith."""
    _require_authenticated(request)
    return {
        "services": service_registry.list_services(),
    }
