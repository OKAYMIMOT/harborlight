"""PR 17 — Organization Configuration Engine.

Supports organization profile, branding, contact details, timezone, resource categories,
donation policies, workflow statuses, approvals, notification settings, and reporting preferences.
All changes are validated, versioned, and audited.
"""
import copy
import json
import re
from typing import Any
from fastapi import HTTPException

DEFAULT_ORG_CONFIG: dict[str, Any] = {
    "profile": {
        "display_name": "Harborlight Community Aid",
        "mission": "Connecting community resources with households in need.",
        "timezone": "UTC",
        "contact_email": "",
        "contact_phone": "",
        "website": "",
    },
    "branding": {
        "primary_color": "#0F4C5C",
        "accent_color": "#E36414",
        "logo_url": "",
    },
    "resource_categories": [
        "Food",
        "Clothing",
        "Furniture",
        "Household Goods",
        "Hygiene Supplies",
        "Electronics",
    ],
    "donation_policies": {
        "require_inspection_before_inventory": True,
        "allow_partial_acceptance": True,
        "estimated_value_currency": "USD",
    },
    "workflow_statuses": [
        "New",
        "Assessing",
        "Approved",
        "Scheduled",
        "Fulfilled",
        "Closed",
    ],
    "approvals": {
        "require_human_approval_for_allocations": True,
        "require_human_approval_for_messages": True,
    },
    "notifications": {
        "email_enabled": False,
        "sms_enabled": False,
        "digest_frequency": "daily",
    },
    "reporting": {
        "fiscal_year_start_month": 1,
        "include_estimated_market_value": True,
    },
}

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = copy.deepcopy(v)
    return merged


def validate_org_config(config: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise HTTPException(400, "Configuration payload must be a JSON object.")

    merged = _deep_merge(DEFAULT_ORG_CONFIG, config)

    # Validate profile
    profile = merged["profile"]
    if not str(profile.get("display_name", "")).strip():
        raise HTTPException(400, "profile.display_name is required.")
    if not str(profile.get("timezone", "")).strip():
        raise HTTPException(400, "profile.timezone is required.")

    # Validate branding colors
    branding = merged["branding"]
    for color_key in ("primary_color", "accent_color"):
        val = str(branding.get(color_key, "")).strip()
        if not _HEX_COLOR_RE.match(val):
            raise HTTPException(400, f"branding.{color_key} must be a 6-digit hex color (e.g. #0F4C5C).")

    # Validate lists
    categories = merged["resource_categories"]
    if not isinstance(categories, list) or not categories or not all(isinstance(c, str) and c.strip() for c in categories):
        raise HTTPException(400, "resource_categories must be a non-empty list of strings.")
    merged["resource_categories"] = [c.strip() for c in categories]

    statuses = merged["workflow_statuses"]
    if not isinstance(statuses, list) or not statuses or not all(isinstance(s, str) and s.strip() for s in statuses):
        raise HTTPException(400, "workflow_statuses must be a non-empty list of strings.")
    merged["workflow_statuses"] = [s.strip() for s in statuses]

    # Validate notifications
    digest = merged["notifications"].get("digest_frequency", "daily")
    if digest not in ("realtime", "daily", "weekly", "off"):
        raise HTTPException(400, "notifications.digest_frequency must be one of: realtime, daily, weekly, off.")

    # Validate reporting
    fy_month = merged["reporting"].get("fiscal_year_start_month", 1)
    if not isinstance(fy_month, int) or not (1 <= fy_month <= 12):
        raise HTTPException(400, "reporting.fiscal_year_start_month must be an integer between 1 and 12.")

    return merged


def get_org_config(org_id: int) -> dict[str, Any]:
    import main as hl

    row = hl.one(
        "SELECT org_id, version, config_json, updated_by, updated_at FROM organization_configs WHERE org_id=?",
        (org_id,),
    )
    if not row:
        org = hl.one("SELECT name FROM organizations WHERE id=?", (org_id,))
        cfg = copy.deepcopy(DEFAULT_ORG_CONFIG)
        if org and org.get("name"):
            cfg["profile"]["display_name"] = org["name"]
        return {
            "org_id": org_id,
            "version": 0,
            "config": cfg,
            "updated_by": "",
            "updated_at": "",
        }
    return {
        "org_id": row["org_id"],
        "version": row["version"],
        "config": json.loads(row["config_json"]),
        "updated_by": row["updated_by"] or "",
        "updated_at": row["updated_at"] or "",
    }


def update_org_config(
    org_id: int,
    patch: dict[str, Any],
    actor_email: str,
    actor_user_id: int | None = None,
    change_note: str = "",
) -> dict[str, Any]:
    import main as hl

    current = get_org_config(org_id)
    merged = _deep_merge(current["config"], patch)
    validated = validate_org_config(merged)
    new_version = int(current["version"]) + 1
    now = hl.stamp()
    encoded = json.dumps(validated, sort_keys=True)

    with hl.connect() as c:
        existing = c.execute(
            "SELECT org_id FROM organization_configs WHERE org_id=?",
            (org_id,),
        ).fetchone()
        if existing:
            c.execute(
                "UPDATE organization_configs SET version=?, config_json=?, updated_by=?, updated_at=? WHERE org_id=?",
                (new_version, encoded, actor_email, now, org_id),
            )
        else:
            c.execute(
                "INSERT INTO organization_configs(org_id, version, config_json, updated_by, updated_at) VALUES(?,?,?,?,?)",
                (org_id, new_version, encoded, actor_email, now),
            )
        c.execute(
            "INSERT INTO organization_config_history(org_id, version, config_json, change_note, changed_by, changed_at) VALUES(?,?,?,?,?,?)",
            (org_id, new_version, encoded, change_note or "", actor_email, now),
        )
        hl.append_audit_event(
            c,
            actor_user_id,
            "PLATFORM_CONFIG_UPDATED",
            f"version={new_version}; note={change_note or 'none'}",
            now,
            org_id,
        )
        c.commit()

    return {
        "org_id": org_id,
        "version": new_version,
        "config": validated,
        "updated_by": actor_email,
        "updated_at": now,
    }


def get_org_config_history(org_id: int, limit: int = 20) -> list[dict[str, Any]]:
    import main as hl

    rows = hl.query(
        "SELECT id, org_id, version, config_json, change_note, changed_by, changed_at FROM organization_config_history WHERE org_id=? ORDER BY version DESC LIMIT ?",
        (org_id, max(1, min(100, int(limit)))),
    )
    return [
        {
            "id": r["id"],
            "org_id": r["org_id"],
            "version": r["version"],
            "config": json.loads(r["config_json"]),
            "change_note": r["change_note"] or "",
            "changed_by": r["changed_by"] or "",
            "changed_at": r["changed_at"] or "",
        }
        for r in rows
    ]
