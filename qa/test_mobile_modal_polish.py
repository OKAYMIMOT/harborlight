"""Regression tests for canonical 40x40 square modal close button, mobile keyboard viewport,
and scenic background overscroll protection."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_canonical_square_modal_close_button_rules():
    graphite = (ROOT / "static" / "graphite.css").read_text(encoding="utf-8")
    styles = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")

    # Canonical 40x40 immutable square close button rule exists
    assert "html body dialog#modal > form[method=\"dialog\"] > button.close" in graphite
    assert "width: 40px !important;" in graphite
    assert "height: 40px !important;" in graphite
    assert "max-width: 40px !important;" in graphite
    assert "max-height: 40px !important;" in graphite
    assert "aspect-ratio: 1 / 1 !important;" in graphite

    # Both subpage and coarse-pointer 48px rules exclude .close
    assert "button:not(.hl-suggest-row):not(.close)" in graphite
    assert "#modal button:not([hidden]):not(.close)" in styles


def test_mobile_keyboard_viewport_and_scenic_overscroll_protection():
    index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    graphite = (ROOT / "static" / "graphite.css").read_text(encoding="utf-8")
    styles = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
    scenic_js = (ROOT / "static" / "scenic_backgrounds.js").read_text(encoding="utf-8")

    assert "interactive-widget=resizes-content" in index_html
    assert "syncMobileKeyboardViewport" in app_js
    assert "--hl-vvh" in app_js and "--hl-vv-top" in app_js
    assert "hl-kb-open" in app_js and "hl-kb-open" in graphite

    # Scenic background covers overscroll and html fallback is never white
    assert "min-height: calc(100lvh + 300px)" in styles
    assert "html.has-scenic-bg" in styles
    assert "overscroll-behavior-y: none" in styles
    assert 'document.documentElement.classList.add("has-scenic-bg")' in scenic_js


def test_ios_safari_full_bleed_scenic_background_no_bars():
    """Guard against iOS 26 Safari top/bottom solid bars and mid-toolbar image cutoffs."""
    graphite = (ROOT / "static" / "graphite.css").read_text(encoding="utf-8")
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    scenic_js = (ROOT / "static" / "scenic_backgrounds.js").read_text(encoding="utf-8")
    index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    manifest = (ROOT / "static" / "manifest.json").read_text(encoding="utf-8")

    # Never hardcode dark charcoal #222226 over dynamic scenic theme-color
    assert 'setAttribute("content","#222226")' not in app_js
    assert '"#222226"' not in manifest

    # Viewport covers safe areas and standalone status bar is translucent
    assert "viewport-fit=cover" in index_html
    assert 'name="apple-mobile-web-app-status-bar-style" content="black-translucent"' in index_html

    # .hl-scenic-bg extends past top status bar and bottom Liquid Glass toolbar without translateZ(0) clipping
    assert "top: -160px !important;" in graphite
    assert "bottom: -260px !important;" in graphite
    assert "min-height: calc(100lvh + 420px) !important;" in graphite
    assert "height: 100lvh !important;" not in graphite
    assert "min-height: calc(100lvh + 100px) !important;" in graphite
    assert "body.has-scenic-bg .auth-backdrop{background:transparent!important;" in graphite

    # Root canvas syncs both html and body and replaces theme-color meta on scene changes
    assert "applyRootCanvasStyle" in scenic_js
    assert "syncChromeColor" in scenic_js
    assert "document.body" in scenic_js
