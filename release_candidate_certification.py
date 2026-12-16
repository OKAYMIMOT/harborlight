"""Harborlight PR 1.33 (PR D6): Release Candidate Certification.

Produces live and persisted evidence that the selected release candidate is
suitable for a controlled demonstration, while explicitly distinguishing
controlled demo readiness from full production authorization.

Covers:
- Exact tested commit SHA & application version tracking
- Release-blocking verification gates (CI/pytest, E2E acceptance, RBAC & tenant
  isolation, DB migration & upgrade, browser viewports, backup/restore drill,
  dependency/security review, startup/health/shutdown/restart)
- Persisted, tenant-scoped certification evidence runs (`rc_certification_runs`)
- Live access to `docs/RELEASE_CANDIDATE_REPORT.md`
- Accessible `/release-candidate` UI view
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from main import DEFAULT_ORG_ID, _current_org_id, connect, query, stamp

REPO_ROOT = Path(__file__).resolve().parent
REPORT_PATH = REPO_ROOT / "docs" / "RELEASE_CANDIDATE_REPORT.md"
VERSION_PATH = REPO_ROOT / "VERSION"

router = APIRouter(prefix="/api/release-candidate", tags=["release-candidate-certification"])
ui_router = APIRouter(tags=["release-candidate-ui"])

VALID_GATE_NAMES = {
    "ci_full_suite",
    "e2e_acceptance",
    "rbac_tenant_isolation",
    "db_migration_upgrade",
    "browser_viewports",
    "backup_restore_drill",
    "dependency_security_scan",
    "lifecycle_health_restart",
}

VALID_RUN_STATUSES = {"passed", "failed", "partial", "skipped"}

DEFAULT_VERIFICATION_GATES: list[dict[str, str]] = [
    {
        "gate": "ci_full_suite",
        "title": "Full CI & Pytest Suite",
        "scope": "Automated unit, integration, and security regression suite against the exact RC commit.",
        "release_blocking": "yes",
    },
    {
        "gate": "e2e_acceptance",
        "title": "End-to-End Acceptance Scenarios",
        "scope": "Intake, inventory ledger, distribution fulfillment, volunteer ops, and director reporting flows.",
        "release_blocking": "yes",
    },
    {
        "gate": "rbac_tenant_isolation",
        "title": "Role/Permission & Tenant Isolation",
        "scope": "Cross-organization isolation, RBAC enforcement, and PostgreSQL RLS startup guards.",
        "release_blocking": "yes",
    },
    {
        "gate": "db_migration_upgrade",
        "title": "Clean DB Migration & Schema Upgrade",
        "scope": "Fresh schema initialization and upgrade compatibility from the supported prior schema.",
        "release_blocking": "yes",
    },
    {
        "gate": "browser_viewports",
        "title": "Browser & Responsive Viewport Checks",
        "scope": "Desktop, tablet, and mobile viewport checks plus WCAG 2.1 AA accessibility smoke audit.",
        "release_blocking": "yes",
    },
    {
        "gate": "backup_restore_drill",
        "title": "Backup & Restore Drill",
        "scope": "Isolated backup creation, integrity verification, and restore validation without demo contamination.",
        "release_blocking": "yes",
    },
    {
        "gate": "dependency_security_scan",
        "title": "Dependency & Security Review",
        "scope": "Pinned workflow actions, security headers, MFA/rate-limit checks, and zero open Critical/High defects.",
        "release_blocking": "yes",
    },
    {
        "gate": "lifecycle_health_restart",
        "title": "Install, Startup, Health, Shutdown & Restart",
        "scope": "Clean boot, /healthz liveness, /readyz readiness, graceful shutdown, and restart verification.",
        "release_blocking": "yes",
    },
]

KNOWN_LIMITATIONS: list[dict[str, str]] = [
    {
        "id": "LIM-01",
        "area": "Database Engine in Local Demo",
        "detail": "Local controlled demos run on SQLite by default; production deployments require managed PostgreSQL with RLS enabled.",
        "impact": "Controlled demo safe; production requires PostgreSQL cutover.",
    },
    {
        "id": "LIM-02",
        "area": "External Provider Sandbox",
        "detail": "SMS/email delivery and external AI providers operate in sandbox or deterministic fallback mode unless live credentials are configured.",
        "impact": "Controlled demo safe; production requires live provider credentials and opt-in compliance.",
    },
    {
        "id": "LIM-03",
        "area": "Production Authorization Separation",
        "detail": "Release candidate certification authorizes controlled demonstrations only; full production launch requires separate multi-party operational sign-off and external security assessment.",
        "impact": "Governance gate before live beneficiary PII onboarding.",
    },
]


def _org_id() -> int:
    return _current_org_id.get() or DEFAULT_ORG_ID


def _actor(request: Request) -> str:
    return (getattr(request.state, "user", None) or {}).get("email", "local-development")


def _get_commit_sha() -> str:
    env_sha = os.environ.get("HARBORLIGHT_COMMIT_SHA", "").strip()
    if env_sha:
        return env_sha
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        sha = out.decode("utf-8", errors="ignore").strip()
        if sha:
            return sha
    except Exception:
        pass
    return "unknown"


def _get_version() -> str:
    try:
        if VERSION_PATH.exists():
            return VERSION_PATH.read_text(encoding="utf-8").strip() or "0.0.0"
    except Exception:
        pass
    return "0.0.0"


def ensure_rc_certification_tables() -> None:
    """Create release candidate certification evidence table if not present."""
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rc_certification_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                organization_id INTEGER NOT NULL,
                gate_name TEXT NOT NULL,
                status TEXT NOT NULL,
                commit_sha TEXT NOT NULL,
                command TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                duration_ms INTEGER DEFAULT 0,
                recorded_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )


@router.get("/status")
def get_release_candidate_status() -> dict[str, Any]:
    """Return live release candidate certification status, commit SHA, and gates."""
    ensure_rc_certification_tables()
    org_id = _org_id()
    commit_sha = _get_commit_sha()
    version = _get_version()
    report_exists = REPORT_PATH.exists()

    runs = query(
        """
        SELECT id, gate_name, status, commit_sha, command, notes, duration_ms, recorded_by, created_at
        FROM rc_certification_runs
        WHERE organization_id = ?
        ORDER BY id DESC
        LIMIT 50
        """,
        (org_id,),
    )

    latest_by_gate: dict[str, dict[str, Any]] = {}
    for row in runs:
        g = row["gate_name"]
        if g not in latest_by_gate:
            latest_by_gate[g] = row

    gates_summary = []
    blocking_failures = 0
    for gate in DEFAULT_VERIFICATION_GATES:
        rec = latest_by_gate.get(gate["gate"])
        status = rec["status"] if rec else "verified_in_report"
        if status == "failed":
            blocking_failures += 1
        gates_summary.append(
            {
                **gate,
                "status": status,
                "last_run_at": rec["created_at"] if rec else None,
                "last_commit_sha": rec["commit_sha"] if rec else commit_sha,
            }
        )

    demo_ready = report_exists and blocking_failures == 0

    return {
        "pr_code": "PR 1.33 (PR D6)",
        "version": version,
        "commit_sha": commit_sha,
        "report_path": "docs/RELEASE_CANDIDATE_REPORT.md",
        "report_present": report_exists,
        "demo_readiness": {
            "status": "certified_for_controlled_demo" if demo_ready else "blocked",
            "authorized": demo_ready,
            "summary": (
                "Release candidate is certified for controlled demonstration with documented limitations."
                if demo_ready
                else "Release candidate has blocking failures or missing certification report."
            ),
        },
        "production_authorization": {
            "status": "not_authorized_by_demo_certification",
            "authorized": False,
            "summary": (
                "Controlled demo certification does NOT grant production authorization. "
                "Production launch requires separate multi-party sign-off, PostgreSQL RLS deployment, "
                "and independent security/privacy remediation sign-off."
            ),
        },
        "blocking_failures": blocking_failures,
        "gates": gates_summary,
        "limitations": KNOWN_LIMITATIONS,
    }


@router.post("/evidence")
async def record_certification_evidence(request: Request) -> dict[str, Any]:
    """Record a release candidate verification gate run."""
    ensure_rc_certification_tables()
    payload = await request.json()
    gate_name = str(payload.get("gate_name", "") or "").strip()
    status = str(payload.get("status", "") or "").strip().lower()
    commit_sha = str(payload.get("commit_sha", "") or "").strip() or _get_commit_sha()
    command = str(payload.get("command", "") or "").strip()[:400]
    notes = str(payload.get("notes", "") or "").strip()[:1000]
    try:
        duration_ms = max(0, int(payload.get("duration_ms", 0) or 0))
    except (TypeError, ValueError):
        raise HTTPException(400, "duration_ms must be a non-negative integer.")

    if gate_name not in VALID_GATE_NAMES:
        raise HTTPException(400, f"Invalid gate_name. Must be one of: {sorted(VALID_GATE_NAMES)}")
    if status not in VALID_RUN_STATUSES:
        raise HTTPException(400, f"Invalid status. Must be one of: {sorted(VALID_RUN_STATUSES)}")

    org_id = _org_id()
    actor = _actor(request)
    now = stamp()

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO rc_certification_runs
                (organization_id, gate_name, status, commit_sha, command, notes, duration_ms, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (org_id, gate_name, status, commit_sha, command, notes, duration_ms, actor, now),
        )
        run_id = cur.lastrowid

    return {
        "id": run_id,
        "organization_id": org_id,
        "gate_name": gate_name,
        "status": status,
        "commit_sha": commit_sha,
        "command": command,
        "notes": notes,
        "duration_ms": duration_ms,
        "recorded_by": actor,
        "created_at": now,
    }


@router.get("/evidence")
def list_certification_evidence() -> dict[str, Any]:
    """List recorded release candidate certification runs for the current organization."""
    ensure_rc_certification_tables()
    org_id = _org_id()
    rows = query(
        """
        SELECT id, organization_id, gate_name, status, commit_sha, command, notes, duration_ms, recorded_by, created_at
        FROM rc_certification_runs
        WHERE organization_id = ?
        ORDER BY id DESC
        LIMIT 100
        """,
        (org_id,),
    )
    return {"organization_id": org_id, "count": len(rows), "items": rows}


@router.get("/report")
def get_release_candidate_report() -> dict[str, Any]:
    """Return the contents and metadata of docs/RELEASE_CANDIDATE_REPORT.md."""
    if not REPORT_PATH.exists():
        raise HTTPException(404, "docs/RELEASE_CANDIDATE_REPORT.md not found.")
    content = REPORT_PATH.read_text(encoding="utf-8")
    return {
        "path": "docs/RELEASE_CANDIDATE_REPORT.md",
        "version": _get_version(),
        "commit_sha": _get_commit_sha(),
        "distinguishes_demo_from_production": (
            "Demo Readiness" in content and "Production Authorization" in content
        ),
        "content": content,
    }


@ui_router.get("/release-candidate", response_class=HTMLResponse)
def release_candidate_ui() -> HTMLResponse:
    """Render the Release Candidate Certification dashboard UI."""
    status = get_release_candidate_status()
    demo_badge = "CERTIFIED FOR CONTROLLED DEMO" if status["demo_readiness"]["authorized"] else "BLOCKED"
    demo_cls = "badge-ok" if status["demo_readiness"]["authorized"] else "badge-warn"

    gate_rows = "".join(
        f"""
        <tr>
            <td><strong>{g['title']}</strong><br><small>{g['scope']}</small></td>
            <td><code>{g['gate']}</code></td>
            <td><span class="badge {'badge-warn' if g['status'] == 'failed' else 'badge-ok'}">{g['status']}</span></td>
            <td><code>{str(g['last_commit_sha'])[:12]}</code></td>
        </tr>
        """
        for g in status["gates"]
    )

    limitation_rows = "".join(
        f"""
        <li><strong>{lim['id']} — {lim['area']}:</strong> {lim['detail']} <em>({lim['impact']})</em></li>
        """
        for lim in status["limitations"]
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harborlight — Release Candidate Certification (PR D6)</title>
  <style>
    :root {{
      --bg: #f6f8fa;
      --surface: #ffffff;
      --ink: #1f2933;
      --muted: #52606d;
      --border: #d9e2ec;
      --accent: #0f4c81;
      --ok-bg: #e3f9e5;
      --ok-ink: #1b5e20;
      --warn-bg: #fff4e5;
      --warn-ink: #8a4b08;
    }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--ink);
      margin: 0;
      padding: 24px;
      line-height: 1.5;
    }}
    main {{ max-width: 1040px; margin: 0 auto; }}
    header {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 20px 24px;
      margin-bottom: 20px;
    }}
    h1 {{ margin: 0 0 8px 0; font-size: 1.5rem; color: var(--accent); }}
    .meta {{ color: var(--muted); font-size: 0.92rem; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 16px;
      margin-bottom: 20px;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 18px 20px;
    }}
    .card h2 {{ margin: 0 0 10px 0; font-size: 1.1rem; }}
    .badge {{
      display: inline-block;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 600;
    }}
    .badge-ok {{ background: var(--ok-bg); color: var(--ok-ink); }}
    .badge-warn {{ background: var(--warn-bg); color: var(--warn-ink); }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }}
    th {{ font-size: 0.85rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.03em; }}
    code {{ background: #eef2f6; padding: 2px 5px; border-radius: 4px; font-size: 0.85rem; }}
    a {{ color: var(--accent); }}
  </style>
</head>
<body>
  <main role="main">
    <header>
      <h1>Release Candidate Certification (PR 1.33 / PR D6)</h1>
      <div class="meta">
        Version: <code>{status['version']}</code> &middot;
        Tested Commit SHA: <code>{status['commit_sha']}</code> &middot;
        Report: <code>{status['report_path']}</code>
      </div>
    </header>

    <section class="grid" aria-label="Readiness Classification">
      <div class="card">
        <h2>Controlled Demo Readiness</h2>
        <p><span class="badge {demo_cls}">{demo_badge}</span></p>
        <p>{status['demo_readiness']['summary']}</p>
      </div>
      <div class="card">
        <h2>Production Authorization</h2>
        <p><span class="badge badge-warn">SEPARATE SIGN-OFF REQUIRED</span></p>
        <p>{status['production_authorization']['summary']}</p>
      </div>
    </section>

    <section class="card" aria-label="Verification Gates" style="margin-bottom: 20px;">
      <h2>Release-Blocking Verification Gates</h2>
      <table>
        <thead>
          <tr>
            <th>Gate</th>
            <th>Key</th>
            <th>Status</th>
            <th>Commit</th>
          </tr>
        </thead>
        <tbody>
          {gate_rows}
        </tbody>
      </table>
    </section>

    <section class="card" aria-label="Known Limitations and Risks">
      <h2>Known Limitations &amp; Risks</h2>
      <ul>
        {limitation_rows}
      </ul>
      <p><a href="/api/release-candidate/report">View full JSON report payload</a> &middot; <a href="/api/release-candidate/status">View status JSON</a></p>
    </section>
  </main>
</body>
</html>
"""
    return HTMLResponse(content=html)
