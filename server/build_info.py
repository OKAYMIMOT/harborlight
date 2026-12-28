"""Build version, commit SHA, and pilot-mode metadata provider."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _build_metadata() -> dict:
    version = "dev"
    try:
        vfile = ROOT / "VERSION"
        if vfile.exists():
            version = vfile.read_text(encoding="utf-8").strip() or "dev"
    except Exception:
        pass
    sha = os.getenv("HARBORLIGHT_BUILD_SHA", "").strip()
    if not sha:
        try:
            head = ROOT / ".git" / "HEAD"
            if head.exists():
                raw = head.read_text(encoding="utf-8").strip()
                if raw.startswith("ref:"):
                    ref_path = ROOT / ".git" / raw.split(" ", 1)[1].strip()
                    if ref_path.exists():
                        sha = ref_path.read_text(encoding="utf-8").strip()
                else:
                    sha = raw
        except Exception:
            pass
    short_sha = sha[:7] if sha else "dev"
    pilot_mode = os.getenv("PILOT_MODE", "true").strip().lower() != "false"
    return {
        "version": version,
        "commit_sha": short_sha,
        "release_sha": sha or None,
        "pilot_mode": pilot_mode,
        "pilot_banner": "PILOT MODE — Fictional Data Only. Do not enter real beneficiary or donor data.",
    }
