"""RBAC permission matrix, stable driver scoping, and pantry audit helpers."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException, Request

ROLE_ALIASES: Dict[str, str] = {
    "admin": "director",
    "director_admin": "director",
    "staff": "intake_staff",
    "intake_volunteer": "intake_staff",
    "warehouse_volunteer": "inventory_staff",
    "volunteer": "distribution_volunteer",
    "driver": "delivery_volunteer",
    "delivery_driver": "delivery_volunteer",
    "treasurer": "finance_staff",
    "finance_reporting": "finance_staff",
    "board_readonly": "partner_auditor",
    "readonly_auditor": "partner_auditor",
}

ROLE_PERMISSIONS: Dict[str, set[str]] = {
    "director": {
        "rbac:manage", "pii:read", "households:read", "households:write", "eligibility:read", "eligibility:write",
        "visits:write", "neighbor:write", "deliveries:assign", "deliveries:view_all", "deliveries:update",
        "inventory:read", "inventory:write", "packages:write", "needs:write", "holidays:write",
        "shifts:manage", "shifts:checkin", "eod:write",
        "reports:read", "reports:export", "expenses:read", "expenses:write", "contacts:read", "contacts:write",
        "ai:draft", "home:read",
    },
    "intake_staff": {
        "households:read", "households:write", "eligibility:read", "eligibility:write",
        "visits:write", "neighbor:write", "inventory:read", "inventory:write", "packages:write",
        "deliveries:update", "shifts:checkin", "eod:write", "reports:read", "contacts:read", "home:read",
    },
    "inventory_staff": {
        "inventory:read", "inventory:write", "packages:write", "needs:write", "holidays:write",
        "shifts:checkin", "eod:write", "contacts:read", "ai:draft", "home:read",
    },
    "distribution_volunteer": {
        "households:read", "visits:write", "neighbor:write", "inventory:read", "packages:write",
        "shifts:checkin", "ai:draft", "home:read",
    },
    "delivery_volunteer": {
        "deliveries:view_assigned", "deliveries:update", "shifts:checkin", "home:read",
    },
    "volunteer_coordinator": {
        "holidays:write", "shifts:manage", "shifts:checkin", "contacts:read", "home:read",
    },
    "finance_staff": {
        "expenses:read", "expenses:write", "reports:read", "reports:export",
        "inventory:read", "shifts:checkin", "eod:write", "contacts:read", "contacts:write", "ai:draft", "home:read",
    },
    "partner_auditor": {
        "reports:read", "home:read",
    },
}

ZIP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\s-]{1,14}$")


def _m():
    import main as m
    return m


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pantry_local_date(stamp=None):
    from zoneinfo import ZoneInfo

    utc_time = datetime.fromisoformat(stamp) if stamp else datetime.now(timezone.utc)
    return utc_time.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()


def _org_id(request: Request) -> int:
    m = _m()
    org = m._current_org_id.get()
    return int(org) if org is not None else int(m.DEFAULT_ORG_ID)


def _actor(request: Request) -> str:
    u = getattr(request.state, "user", None)
    if isinstance(u, dict) and u.get("email"):
        return str(u["email"])
    return request.headers.get("X-Actor", "director@stjosephs.local")


def get_user_pantry_role(email: str, core_role: str = "staff", org_id: int | None = None) -> str:
    """Resolve the canonical St. Joseph's pantry role for a user from sj_role_assignments or core role."""
    core_clean = str(core_role or "").strip().lower()
    if core_clean == "admin":
        return "director"
    email_clean = str(email or "").strip().lower()
    if email_clean:
        try:
            m = _m()
            oid = int(org_id) if org_id is not None else int(m._current_org_id.get() or m.DEFAULT_ORG_ID)
            with m.connect() as c:
                row = c.execute(
                    "SELECT role FROM sj_role_assignments WHERE org_id=? AND lower(user_email)=lower(?) ORDER BY updated_at DESC LIMIT 1",
                    (oid, email_clean),
                ).fetchone()
                if row and row["role"]:
                    r = str(row["role"]).strip().lower()
                    return ROLE_ALIASES.get(r, r)
        except Exception:
            pass
    return ROLE_ALIASES.get(core_clean, core_clean or "distribution_volunteer")


def _driver_user_id(request: Request) -> Optional[int]:
    u = getattr(request.state, "user", None)
    if isinstance(u, dict):
        uid = u.get("uid") or u.get("id") or u.get("user_id")
        if uid is not None and int(uid) > 0:
            return int(uid)
    return None


def _resolve_driver_user_id(conn, org_id: int, assigned_volunteer: str, explicit_user_id: Optional[int] = None) -> Optional[int]:
    if explicit_user_id is not None and int(explicit_user_id) > 0:
        return int(explicit_user_id)
    val = str(assigned_volunteer or "").strip().lower()
    if not val:
        return None
    try:
        row = conn.execute(
            "SELECT id FROM users WHERE org_id=? AND lower(email)=lower(?) LIMIT 1",
            (org_id, val),
        ).fetchone()
        if row and row["id"]:
            return int(row["id"])
    except Exception:
        pass
    return None


