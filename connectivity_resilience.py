"""PR 1.29 (PR D2) — Connectivity resilience and safe recovery.

Provides:
- Durable idempotency key store and FastAPI middleware so retried submissions
  (after client/network timeouts) never create duplicate requests, donations,
  or distributions.
- Server-authoritative inventory guard rejecting client-side offline overrides.
- Workflow online-confirmation catalog and safe retry policy endpoints.
- Action state lookup endpoint so users/clients can distinguish saved, pending,
  and failed actions after transient failures.
- Live connectivity & service status endpoint and /resilience UI view.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

router = APIRouter(prefix="/api/resilience", tags=["connectivity-resilience"])
ui_router = APIRouter(tags=["connectivity-resilience-ui"])

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
IDEMPOTENCY_TTL_HOURS = 24

INVENTORY_CHANGING_PATH_PATTERNS = (
    re.compile(r"^/api/inventory(?:/|$)"),
    re.compile(r"^/api/food-inventory(?:/|$)"),
    re.compile(r"^/api/donations(?:/|$)"),
    re.compile(r"^/api/donation-receiving(?:/|$)"),
    re.compile(r"^/api/distributions(?:/|$)"),
    re.compile(r"^/api/distribution(?:/|$)"),
    re.compile(r"^/api/requests/\d+/(?:allocations|fulfill)(?:/|$)"),
)

FORBIDDEN_CLIENT_AUTHORITY_KEYS = (
    "offline_override",
    "bypass_server_authority",
    "client_computed_stock",
    "force_offline_commit",
)

WORKFLOW_CONFIRMATION_CATALOG = [
    {
        "workflow": "assistance_request_intake",
        "label": "Assistance request & public intake",
        "endpoints": ["POST /api/requests", "POST /api/public/intake/{org_slug}"],
        "requires_online_confirmation": True,
        "idempotent_with_key": True,
        "inventory_changing": False,
        "server_authoritative": True,
        "preserve_unsent_form_input": True,
        "offline_write_allowed": False,
        "notes": "Preserve non-sensitive draft fields locally until server returns 2xx; retry with same Idempotency-Key.",
    },
    {
        "workflow": "donation_receiving",
        "label": "Donation receiving & lot intake",
        "endpoints": ["POST /api/donations", "POST /api/donation-receiving/*"],
        "requires_online_confirmation": True,
        "idempotent_with_key": True,
        "inventory_changing": True,
        "server_authoritative": True,
        "preserve_unsent_form_input": True,
        "offline_write_allowed": False,
        "notes": "Inventory-changing operation. Strictly server-authoritative; never show saved state before commit.",
    },
    {
        "workflow": "distribution_fulfillment",
        "label": "Distribution & package fulfillment",
        "endpoints": [
            "POST /api/requests/{rid}/allocations",
            "POST /api/requests/{rid}/fulfill",
            "POST /api/distributions/*",
        ],
        "requires_online_confirmation": True,
        "idempotent_with_key": True,
        "inventory_changing": True,
        "server_authoritative": True,
        "preserve_unsent_form_input": True,
        "offline_write_allowed": False,
        "notes": "Inventory-changing operation. Strictly server-authoritative; retry safely with Idempotency-Key.",
    },
    {
        "workflow": "inventory_ledger_adjustment",
        "label": "Inventory stock & ledger adjustments",
        "endpoints": ["POST /api/inventory", "POST /api/food-inventory/*"],
        "requires_online_confirmation": True,
        "idempotent_with_key": True,
        "inventory_changing": True,
        "server_authoritative": True,
        "preserve_unsent_form_input": True,
        "offline_write_allowed": False,
        "notes": "Server ledger is the sole source of truth for stock quantities.",
    },
    {
        "workflow": "authentication_and_mfa",
        "label": "Sign-in, MFA & password recovery",
        "endpoints": ["POST /api/auth/login", "POST /api/auth/mfa/*", "POST /api/auth/password-reset/*"],
        "requires_online_confirmation": True,
        "idempotent_with_key": False,
        "inventory_changing": False,
        "server_authoritative": True,
        "preserve_unsent_form_input": False,
        "offline_write_allowed": False,
        "notes": "Credentials and MFA codes must never be persisted in browser storage.",
    },
    {
        "workflow": "read_only_queries",
        "label": "Read-only dashboards & listings",
        "endpoints": ["GET /api/*"],
        "requires_online_confirmation": False,
        "idempotent_with_key": True,
        "inventory_changing": False,
        "server_authoritative": True,
        "preserve_unsent_form_input": False,
        "offline_write_allowed": False,
        "notes": "Safe to retry automatically with exponential backoff on transient failures.",
    },
]

SAFE_RETRY_POLICY = {
    "max_attempts": 3,
    "base_delay_ms": 500,
    "max_delay_ms": 4000,
    "backoff_multiplier": 2.0,
    "jitter": True,
    "retryable_http_statuses": [408, 429, 502, 503, 504],
    "non_retryable_http_statuses": [400, 401, 403, 404, 409, 422],
    "retryable_methods_without_key": ["GET", "HEAD", "OPTIONS"],
    "retryable_methods_with_idempotency_key": ["POST", "PUT", "PATCH"],
    "never_show_success_before_server_commit": True,
    "offline_writes_supported": False,
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _utc_expires_iso(hours: int = IDEMPOTENCY_TTL_HOURS) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds").replace("+00:00", "Z")


def _get_main():
    import main as app_main
    return app_main


def ensure_idempotency_table() -> None:
    m = _get_main()
    with m.connect() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS idempotency_records (
                org_id TEXT NOT NULL,
                method TEXT NOT NULL,
                path TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                action_state TEXT NOT NULL,
                status_code INTEGER,
                response_body TEXT,
                response_content_type TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY (org_id, method, path, idempotency_key)
            )
            """
        )


