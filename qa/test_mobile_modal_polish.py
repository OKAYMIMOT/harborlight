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

    # Scenic background covers full viewport and html fallback is never white
    assert "min-height: 100lvh;" in styles
    assert "html.has-scenic-bg" in styles
    assert "overscroll-behavior-y: none" in styles
    assert 'document.documentElement.classList.add("has-scenic-bg")' in scenic_js


def test_ios_safari_full_bleed_scenic_background_no_bars():
    """Guard against iOS 26 Safari top/bottom solid bars, seams, and low-res blur regressions."""
    graphite = (ROOT / "static" / "graphite.css").read_text(encoding="utf-8")
    styles = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    scenic_js = (ROOT / "static" / "scenic_backgrounds.js").read_text(encoding="utf-8")
    index_html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    manifest = (ROOT / "static" / "manifest.json").read_text(encoding="utf-8")

    # Never hardcode dark charcoal #222226 over dynamic scenic theme-color
    assert 'setAttribute("content","#222226")' not in app_js
    assert '"#222226"' not in manifest
    assert 'name="theme-color"' in index_html

    # Viewport covers safe areas and standalone status bar is translucent
    assert "viewport-fit=cover" in index_html
    assert 'name="apple-mobile-web-app-status-bar-style" content="black-translucent"' in index_html

    # Desktop preserves the original silky high-res blur(12px) scale(1.06) on .hl-scenic-layer
    assert "filter: blur(12px);" in styles
    assert "filter: blur(12px) !important;" in graphite
    assert "transform: scale(1.06) !important;" in graphite

    # Never oversize .hl-scenic-bg with negative top/bottom offsets (causes seams on iOS Safari)
    assert "top: -160px !important;" not in graphite
    assert "bottom: -260px !important;" not in graphite
    assert "min-height: calc(100lvh + 420px) !important;" not in graphite

    # Mobile/touch uses ONE continuous <html> scenic canvas with full-bleed +100px coverage and native pull-to-refresh
    assert "display: none !important;" in graphite
    assert "min-height: calc(100lvh + 100px) !important;" in graphite
    assert "overscroll-behavior-y: none !important;" not in graphite
    assert "background-color: transparent !important;" in graphite
    assert "body.has-scenic-bg .auth-backdrop{background:transparent!important;" in graphite

    # Root canvas uses vertically mirrored mobileTileUrl with matching top & bottom edge feathers + repeat-y
    assert "applyRootCanvasStyle" in scenic_js
    assert "mobileTileUrl" in scenic_js
    assert "mobileFocalPosition" in scenic_js
    assert '"no-repeat, no-repeat, repeat-y"' in scenic_js
    assert "setThemeColorMeta" in scenic_js
    assert "syncChromeColor" in scenic_js
    assert "linear-gradient(to bottom," in scenic_js
    assert "linear-gradient(to top," in scenic_js
    assert 'root.style.setProperty("background-color", edgeColor, "important")' in scenic_js
    assert 'document.body.style.setProperty("background-color", "transparent", "important")' in scenic_js
    assert 'document.body.style.setProperty("background-image", "none", "important")' in scenic_js
