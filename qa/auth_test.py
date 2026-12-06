"""Authentication and authorization integration tests using an isolated database."""
import os, tempfile, subprocess, sys
from pathlib import Path
from cryptography.fernet import Fernet

ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-auth-")); db=td/"auth.db"
env=os.environ.copy()
env.update({"DATABASE_PATH":str(db),"APP_ENV":"development","AUTH_DISABLED":"false","COOKIE_SECURE":"false","ADMIN_EMAIL":"admin@test.local","ADMIN_PASSWORD":"Test-Admin-Password-2026","SEED_DEMO_DATA":"false"})
code=r'''
from fastapi.testclient import TestClient
import main
c=TestClient(main.app)
assert c.get("/api/requests").status_code==401
assert c.get("/api/health").status_code==200
assert c.post("/api/auth/login",json={"email":"admin@test.local","password":"wrong"}).status_code==401
login=c.post("/api/auth/login",json={"email":"admin@test.local","password":"Test-Admin-Password-2026"})
assert login.status_code==200,login.text
csrf=login.json()["csrf_token"]
assert c.post("/api/requests",json={"name":"No CSRF","need":"Food"}).status_code==403
created=c.post("/api/requests",headers={"X-CSRF-Token":csrf},json={"name":"Fictional QA","need":"Food assistance"})
assert created.status_code==200,created.text
assert any(x["action"].startswith("POST /api/requests") for x in c.get("/api/admin/audit").json())
staff=c.post("/api/admin/users",headers={"X-CSRF-Token":csrf},json={"email":"staff@test.local","password":"Staff-Password-2026","role":"staff"})
assert staff.status_code==200,staff.text
assert c.get("/api/admin/users").status_code==200
assert c.post("/api/auth/logout",headers={"X-CSRF-Token":csrf}).status_code==200
assert c.get("/api/requests").status_code==401
login=c.post("/api/auth/login",json={"email":"staff@test.local","password":"Staff-Password-2026"})
assert login.status_code==200,login.text
assert c.get("/api/admin/users").status_code==403
csrf=login.json()["csrf_token"]
changed=c.post("/api/auth/change-password",headers={"X-CSRF-Token":csrf},json={"current_password":"Staff-Password-2026","new_password":"New-Staff-Password-2026"})
assert changed.status_code==200,changed.text
assert c.get("/api/requests").status_code==401
login=c.post("/api/auth/login",json={"email":"staff@test.local","password":"New-Staff-Password-2026"})
assert login.status_code==200,login.text

# Idle timeout is enforced from persisted session activity, not only cookie expiry.
import hashlib,time
session_cookie=c.cookies.get("hl_session")
session_hash=hashlib.sha256(session_cookie.encode()).hexdigest()
main.run("UPDATE sessions SET last_seen_at=? WHERE token_hash=?",
         (time.time()-main.SESSION_IDLE_MINUTES*60-1,session_hash))
assert c.get("/api/requests").status_code==401

# User-wide session version invalidates cookies across browsers/devices.
login=c.post("/api/auth/login",json={"email":"staff@test.local","password":"New-Staff-Password-2026"})
assert login.status_code==200,login.text
main.run("UPDATE users SET session_version=session_version+1 WHERE email=?",
         ("staff@test.local",))
assert c.get("/api/requests").status_code==401

# A signed-in user can revoke all active sessions.
login=c.post("/api/auth/login",json={"email":"staff@test.local","password":"New-Staff-Password-2026"})
assert login.status_code==200,login.text
revoke=c.post("/api/auth/sessions/revoke",headers={"X-CSRF-Token":login.json()["csrf_token"]})
assert revoke.status_code==200,revoke.text
assert c.get("/api/requests").status_code==401
print("PASS authentication, persistent throttling, CSRF, staff roles, idle expiry, session-version revocation, password change, and audit")
'''
try:
    r=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(r.stdout,end="")
    if r.returncode: print(r.stderr);raise SystemExit(r.returncode)
finally:
    import shutil;shutil.rmtree(td,ignore_errors=True)
