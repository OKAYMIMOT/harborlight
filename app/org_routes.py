"""FastAPI routes for organization configuration management, validation, and auditing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.config_store import CONFIG_SECTIONS, OrganizationConfigStore
from app.org_config import (
    ConfigAuditEntry,
    OrganizationConfig,
    ValidationResult,
    validate_organization_config,
)

ALLOWED_ADMIN_ROLES = {"admin", "org_admin", "super_admin"}
HTTP_422_STATUS = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)


class AdminActor(BaseModel):
    actor_id: str
    actor_role: str


class SectionUpdateRequest(BaseModel):
    value: Any
    reason: str = Field(default="")


class FullConfigUpdateRequest(BaseModel):
    config: OrganizationConfig
    reason: str = Field(default="")


class ConfigUpdateResponse(BaseModel):
    config: OrganizationConfig
    validation: ValidationResult
    audit_entry: ConfigAuditEntry


def get_config_store(request: Request) -> OrganizationConfigStore:
    store = getattr(request.app.state, "org_config_store", None)
    if store is None:
        store = OrganizationConfigStore()
        request.app.state.org_config_store = store
    return store


def require_authorized_admin(
    x_admin_role: str | None = Header(default=None, alias="X-Admin-Role"),
    x_actor_id: str | None = Header(default=None, alias="X-Actor-Id"),
) -> AdminActor:
    """Enforce that only authorized administrators can mutate organization settings."""
    role = (x_admin_role or "").strip().lower()
    actor = (x_actor_id or "").strip()
    if role not in ALLOWED_ADMIN_ROLES or not actor:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Authorized administrator credentials required "
                "(provide X-Admin-Role in {admin, org_admin, super_admin} and X-Actor-Id)."
            ),
        )
    return AdminActor(actor_id=actor, actor_role=role)


router = APIRouter(prefix="/api/v1/organization", tags=["organization-configuration"])
org_ui_router = APIRouter(tags=["organization-configuration-ui"])


@router.get("/sections", response_model=list[str])
def list_configuration_sections() -> list[str]:
    """Return the list of configurable organization sections."""
    return list(CONFIG_SECTIONS)


@router.get("/config", response_model=OrganizationConfig)
def read_organization_config(
    store: OrganizationConfigStore = Depends(get_config_store),
) -> OrganizationConfig:
    """Return the current organization configuration."""
    return store.get_config()


@router.get("/config/{section}")
def read_organization_section(
    section: str,
    store: OrganizationConfigStore = Depends(get_config_store),
) -> dict[str, Any]:
    """Return a single configuration section."""
    if section not in CONFIG_SECTIONS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown configuration section '{section}'. Valid sections: {list(CONFIG_SECTIONS)}",
        )
    cfg = store.get_config().model_dump()
    return {"section": section, "value": cfg[section], "version": cfg["version"]}


@router.put("/config", response_model=ConfigUpdateResponse)
def replace_organization_config(
    payload: FullConfigUpdateRequest,
    actor: AdminActor = Depends(require_authorized_admin),
    store: OrganizationConfigStore = Depends(get_config_store),
) -> ConfigUpdateResponse:
    """Validate and replace the full organization configuration (admin only)."""
    updated, validation, audit_entry = store.update_config(
        payload.config,
        actor_id=actor.actor_id,
        actor_role=actor.actor_role,
        reason=payload.reason,
    )
    if not validation.valid or audit_entry is None:
        raise HTTPException(
            status_code=HTTP_422_STATUS,
            detail={
                "message": "Organization configuration validation failed.",
                "validation": validation.model_dump(),
            },
        )
    return ConfigUpdateResponse(
        config=updated,
        validation=validation,
        audit_entry=audit_entry,
    )


@router.patch("/config/{section}", response_model=ConfigUpdateResponse)
def update_organization_section(
    section: str,
    payload: SectionUpdateRequest,
    actor: AdminActor = Depends(require_authorized_admin),
    store: OrganizationConfigStore = Depends(get_config_store),
) -> ConfigUpdateResponse:
    """Update a single configuration section (profile, branding, contact, etc.)."""
    if section not in CONFIG_SECTIONS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown configuration section '{section}'. Valid sections: {list(CONFIG_SECTIONS)}",
        )
    try:
        updated, validation, audit_entry = store.patch_section(
            section,
            payload.value,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
            reason=payload.reason,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=HTTP_422_STATUS,
            detail=f"Invalid payload for section '{section}': {exc}",
        ) from exc

    if not validation.valid or audit_entry is None:
        raise HTTPException(
            status_code=HTTP_422_STATUS,
            detail={
                "message": f"Validation failed after updating section '{section}'.",
                "validation": validation.model_dump(),
            },
        )
    return ConfigUpdateResponse(
        config=updated,
        validation=validation,
        audit_entry=audit_entry,
    )


@router.post("/validate", response_model=ValidationResult)
def validate_configuration_payload(config: OrganizationConfig) -> ValidationResult:
    """Validate a candidate organization configuration without saving it."""
    return validate_organization_config(config)


@router.get("/audit", response_model=list[ConfigAuditEntry])
def list_configuration_audit_log(
    limit: int = Query(default=50, ge=1, le=500),
    actor: AdminActor = Depends(require_authorized_admin),
    store: OrganizationConfigStore = Depends(get_config_store),
) -> list[ConfigAuditEntry]:
    """Return the immutable configuration change audit log (admin only)."""
    _ = actor
    return store.get_audit_log(limit=limit)


ORG_ADMIN_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Organization Configuration</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-alt: #334155;
      --border: #475569;
      --text: #f8fafc;
      --muted: #94a3b8;
      --primary: #38bdf8;
      --success: #22c55e;
      --warning: #f59e0b;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    header {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 1rem;
    }
    header h1 { margin: 0; font-size: 1.25rem; color: var(--primary); }
    header p { margin: 0.25rem 0 0; font-size: 0.85rem; color: var(--muted); }
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.5rem 2rem; }
    .status-banner {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      margin-bottom: 1.5rem;
      font-size: 0.875rem;
      color: var(--muted);
    }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
      margin-bottom: 1.5rem;
    }
    .card h2 { margin: 0 0 1rem; font-size: 1rem; color: var(--primary); }
    label { display: block; font-size: 0.8rem; color: var(--muted); margin-bottom: 0.25rem; }
    input, select, textarea {
      width: 100%;
      background: var(--bg);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.5rem 0.75rem;
      font-size: 0.875rem;
      margin-bottom: 0.75rem;
      font-family: inherit;
    }
    textarea { min-height: 220px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.8rem; }
    .actions { display: flex; gap: 0.75rem; flex-wrap: wrap; }
    button {
      background: var(--primary);
      color: #0f172a;
      border: none;
      border-radius: 6px;
      padding: 0.5rem 1rem;
      font-weight: 600;
      font-size: 0.875rem;
      cursor: pointer;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); border: 1px solid var(--border); }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 0.6rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    code { color: var(--primary); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight — Organization Configuration</h1>
      <p>Manage organization profile, branding, contact, hours, locations, schedules, categories, storage, language, and policies via <code>/api/v1/organization/config</code>.</p>
    </div>
    <div class="actions">
      <button class="secondary" onclick="loadConfig()">Refresh Config</button>
      <button class="secondary" onclick="loadAudit()">Refresh Audit Log</button>
    </div>
  </header>
  <main>
    <div id="status" class="status-banner" role="status">Ready. Load or validate organization configuration.</div>
    <div class="grid-2">
      <section class="card">
        <h2>Administrator Credentials</h2>
        <label for="actorId">Actor ID (X-Actor-Id)</label>
        <input id="actorId" type="text" value="admin@bigbearfoodbank.org" />
        <label for="adminRole">Admin Role (X-Admin-Role)</label>
        <select id="adminRole">
          <option value="org_admin">org_admin</option>
          <option value="admin">admin</option>
          <option value="super_admin">super_admin</option>
        </select>
        <label for="changeReason">Change Reason</label>
        <input id="changeReason" type="text" placeholder="e.g. Updated winter distribution schedule" />
      </section>
      <section class="card">
        <h2>Configuration JSON Editor</h2>
        <label for="configJson">Full Organization Configuration</label>
        <textarea id="configJson"></textarea>
        <div class="actions">
          <button class="secondary" onclick="validateConfig()">Validate</button>
          <button onclick="saveConfig()">Save Configuration</button>
        </div>
      </section>
    </div>
    <section class="card">
      <h2>Configuration Change Audit Log</h2>
      <table>
        <thead>
          <tr><th>Timestamp</th><th>Actor</th><th>Role</th><th>Action</th><th>Changed Sections</th><th>Version</th><th>Reason</th></tr>
        </thead>
        <tbody id="auditBody">
          <tr><td colspan="7">Click "Refresh Audit Log" with admin credentials to view audit entries.</td></tr>
        </tbody>
      </table>
    </section>
  </main>
  <script>
    const statusEl = document.getElementById('status');
    function setStatus(msg, ok = true) {
      statusEl.textContent = msg;
      statusEl.style.borderColor = ok ? 'var(--success)' : 'var(--danger)';
      statusEl.style.color = ok ? 'var(--text)' : 'var(--danger)';
    }
    function adminHeaders() {
      return {
        'Content-Type': 'application/json',
        'X-Actor-Id': document.getElementById('actorId').value.trim(),
        'X-Admin-Role': document.getElementById('adminRole').value
      };
    }
    async function loadConfig() {
      const res = await fetch('/api/v1/organization/config');
      const data = await res.json();
      document.getElementById('configJson').value = JSON.stringify(data, null, 2);
      setStatus(`Loaded organization configuration (version ${data.version}).`, true);
    }
    async function validateConfig() {
      try {
        const cfg = JSON.parse(document.getElementById('configJson').value);
        const res = await fetch('/api/v1/organization/validate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(cfg)
        });
        const data = await res.json();
        setStatus(data.valid ? 'Validation passed with 0 errors.' : `Validation failed: ${JSON.stringify(data.issues)}`, data.valid);
      } catch (e) { setStatus(`Invalid JSON: ${e.message}`, false); }
    }
    async function saveConfig() {
      try {
        const cfg = JSON.parse(document.getElementById('configJson').value);
        const reason = document.getElementById('changeReason').value.trim();
        const res = await fetch('/api/v1/organization/config', {
          method: 'PUT',
          headers: adminHeaders(),
          body: JSON.stringify({ config: cfg, reason })
        });
        const data = await res.json();
        if (!res.ok) { setStatus(`Save failed (${res.status}): ${JSON.stringify(data.detail)}`, false); return; }
        document.getElementById('configJson').value = JSON.stringify(data.config, null, 2);
        setStatus(`Saved configuration version ${data.config.version} (audit ${data.audit_entry.audit_id}).`, true);
        loadAudit();
      } catch (e) { setStatus(`Save error: ${e.message}`, false); }
    }
    async function loadAudit() {
      const res = await fetch('/api/v1/organization/audit?limit=25', { headers: adminHeaders() });
      const tbody = document.getElementById('auditBody');
      if (!res.ok) { setStatus(`Audit fetch failed (${res.status}).`, false); return; }
      const entries = await res.json();
      tbody.innerHTML = entries.length ? entries.map(e =>
        `<tr><td>${e.timestamp}</td><td>${e.actor_id}</td><td>${e.actor_role}</td><td>${e.action}</td><td>${(e.changed_sections||[]).join(', ')}</td><td>${e.previous_version} &rarr; ${e.new_version}</td><td>${e.reason||''}</td></tr>`
      ).join('') : '<tr><td colspan="7">No configuration changes recorded yet.</td></tr>';
    }
    loadConfig();
  </script>
</body>
</html>
"""


@router.get("/ui", response_class=HTMLResponse)
def organization_admin_ui() -> HTMLResponse:
    """Serve the Organization Configuration Admin UI."""
    return HTMLResponse(content=ORG_ADMIN_UI_HTML)


@org_ui_router.get("/organization", response_class=HTMLResponse)
@org_ui_router.get("/ui/organization", response_class=HTMLResponse)
def organization_admin_ui_page() -> HTMLResponse:
    """Serve the Organization Configuration Admin UI at /organization and /ui/organization."""
    return HTMLResponse(content=ORG_ADMIN_UI_HTML)


def create_org_app(data_dir: Path | str | None = None) -> FastAPI:
    """Create a standalone FastAPI app for organization configuration testing."""
    app = FastAPI(title="Harborlight — Organization Configuration API", version="0.24.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.org_config_store = OrganizationConfigStore(data_dir=data_dir)
    app.include_router(router)
    app.include_router(org_ui_router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
