"""PR 16 — Global Identity, Organization Memberships, Invitations & Workspace Switching.

Allows a single global user account to belong to multiple organizations with distinct
roles per organization, switch active workspaces securely, and provision new organizations
without editing application source code.
"""
import hashlib
import re
import secrets
import time
from typing import Any
from fastapi import HTTPException

VALID_ROLES = ("admin", "staff", "volunteer", "viewer")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$")


def ensure_platform_schema(c) -> None:
    """Create Phase 3 platform tables if they do not exist (SQLite & PostgreSQL compatible)."""
    import main as hl

    schema = """
    CREATE TABLE IF NOT EXISTS organization_memberships(
        id INTEGER PRIMARY KEY,
        user_id BIGINT NOT NULL,
        org_id BIGINT NOT NULL,
        role TEXT NOT NULL DEFAULT 'staff' CHECK(role IN ('admin','staff','volunteer','viewer')),
        status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','revoked')),
        created_by TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(user_id, org_id),
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(org_id) REFERENCES organizations(id)
    );
    CREATE TABLE IF NOT EXISTS organization_invitations(
        id INTEGER PRIMARY KEY,
        org_id BIGINT NOT NULL,
        email TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'staff' CHECK(role IN ('admin','staff','volunteer','viewer')),
        token_hash TEXT NOT NULL UNIQUE,
        expires_at DOUBLE PRECISION NOT NULL,
        accepted_at TEXT,
        revoked_at TEXT,
        invited_by TEXT DEFAULT '',
        created_at TEXT NOT NULL,
        FOREIGN KEY(org_id) REFERENCES organizations(id)
    );
    CREATE TABLE IF NOT EXISTS organization_configs(
        org_id BIGINT PRIMARY KEY,
        version INTEGER NOT NULL DEFAULT 1,
        config_json TEXT NOT NULL,
        updated_by TEXT DEFAULT '',
        updated_at TEXT NOT NULL,
        FOREIGN KEY(org_id) REFERENCES organizations(id)
    );
    CREATE TABLE IF NOT EXISTS organization_config_history(
        id INTEGER PRIMARY KEY,
        org_id BIGINT NOT NULL,
        version INTEGER NOT NULL,
        config_json TEXT NOT NULL,
        change_note TEXT DEFAULT '',
        changed_by TEXT DEFAULT '',
        changed_at TEXT NOT NULL,
        FOREIGN KEY(org_id) REFERENCES organizations(id)
    );
    CREATE TABLE IF NOT EXISTS organization_modules(
        id INTEGER PRIMARY KEY,
        org_id BIGINT NOT NULL,
        module_key TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        updated_by TEXT DEFAULT '',
        updated_at TEXT NOT NULL,
        UNIQUE(org_id, module_key),
        FOREIGN KEY(org_id) REFERENCES organizations(id)
    );
    """
    if hl.DATABASE_URL:
        schema = schema.replace("id INTEGER PRIMARY KEY", "id BIGSERIAL PRIMARY KEY")
    c.executescript(schema)


def backfill_user_memberships(c) -> None:
    """Ensure every existing user has an active membership in their primary organization."""
    import main as hl

    now = hl.stamp()
    users = c.execute("SELECT id, org_id, role FROM users WHERE org_id IS NOT NULL").fetchall()
    for u in users:
        role = u["role"] if u["role"] in VALID_ROLES else "staff"
        existing = c.execute(
            "SELECT id FROM organization_memberships WHERE user_id=? AND org_id=?",
            (u["id"], u["org_id"]),
        ).fetchone()
        if not existing:
            c.execute(
                "INSERT INTO organization_memberships(user_id, org_id, role, status, created_by, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (u["id"], u["org_id"], role, "active", "system-migration", now, now),
            )


def get_membership_role(user_id: int, org_id: int) -> str | None:
    import main as hl

    row = hl.one(
        "SELECT role FROM organization_memberships WHERE user_id=? AND org_id=? AND status='active'",
        (user_id, org_id),
    )
    return row["role"] if row else None


def get_user_memberships(user_id: int) -> list[dict[str, Any]]:
    import main as hl

    return hl.query(
        """SELECT m.id, m.user_id, m.org_id, m.role, m.status, m.created_at, o.name AS org_name, o.slug AS org_slug
           FROM organization_memberships m
           JOIN organizations o ON o.id = m.org_id
           WHERE m.user_id=? AND m.status='active'
           ORDER BY o.id""",
        (user_id,),
    )