def is_inventory_changing_path(path: str) -> bool:
    return any(p.match(path) for p in INVENTORY_CHANGING_PATH_PATTERNS)


def _resolve_org_id(request: Request) -> str:
    m = _get_main()
    user = getattr(request.state, "user", None)
    if isinstance(user, dict) and user.get("org_id"):
        return str(user["org_id"])
    ctx_org = m._current_org_id.get()
    if ctx_org:
        return str(ctx_org)
    return str(m.DEFAULT_ORG_ID or "default")


def prepare_runtime_store() -> None:
    # Only the controlled owner migration initializes production tables.
    if _get_main().APP_ENV != "production":
        ensure_idempotency_table()


def request_scope(request: Request) -> str:
    user = getattr(request.state, "user", None) or {}
    return f"{user.get('uid', 'local')}:{user.get('role', 'development')}:"


def reserve_request(c, org_id, method, path, key, request_hash):
    now = _utc_now_iso()
    identity = (org_id, method, path, key)
    # Discard expired response data, retaining a tombstone against late retries.
    c.execute("""UPDATE idempotency_records SET response_body=NULL
                 WHERE org_id=? AND expires_at<=? AND response_body IS NOT NULL""", (org_id, now))
    inserted = c.execute("""
        INSERT INTO idempotency_records(org_id,method,path,idempotency_key,request_hash,
            action_state,created_at,updated_at,expires_at)
        VALUES(?,?,?,?,?,'pending',?,?,?) ON CONFLICT DO NOTHING
    """, (*identity, request_hash, now, now, _utc_expires_iso()))
    if inserted.rowcount == 1:
        return "proceed", None
    row = dict(c.execute("""
        SELECT * FROM idempotency_records WHERE org_id=? AND method=? AND path=? AND idempotency_key=?
    """ + (" FOR UPDATE" if _get_main().DATABASE_URL else ""), identity).fetchone())
    if row["request_hash"] != request_hash or row["expires_at"] <= now:
        return "conflict_payload", None
    if row["action_state"] == "saved":
        return "replay", row
    if row["action_state"] == "failed":
        c.execute("""UPDATE idempotency_records SET action_state='pending',updated_at=?
                     WHERE org_id=? AND method=? AND path=? AND idempotency_key=?""", (now, *identity))
        return "proceed", None
    return "in_progress", None


