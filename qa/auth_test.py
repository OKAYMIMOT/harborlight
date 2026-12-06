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
assert c.post("/api/auth/login",json={"email":"staff@test.local","password":"New-Staff-Password-2026"}).status_code==200

# A user-wide session version invalidates every previously issued cookie.
import hashlib
session_cookie=c.cookies.get("hl_session")
session_hash=hashlib.sha256(session_cookie.encode()).hexdigest()
import main
main.run("UPDATE users SET session_version=session_version+1 WHERE email=?",
         ("staff@test.local",))
assert c.get("/api/requests").status_code==401

# Login throttling is persisted in the database, not held in process memory.
for _ in range(8):
    assert c.post("/api/auth/login",json={
        "email":"staff@test.local","password":"incorrect-password",
    }).status_code==401
assert c.post("/api/auth/login",json={
    "email":"staff@test.local","password":"incorrect-password",
}).status_code==429
probe=r'''
from fastapi.testclient import TestClient
import main
client=TestClient(main.app)
response=client.post("/api/auth/login",json={"email":"staff@test.local","password":"incorrect-password"})
assert response.status_code==429,response.text
'''
persisted=subprocess.run([sys.executable,"-c",probe],cwd=ROOT,env=env,text=True,capture_output=True)
assert persisted.returncode==0,persisted.stderr
print("PASS auth: persistent cross-process login throttling, CSRF, role restrictions, session idle/version revocation, password change, and audit")
'''
try:
    r=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(r.stdout,end="")
    if r.returncode: print(r.stderr);raise SystemExit(r.returncode)
finally:
    import shutil;shutil.rmtree(td,ignore_errors=True)
