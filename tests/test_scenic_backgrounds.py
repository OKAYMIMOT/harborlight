"""Static asset, manifest, and HTML/CSS contract tests for Big Bear scenic backgrounds."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BG_DIR = ROOT / "static" / "backgrounds"


def test_five_webp_assets_and_manifest_contract():
    manifest_path = BG_DIR / "manifest.json"
    assert manifest_path.exists(), "manifest.json missing"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["intervalMs"] == 3600000
    scenes = manifest["scenes"]
    assert len(scenes) == 5

    expected_files = [
        "01-big-bear-mountain-view.webp",
        "02-forest-calm.webp",
        "03-sunrise-serenity.webp",
        "04-winter-wonderland.webp",
        "05-nature-accent.webp",
    ]
    for scene, fname in zip(scenes, expected_files):
        assert scene["id"]
        assert scene["label"]
        assert scene["assetUrl"] == f"/static/backgrounds/{fname}"
        assert scene["focalPosition"]
        assert scene["provenance"]
        asset_file = BG_DIR / fname
        assert asset_file.exists(), f"Missing asset {fname}"
        assert asset_file.stat().st_size <= 500 * 1024, f"{fname} exceeds 500 KB"


def test_scenic_html_css_and_controller_contract():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="hl-scenic-bg"' in html
    assert 'aria-hidden="true"' in html
    assert "scenic_backgrounds.js" in html

    css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
    assert "pointer-events: none;" in css
    assert "prefers-reduced-motion: reduce" in css
    assert "forced-colors: active" in css
    assert "rgba(255, 255, 255, 0.32)" in css

    js = (ROOT / "static" / "scenic_backgrounds.js").read_text(encoding="utf-8")
    assert "3600000" in js
    assert "visibilitychange" in js
    assert "isWorkflowBusy" in js
