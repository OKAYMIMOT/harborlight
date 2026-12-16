"""
PR 1.28 (PR D1) — UI/UX and accessibility completion.

Provides:
- Canonical task-based navigation manifest (Intake, Requests, Inventory, Donations,
  Distribution, Volunteers, Referrals, Reports, Administration) with zero dead links.
- Standardized UI state contract (empty, loading, success, validation, permission_denied, failure).
- Deterministic WCAG 2.1 AA HTML smoke audit across mounted UI screens.
- Accessible /accessibility workspace view documenting navigation, states, viewports,
  and known accessibility limitations.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(prefix="/api/ui", tags=["ui-accessibility"])
ui_router = APIRouter(tags=["ui-accessibility-ui"])

STATIC_DIR = Path(__file__).resolve().parent / "static"

TASK_NAVIGATION: list[dict[str, Any]] = [
    {
        "id": "intake",
        "label": "Intake",
        "primary_route": "/#requests",
        "secondary_routes": ["/intake/demo"],
        "description": "Staff-assisted and public household intake with duplicate checks.",
        "roles": ["admin", "staff", "volunteer"],
    },
    {
        "id": "requests",
        "label": "Requests",
        "primary_route": "/#requests",
        "secondary_routes": ["/command-center"],
        "description": "Review, assess, assign, and track assistance requests.",
        "roles": ["admin", "staff"],
    },
    {
        "id": "inventory",
        "label": "Inventory",
        "primary_route": "/#inventory",
        "secondary_routes": ["/food-inventory", "/food-safety"],
        "description": "Stock balances, ledger reconciliation, FEFO picking, and recalls.",
        "roles": ["admin", "staff"],
    },
    {
        "id": "donations",
        "label": "Donations",
        "primary_route": "/#donors",
        "secondary_routes": [],
        "description": "Receive in-kind donations, issue receipts, and trace lots.",
        "roles": ["admin", "staff"],
    },
    {
        "id": "distribution",
        "label": "Distribution",
        "primary_route": "/distribution",
        "secondary_routes": [],
        "description": "Manage distribution sessions, package suggestions, and fulfillment.",
        "roles": ["admin", "staff", "volunteer"],
    },
    {
        "id": "volunteers",
        "label": "Volunteers",
        "primary_route": "/volunteers",
        "secondary_routes": ["/#people"],
        "description": "Coordinate shifts, attendance, hours, and understaffed alerts.",
        "roles": ["admin", "staff", "volunteer"],
    },
    {
        "id": "referrals",
        "label": "Referrals",
        "primary_route": "/referrals",
        "secondary_routes": ["/#providers"],
        "description": "Connect households with community partners and track confirmed outcomes.",
        "roles": ["admin", "staff"],
    },
    {
        "id": "reports",
        "label": "Reports",
        "primary_route": "/#reports",
        "secondary_routes": ["/director-dashboard"],
        "description": "Director dashboard, reconciled metrics, and authorized exports.",
        "roles": ["admin", "staff"],
    },
    {
        "id": "administration",
        "label": "Administration",
        "primary_route": "/#privacy",
        "secondary_routes": ["/accessibility"],
        "description": "Privacy controls, audit logs, and accessibility verification.",
        "roles": ["admin"],
    },
]

UI_STATE_CONTRACT: dict[str, dict[str, str]] = {
    "empty": {
        "css_class": "ui-state state-empty",
        "aria_live": "polite",
        "guidance": "Explain why no records appear and offer a clear primary next action.",
    },
    "loading": {
        "css_class": "ui-state state-loading",
        "aria_live": "polite",
        "guidance": "Display an explicit loading indicator without shifting layout.",
    },
    "success": {
        "css_class": "ui-state state-success",
        "aria_live": "polite",
        "guidance": "Confirm only after the server commits the operation.",
    },
    "validation": {
        "css_class": "ui-state state-validation",
        "aria_live": "polite",
        "guidance": "Preserve user input and identify the specific field(s) to correct.",
    },
    "permission_denied": {
        "css_class": "ui-state state-denied",
        "aria_live": "assertive",
        "guidance": "State the required role clearly without exposing restricted data.",
    },
    "failure": {
        "css_class": "ui-state state-error",
        "aria_live": "assertive",
        "guidance": "Preserve unsent form input and provide a safe retry or contact path.",
    },
}

KNOWN_ACCESSIBILITY_LIMITATIONS: list[str] = [
    "Automated HTML smoke checks verify landmarks, labels, skip links, and focus rules, "
    "but do not replace manual assistive-technology testing with NVDA, JAWS, or VoiceOver.",
    "Complex data tables on narrow phone viewports (<480px) rely on horizontal scrolling "
    "to preserve tabular numeral alignment.",
    "Interactive charts or third-party embeds, if added in future releases, will require "
    "companion tabular summaries.",
]


def audit_html_document(route: str, html: str) -> dict[str, Any]:
    """Run deterministic WCAG 2.1 AA smoke checks on an HTML document."""
    checks = {
        "lang_attribute": bool(re.search(r"<html[^>]*\blang=[\"'][a-zA-Z-]+[\"']", html, re.I)),
        "page_title": bool(re.search(r"<title>[^<]+</title>", html, re.I)),
        "viewport_meta": bool(re.search(r"<meta[^>]*name=[\"']viewport[\"']", html, re.I)),
        "skip_link": bool(re.search(r"skip-link|Skip to", html, re.I)),
        "main_landmark": bool(re.search(r"<main\b", html, re.I)),
        "live_region": bool(re.search(r"\baria-live=[\"'](polite|assertive)[\"']", html, re.I)),
        "no_dead_links": not bool(re.search(r'\bhref=["\'](?:#|)["\']', html, re.I)),
    }
    passed = all(checks.values())
    return {
        "route": route,
        "passed": passed,
        "checks": checks,
    }


def _accessibility_html() -> str:
    nav_rows = "".join(
        f"<tr><td><strong>{item['label']}</strong></td>"
        f"<td><a href=\"{item['primary_route']}\">{item['primary_route']}</a></td>"
        f"<td>{item['description']}</td>"
        f"<td>{', '.join(item['roles'])}</td></tr>"
        for item in TASK_NAVIGATION
    )
    state_cards = "".join(
        f"<div class=\"{meta['css_class']}\" role=\"status\">"
        f"<strong>{name.replace('_', ' ').title()}</strong>: {meta['guidance']}</div>"
        for name, meta in UI_STATE_CONTRACT.items()
    )
    limitations_items = "".join(f"<li>{item}</li>" for item in KNOWN_ACCESSIBILITY_LIMITATIONS)

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harborlight | UI/UX &amp; Accessibility</title>
  <style>
    :root {{
      --navy: #0F2942;
      --amber: #D97706;
      --green: #15803D;
      --bg: #F8FAFC;
      --surface: #FFFFFF;
      --border: #E2E8F0;
      --text: #0F172A;
      --muted: #475569;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, -apple-system, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .skip-link {{
      position: absolute;
      left: -9999px;
      top: 0;
      background: var(--navy);
      color: #fff;
      padding: 10px 14px;
      z-index: 1000;
    }}
    .skip-link:focus {{
      left: 12px;
      top: 12px;
      outline: 3px solid var(--amber);
    }}
    a:focus-visible, button:focus-visible {{
      outline: 3px solid var(--amber);
      outline-offset: 2px;
    }}
    header {{
      background: var(--navy);
      color: #fff;
      padding: 16px 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }}
    header a {{ color: #F8FAFC; text-decoration: none; font-weight: 600; }}
    main {{
      max-width: 1120px;
      margin: 24px auto;
      padding: 0 20px 40px;
      display: grid;
      gap: 20px;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px;
    }}
    h1, h2 {{ margin-top: 0; color: var(--navy); }}
    header h1 {{ color: #fff; margin: 0; font-size: 1.35rem; }}
    table {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); }}
    th {{ background: #F1F5F9; font-size: 0.85rem; text-transform: uppercase; letter-spacing: 0.03em; }}
    .table-wrap {{ overflow-x: auto; }}
    .state-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }}
    .ui-state {{ padding: 12px 14px; border-radius: 8px; border: 1px solid #CBD5E1; font-size: 0.92rem; }}
    .state-empty {{ background: #F8FAFC; color: #334155; border-style: dashed; }}
    .state-loading {{ background: #EFF6FF; color: #1E3A8A; border-color: #BFDBFE; }}
    .state-success {{ background: #DCFCE7; color: #14532D; border-color: #86EFAC; }}
    .state-validation {{ background: #FEF3C7; color: #78350F; border-color: #FCD34D; }}
    .state-denied {{ background: #FEE2E2; color: #7F1D1D; border-color: #FCA5A5; }}
    .state-error {{ background: #FEF2F2; color: #991B1B; border-color: #F87171; }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header role="banner">
    <h1>Harborlight — UI/UX &amp; Accessibility</h1>
    <nav aria-label="Quick return">
      <a href="/">Back to Workspace</a>
    </nav>
  </header>
  <main id="main-content" tabindex="-1">
    <section class="card" aria-labelledby="nav-heading">
      <h2 id="nav-heading">Task-Based Navigation</h2>
      <p>Primary workflows organized for nontechnical pantry staff with zero dead links.</p>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Task Area</th><th>Primary Route</th><th>Purpose</th><th>Roles</th></tr>
          </thead>
          <tbody>{nav_rows}</tbody>
        </table>
      </div>
    </section>
    <section class="card" aria-labelledby="states-heading">
      <h2 id="states-heading">Standardized UI States</h2>
      <div class="state-grid" aria-live="polite">{state_cards}</div>
    </section>
    <section class="card" aria-labelledby="limits-heading">
      <h2 id="limits-heading">Known Accessibility Limitations</h2>
      <ul>{limitations_items}</ul>
    </section>
  </main>
</body>
</html>"""


