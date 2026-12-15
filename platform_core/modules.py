"""PR 18 — Module Registry and Server-Side Permission Enforcement.

Defines the canonical registry of Harborlight platform modules, their dependencies,
default activation state, required permissions, and configuration schemas.
"""
from typing import Any
from fastapi import HTTPException

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "org:manage",
        "config:read",
        "config:write",
        "modules:read",
        "modules:write",
        "memberships:read",
        "memberships:write",
        "intake:read",
        "intake:write",
        "inventory:read",
        "inventory:write",
        "fulfillment:read",
        "fulfillment:write",
        "donors:read",
        "donors:write",
        "volunteers:read",
        "volunteers:write",
        "referrals:read",
        "referrals:write",
        "communications:read",
        "communications:write",
        "reporting:read",
        "pilot:manage",
    },
    "staff": {
        "config:read",
        "modules:read",
        "memberships:read",
        "intake:read",
        "intake:write",
        "inventory:read",
        "inventory:write",
        "fulfillment:read",
        "fulfillment:write",
        "donors:read",
        "donors:write",
        "volunteers:read",
        "volunteers:write",
        "referrals:read",
        "referrals:write",
        "communications:read",
        "communications:write",
        "reporting:read",
    },
    "volunteer": {
        "config:read",
        "modules:read",
        "intake:read",
        "inventory:read",
        "fulfillment:read",
        "volunteers:read",
    },
    "viewer": {
        "config:read",
        "modules:read",
        "reporting:read",
    },
}

MODULE_REGISTRY: dict[str, dict[str, Any]] = {
    "core": {
        "key": "core",
        "name": "Platform Core",
        "description": "Identity, organizations, memberships, configuration, and audit.",
        "dependencies": [],
        "default_enabled": True,
        "locked": True,
        "required_permissions": ["config:read"],
        "config_schema": {},
    },
    "intake": {
        "key": "intake",
        "name": "Assistance Intake",
        "description": "Public and staff-assisted household assistance intake and assessment.",
        "dependencies": ["core"],
        "default_enabled": True,
        "locked": False,
        "required_permissions": ["intake:read"],
        "config_schema": {
            "public_intake_enabled": {"type": "boolean", "default": True},
            "require_assessment": {"type": "boolean", "default": True},
        },
    },
    "inventory": {
        "key": "inventory",
        "name": "Resource Inventory",
        "description": "Stock tracking, storage locations, reorder thresholds, and movements.",
        "dependencies": ["core"],
        "default_enabled": True,
        "locked": False,
        "required_permissions": ["inventory:read"],
        "config_schema": {
            "low_stock_alert_enabled": {"type": "boolean", "default": True},
        },
    },
    "fulfillment": {
        "key": "fulfillment",
        "name": "Fulfillment & Allocations",
        "description": "Atomic reservations, fulfillment bundles, and distribution tracking.",
        "dependencies": ["core", "intake", "inventory"],
        "default_enabled": True,
        "locked": False,
        "required_permissions": ["fulfillment:read"],
        "config_schema": {
            "require_human_approval": {"type": "boolean", "default": True},
        },
    },
    "donors": {
        "key": "donors",
        "name": "Donors & Donations",
        "description": "Donor directory, monetary and in-kind donation records, acknowledgements.",
        "dependencies": ["core"],
        "default_enabled": True,
        "locked": False,
        "required_permissions": ["donors:read"],
        "config_schema": {
            "auto_receipt_prefix": {"type": "string", "default": "HL-DON"},
        },
    },
    "volunteers": {
        "key": "volunteers",
        "name": "Volunteers & Shifts",
        "description": "Volunteer roster, shift scheduling, check-in/out, and skills matching.",
        "dependencies": ["core"],
        "default_enabled": True,
        "locked": False,
        "required_permissions": ["volunteers:read"],
        "config_schema": {},
    },
    "referrals": {
        "key": "referrals",
        "name": "Partner Referrals",
        "description": "External provider directory, warm handoffs, and follow-up tasks.",
        "dependencies": ["core", "intake"],
        "default_enabled": True,
        "locked": False,
        "required_permissions": ["referrals:read"],
        "config_schema": {},
    },
    "communications": {
        "key": "communications",
        "name": "Communications & Consent",
        "description": "Email drafts, approval workflow, delivery tracking, and opt-in consent.",
        "dependencies": ["core"],
        "default_enabled": True,
        "locked": False,
        "required_permissions": ["communications:read"],
        "config_schema": {},
    },
    "reporting": {
        "key": "reporting",
        "name": "Impact Reporting",
        "description": "Operational summaries, grant-ready impact reports, and CSV exports.",
        "dependencies": ["core"],
        "default_enabled": True,
        "locked": False,
        "required_permissions": ["reporting:read"],
        "config_schema": {},
    },
    "pilot_sandbox": {
        "key": "pilot_sandbox",
        "name": "Pilot Sandbox",
        "description": "Fictional-data sandbox seeding, timing metrics, and pilot feedback.",
        "dependencies": ["core"],
        "default_enabled": False,
        "locked": False,
        "required_permissions": ["pilot:manage"],
        "config_schema": {},
    },
}


