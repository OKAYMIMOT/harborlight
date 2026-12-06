"""Docker health check against the application's database readiness endpoint."""
from __future__ import annotations

import http.client
import os


def main() -> int:
    port = os.getenv("PORT", "8000").strip()
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        return 1
    connection = http.client.HTTPConnection("127.0.0.1", int(port), timeout=3)
    try:
        connection.request(
            "GET",
            "/api/health/ready",
            headers={"Accept": "application/json"},
        )
        response = connection.getresponse()
        return 0 if response.status == 200 else 1
    except (OSError, http.client.HTTPException):
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
