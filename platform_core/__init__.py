"""Harborlight Phase 3 — Reusable Platform Architecture core package.

Provides modular boundaries for:
- Module Registry & Server-Side Permissions (PR 18)
- Organization Configuration Engine with versioning & audit (PR 17)
- Global Identity, Multi-Org Memberships, Invitations & Workspace Switching (PR 16)
- Modular FastAPI router & service layer (PR 15)
"""
from platform_core.modules import (
    MODULE_REGISTRY,
    ROLE_PERMISSIONS,
    get_org_modules,
    is_module_enabled,
    require_module_enabled,
    require_permission,
    set_org_module,
)
from platform_core.config import (
    DEFAULT_ORG_CONFIG,
    get_org_config,
    get_org_config_history,
    update_org_config,
    validate_org_config,
)
from platform_core.memberships import (
    VALID_ROLES,
    ensure_platform_schema,
    backfill_user_memberships,
    get_user_memberships,
    get_membership_role,
    provision_organization,
)
from platform_core.router import router as platform_router

__all__ = [
    "MODULE_REGISTRY",
    "ROLE_PERMISSIONS",
    "DEFAULT_ORG_CONFIG",
    "VALID_ROLES",
    "ensure_platform_schema",
    "backfill_user_memberships",
    "get_org_modules",
    "is_module_enabled",
    "require_module_enabled",
    "require_permission",
    "set_org_module",
    "get_org_config",
    "get_org_config_history",
    "update_org_config",
    "validate_org_config",
    "get_user_memberships",
    "get_membership_role",
    "provision_organization",
    "platform_router",
]
