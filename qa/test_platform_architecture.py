"""PR 1.3 — Phase 3 Reusable Platform Architecture tests.

Covers:
- PR 15: Modular backend architecture & router mounting
- PR 16: Global identity, multi-org memberships, invitations, revocation & workspace switching
- PR 17: Organization configuration engine with validation, versioning & history
- PR 18: Module registry, dependency validation & server-side permission/module enforcement
"""
import importlib
import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


@pytest.fixture()
def platform_env(monkeypatch):
    tmp = tempfile.TemporaryDirectory(prefix="hl-phase3-", ignore_cleanup_errors=True)
    db_path = str(Path(tmp.name) / "phase3.db")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", db_path)
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    monkeypatch.setenv("ADMIN_EMAIL", "admin@harborlight.local")
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminPass123!")

    saved_modules = {}
    for mod in list(sys.modules):
        if mod == "main" or mod.startswith("platform_core"):
            saved_modules[mod] = sys.modules.pop(mod)

    import main as hl
    client = TestClient(hl.app)

    # Sign in as default admin
    resp = client.post(
        "/api/auth/login",
        json={"email": "admin@harborlight.local", "password": "AdminPass123!"},
    )
    assert resp.status_code == 200, resp.text
    csrf = resp.json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}

    try:
        yield hl, client, headers
    finally:
        client.close()
        for mod in list(sys.modules):
            if mod == "main" or mod.startswith("platform_core"):
                sys.modules.pop(mod, None)
        sys.modules.update(saved_modules)
    tmp.cleanup()


