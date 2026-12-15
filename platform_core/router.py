"""PR 15–18 — Modular FastAPI Router for Platform Core APIs.

Exposes:
- Organizations provisioning: POST /api/platform/organizations
- Workspaces & Memberships:
    GET  /api/platform/workspaces
    POST /api/platform/workspaces/switch
    GET  /api/platform/memberships
    POST /api/platform/memberships/invite
    POST /api/platform/memberships/accept
    PATCH /api/platform/memberships/{membership_id}
    DELETE /api/platform/memberships/{membership_id}
- Organization Configuration Engine:
    GET /api/platform/config
    PUT /api/platform/config
    GET /api/platform/config/history
- Module Registry & Activation:
    GET /api/platform/modules
    PUT /api/platform/modules/{module_key}
"""
import hashlib
from fastapi import APIRouter, HTTPException, Request

from platform_core.config import get_org_config, get_org_config_history, update_org_config
from platform_core.memberships import (
    accept_invitation,
    create_invitation,
    get_user_memberships,
    list_org_memberships,
    provision_organization,
    revoke_membership,
    switch_workspace,
    update_membership_role,
)
from platform_core.modules import (
    get_org_modules,
    require_permission,
    set_org_module,
)

router = APIRouter(prefix="/api/platform", tags=["platform"])


def _actor(request: Request) -> dict:
    import main as hl

    user = getattr(request.state, "user", None)
    if user:
        return user
    if hl.AUTH_DISABLED:
        return {
            "uid": None,
            "email": hl.ADMIN_EMAIL,
            "role": "admin",
            "org_id": hl._current_org_id.get() or hl.DEFAULT_ORG_ID,
        }
    raise HTTPException(401, "Authentication required.")


@router.get("/workspaces")
def list_workspaces(request: Request):
    user = _actor(request)
    if user.get("uid") is None:
        import main as hl

        orgs = hl.query("SELECT id AS org_id, name AS org_name, slug AS org_slug FROM organizations ORDER BY id")
        return {"active_org_id": user["org_id"], "workspaces": [{**o, "role": "admin"} for o in orgs]}
    return {
        "active_org_id": user["org_id"],
        "workspaces": get_user_memberships(user["uid"]),
    }


@router.post("/workspaces/switch")
def switch_active_workspace(payload: dict, request: Request):
    user = _actor(request)
    target_org_id = payload.get("org_id")
    if not isinstance(target_org_id, int):
        raise HTTPException(400, "org_id must be an integer.")
    if user.get("uid") is None:
        raise HTTPException(400, "Workspace switching requires an authenticated user session.")
    raw_cookie = request.cookies.get("hl_session", "")
    token_hash = hashlib.sha256(raw_cookie.encode()).hexdigest() if raw_cookie else ""
    return switch_workspace(token_hash, user["uid"], target_org_id)


@router.post("/organizations")
def create_organization(payload: dict, request: Request):
    user = require_permission(_actor(request), "org:manage")
    return provision_organization(
        name=payload.get("name", ""),
        slug=payload.get("slug", ""),
        creator_user_id=user.get("uid"),
        creator_email=user.get("email") or "",
        initial_config=payload.get("config"),
        enabled_modules=payload.get("enabled_modules"),
    )


@router.get("/memberships")
def get_memberships(request: Request):
    user = require_permission(_actor(request), "memberships:read")
    return {"org_id": user["org_id"], "memberships": list_org_memberships(user["org_id"])}


@router.post("/memberships/invite")
def invite_member(payload: dict, request: Request):
    user = require_permission(_actor(request), "memberships:write")
    return create_invitation(
        org_id=user["org_id"],
        email=payload.get("email", ""),
        role=payload.get("role", "staff"),
        actor_email=user.get("email") or "",
        actor_user_id=user.get("uid"),
        ttl_hours=int(payload.get("ttl_hours", 72)),
    )


@router.post("/memberships/accept")
def accept_member_invitation(payload: dict, request: Request):
    user = _actor(request)
    if user.get("uid") is None:
        raise HTTPException(401, "Sign in with a user account to accept an invitation.")
    return accept_invitation(
        token=payload.get("token", ""),
        user_id=user["uid"],
        user_email=user.get("email") or "",
    )


@router.patch("/memberships/{membership_id}")
def patch_membership(membership_id: int, payload: dict, request: Request):
    user = require_permission(_actor(request), "memberships:write")
    return update_membership_role(
        org_id=user["org_id"],
        membership_id=membership_id,
        new_role=payload.get("role", ""),
        actor_user_id=user.get("uid"),
    )


@router.delete("/memberships/{membership_id}")
def delete_membership(membership_id: int, request: Request):
    user = require_permission(_actor(request), "memberships:write")
    return revoke_membership(
        org_id=user["org_id"],
        membership_id=membership_id,
        actor_user_id=user.get("uid"),
    )


@router.get("/config")
def read_org_config(request: Request):
    user = require_permission(_actor(request), "config:read")
    return get_org_config(user["org_id"])


@router.put("/config")
def write_org_config(payload: dict, request: Request):
    user = require_permission(_actor(request), "config:write")
    patch = payload.get("config") if isinstance(payload.get("config"), dict) else payload
    note = str(payload.get("change_note", "")).strip() if isinstance(payload, dict) else ""
    return update_org_config(
        org_id=user["org_id"],
        patch=patch,
        actor_email=user.get("email") or "",
        actor_user_id=user.get("uid"),
        change_note=note,
    )


@router.get("/config/history")
def read_org_config_history(request: Request, limit: int = 20):
    user = require_permission(_actor(request), "config:read")
    return {"org_id": user["org_id"], "history": get_org_config_history(user["org_id"], limit=limit)}


@router.get("/modules")
def read_org_modules(request: Request):
    user = require_permission(_actor(request), "modules:read")
    return {"org_id": user["org_id"], "modules": get_org_modules(user["org_id"])}


@router.put("/modules/{module_key}")
def toggle_org_module(module_key: str, payload: dict, request: Request):
    user = require_permission(_actor(request), "modules:write")
    if not isinstance(payload.get("enabled"), bool):
        raise HTTPException(400, "enabled must be a boolean.")
    return set_org_module(
        org_id=user["org_id"],
        module_key=module_key,
        enabled=payload["enabled"],
        actor_email=user.get("email") or "",
        actor_user_id=user.get("uid"),
    )
