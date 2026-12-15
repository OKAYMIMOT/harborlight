"""PR 1.15: Integration design — signed versioned events, replay protection,
idempotent processing, out-of-order handling, retry/DLQ, manual reconciliation,
and MovingOn/Harborlight credential & datastore isolation enforcement.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/integration-design", tags=["integration-design"])

SUPPORTED_SCHEMA_VERSIONS = frozenset({"1.0", "1.1", "2.0"})
DEFAULT_REPLAY_WINDOW_SECONDS = 300
DEFAULT_MAX_RETRIES = 3
DEFAULT_BASE_BACKOFF_SECONDS = 5
FORBIDDEN_DIRECT_DB_SCHEMES = frozenset(
    {"postgres", "postgresql", "sqlite", "mysql", "mariadb", "mssql", "oracle", "mongodb"}
)


# ---------------------------------------------------------------------------
# Canonical Signing & Replay Protection
# ---------------------------------------------------------------------------

class EventEnvelope(BaseModel):
    event_id: str = Field(..., min_length=1, max_length=128)
    schema_version: str = Field(..., min_length=1, max_length=16)
    source: str = Field(..., min_length=1, max_length=64)
    event_type: str = Field(..., min_length=1, max_length=128)
    timestamp: int = Field(..., description="Unix epoch seconds when event was signed")
    sequence_num: int = Field(default=0, ge=0)
    stream_key: str = Field(default="default", min_length=1, max_length=128)
    payload: Dict[str, Any] = Field(default_factory=dict)
    signature: str = Field(default="")


def canonical_signing_string(envelope: EventEnvelope) -> bytes:
    """Build deterministic canonical bytes for HMAC-SHA256 signing."""
    canonical_payload = json.dumps(envelope.payload, sort_keys=True, separators=(",", ":"))
    parts = [
        envelope.schema_version,
        envelope.event_id,
        envelope.source,
        envelope.event_type,
        str(envelope.timestamp),
        str(envelope.sequence_num),
        envelope.stream_key,
        canonical_payload,
    ]
    return "|".join(parts).encode("utf-8")


def sign_event_envelope(envelope: EventEnvelope, secret: str) -> str:
    """Compute HMAC-SHA256 hex signature for an EventEnvelope."""
    if not secret:
        raise ValueError("Signing secret must be non-empty")
    return hmac.new(
        secret.encode("utf-8"),
        canonical_signing_string(envelope),
        hashlib.sha256,
    ).hexdigest()


def verify_event_envelope(
    envelope: EventEnvelope,
    secret: str,
    *,
    now: Optional[int] = None,
    replay_window_seconds: int = DEFAULT_REPLAY_WINDOW_SECONDS,
) -> Tuple[bool, Optional[str]]:
    """Verify schema version, replay window, and HMAC-SHA256 signature."""
    if envelope.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        return False, f"Unsupported schema_version '{envelope.schema_version}'"

    current_ts = int(time.time()) if now is None else int(now)
    skew = abs(current_ts - int(envelope.timestamp))
    if skew > replay_window_seconds:
        return (
            False,
            f"Timestamp outside replay window (skew={skew}s > {replay_window_seconds}s)",
        )

    if not envelope.signature:
        return False, "Missing event signature"

    expected = sign_event_envelope(envelope, secret)
    if not hmac.compare_digest(expected, envelope.signature):
        return False, "Invalid event signature"

    return True, None


# ---------------------------------------------------------------------------
# Resilient Event Processor (Idempotency, Reordering, Retry, DLQ, Reconciliation)
# ---------------------------------------------------------------------------

@dataclass
class EventRecord:
    event_id: str
    schema_version: str
    source: str
    event_type: str
    stream_key: str
    sequence_num: int
    timestamp: int
    payload: Dict[str, Any]
    status: str  # processed | duplicate | reordered | retrying | dead_letter | reconciled | discarded
    attempt_count: int = 0
    max_retries: int = DEFAULT_MAX_RETRIES
    next_retry_at: Optional[int] = None
    last_error: Optional[str] = None
    dead_letter_reason: Optional[str] = None
    reconciled_by: Optional[str] = None
    reconciliation_notes: Optional[str] = None
    audit_trail: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "schema_version": self.schema_version,
            "source": self.source,
            "event_type": self.event_type,
            "stream_key": self.stream_key,
            "sequence_num": self.sequence_num,
            "timestamp": self.timestamp,
            "status": self.status,
            "attempt_count": self.attempt_count,
            "max_retries": self.max_retries,
            "next_retry_at": self.next_retry_at,
            "last_error": self.last_error,
            "dead_letter_reason": self.dead_letter_reason,
            "reconciled_by": self.reconciled_by,
            "reconciliation_notes": self.reconciliation_notes,
            "audit_trail": list(self.audit_trail),
        }


class IntegrationEventProcessor:
    """In-memory resilient event processor implementing idempotency, out-of-order
    detection, exponential backoff retries, dead-letter queue, and manual reconciliation.
    """

    def __init__(
        self,
        *,
        max_retries: int = DEFAULT_MAX_RETRIES,
        base_backoff_seconds: int = DEFAULT_BASE_BACKOFF_SECONDS,
        replay_window_seconds: int = DEFAULT_REPLAY_WINDOW_SECONDS,
    ) -> None:
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self.replay_window_seconds = replay_window_seconds
        self._records: Dict[str, EventRecord] = {}
        self._stream_high_water: Dict[Tuple[str, str], int] = {}
        self._duplicate_hits: int = 0

    def reset(self) -> None:
        self._records.clear()
        self._stream_high_water.clear()
        self._duplicate_hits = 0

    def ingest(
        self,
        envelope: EventEnvelope,
        secret: str,
        *,
        handler: Optional[Callable[[EventEnvelope], Any]] = None,
        now: Optional[int] = None,
        permanent_error: bool = False,
    ) -> Dict[str, Any]:
        current_ts = int(time.time()) if now is None else int(now)

        # 1. Authenticate, validate schema version, and check replay window
        valid, err = verify_event_envelope(
            envelope,
            secret,
            now=current_ts,
            replay_window_seconds=self.replay_window_seconds,
        )
        if not valid:
            raise ValueError(err or "Envelope verification failed")

        # 2. Idempotent duplicate detection
        if envelope.event_id in self._records:
            existing = self._records[envelope.event_id]
            self._duplicate_hits += 1
            existing.audit_trail.append(
                {"action": "duplicate_ignored", "at": current_ts}
            )
            return {
                "event_id": existing.event_id,
                "status": "duplicate",
                "original_status": existing.status,
                "idempotent": True,
            }

        record = EventRecord(
            event_id=envelope.event_id,
            schema_version=envelope.schema_version,
            source=envelope.source,
            event_type=envelope.event_type,
            stream_key=envelope.stream_key,
            sequence_num=envelope.sequence_num,
            timestamp=envelope.timestamp,
            payload=dict(envelope.payload),
            status="pending",
            max_retries=self.max_retries,
        )
        self._records[envelope.event_id] = record

        # 3. Reordered / out-of-order delivery check (when sequence_num > 0)
        stream_id = (envelope.source, envelope.stream_key)
        high_water = self._stream_high_water.get(stream_id, 0)
        if envelope.sequence_num > 0 and envelope.sequence_num < high_water:
            record.status = "reordered"
            record.last_error = (
                f"Out-of-order sequence_num {envelope.sequence_num} < high_water {high_water}"
            )
            record.audit_trail.append(
                {
                    "action": "marked_reordered",
                    "sequence_num": envelope.sequence_num,
                    "high_water": high_water,
                    "at": current_ts,
                }
            )
            return record.to_dict()

        # 4. Execute handler with retry/DLQ semantics
        return self._attempt_delivery(
            record,
            envelope,
            handler=handler,
            now=current_ts,
            permanent_error=permanent_error,
        )

    def _attempt_delivery(
        self,
        record: EventRecord,
        envelope: EventEnvelope,
        *,
        handler: Optional[Callable[[EventEnvelope], Any]],
        now: int,
        permanent_error: bool = False,
    ) -> Dict[str, Any]:
        record.attempt_count += 1
        try:
            if handler is not None:
                handler(envelope)
            record.status = "processed"
            record.last_error = None
            record.next_retry_at = None
            stream_id = (record.source, record.stream_key)
            if record.sequence_num > self._stream_high_water.get(stream_id, 0):
                self._stream_high_water[stream_id] = record.sequence_num
            record.audit_trail.append(
                {"action": "processed", "attempt": record.attempt_count, "at": now}
            )
        except Exception as exc:
            record.last_error = str(exc)
            if permanent_error or record.attempt_count >= record.max_retries:
                record.status = "dead_letter"
                record.dead_letter_reason = (
                    f"Permanent error: {exc}"
                    if permanent_error
                    else f"Exhausted {record.max_retries} retries: {exc}"
                )
                record.next_retry_at = None
                record.audit_trail.append(
                    {
                        "action": "dead_lettered",
                        "attempt": record.attempt_count,
                        "reason": record.dead_letter_reason,
                        "at": now,
                    }
                )
            else:
                backoff = self.base_backoff_seconds * (2 ** (record.attempt_count - 1))
                record.status = "retrying"
                record.next_retry_at = now + backoff
                record.audit_trail.append(
                    {
                        "action": "scheduled_retry",
                        "attempt": record.attempt_count,
                        "next_retry_at": record.next_retry_at,
                        "error": str(exc),
                        "at": now,
                    }
                )
        return record.to_dict()

    def retry_event(
        self,
        event_id: str,
        *,
        handler: Optional[Callable[[EventEnvelope], Any]] = None,
        now: Optional[int] = None,
    ) -> Dict[str, Any]:
        record = self._records.get(event_id)
        if record is None:
            raise KeyError(f"Event '{event_id}' not found")
        if record.status not in {"retrying", "dead_letter"}:
            raise ValueError(f"Event '{event_id}' in status '{record.status}' cannot be retried")

        current_ts = int(time.time()) if now is None else int(now)
        envelope = EventEnvelope(
            event_id=record.event_id,
            schema_version=record.schema_version,
            source=record.source,
            event_type=record.event_type,
            timestamp=record.timestamp,
            sequence_num=record.sequence_num,
            stream_key=record.stream_key,
            payload=record.payload,
        )
        return self._attempt_delivery(record, envelope, handler=handler, now=current_ts)

    def reconcile(
        self,
        event_id: str,
        *,
        resolution: str,
        actor: str,
        notes: str = "",
        handler: Optional[Callable[[EventEnvelope], Any]] = None,
        now: Optional[int] = None,
    ) -> Dict[str, Any]:
        if resolution not in {"replay", "resolve", "discard"}:
            raise ValueError("resolution must be one of: replay, resolve, discard")
        record = self._records.get(event_id)
        if record is None:
            raise KeyError(f"Event '{event_id}' not found")
        if record.status not in {"dead_letter", "reordered", "retrying"}:
            raise ValueError(
                f"Event '{event_id}' in status '{record.status}' does not require reconciliation"
            )

        current_ts = int(time.time()) if now is None else int(now)
        record.reconciled_by = actor
        record.reconciliation_notes = notes

        if resolution == "replay":
            envelope = EventEnvelope(
                event_id=record.event_id,
                schema_version=record.schema_version,
                source=record.source,
                event_type=record.event_type,
                timestamp=record.timestamp,
                sequence_num=record.sequence_num,
                stream_key=record.stream_key,
                payload=record.payload,
            )
            record.audit_trail.append(
                {"action": "manual_replay", "actor": actor, "notes": notes, "at": current_ts}
            )
            return self._attempt_delivery(record, envelope, handler=handler, now=current_ts)

        record.status = "reconciled" if resolution == "resolve" else "discarded"
        record.next_retry_at = None
        record.audit_trail.append(
            {
                "action": f"manual_{resolution}",
                "actor": actor,
                "notes": notes,
                "at": current_ts,
            }
        )
        return record.to_dict()

    def list_dlq(self) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self._records.values() if r.status == "dead_letter"]

    def get_record(self, event_id: str) -> Optional[Dict[str, Any]]:
        r = self._records.get(event_id)
        return r.to_dict() if r else None

    def metrics(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {
            "processed": 0,
            "reordered": 0,
            "retrying": 0,
            "dead_letter": 0,
            "reconciled": 0,
            "discarded": 0,
        }
        for rec in self._records.values():
            counts[rec.status] = counts.get(rec.status, 0) + 1
        return {
            "total_events": len(self._records),
            "duplicate_hits": self._duplicate_hits,
            "by_status": counts,
        }


# ---------------------------------------------------------------------------
# MovingOn / Harborlight Credential & Datastore Isolation Guard
# ---------------------------------------------------------------------------

class IsolationCheckRequest(BaseModel):
    harborlight_db_url: str = Field(default="")
    movingon_db_url: str = Field(default="")
    movingon_integration_endpoint: str = Field(default="https://movingon.example.org/api/v1/webhooks")
    shared_credentials_detected: bool = Field(default=False)
    direct_db_mutation_enabled: bool = Field(default=False)


def _extract_db_identity(url: str) -> Tuple[str, str, str, str]:
    parsed = urlparse(url)
    return (
        (parsed.scheme or "").lower(),
        (parsed.hostname or "").lower(),
        (parsed.path or "").strip("/").lower(),
        (parsed.username or "").lower(),
    )


def validate_integration_isolation(cfg: IsolationCheckRequest) -> Dict[str, Any]:
    """Verify MovingOn and Harborlight do not share database credentials or
    directly mutate one another's data stores.
    """
    violations: List[str] = []
    checks: List[Dict[str, Any]] = []

    # Check 1: No shared DB URL / credentials
    hl_url = cfg.harborlight_db_url.strip()
    mo_url = cfg.movingon_db_url.strip()
    if hl_url and mo_url:
        hl_id = _extract_db_identity(hl_url)
        mo_id = _extract_db_identity(mo_url)
        same_dsn = hl_url == mo_url
        same_db_and_user = (
            hl_id[1] == mo_id[1]
            and hl_id[2] == mo_id[2]
            and bool(hl_id[3])
            and hl_id[3] == mo_id[3]
        )
        if same_dsn or same_db_and_user:
            violations.append(
                "MovingOn and Harborlight must not share database credentials or DSN"
            )
            checks.append({"check": "distinct_db_credentials", "passed": False})
        else:
            checks.append({"check": "distinct_db_credentials", "passed": True})
    else:
        checks.append({"check": "distinct_db_credentials", "passed": True})

    # Check 2: Integration transport must be HTTP/HTTPS API, not direct DB protocol
    ep_scheme = (urlparse(cfg.movingon_integration_endpoint).scheme or "").lower()
    if ep_scheme in FORBIDDEN_DIRECT_DB_SCHEMES or ep_scheme not in {"http", "https"}:
        violations.append(
            f"Integration endpoint must use HTTP/HTTPS API transport, not '{ep_scheme or 'empty'}'"
        )
        checks.append({"check": "api_only_transport", "passed": False})
    else:
        checks.append({"check": "api_only_transport", "passed": True})

    # Check 3: Explicit shared-credential flag
    if cfg.shared_credentials_detected:
        violations.append("Shared database or runtime credentials detected between services")
        checks.append({"check": "no_shared_credentials_flag", "passed": False})
    else:
        checks.append({"check": "no_shared_credentials_flag", "passed": True})

    # Check 4: Direct cross-store mutation flag
    if cfg.direct_db_mutation_enabled:
        violations.append("Direct cross-service database mutation is forbidden")
        checks.append({"check": "no_direct_db_mutation", "passed": False})
    else:
        checks.append({"check": "no_direct_db_mutation", "passed": True})

    return {
        "compliant": len(violations) == 0,
        "violations": violations,
        "checks": checks,
    }


# ---------------------------------------------------------------------------
# Module-level processor & API routes
# ---------------------------------------------------------------------------

processor = IntegrationEventProcessor()


def _integration_secret() -> str:
    return os.environ.get("HARBORLIGHT_INTEGRATION_SECRET", "harborlight-dev-integration-secret")


class IngestRequest(BaseModel):
    envelope: EventEnvelope
    simulate_failure: bool = Field(default=False)
    permanent_error: bool = Field(default=False)


class ReconcileRequest(BaseModel):
    resolution: str = Field(..., description="replay | resolve | discard")
    actor: str = Field(..., min_length=1)
    notes: str = Field(default="")


@router.get("/status")
async def integration_design_status() -> Dict[str, Any]:
    isolation = validate_integration_isolation(
        IsolationCheckRequest(
            harborlight_db_url=os.environ.get("DATABASE_URL", ""),
            movingon_db_url=os.environ.get("MOVINGON_DATABASE_URL", ""),
            movingon_integration_endpoint=os.environ.get(
                "MOVINGON_INTEGRATION_ENDPOINT",
                "https://movingon.example.org/api/v1/webhooks",
            ),
        )
    )
    return {
        "supported_schema_versions": sorted(SUPPORTED_SCHEMA_VERSIONS),
        "replay_window_seconds": processor.replay_window_seconds,
        "max_retries": processor.max_retries,
        "metrics": processor.metrics(),
        "isolation": isolation,
    }


@router.post("/events/ingest")
async def ingest_signed_event(body: IngestRequest) -> Dict[str, Any]:
    def _handler(env: EventEnvelope) -> None:
        if body.simulate_failure:
            raise RuntimeError("Simulated downstream delivery failure")

    try:
        return processor.ingest(
            body.envelope,
            _integration_secret(),
            handler=_handler,
            permanent_error=body.permanent_error,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/dlq")
async def list_dead_letter_events() -> Dict[str, Any]:
    items = processor.list_dlq()
    return {"count": len(items), "items": items}


@router.post("/events/{event_id}/retry")
async def retry_event_endpoint(event_id: str) -> Dict[str, Any]:
    try:
        return processor.retry_event(event_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/events/{event_id}/reconcile")
async def reconcile_event_endpoint(event_id: str, body: ReconcileRequest) -> Dict[str, Any]:
    try:
        return processor.reconcile(
            event_id,
            resolution=body.resolution,
            actor=body.actor,
            notes=body.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/isolation/check")
async def check_isolation_endpoint(body: IsolationCheckRequest) -> Dict[str, Any]:
    return validate_integration_isolation(body)