def list_org_memberships(org_id: int) -> list[dict[str, Any]]:
    import main as hl

    return hl.query(
        """SELECT m.id, m.user_id, m.org_id, m.role, m.status, m.created_by, m.created_at, m.updated_at, u.email
           FROM organization_memberships m
           JOIN users u ON u.id = m.user_id
           WHERE m.org_id=?
           ORDER BY m.id""",
        (org_id,),
    )


def create_invitation(
    org_id: int,
    email: str,
    role: str,
    actor_email: str,
    actor_user_id: int | None = None,
    ttl_hours: int = 72,
) -> dict[str, Any]:
    import main as hl

    normalized_email = hl._normalize_email_recipient(email)
    role = str(role or "staff").strip().lower()
    if role not in VALID_ROLES:
        raise HTTPException(400, f"Invalid role. Must be one of: {', '.join(VALID_ROLES)}")

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = hl.stamp()
    expires_at = time.time() + max(1, min(336, int(ttl_hours))) * 3600

    with hl.connect() as c:
        c.execute(
            "INSERT INTO organization_invitations(org_id, email, role, token_hash, expires_at, invited_by, created_at) VALUES(?,?,?,?,?,?,?)",
            (org_id, normalized_email, role, token_hash, expires_at, actor_email, now),
        )
        hl.append_audit_event(
            c,
            actor_user_id,
            "MEMBERSHIP_INVITATION_CREATED",
            f"role={role}; ttl_hours={ttl_hours}",
            now,
            org_id,
        )
        c.commit()

    return {
        "org_id": org_id,
        "email": normalized_email,
        "role": role,
        "invitation_token": raw_token,
        "expires_at": expires_at,
        "created_at": now,
    }


def accept_invitation(token: str, user_id: int, user_email: str) -> dict[str, Any]:
    import main as hl

    token_hash = hashlib.sha256(str(token or "").strip().encode("utf-8")).hexdigest()
    now_ts = time.time()
    now = hl.stamp()

    with hl.connect() as c:
        inv = c.execute(
            "SELECT * FROM organization_invitations WHERE token_hash=?",
            (token_hash,),
        ).fetchone()
        if not inv:
            raise HTTPException(404, "Invitation not found.")
        if inv["revoked_at"]:
            raise HTTPException(400, "Invitation has been revoked.")
        if inv["accepted_at"]:
            raise HTTPException(409, "Invitation has already been accepted.")
        if inv["expires_at"] < now_ts:
            raise HTTPException(400, "Invitation has expired.")
        if inv["email"].lower() != user_email.lower():
            raise HTTPException(403, "Invitation email does not match the signed-in user.")

        existing = c.execute(
            "SELECT id FROM organization_memberships WHERE user_id=? AND org_id=?",
            (user_id, inv["org_id"]),
        ).fetchone()
        if existing:
            c.execute(
                "UPDATE organization_memberships SET role=?, status='active', updated_at=? WHERE id=?",
                (inv["role"], now, existing["id"]),
            )
        else:
            c.execute(
                "INSERT INTO organization_memberships(user_id, org_id, role, status, created_by, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (user_id, inv["org_id"], inv["role"], "active", inv["invited_by"], now, now),
            )
        c.execute(
            "UPDATE organization_invitations SET accepted_at=? WHERE id=?",
            (now, inv["id"]),
        )
        hl.append_audit_event(
            c,
            user_id,
            "MEMBERSHIP_INVITATION_ACCEPTED",
            f"org_id={inv['org_id']}; role={inv['role']}",
            now,
            inv["org_id"],
        )
        c.commit()

    return {
        "ok": True,
        "org_id": inv["org_id"],
        "role": inv["role"],
        "status": "active",
    }