def _begin_idempotent(org_id, method, path, key, request_hash):
    prepare_runtime_store()
    with _get_main().connect() as c:
        return reserve_request(c, org_id, method, path, key, request_hash)


def save_result(c, org_id, method, path, key, status_code, response_body, content_type):
    # A 5xx may follow a committed side effect. Keep the reservation for reconciliation.
    state = "pending" if status_code >= 500 else "failed" if status_code in (401, 403) else "saved"
    c.execute("""UPDATE idempotency_records SET action_state=?,status_code=?,response_body=?,
                 response_content_type=?,updated_at=?
                 WHERE org_id=? AND method=? AND path=? AND idempotency_key=?""",
              (state, status_code, response_body if state == "saved" else None, content_type,
               _utc_now_iso(), org_id, method, path, key))
    return state


def _mark_failed_idempotent(org_id: str, method: str, path: str, key: str) -> None:
    m = _get_main()
    now = _utc_now_iso()
    with m.connect() as c:
        c.execute(
            """
            UPDATE idempotency_records
            SET action_state = 'failed', status_code = 500, updated_at = ?
            WHERE org_id = ? AND method = ? AND path = ? AND idempotency_key = ?
            """,
            (now, org_id, method, path, key),
        )


async def connectivity_resilience_middleware(request: Request, call_next: Callable):
    """Enforce server-authoritative inventory guards and Idempotency-Key deduplication."""
    method = request.method.upper()
    path = request.url.path

    if method not in ("POST", "PUT", "PATCH") or not path.startswith("/api/"):
        return await call_next(request)

    body_bytes = await request.body()

    # 1. Server-authoritative inventory guard
    if is_inventory_changing_path(path) and body_bytes:
        try:
            parsed = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            parsed = None
        if isinstance(parsed, dict):
            for forbidden in FORBIDDEN_CLIENT_AUTHORITY_KEYS:
                if parsed.get(forbidden):
                    return JSONResponse(
                        status_code=400,
                        content={
                            "detail": (
                                f"Inventory-changing operations are strictly server-authoritative "
                                f"and require online confirmation; '{forbidden}' is not permitted."
                            ),
                            "action_state": "failed",
                            "server_authoritative": True,
                        },
                        headers={"X-Action-State": "failed"},
                    )

    # 2. Idempotency-Key deduplication for retried submissions
    key = (request.headers.get("Idempotency-Key") or "").strip()
    if not key:
        return await call_next(request)

    if not IDEMPOTENCY_KEY_RE.fullmatch(key):
        return JSONResponse(
            status_code=400,
            content={
                "detail": "Invalid Idempotency-Key header. Use 8-128 alphanumeric or ._:- characters.",
                "action_state": "failed",
            },
            headers={"X-Action-State": "failed"},
        )

    if path.startswith("/api/auth/") or (not getattr(request.state, "user", None) and not _get_main().AUTH_DISABLED):
        return await call_next(request)
    org_id = _resolve_org_id(request)
    request_hash = request_scope(request) + hashlib.sha256(request.url.query.encode() + b"\x00" + body_bytes).hexdigest()
    retry = (org_id, method, path, key, request_hash)
    if method == "POST" and re.fullmatch(r"/api/inventory/[0-9]+/movement", path):
        prepare_runtime_store()
        request.state.movement_retry = retry
        return await call_next(request)

    outcome, existing = _begin_idempotent(*retry)
    if outcome != "proceed":
        return replay_response(outcome, existing, key)
    response = await call_next(request)
    chunks = []
    async for chunk in response.body_iterator:
        chunks.append(chunk)
    raw_body = b"".join(chunks)
    content_type = response.headers.get("content-type", "application/json").split(";")[0].strip()
    is_gzip = response.headers.get("content-encoding", "").lower() == "gzip"
    decoded_bytes = gzip.decompress(raw_body) if (is_gzip and raw_body) else raw_body
    with _get_main().connect() as c:
        action_state = save_result(c, *retry[:4], response.status_code,
                                   decoded_bytes.decode("utf-8", errors="replace"), content_type)

    new_headers = dict(response.headers)
    new_headers.pop("content-length", None)
    new_headers["X-Idempotency-Key"] = key
    new_headers["X-Idempotency-Replayed"] = "false"
    new_headers["X-Action-State"] = action_state

    return Response(
        content=raw_body,
        status_code=response.status_code,
        headers=new_headers,
        media_type=response.media_type,
    )


