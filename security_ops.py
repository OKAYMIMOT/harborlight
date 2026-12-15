"""Harborlight PR 1.2 (Phase 2): External partner handoff token security & operational readiness."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["security-ops"])


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class PartnerTokenStore:
    """Thread-safe store for high-entropy, SHA-256 hashed, expiring, revocable, single-use partner tokens."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_hash: dict[str, dict[str, Any]] = {}
        self._id_to_hash: dict[str, str] = {}

    def issue(
        self,
        organization_id: int,
        resource_id: str,
        issued_by: str,
        ttl_seconds: int = 900,
    ) -> dict[str, Any]:
        now = time.time()
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_token(raw_token)
        token_id = secrets.token_hex(8)
        expires_at = now + ttl_seconds
        record = {
            "token_id": token_id,
            "organization_id": organization_id,
            "resource_id": resource_id,
            "issued_by": issued_by,
            "created_at": now,
            "expires_at": expires_at,
            "redeemed_at": None,
            "revoked_at": None,
        }
        with self._lock:
            self._by_hash[token_hash] = record
            self._id_to_hash[token_id] = token_hash
        return {
            "token": raw_token,
            "token_id": token_id,
            "organization_id": organization_id,
            "resource_id": resource_id,
            "expires_at": datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat(),
        }

    def redeem(self, raw_token: str, now: float | None = None) -> dict[str, Any]:
        check_time = time.time() if now is None else now
        token_hash = _hash_token(raw_token)
        with self._lock:
            record = self._by_hash.get(token_hash)
            if record is None:
                raise HTTPException(401, "Invalid partner handoff token.")
            if record["revoked_at"] is not None:
                raise HTTPException(403, "Partner handoff token has been revoked.")
            if record["redeemed_at"] is not None:
                raise HTTPException(409, "Partner handoff token has already been redeemed.")
            if check_time > record["expires_at"]:
                raise HTTPException(410, "Partner handoff token has expired.")
            record["redeemed_at"] = check_time
            return {
                "status": "redeemed",
                "token_id": record["token_id"],
                "organization_id": record["organization_id"],
                "resource_id": record["resource_id"],
                "redeemed_at": datetime.fromtimestamp(check_time, tz=timezone.utc).isoformat(),
            }

    def revoke(self, token_id: str, organization_id: int) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            token_hash = self._id_to_hash.get(token_id)
            if token_hash is None:
                raise HTTPException(404, "Partner handoff token not found.")
            record = self._by_hash[token_hash]
            if record["organization_id"] != organization_id:
                raise HTTPException(404, "Partner handoff token not found.")
            if record["revoked_at"] is None:
                record["revoked_at"] = now
            return {
                "status": "revoked",
                "token_id": token_id,
                "organization_id": organization_id,
            }

    def active_count(self, now: float | None = None) -> int:
        check_time = time.time() if now is None else now
        with self._lock:
            return sum(
                1
                for r in self._by_hash.values()
                if r["revoked_at"] is None and r["redeemed_at"] is None and check_time <= r["expires_at"]
            )

    def clear(self) -> None:
        with self._lock:
            self._by_hash.clear()
            self._id_to_hash.clear()


partner_tokens = PartnerTokenStore()


class PartnerTokenCreate(BaseModel):
    resource_id: str = Field(..., min_length=1, max_length=128)
    ttl_seconds: int = Field(900, ge=60, le=3600)


class PartnerTokenRedeem(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)


def _require_staff(request: Request, m) -> dict[str, Any]:
    user = getattr(request.state, "user", None)
    if not user and m.AUTH_DISABLED:
        return {"email": "local-dev@harborlight.local", "role": "admin", "organization_id": 1}
    if not user or user.get("role") not in {"admin", "staff"}:
        raise HTTPException(403, "Staff or administrator access required.")
    return user


@router.post("/api/security/partner-tokens")
def issue_partner_token(payload: PartnerTokenCreate, request: Request):
    """Issue a high-entropy, expiring, single-use partner handoff token scoped to the active organization."""
    import main as m

    user = _require_staff(request, m)
    org_id = int(user.get("organization_id") or 1)
    issued = partner_tokens.issue(
        organization_id=org_id,
        resource_id=payload.resource_id.strip(),
        issued_by=user.get("email", "unknown"),
        ttl_seconds=payload.ttl_seconds,
    )
    return issued


@router.post("/api/security/partner-tokens/redeem")
def redeem_partner_token(payload: PartnerTokenRedeem):
    """Redeem a single-use partner handoff token with replay and expiration protection."""
    return partner_tokens.redeem(payload.token.strip())


@router.post("/api/security/partner-tokens/{token_id}/revoke")
def revoke_partner_token(token_id: str, request: Request):
    """Revoke an active partner handoff token belonging to the caller's organization."""
    import main as m

    user = _require_staff(request, m)
    org_id = int(user.get("organization_id") or 1)
    return partner_tokens.revoke(token_id, organization_id=org_id)


@router.get("/api/ops/readiness")
def operational_readiness():
    """Structured operational readiness probe for database connectivity and security subsystems."""
    import main as m

    started = time.perf_counter()
    db_ok = True
    db_error = None
    try:
        m.one("SELECT 1 AS ok")
    except Exception as exc:  # pragma: no cover - defensive runtime check
        db_ok = False
        db_error = str(exc)
    latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

    status = "ok" if db_ok else "degraded"
    return {
        "service": "harborlight",
        "status": status,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "database": {
            "ok": db_ok,
            "latency_ms": latency_ms,
            "error": db_error,
        },
        "security": {
            "partner_tokens_active": partner_tokens.active_count(),
        },
    }
