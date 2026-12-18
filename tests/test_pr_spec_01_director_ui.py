"""PR SPEC-01 tests: Big Bear Director-First UI simplification and route compatibility."""

from pathlib import Path
import re

from fastapi.testclient import TestClient

from app.main import app


ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "static" / "index.html"
APP_JS = ROOT / "static" / "app.js"
STYLES_CSS = ROOT / "static" / "styles.css"
DESIGN_MD = ROOT / "DESIGN.md"


def test_simplified_primary_navigation():
    html = INDEX_HTML.read_text(encoding="utf-8")
    nav_match = re.search(r"<nav[^>]*>(.*?)</nav>", html, re.S)
    assert nav_match, "Primary <nav> element must exist"
    nav_html = nav_match.group(1)

    expected_links = [
        ('href="#home"', "Home"),
        ('href="#households"', "Households"),
        ('href="#distribution"', "Distribution"),
        ('href="#inventory"', "Inventory &amp; Donations"),
        ('href="#volunteers"', "Volunteers"),
        ('href="#reports"', "Reports"),
        ('href="#settings"', "Settings"),
    ]
    for href, label in expected_links:
        assert href in nav_html, f"Missing nav link {href}"
        assert label in nav_html, f"Missing nav label {label}"

    # Settings must remain admin-only and hidden by default
    assert 'data-view="settings" data-admin-only hidden' in nav_html

    # Exactly 7 primary navigation links
    link_count = len(re.findall(r"<a\s+href=", nav_html))
    assert link_count == 7, f"Expected 7 nav links, found {link_count}"

    # Deferred / enterprise clutter must not appear in primary navigation
    for removed in [
        "Command center",
        "External providers",
        "Package builder",
        "AI assistant",
        "Live monitoring",
        "Launch readiness",
        "Disaster recovery",
    ]:
        assert removed not in nav_html, f"Unexpected enterprise link in nav: {removed}"


def test_app_js_aliases_and_director_workflows():
    js = APP_JS.read_text(encoding="utf-8")

    # Backward-compatible deep link aliases preserved
    for alias in [
        'overview:"home"',
        'requests:"households"',
        'donors:"inventory"',
        'people:"volunteers"',
        'privacy:"settings"',
    ]:
        assert alias in js, f"Missing route alias {alias}"

    # Home dashboard: 3 today's activity metrics + 4 quick actions
    for marker in [
        "Households served today",
        "Individuals served today",
        "Distributions completed today",
        "Add Household",
        "Record Distribution",
        "Receive Donation",
        "View Inventory",
        "Needs Attention",
        "Today's Volunteer Schedule",
    ]:
        assert marker in js, f"Missing Home dashboard element: {marker}"

    # Core operational views present
    for view_check in [
        'if(view==="home")',
        'if(view==="households")',
        'if(view==="distribution")',
        'if(view==="inventory")',
        'if(view==="volunteers")',
        'if(view==="reports")',
        'if(view==="settings")',
    ]:
        assert view_check in js, f"Missing view handler: {view_check}"

    # Admin-only guard on settings
    assert 'if(view==="settings"&&currentUserRole!=="admin")' in js

    # Reports: distinct metrics and metric definitions
    for report_marker in [
        "Households served",
        "Individuals served",
        "Total visits",
        "Total distributions",
        "Export CSV",
        "Print Report",
        "Metric Definitions",
    ]:
        assert report_marker in js, f"Missing Reports element: {report_marker}"


def test_accessibility_typography_and_touch_targets():
    css = STYLES_CSS.read_text(encoding="utf-8")
    assert "font-size: 16px;" in css
    assert "min-height: 44px;" in css
    assert ".quick-action-btn" in css
    assert ".welcome-banner" in css
    assert ".attention-item" in css


def test_design_md_updated_for_pr_spec_01():
    design = DESIGN_MD.read_text(encoding="utf-8")
    assert "PR SPEC-01" in design
    assert "Big Bear Director-First Experience" in design


def test_app_mounts_routes_cleanly():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code in (200, 404)
    # Verify OpenAPI schema loads cleanly with mounted routes
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    assert len(openapi.json().get("paths", {})) > 0