def replay_response(outcome, existing, key):
    if outcome == "conflict_payload":
        return JSONResponse(
            status_code=409,
            content={
                "detail": "Idempotency-Key is unavailable for this request. Review the original action before retrying.",
                "action_state": "failed",
                "idempotency_key": key,
            },
            headers={"X-Idempotency-Key": key, "X-Action-State": "failed"},
        )
    if outcome == "in_progress":
        return JSONResponse(
            status_code=409,
            content={
                "detail": "A request with this Idempotency-Key is currently pending on the server. Retry shortly.",
                "action_state": "pending",
                "idempotency_key": key,
            },
            headers={
                "Retry-After": "2",
                "X-Idempotency-Key": key,
                "X-Action-State": "pending",
            },
        )
    if outcome == "replay" and existing is not None:
        return Response(
            content=(existing["response_body"] or "").encode("utf-8"),
            status_code=int(existing["status_code"] or 200),
            media_type=existing["response_content_type"] or "application/json",
            headers={
                "X-Idempotency-Key": key,
                "X-Idempotency-Replayed": "true",
                "X-Action-State": "saved",
            },
        )

@router.get("/status")
def get_connectivity_status():
    """Return live connection/service status for the workspace status indicator."""
    m = _get_main()
    t0 = time.perf_counter()
    db_connected = False
    db_error = None
    try:
        with m.connect() as c:
            row = c.execute("SELECT 1 AS ok").fetchone()
            db_connected = bool(row and row["ok"] == 1)
    except Exception as exc:
        db_error = type(exc).__name__
    latency_ms = round((time.perf_counter() - t0) * 1000, 2)

    idempotency_ready = False
    if db_connected:
        try:
            prepare_runtime_store()
            with m.connect() as c:
                c.execute("SELECT 1 FROM idempotency_records LIMIT 0")
            idempotency_ready = True
        except Exception:
            idempotency_ready = False

    if db_connected and idempotency_ready:
        service_status = "online"
        message = "Connected. Server-confirmed writes and idempotency protection are active."
    elif db_connected:
        service_status = "degraded"
        message = "Database reachable, but idempotency store is unavailable."
    else:
        service_status = "offline"
        message = "Service database is unreachable. Writes cannot be confirmed."

    return {
        "status": service_status,
        "message": message,
        "database": {
            "connected": db_connected,
            "engine": "PostgreSQL" if m.DATABASE_URL else "SQLite",
            "latency_ms": latency_ms,
            "error": db_error,
        },
        "idempotency_enabled": idempotency_ready,
        "inventory_authority": "server_authoritative",
        "offline_writes_supported": False,
        "checked_at": _utc_now_iso(),
    }


@router.get("/workflows")
def get_workflow_confirmation_matrix():
    """Identify which workflows require online confirmation and server authority."""
    return {
        "workflows": WORKFLOW_CONFIRMATION_CATALOG,
        "offline_writes_supported": False,
        "server_authoritative_inventory": True,
    }


@router.get("/retry-policy")
def get_safe_retry_policy():
    """Return safe retry policy for idempotent operations."""
    return SAFE_RETRY_POLICY


