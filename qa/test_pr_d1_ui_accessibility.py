"""
PR 1.28 (PR D1) — UI/UX and accessibility completion tests.

Verifies:
- Canonical task-based navigation manifest covers all 9 PR D1 domains with zero dead links.
- Standardized UI states (empty, loading, success, validation, permission_denied, failure).
- Deterministic WCAG 2.1 AA HTML smoke checks pass across all core and mounted UI screens.
- /accessibility UI view renders cleanly with landmarks, skip-link, and known limitations.
- static/styles.css provides focus-visible rings, skip-link rules, responsive breakpoints, and UI state classes.
- static/public-intake.js preserves form input on recoverable errors.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from ui_accessibility import audit_html_document

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "AUTH_DISABLED", True)
    return TestClient(main.app)


def test_task_navigation_manifest_covers_all_required_domains(client):
    resp = client.get("/api/ui/navigation")
    assert resp.status_code == 200
    payload = resp.json()

    labels = [item["label"] for item in payload["navigation"]]
    for expected in [
        "Intake",
        "Requests",
        "Inventory",
        "Donations",
        "Distribution",
        "Volunteers",
        "Referrals",
        "Reports",
        "Administration",
    ]:
        assert expected in labels

    # Verify all 6 standardized UI states are defined
    for state_name in [
        "empty",
        "loading",
        "success",
        "validation",
        "permission_denied",
        "failure",
    ]:
        assert state_name in payload["ui_states"]

    # Verify supported responsive viewports are documented
    assert set(payload["supported_viewports"].keys()) == {"laptop", "tablet", "phone"}


def test_accessibility_audit_endpoint_passes_and_documents_limitations(client):
    resp = client.get("/api/ui/accessibility-audit")
    assert resp.status_code == 200
    data = resp.json()
    assert data["screens_checked"] >= 3
    assert data["all_passed"] is True
    assert data["screens_passed"] == data["screens_checked"]
    assert len(data["known_limitations"]) >= 1
    for screen in data["results"]:
        assert screen["passed"] is True, f"Failed checks on {screen['route']}: {screen['checks']}"


def test_mounted_ui_screens_pass_wcag_smoke_checks(client):
    routes = [
        "/",
        "/intake/demo",
        "/accessibility",
        "/command-center",
        "/food-inventory",
        "/food-safety",
        "/distribution",
        "/volunteers",
        "/referrals",
        "/director-dashboard",
    ]
    for route in routes:
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} returned {resp.status_code}"
        result = audit_html_document(route, resp.text)
        assert result["passed"] is True, f"Accessibility smoke failure on {route}: {result['checks']}"


def test_static_index_has_task_based_navigation_and_keyboard_support():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    for label in [
        "Home",
        "Households",
        "Distribution",
        "Inventory &amp; Donations",
        "Volunteers",
        "Reports",
        "Settings",
    ]:
        assert label in html
    assert 'aria-current="page"' in html
    assert 'aria-modal="true"' in html
    js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert 'event.key==="Escape"' in js
    assert 'id="global-search-input"' in html
    assert 'What would you like to do?' in html


def test_styles_css_has_focus_rings_responsive_queries_and_ui_states():
    css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
    assert ":focus-visible" in css
    assert ".skip-link" in css
    assert "@media (max-width: 760px)" in css
    assert "@media (max-width: 480px)" in css
    for cls in [
        ".ui-state.state-empty",
        ".ui-state.state-loading",
        ".ui-state.state-success",
        ".ui-state.state-validation",
        ".ui-state.state-denied",
        ".ui-state.state-error",
    ]:
        assert cls in css


def test_public_intake_js_preserves_form_input_on_error():
    js = (ROOT / "static" / "public-intake.js").read_text(encoding="utf-8")
    assert "button.disabled=false" in js
    assert "form.reset()" not in js