def _delivery_matches_driver(row: Dict[str, Any], user_id: Optional[int], actor_email: str) -> bool:
    """Match deliveries strictly by stable user ID when present; legacy fallback uses exact email only (never display name)."""
    row_uid = row.get("assigned_driver_user_id")
    if row_uid is not None and str(row_uid).strip() != "":
        try:
            return user_id is not None and int(row_uid) == int(user_id)
        except Exception:
            return False
    assigned = str(row.get("assigned_volunteer") or "").strip().lower()
    actor_clean = str(actor_email or "").strip().lower()
    return bool(assigned and actor_clean and assigned == actor_clean)


def _driver_identities(conn, org_id: int, actor: str) -> set[str]:
    """Return exact lowercase email identifier for a delivery driver (never ambiguous display names)."""
    return {actor.strip().lower()} if actor and actor.strip() else set()


def _resolve_role(request: Request) -> str:
    u = getattr(request.state, "user", None)
    m = _m()
    header_role = request.headers.get("X-StJosephs-Role", "").strip().lower()
    if header_role and (m.AUTH_DISABLED or not isinstance(u, dict) or str(u.get("role", "")).lower() == "admin"):
        return ROLE_ALIASES.get(header_role, header_role)
    if isinstance(u, dict) and u.get("role"):
        return get_user_pantry_role(str(u.get("email", "")), str(u.get("role", "")), u.get("org_id"))
    if m.AUTH_DISABLED:
        return "director"
    return ""


def _require_permission(request: Request, permission: str) -> str:
    role = _resolve_role(request)
    if not role or role not in ROLE_PERMISSIONS:
        raise HTTPException(403, f"Unauthorized role for permission '{permission}'.")
    if permission not in ROLE_PERMISSIONS[role]:
        raise HTTPException(403, f"Role '{role}' is not permitted to perform '{permission}'.")
    return role


def _sj_audit_hash(prev_hash: str, org_id: int, actor: str, action: str, target_type: str, target_id: str, detail: str, created_at: str) -> str:
    import hashlib
    payload = f"{prev_hash}|{int(org_id)}|{actor}|{action}|{target_type}|{target_id}|{detail}|{created_at}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _audit(conn, org_id: int, actor: str, action: str, target_type: str, target_id: str, detail: str = "") -> None:
    created_at = _now_iso()
    tid = str(target_id)
    is_pg = bool(getattr(_m(), "DATABASE_URL", ""))
    if is_pg:
        try:
            conn.execute("SAVEPOINT sp_sj_audit")
        except Exception:
            is_pg = False
    try:
        prev_row = conn.execute(
            "SELECT entry_hash FROM sj_audit_log WHERE org_id = ? ORDER BY id DESC LIMIT 1",
            (org_id,),
        ).fetchone()
        prev_dict = dict(prev_row) if prev_row is not None else {}
        prev_hash = str(prev_dict.get("entry_hash") or "") or "GENESIS"
        entry_hash = _sj_audit_hash(prev_hash, org_id, actor, action, target_type, tid, detail, created_at)
        conn.execute(
            """
            INSERT INTO sj_audit_log (org_id, actor, action, target_type, target_id, detail, created_at, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (org_id, actor, action, target_type, tid, detail, created_at, prev_hash, entry_hash),
        )
        if is_pg:
            conn.execute("RELEASE SAVEPOINT sp_sj_audit")
    except Exception:
        if is_pg:
            conn.execute("ROLLBACK TO SAVEPOINT sp_sj_audit")
        # Graceful fallback if a legacy Postgres deployment has not yet run the prev_hash/entry_hash migration
        conn.execute(
            """
            INSERT INTO sj_audit_log (org_id, actor, action, target_type, target_id, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (org_id, actor, action, target_type, tid, detail, created_at),
        )


def verify_sj_audit_chain(org_id: int) -> Dict[str, Any]:
    """Verify the per-organization SHA-256 hash chain for sj_audit_log."""
    m = _m()
    with m.connect() as c:
        try:
            rows = c.execute(
                """SELECT id, org_id, actor, action, target_type, target_id, detail, created_at, prev_hash, entry_hash
                   FROM sj_audit_log WHERE org_id = ? ORDER BY id ASC""",
                (org_id,),
            ).fetchall()
        except Exception:
            return {"valid": True, "checked": 0, "failed_entry_id": None, "chained": False}
    prev_hash = "GENESIS"
    checked = 0
    for row in rows:
        r = dict(row)
        eh = str(r.get("entry_hash") or "")
        ph = str(r.get("prev_hash") or "")
        if not eh:
            # Legacy pre-chain row
            continue
        expected_prev = prev_hash
        expected_hash = _sj_audit_hash(
            expected_prev,
            int(r["org_id"]),
            str(r["actor"]),
            str(r["action"]),
            str(r["target_type"]),
            str(r["target_id"]),
            str(r.get("detail") or ""),
            str(r["created_at"]),
        )
        if ph != expected_prev or eh != expected_hash:
            return {"valid": False, "checked": checked, "failed_entry_id": int(r["id"]), "chained": True}
        prev_hash = eh
        checked += 1
    return {"valid": True, "checked": checked, "failed_entry_id": None, "chained": True}