def update_membership_role(
    org_id: int,
    membership_id: int,
    new_role: str,
    actor_user_id: int | None = None,
) -> dict[str, Any]:
    import main as hl

    new_role = str(new_role or "").strip().lower()
    if new_role not in VALID_ROLES:
        raise HTTPException(400, f"Invalid role. Must be one of: {', '.join(VALID_ROLES)}")

    now = hl.stamp()
    with hl.connect() as c:
        row = c.execute(
            "SELECT * FROM organization_memberships WHERE id=? AND org_id=?",
            (membership_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Membership not found.")
        c.execute(
            "UPDATE organization_memberships SET role=?, updated_at=? WHERE id=? AND org_id=?",
            (new_role, now, membership_id, org_id),
        )
        hl.append_audit_event(
            c,
            actor_user_id,
            "MEMBERSHIP_ROLE_UPDATED",
            f"membership_id={membership_id}; role={new_role}",
            now,
            org_id,
        )
        c.commit()

    return hl.one("SELECT * FROM organization_memberships WHERE id=?", (membership_id,))


def revoke_membership(
    org_id: int,
    membership_id: int,
    actor_user_id: int | None = None,
) -> dict[str, Any]:
    import main as hl

    now = hl.stamp()
    with hl.connect() as c:
        row = c.execute(
            "SELECT * FROM organization_memberships WHERE id=? AND org_id=?",
            (membership_id, org_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Membership not found.")
        if row["user_id"] == actor_user_id:
            raise HTTPException(400, "Administrators cannot revoke their own active membership.")
        c.execute(
            "UPDATE organization_memberships SET status='revoked', updated_at=? WHERE id=? AND org_id=?",
            (now, membership_id, org_id),
        )
        hl.append_audit_event(
            c,
            actor_user_id,
            "MEMBERSHIP_REVOKED",
            f"membership_id={membership_id}; target_user_id={row['user_id']}",
            now,
            org_id,
        )
        c.commit()

    return {"ok": True, "membership_id": membership_id, "status": "revoked"}


def switch_workspace(session_token_hash: str, user_id: int, target_org_id: int) -> dict[str, Any]:
    import main as hl

    role = get_membership_role(user_id, target_org_id)
    if not role:
        raise HTTPException(403, "You do not have an active membership in the target organization.")

    org = hl.one("SELECT id, name, slug FROM organizations WHERE id=?", (target_org_id,))
    if not org:
        raise HTTPException(404, "Target organization not found.")

    now = hl.stamp()
    with hl.connect() as c:
        if session_token_hash:
            c.execute(
                "UPDATE sessions SET org_id=? WHERE token_hash=? AND user_id=?",
                (target_org_id, session_token_hash, user_id),
            )
        hl.append_audit_event(
            c,
            user_id,
            "WORKSPACE_SWITCHED",
            f"target_org_id={target_org_id}; role={role}",
            now,
            target_org_id,
        )
        c.commit()

    return {
        "ok": True,
        "active_org_id": org["id"],
        "org_name": org["name"],
        "org_slug": org["slug"],
        "role": role,
    }


def provision_organization(
    name: str,
    slug: str,
    creator_user_id: int | None,
    creator_email: str,
    initial_config: dict[str, Any] | None = None,
    enabled_modules: list[str] | None = None,
) -> dict[str, Any]:
    """Provision a new organization with default config, modules, and creator admin membership."""
    import main as hl
    from platform_core.config import update_org_config
    from platform_core.modules import MODULE_REGISTRY, set_org_module

    clean_name = str(name or "").strip()
    clean_slug = str(slug or "").strip().lower()
    if len(clean_name) < 2 or len(clean_name) > 120:
        raise HTTPException(400, "Organization name must be 2–120 characters.")
    if not _SLUG_RE.match(clean_slug):
        raise HTTPException(400, "Organization slug must be 3–50 lowercase alphanumeric characters or hyphens.")

    now = hl.stamp()
    try:
        org_id = hl.run(
            "INSERT INTO organizations(name, slug, created_at) VALUES(?,?,?)",
            (clean_name, clean_slug, now),
        )
    except hl.DB_INTEGRITY_ERRORS:
        raise HTTPException(409, f"Organization slug '{clean_slug}' is already in use.")

    if creator_user_id is not None:
        with hl.connect() as c:
            c.execute(
                "INSERT INTO organization_memberships(user_id, org_id, role, status, created_by, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (creator_user_id, org_id, "admin", "active", creator_email, now, now),
            )
            hl.append_audit_event(
                c,
                creator_user_id,
                "ORGANIZATION_PROVISIONED",
                f"slug={clean_slug}",
                now,
                org_id,
            )
            c.commit()

    cfg_patch = dict(initial_config or {})
    profile_patch = dict(cfg_patch.get("profile") or {})
    profile_patch.setdefault("display_name", clean_name)
    cfg_patch["profile"] = profile_patch
    cfg = update_org_config(org_id, cfg_patch, creator_email, creator_user_id, change_note="Initial provisioning")

    if enabled_modules is not None:
        desired = set(enabled_modules) | {"core"}
        for key, spec in MODULE_REGISTRY.items():
            if spec.get("locked"):
                continue
            if key in desired:
                set_org_module(org_id, key, True, creator_email, creator_user_id)
        for key, spec in MODULE_REGISTRY.items():
            if spec.get("locked"):
                continue
            if key not in desired:
                set_org_module(org_id, key, False, creator_email, creator_user_id)

    return {
        "id": org_id,
        "name": clean_name,
        "slug": clean_slug,
        "created_at": now,
        "config_version": cfg["version"],
    }
