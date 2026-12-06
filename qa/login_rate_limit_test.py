"""Persistent login throttling tests using an isolated SQLite database."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
temporary = tempfile.TemporaryDirectory(prefix="harborlight-login-limit-")
database = Path(temporary.name) / "rate-limits.sqlite"
env = os.environ.copy()
env.update({
    "DATABASE_PATH": str(database),
    "APP_ENV": "development",
    "AUTH_DISABLED": "false",
    "COOKIE_SECURE": "false",
    "ADMIN_EMAIL": "rate-limit-admin@example.test",
    "ADMIN_PASSWORD": "test-only-password-not-for-use",
    "LOGIN_RATE_LIMIT_SECRET": "test-only-rate-limit-secret-0123456789",
    "SEED_DEMO_DATA": "false",
})
code = r'''
import os
import subprocess
import sys
from fastapi.testclient import TestClient
import main

account = TestClient(main.app, client=("192.0.2.10", 51000))
for _ in range(main.LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS):
    response = account.post("/api/auth/login", json={"email":"locked@example.test","password":"invalid"})
    assert response.status_code == 401, response.text
other_ip = TestClient(main.app, client=("192.0.2.11", 51001))
assert other_ip.post("/api/auth/login", json={"email":"locked@example.test","password":"invalid"}).status_code == 429

# A new process must observe the same database-backed account lock.
restart = r"""
from fastapi.testclient import TestClient
import main
client = TestClient(main.app, client=("192.0.2.12", 51002))
response = client.post("/api/auth/login", json={"email":"locked@example.test","password":"invalid"})
assert response.status_code == 429, response.text
"""
subprocess.run([sys.executable, "-c", restart], check=True, capture_output=True, text=True, env=os.environ.copy())

# A separate IP bucket limits password spraying across distinct account names.
spray = TestClient(main.app, client=("198.51.100.44", 52000))
for index in range(main.LOGIN_RATE_LIMIT_IP_ATTEMPTS):
    response = spray.post("/api/auth/login", json={"email":f"unknown-{index}@example.test","password":"invalid"})
    assert response.status_code == 401, response.text
assert spray.post("/api/auth/login", json={"email":"rate-limit-admin@example.test","password":os.environ["ADMIN_PASSWORD"]}).status_code == 429

with main.connect() as db:
    hashes = [row["bucket_hash"] for row in db.execute("SELECT bucket_hash FROM login_rate_limits").fetchall()]
assert hashes and all(len(value) == 64 and all(ch in "0123456789abcdef" for ch in value) for value in hashes)
print("PASS persistent account/IP login limits, cross-process enforcement, and hashed bucket identifiers")
'''
try:
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, text=True, capture_output=True)
    print(result.stdout, end="")
    if result.returncode:
        print(result.stderr)
        raise SystemExit(result.returncode)
finally:
    temporary.cleanup()