def test_provision_org_and_switch_workspace(platform_env):
    hl, client, headers = platform_env

    # Provision a brand new organization without editing code
    r = client.post(
        "/api/platform/organizations",
        json={
            "name": "Northside Mutual Aid",
            "slug": "northside-aid",
            "config": {
                "profile": {"timezone": "America/Chicago"},
                "branding": {"primary_color": "#123456"},
            },
            "enabled_modules": ["core", "intake", "inventory"],
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    org = r.json()
    assert org["slug"] == "northside-aid"
    assert org["config_version"] == 1
    new_org_id = org["id"]

    # Duplicate slug rejected
    dup = client.post(
        "/api/platform/organizations",
        json={"name": "Duplicate", "slug": "northside-aid"},
        headers=headers,
    )
    assert dup.status_code == 409

    # List workspaces should include both default org and new org
    ws = client.get("/api/platform/workspaces")
    assert ws.status_code == 200
    org_ids = {w["org_id"] for w in ws.json()["workspaces"]}
    assert new_org_id in org_ids

    # Switch active workspace to new org
    sw = client.post(
        "/api/platform/workspaces/switch",
        json={"org_id": new_org_id},
        headers=headers,
    )
    assert sw.status_code == 200, sw.text
    assert sw.json()["active_org_id"] == new_org_id
    assert sw.json()["role"] == "admin"

    # Subsequent config read reflects the switched organization
    cfg = client.get("/api/platform/config")
    assert cfg.status_code == 200
    assert cfg.json()["org_id"] == new_org_id
    assert cfg.json()["config"]["profile"]["timezone"] == "America/Chicago"
    assert cfg.json()["config"]["branding"]["primary_color"] == "#123456"

    # Modules reflect provisioned enabled_modules
    mods = client.get("/api/platform/modules")
    assert mods.status_code == 200
    mod_map = {m["key"]: m["enabled"] for m in mods.json()["modules"]}
    assert mod_map["core"] is True
    assert mod_map["intake"] is True
    assert mod_map["inventory"] is True
    assert mod_map["fulfillment"] is False


def test_org_config_versioning_and_validation(platform_env):
    hl, client, headers = platform_env

    r1 = client.put(
        "/api/platform/config",
        json={
            "change_note": "Update branding and categories",
            "config": {
                "branding": {"primary_color": "#2A9D8F", "accent_color": "#E76F51"},
                "resource_categories": ["Food", "Winter Coats", "Hygiene"],
                "reporting": {"fiscal_year_start_month": 7},
            },
        },
        headers=headers,
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["version"] == 1
    assert r1.json()["config"]["resource_categories"] == ["Food", "Winter Coats", "Hygiene"]

    r2 = client.put(
        "/api/platform/config",
        json={
            "change_note": "Enable weekly digest",
            "config": {"notifications": {"digest_frequency": "weekly"}},
        },
        headers=headers,
    )
    assert r2.status_code == 200
    assert r2.json()["version"] == 2

    hist = client.get("/api/platform/config/history")
    assert hist.status_code == 200
    versions = [h["version"] for h in hist.json()["history"]]
    assert versions == [2, 1]

    # Validation failures
    bad_color = client.put(
        "/api/platform/config",
        json={"config": {"branding": {"primary_color": "not-a-hex"}}},
        headers=headers,
    )
    assert bad_color.status_code == 400

    bad_month = client.put(
        "/api/platform/config",
        json={"config": {"reporting": {"fiscal_year_start_month": 13}}},
        headers=headers,
    )
    assert bad_month.status_code == 400


def test_module_registry_dependencies_and_enforcement(platform_env):
    hl, client, headers = platform_env
    from platform_core.modules import require_module_enabled, require_permission

    # Locked core module cannot be disabled
    r_core = client.put(
        "/api/platform/modules/core",
        json={"enabled": False},
        headers=headers,
    )
    assert r_core.status_code == 400

    # Cannot disable intake while fulfillment & referrals depend on it
    r_intake = client.put(
        "/api/platform/modules/intake",
        json={"enabled": False},
        headers=headers,
    )
    assert r_intake.status_code == 400

    # Disable fulfillment and referrals first, then intake can be disabled
    assert client.put("/api/platform/modules/fulfillment", json={"enabled": False}, headers=headers).status_code == 200
    assert client.put("/api/platform/modules/referrals", json={"enabled": False}, headers=headers).status_code == 200
    assert client.put("/api/platform/modules/intake", json={"enabled": False}, headers=headers).status_code == 200

    # Server-side enforcement blocks disabled module
    with pytest.raises(HTTPException) as exc:
        require_module_enabled(hl.DEFAULT_ORG_ID, "intake")
    assert exc.value.status_code == 403

    # Cannot re-enable fulfillment while intake is disabled
    r_ful = client.put("/api/platform/modules/fulfillment", json={"enabled": True}, headers=headers)
    assert r_ful.status_code == 400

    # Server-side permission enforcement
    with pytest.raises(HTTPException) as p_exc:
        require_permission({"uid": 99, "role": "viewer", "org_id": 1}, "config:write")
    assert p_exc.value.status_code == 403


def test_membership_invitation_acceptance_role_update_and_revocation(platform_env):
    hl, client, headers = platform_env

    # Create a second global user in the database
    staff_email = "caseworker@harborlight.local"
    staff_id = hl.run(
        "INSERT INTO users(email, password_hash, role, active, org_id, session_version) VALUES(?,?,?,?,?,1)",
        (staff_email, hl.password_hash("StaffPass123!"), "staff", 1, hl.DEFAULT_ORG_ID),
    )

    # Provision a second org as admin
    org2 = client.post(
        "/api/platform/organizations",
        json={"name": "Eastside Pantry", "slug": "eastside-pantry"},
        headers=headers,
    ).json()
    org2_id = org2["id"]

    # Switch admin to org2 and invite staff_email as viewer
    assert client.post("/api/platform/workspaces/switch", json={"org_id": org2_id}, headers=headers).status_code == 200
    inv = client.post(
        "/api/platform/memberships/invite",
        json={"email": staff_email, "role": "viewer"},
        headers=headers,
    )
    assert inv.status_code == 200, inv.text
    token = inv.json()["invitation_token"]

    # Sign in as staff user in a separate client
    staff_client = TestClient(hl.app)
    s_login = staff_client.post(
        "/api/auth/login",
        json={"email": staff_email, "password": "StaffPass123!"},
    )
    assert s_login.status_code == 200
    s_headers = {"X-CSRF-Token": s_login.json()["csrf_token"]}

    # Before accepting invitation, staff cannot switch to org2
    denied = staff_client.post(
        "/api/platform/workspaces/switch",
        json={"org_id": org2_id},
        headers=s_headers,
    )
    assert denied.status_code == 403

    # Accept invitation
    acc = staff_client.post(
        "/api/platform/memberships/accept",
        json={"token": token},
        headers=s_headers,
    )
    assert acc.status_code == 200, acc.text
    assert acc.json()["org_id"] == org2_id
    assert acc.json()["role"] == "viewer"

    # Now staff can switch to org2 with role=viewer
    sw = staff_client.post(
        "/api/platform/workspaces/switch",
        json={"org_id": org2_id},
        headers=s_headers,
    )
    assert sw.status_code == 200
    assert sw.json()["role"] == "viewer"

    # As viewer in org2, staff cannot write org config (403)
    forbidden = staff_client.put(
        "/api/platform/config",
        json={"config": {"profile": {"timezone": "UTC"}}},
        headers=s_headers,
    )
    assert forbidden.status_code == 403

    # Admin lists memberships in org2, updates role to staff, then revokes
    m_list = client.get("/api/platform/memberships").json()["memberships"]
    staff_m = next(m for m in m_list if m["user_id"] == staff_id)

    upd = client.patch(
        f"/api/platform/memberships/{staff_m['id']}",
        json={"role": "staff"},
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.json()["role"] == "staff"

    rev = client.delete(
        f"/api/platform/memberships/{staff_m['id']}",
        headers=headers,
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "revoked"
    staff_client.close()
