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
