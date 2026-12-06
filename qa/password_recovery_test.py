"""Email-based password recovery: non-enumerating, expiring, single-use, session-revoking."""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-password-reset-"))
env=os.environ.copy()
env.update({
 "DATABASE_PATH":str(td/"recovery.db"),
 "APP_ENV":"development",
 "AUTH_DISABLED":"false",
 "COOKIE_SECURE":"false",
 "ADMIN_EMAIL":"recovery-admin@test.local",
 "ADMIN_PASSWORD":"Recovery-Test-Admin-Password-2026",
 "SEED_DEMO_DATA":"false",
 "SMTP_HOST":"smtp.test.local",
 "SMTP_FROM":"no-reply@test.local",
 "APP_BASE_URL":"https://harborlight.test",
})
code=r'''
from fastapi.testclient import TestClient
from urllib.parse import urlparse,parse_qs
import hashlib,main
client=TestClient(main.app)
sent=[]
main.send_password_reset_email=lambda recipient,url:sent.append((recipient,url))
email="recovery-admin@test.local"
old_password="Recovery-Test-Admin-Password-2026"
new_password="New-Recovery-Password-2026"
def login(password):
    return client.post("/api/auth/login",json={"email":email,"password":password})
first=login(old_password)
assert first.status_code==200,first.text
assert main.one("SELECT COUNT(*) AS n FROM sessions WHERE user_id=(SELECT id FROM users WHERE email=?)",(email,))["n"]==1
unknown=client.post("/api/auth/password-reset/request",json={"email":"nobody@test.local"})
known=client.post("/api/auth/password-reset/request",json={"email":email})
assert unknown.status_code==known.status_code==202
assert unknown.json()==known.json(),"Recovery request response reveals whether an account exists."
assert len(sent)==1 and sent[0][0]==email
token=parse_qs(urlparse(sent[0][1]).query)["reset_token"][0]
stored=main.one("SELECT token_hash,expires_at,used_at FROM password_reset_tokens")
assert stored["token_hash"]==hashlib.sha256(token.encode()).hexdigest()
assert token not in stored["token_hash"] and stored["used_at"] is None
weak=client.post("/api/auth/password-reset/confirm",json={"token":token,"new_password":"short"})
assert weak.status_code==400
reset=client.post("/api/auth/password-reset/confirm",json={"token":token,"new_password":new_password})
assert reset.status_code==200,reset.text
assert main.one("SELECT COUNT(*) AS n FROM sessions WHERE user_id=(SELECT id FROM users WHERE email=?)",(email,))["n"]==0
assert client.get("/api/auth/me").json()["authenticated"] is False
assert login(old_password).status_code==401
assert login(new_password).status_code==200
replay=client.post("/api/auth/password-reset/confirm",json={"token":token,"new_password":"Another-New-Password-2026"})
assert replay.status_code==400,"A recovery token was accepted more than once."
# A normal authenticated password change also invalidates outstanding reset links.
client.post("/api/auth/password-reset/request",json={"email":email})
pending_token=parse_qs(urlparse(sent[-1][1]).query)["reset_token"][0]
csrf=client.cookies.get("hl_csrf")
changed_password="Changed-Again-Password-2026"
change=client.post("/api/auth/change-password",headers={"X-CSRF-Token":csrf},json={"current_password":new_password,"new_password":changed_password})
assert change.status_code==200,change.text
pending_replay=client.post("/api/auth/password-reset/confirm",json={"token":pending_token,"new_password":"Pending-Replay-Password-2026"})
assert pending_replay.status_code==400,"A reset token survived a normal password change."
# Verify expiration is enforced independently of the UI link.
client.post("/api/auth/password-reset/request",json={"email":email})
expired_token=parse_qs(urlparse(sent[-1][1]).query)["reset_token"][0]
main.run("UPDATE password_reset_tokens SET expires_at=? WHERE token_hash=?",(0,hashlib.sha256(expired_token.encode()).hexdigest()))
expired=client.post("/api/auth/password-reset/confirm",json={"token":expired_token,"new_password":"Expired-Token-Password-2026"})
assert expired.status_code==400,"An expired recovery token was accepted."
# Three requests consume the per-account allowance; subsequent requests stay generic and do not send mail.
for _ in range(2):client.post("/api/auth/password-reset/request",json={"email":email})
before=len(sent)
limited=client.post("/api/auth/password-reset/request",json={"email":email})
assert limited.status_code==202 and limited.json()==known.json()
assert len(sent)==before,"Account throttling failed to stop repeated recovery email delivery."
print("PASS non-enumerating email recovery, hashed expiring single-use tokens, password change, session revocation, replay rejection, and throttling")
'''
try:
    result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(result.stdout,end="")
    if result.returncode:
        print(result.stderr);raise SystemExit(result.returncode)
finally:
    shutil.rmtree(td,ignore_errors=True)
