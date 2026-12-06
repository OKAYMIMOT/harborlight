"""TOTP MFA enrollment, challenge, encrypted-secret, and one-time recovery tests."""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-mfa-"))
env=os.environ.copy()
env.update({
 "DATABASE_PATH":str(td/"mfa.db"),
 "APP_ENV":"development",
 "AUTH_DISABLED":"false",
 "COOKIE_SECURE":"false",
 "ADMIN_EMAIL":"mfa-admin@test.local",
 "ADMIN_PASSWORD":"MFA-Test-Admin-Password-2026",
 "SEED_DEMO_DATA":"false",
 "MFA_ENCRYPTION_KEY":"MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
})
code=r'''
from fastapi.testclient import TestClient
import main,sqlite3,json
client=TestClient(main.app)
def login(extra=None):
    return client.post("/api/auth/login",json={"email":"mfa-admin@test.local","password":"MFA-Test-Admin-Password-2026",**(extra or {})})
first=login()
assert first.status_code==200,first.text
csrf=first.json()["csrf_token"]
headers={"X-CSRF-Token":csrf}
setup=client.post("/api/auth/mfa/setup",headers=headers,json={"password":"MFA-Test-Admin-Password-2026"})
assert setup.status_code==200,setup.text
secret=setup.json()["secret"]
stored=main.one("SELECT mfa_secret,mfa_enabled FROM users WHERE email=?",("mfa-admin@test.local",))
assert stored["mfa_secret"]!=secret and stored["mfa_enabled"]==0
assert main._decrypt_mfa_secret(stored["mfa_secret"])==secret
confirm=client.post("/api/auth/mfa/confirm",headers=headers,json={"totp_code":main._totp_code(secret)})
assert confirm.status_code==200,confirm.text
codes=confirm.json()["recovery_codes"]
assert len(codes)==10 and len(set(codes))==10
assert main.one("SELECT mfa_enabled FROM users WHERE email=?",("mfa-admin@test.local",))["mfa_enabled"]==1
client.post("/api/auth/logout",headers=headers,json={})
challenge=login()
assert challenge.status_code==200 and challenge.json().get("mfa_required") is True
assert "hl_session" not in client.cookies
bad=login({"totp_code":"000000"})
assert bad.status_code==401,bad.text
auth_code=main._totp_code(secret)
valid=login({"totp_code":auth_code})
assert valid.status_code==200 and valid.json().get("mfa_enabled") is True,valid.text
client.post("/api/auth/logout",headers={"X-CSRF-Token":valid.json()["csrf_token"]},json={})
replayed_totp=login({"totp_code":auth_code})
assert replayed_totp.status_code==401,"A TOTP code was accepted more than once."
recovery=login({"totp_code":codes[0]})
assert recovery.status_code==200,recovery.text
client.post("/api/auth/logout",headers={"X-CSRF-Token":recovery.json()["csrf_token"]},json={})
replay=login({"totp_code":codes[0]})
assert replay.status_code==401,"A recovery code was accepted more than once."
print("PASS TOTP enrollment, encrypted secret storage, MFA login challenge, authenticator verification, and single-use recovery codes and TOTP replay prevention")
'''
try:
    result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(result.stdout,end="")
    if result.returncode:
        print(result.stderr)
        raise SystemExit(result.returncode)
finally:
    shutil.rmtree(td,ignore_errors=True)