@router.get("/navigation")
def get_task_navigation() -> dict[str, Any]:
    """Return the canonical task-based navigation manifest and UI state contract."""
    return {
        "navigation": TASK_NAVIGATION,
        "ui_states": UI_STATE_CONTRACT,
        "supported_viewports": {
            "laptop": ">=1024px",
            "tablet": "768px-1023px",
            "phone": "<=767px",
        },
    }


@router.get("/accessibility-audit")
def get_accessibility_audit() -> dict[str, Any]:
    """Run deterministic WCAG 2.1 AA smoke checks on core static and UI screens."""
    documents: list[tuple[str, str]] = []
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        documents.append(("/", index_path.read_text(encoding="utf-8")))
    intake_path = STATIC_DIR / "intake.html"
    if intake_path.exists():
        documents.append(("/intake/{org_slug}", intake_path.read_text(encoding="utf-8")))
    documents.append(("/accessibility", _accessibility_html()))

    results = [audit_html_document(route, html) for route, html in documents]
    passed_count = sum(1 for r in results if r["passed"])
    return {
        "standard": "WCAG 2.1 AA (automated smoke baseline)",
        "screens_checked": len(results),
        "screens_passed": passed_count,
        "all_passed": passed_count == len(results),
        "results": results,
        "known_limitations": KNOWN_ACCESSIBILITY_LIMITATIONS,
    }


@ui_router.get("/accessibility", response_class=HTMLResponse)
def accessibility_workspace() -> HTMLResponse:
    """Serve the accessible UI/UX & Accessibility status page."""
    return HTMLResponse(_accessibility_html())
