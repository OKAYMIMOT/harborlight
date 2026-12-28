"""Uniform idempotency key deduplication helpers for St. Joseph's operations."""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import Request


def _extract_idem_key(request: Request, body_key: Optional[str] = None) -> str:
    val = (body_key or request.headers.get("Idempotency-Key") or "").strip()
    return val[:128]


def _check_idempotency(c, org_id: int, scope: str, key: str) -> Optional[Dict[str, Any]]:
    if not key:
        return None
    try:
        row = c.execute(
            "SELECT response_json FROM sj_idempotency_keys WHERE org_id=? AND scope=? AND idempotency_key=?",
            (org_id, scope, key),
        ).fetchone()
        if row and row["response_json"]:
            parsed = json.loads(row["response_json"])
            if isinstance(parsed, dict):
                return {**parsed, "idempotent_replay": True}
    except Exception:
        pass
    return None


def _save_idempotency(c, org_id: int, scope: str, key: str, response: Dict[str, Any], now_s: str) -> None:
    if not key:
        return
    try:
        c.execute(
            """INSERT INTO sj_idempotency_keys(org_id, scope, idempotency_key, response_json, created_at)
               VALUES(?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (org_id, scope, key, json.dumps(response), now_s),
        )
    except Exception:
        pass
