"""Docker health check against the application's database readiness endpoint."""
from __future__ import annotations

import os
import urllib.error
import urllib.request


def main() -> int:
    port = os.getenv("PORT", "8000").strip()
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        return 1
    request = urllib.request.Request(
        f"http://127.0.0.1:{int(port)}/api/health/ready",
        headers={"Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return 0 if response.status == 200 else 1
    except (OSError, TimeoutError, urllib.error.URLError):
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