def has_permission(user: dict | None, permission: str) -> bool:
    if not user:
        return False
    role = str(user.get("role") or "").strip().lower()
    return permission in ROLE_PERMISSIONS.get(role, set())


def require_permission(user: dict | None, permission: str) -> dict:
    if not user:
        raise HTTPException(401, "Authentication required.")
    if not has_permission(user, permission):
        raise HTTPException(403, f"Missing required permission: {permission}")
    return user


def get_org_modules(org_id: int) -> list[dict[str, Any]]:
    import main as hl

    rows = hl.query(
        "SELECT module_key, enabled, updated_by, updated_at FROM organization_modules WHERE org_id=?",
        (org_id,),
    )
    overrides = {r["module_key"]: r for r in rows}
    result = []
    for key, spec in MODULE_REGISTRY.items():
        ov = overrides.get(key)
        enabled = True if spec.get("locked") else (bool(ov["enabled"]) if ov is not None else bool(spec["default_enabled"]))
        result.append(
            {
                "key": key,
                "name": spec["name"],
                "description": spec["description"],
                "dependencies": list(spec["dependencies"]),
                "locked": bool(spec.get("locked")),
                "enabled": enabled,
                "required_permissions": list(spec["required_permissions"]),
                "config_schema": spec["config_schema"],
                "updated_by": ov["updated_by"] if ov else "",
                "updated_at": ov["updated_at"] if ov else "",
            }
        )
    return result


def is_module_enabled(org_id: int, module_key: str) -> bool:
    if module_key not in MODULE_REGISTRY:
        return False
    if MODULE_REGISTRY[module_key].get("locked"):
        return True
    import main as hl

    row = hl.one(
        "SELECT enabled FROM organization_modules WHERE org_id=? AND module_key=?",
        (org_id, module_key),
    )
    if row is None:
        return bool(MODULE_REGISTRY[module_key]["default_enabled"])
    return bool(row["enabled"])


def require_module_enabled(org_id: int, module_key: str) -> None:
    if module_key not in MODULE_REGISTRY:
        raise HTTPException(404, f"Unknown platform module: {module_key}")
    if not is_module_enabled(org_id, module_key):
        raise HTTPException(
            403,
            f"Module '{module_key}' is disabled for this organization.",
        )


def set_org_module(org_id: int, module_key: str, enabled: bool, actor_email: str, actor_user_id: int | None = None) -> dict[str, Any]:
    import main as hl

    if module_key not in MODULE_REGISTRY:
        raise HTTPException(404, f"Unknown platform module: {module_key}")
    spec = MODULE_REGISTRY[module_key]
    if spec.get("locked") and not enabled:
        raise HTTPException(400, f"Module '{module_key}' is required by the platform core and cannot be disabled.")

    current_states = {m["key"]: m["enabled"] for m in get_org_modules(org_id)}

    if enabled:
        missing_deps = [dep for dep in spec["dependencies"] if not current_states.get(dep, False)]
        if missing_deps:
            raise HTTPException(
                400,
                f"Cannot enable '{module_key}' because required dependencies are disabled: {', '.join(missing_deps)}",
            )
    else:
        dependents = [
            k
            for k, s in MODULE_REGISTRY.items()
            if module_key in s["dependencies"] and current_states.get(k, False)
        ]
        if dependents:
            raise HTTPException(
                400,
                f"Cannot disable '{module_key}' because enabled modules depend on it: {', '.join(dependents)}",
            )

    now = hl.stamp()
    with hl.connect() as c:
        existing = c.execute(
            "SELECT id FROM organization_modules WHERE org_id=? AND module_key=?",
            (org_id, module_key),
        ).fetchone()
        if existing:
            c.execute(
                "UPDATE organization_modules SET enabled=?, updated_by=?, updated_at=? WHERE org_id=? AND module_key=?",
                (1 if enabled else 0, actor_email, now, org_id, module_key),
            )
        else:
            c.execute(
                "INSERT INTO organization_modules(org_id, module_key, enabled, updated_by, updated_at) VALUES(?,?,?,?,?)",
                (org_id, module_key, 1 if enabled else 0, actor_email, now),
            )
        hl.append_audit_event(
            c,
            actor_user_id,
            "PLATFORM_MODULE_UPDATED",
            f"module={module_key}; enabled={bool(enabled)}",
            now,
            org_id,
        )
        c.commit()

    return next(m for m in get_org_modules(org_id) if m["key"] == module_key)