@router.get("/idempotency/{key}")
def get_idempotency_status(key: str, request: Request):
    """Inspect server-side state (saved, pending, failed, not_found) for an Idempotency-Key."""
    if not IDEMPOTENCY_KEY_RE.fullmatch(key):
        raise HTTPException(400, "Invalid Idempotency-Key format.")
    prepare_runtime_store()
    m = _get_main()
    org_id = _resolve_org_id(request)
    scope = request_scope(request)
    with m.connect() as c:
        row = c.execute(
            """
            SELECT method, path, action_state, status_code, created_at, updated_at
            FROM idempotency_records
            WHERE org_id = ? AND idempotency_key = ? AND substr(request_hash, 1, ?) = ? AND expires_at > ?
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (org_id, key, len(scope), scope, _utc_now_iso()),
        ).fetchone()
    if not row:
        return {
            "idempotency_key": key,
            "action_state": "not_found",
            "confirmed": False,
        }
    rec = dict(row)
    return {
        "idempotency_key": key,
        "action_state": rec["action_state"],
        "confirmed": rec["action_state"] == "saved" and (rec["status_code"] or 500) < 400,
        "status_code": rec["status_code"],
        "method": rec["method"],
        "path": rec["path"],
        "created_at": rec["created_at"],
        "updated_at": rec["updated_at"],
    }


@ui_router.get("/resilience", response_class=HTMLResponse)
def resilience_ui():
    """Dedicated Connectivity Resilience & Safe Recovery operational view."""
    html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harborlight | Connectivity Resilience &amp; Safe Recovery</title>
  <style>
    :root { --bg:#f5f7f6; --surface:#ffffff; --ink:#132620; --muted:#51655e; --accent:#153c32; --border:#d7e0dc; --ok:#166534; --warn:#92400e; --err:#991b1b; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--ink); line-height:1.5; }
    header { background:var(--accent); color:#fff; padding:16px 24px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }
    header a { color:#d8efe6; text-decoration:none; font-size:0.9rem; }
    main { max-width:1080px; margin:24px auto; padding:0 16px 48px; display:grid; gap:20px; }
    .card { background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:20px; }
    h1 { margin:0; font-size:1.25rem; }
    h2 { margin:0 0 12px; font-size:1.05rem; color:var(--accent); }
    .badge { display:inline-block; padding:3px 10px; border-radius:999px; font-size:0.82rem; font-weight:600; }
    .badge.online, .badge.saved { background:#dcfce7; color:var(--ok); }
    .badge.degraded, .badge.pending { background:#fef3c7; color:var(--warn); }
    .badge.offline, .badge.failed { background:#fee2e2; color:var(--err); }
    table { width:100%; border-collapse:collapse; font-size:0.9rem; }
    th, td { text-align:left; padding:10px 8px; border-bottom:1px solid var(--border); vertical-align:top; }
    th { color:var(--muted); font-weight:600; }
    .row { display:flex; gap:10px; flex-wrap:wrap; align-items:center; }
    input[type="text"] { padding:8px 10px; border:1px solid var(--border); border-radius:6px; min-width:260px; font-size:0.9rem; }
    button { background:var(--accent); color:#fff; border:none; border-radius:6px; padding:8px 14px; cursor:pointer; font-size:0.9rem; }
    button:hover { opacity:0.92; }
    .muted { color:var(--muted); font-size:0.88rem; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Connectivity Resilience &amp; Safe Recovery</h1>
    </div>
    <a href="/">&larr; Back to Harborlight Workspace</a>
  </header>
  <main>
    <section class="card" aria-live="polite">
      <div class="row" style="justify-content:space-between;">
        <h2>Live Connection &amp; Service Status</h2>
        <button type="button" id="refresh-status">Check connection</button>
      </div>
      <p><span id="status-badge" class="badge pending">Checking...</span> <span id="status-message" class="muted"></span></p>
      <p id="status-meta" class="muted"></p>
    </section>

    <section class="card">
      <h2>Verify Action State (Saved / Pending / Failed)</h2>
      <p class="muted">If a request, donation, or distribution timed out, paste its Idempotency-Key below to confirm whether the server committed the transaction.</p>
      <form id="lookup-form" class="row">
        <label for="idem-key" class="muted">Idempotency-Key</label>
        <input id="idem-key" type="text" placeholder="e.g. req-20261216-abc12345" required>
        <button type="submit">Check action state</button>
      </form>
      <div id="lookup-result" style="margin-top:12px;" aria-live="polite"></div>
    </section>

    <section class="card">
      <h2>Workflow Online-Confirmation &amp; Server Authority Matrix</h2>
      <p class="muted">Inventory-changing operations remain strictly server-authoritative. Success states are never shown before the server confirms a committed transaction.</p>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>Workflow</th>
              <th>Online Confirmation</th>
              <th>Idempotency Key</th>
              <th>Inventory Changing</th>
              <th>Preserve Unsent Draft</th>
              <th>Offline Writes</th>
            </tr>
          </thead>
          <tbody id="workflow-rows">
            <tr><td colspan="6" class="muted">Loading workflow policy...</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  </main>
  <script>
    async function loadStatus() {
      const badge = document.getElementById("status-badge");
      const msg = document.getElementById("status-message");
      const meta = document.getElementById("status-meta");
      try {
        const r = await fetch("/api/resilience/status", { cache: "no-store" });
        const d = await r.json();
        badge.className = "badge " + (d.status || "offline");
        badge.textContent = (d.status || "offline").toUpperCase();
        msg.textContent = d.message || "";
        meta.textContent = "Database: " + d.database.engine + " (" + d.database.latency_ms + " ms) · Inventory authority: " + d.inventory_authority + " · Checked: " + d.checked_at;
      } catch (e) {
        badge.className = "badge offline";
        badge.textContent = "OFFLINE";
        msg.textContent = "Unable to reach Harborlight server. Unsent form drafts are preserved locally where safe.";
        meta.textContent = "";
      }
    }
    async function loadWorkflows() {
      const tbody = document.getElementById("workflow-rows");
      try {
        const r = await fetch("/api/resilience/workflows");
        const d = await r.json();
        tbody.innerHTML = d.workflows.map(w =>
          "<tr><td><strong>" + w.label + "</strong><div class='muted'>" + w.notes + "</div></td>" +
          "<td>" + (w.requires_online_confirmation ? "Required" : "Optional") + "</td>" +
          "<td>" + (w.idempotent_with_key ? "Supported" : "No") + "</td>" +
          "<td>" + (w.inventory_changing ? "Yes (Server-authoritative)" : "No") + "</td>" +
          "<td>" + (w.preserve_unsent_form_input ? "Yes (non-sensitive)" : "No") + "</td>" +
          "<td>" + (w.offline_write_allowed ? "Yes" : "Disabled") + "</td></tr>"
        ).join("");
      } catch (e) {
        tbody.innerHTML = "<tr><td colspan='6' class='muted'>Unable to load workflow matrix while offline.</td></tr>";
      }
    }
    document.getElementById("refresh-status").onclick = loadStatus;
    document.getElementById("lookup-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const key = document.getElementById("idem-key").value.trim();
      const out = document.getElementById("lookup-result");
      out.innerHTML = '<span class="badge pending">PENDING</span> Checking server...';
      try {
        const r = await fetch("/api/resilience/idempotency/" + encodeURIComponent(key));
        const d = await r.json();
        if (!r.ok) {
          out.innerHTML = '<span class="badge failed">FAILED</span> ' + (d.detail || "Lookup failed");
          return;
        }
        const st = d.action_state || "not_found";
        out.innerHTML = '<span class="badge ' + st + '">' + st.toUpperCase() + '</span> ' +
          (st === "not_found" ? "No committed or pending record found for this key." :
            (d.method + " " + d.path + " · HTTP " + (d.status_code || "—") + " · Updated " + d.updated_at));
      } catch (e) {
        out.innerHTML = '<span class="badge failed">OFFLINE</span> Could not reach server to verify action state.';
      }
    };
    window.addEventListener("online", loadStatus);
    window.addEventListener("offline", loadStatus);
    loadStatus();
    loadWorkflows();
  </script>
</body>
</html>
"""
    return HTMLResponse(html)
