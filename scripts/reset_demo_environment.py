#!/usr/bin/env python3
"""One-command reset script for the Harborlight Big Bear Demo Environment (PR 1.32 / PR D5).

Usage:
    HARBORLIGHT_DEMO_MODE=true python scripts/reset_demo_environment.py

Safety:
    Refuses to run in production (ENVIRONMENT=production / APP_ENV=production)
    or when HARBORLIGHT_DEMO_MODE is not explicitly enabled.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import HTTPException  # noqa: E402

import demo_environment  # noqa: E402


def main() -> int:
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__)
        return 0

    try:
        result = demo_environment.reset_demo_dataset()
    except HTTPException as exc:
        print(f"ERROR ({exc.status_code}): {exc.detail}", file=sys.stderr)
        return 2

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
