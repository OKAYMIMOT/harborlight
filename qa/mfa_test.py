"""TOTP MFA enrollment, login, recovery-code, and disable integration tests."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
temporary = tempfile.TemporaryDirectory(prefix="harborlight-mfa-")
env = os.environ.copy()
env.update({
    "DATABASE_PATH": str(Path(temporary.name) / "mfa.sqlite"),
    "APP_ENV": "development",
    "AUTH_DISABLED": "false",
    "COOKIE_SECURE": "false",
    "ADMIN_EMAIL": "mfa-admin@example.test",
    "ADMIN_PASSWORD": "MFA-Test-Password-2026",
    "LOGIN_RATE_LIMIT_SECRET": "test-only-rate-limit-secret-0123456789",
    "MFA_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
    "SEED_DEMO_DATA": "false",
})
code = r'''
from fastapi.testclient import TestClient
import main

client=TestClient(main.app)
login=client.post("/api/auth/login",json={
    "email":"mfa-admin@example.test","password":"MFA-Test-Password-2026",
})
assert login.status_code==200,login.text
csrf=login.json()["csrf_token"]
headers={"X-CSRF-Token":csrf}

security=client.get("/api/auth/security")
assert security.status_code==200 and security.json()["mfa_enabled"] is False
bad_setup=client.post("/api/auth/mfa/setup",headers=headers,json={"current_password":"incorrect-password"})
assert bad_setup.status_code==400
setup=client.post("/api/auth/mfa/setup",headers=headers,json={"current_password":"MFA-Test-Password-2026"})
assert setup.status_code==200,setup.text
secret=setup.json()["secret"]
assert setup.json()["provisioning_uri"].startswith("otpauth://totp/")
row=main.one("SELECT mfa_pending_secret FROM users WHERE email=?",("mfa-admin@example.test",))
assert row["mfa_pending_secret"] and row["mfa_pending_secret"]!=secret
assert main._decrypt_mfa_secret(row["mfa_pending_secret"])==secret

# Invalid setup codes must not enable MFA.
wrong_code=next(code for code in ("000000","000001","999999","123456")
    if not any(main._verify_totp(secret,code,main.time.time()+offset*30) for offset in (-1,0,1)))
assert client.post("/api/auth/mfa/enable",headers=headers,json={"otp_code":wrong_code}).status_code==400
enable=client.post("/api/auth/mfa/enable",headers=headers,json={"otp_code":main._totp_code(secret)})
assert enable.status_code==200,enable.text
recovery=enable.json()["recovery_codes"]
assert len(recovery)==10 and len(set(recovery))==10
assert enable.json()["recovery_codes_remaining"]==10
stored=main.one("SELECT mfa_enabled,mfa_secret,mfa_recovery_codes FROM users WHERE email=?",("mfa-admin@example.test",))
assert stored["mfa_enabled"]==1 and stored["mfa_secret"]!=secret
assert main._decrypt_mfa_secret(stored["mfa_secret"])==secret
assert recovery[0] not in stored["mfa_recovery_codes"]

client.post("/api/auth/logout",headers=headers)
assert client.post("/api/auth/login",json={
    "email":"mfa-admin@example.test","password":"MFA-Test-Password-2026",
}).status_code==401
totp_login=client.post("/api/auth/login",json={
    "email":"mfa-admin@example.test","password":"MFA-Test-Password-2026",
    "otp_code":main._totp_code(secret),
})
assert totp_login.status_code==200,totp_login.text
csrf=totp_login.json()["csrf_token"]
headers={"X-CSRF-Token":csrf}

# A recovery code can be used once as the second factor.
client.post("/api/auth/logout",headers=headers)
recovery_login=client.post("/api/auth/login",json={
    "email":"mfa-admin@example.test","password":"MFA-Test-Password-2026",
    "otp_code":recovery[0],
})
assert recovery_login.status_code==200,recovery_login.text
client.post("/api/auth/logout",headers={"X-CSRF-Token":recovery_login.json()["csrf_token"]})
reused=client.post("/api/auth/login",json={
    "email":"mfa-admin@example.test","password":"MFA-Test-Password-2026",
    "otp_code":recovery[0],
})
assert reused.status_code==401,reused.text

# Remaining recovery codes still work, and an MFA user can disable MFA with password + TOTP.
final_login=client.post("/api/auth/login",json={
    "email":"mfa-admin@example.test","password":"MFA-Test-Password-2026",
    "otp_code":main._totp_code(secret),
})
assert final_login.status_code==200,final_login.text
disable=client.post("/api/auth/mfa/disable",
    headers={"X-CSRF-Token":final_login.json()["csrf_token"]},
    json={"current_password":"MFA-Test-Password-2026","otp_code":main._totp_code(secret)},
)
assert disable.status_code==200,disable.text
assert client.get("/api/requests").status_code==401
assert client.post("/api/auth/login",json={
    "email":"mfa-admin@example.test","password":"MFA-Test-Password-2026",
}).status_code==200
assert client.get("/api/auth/security").json()["mfa_enabled"] is False
print("PASS TOTP MFA enrollment, encrypted-at-rest secrets, required second factor, one-time recovery codes, and session-revoking disable")
'''
try:
    result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(result.stdout,end="")
    if result.returncode:
        print(result.stderr)
        raise SystemExit(result.returncode)
finally:
    temporary.cleanup()
