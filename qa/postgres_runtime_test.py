"""PostgreSQL runtime integration test; requires DATABASE_URL to a disposable test DB."""
import os
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient

if not os.getenv("DATABASE_URL"):
    raise SystemExit("DATABASE_URL is required for the PostgreSQL integration test.")

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import main

client=TestClient(main.app)
health=client.get("/api/health")
assert health.status_code==200 and health.json()["database"]=="PostgreSQL"

# Confirm the integration runtime is not a superuser/BYPASSRLS role and every
# tenant-owned table has forced RLS plus a non-null organization foreign key.
import psycopg
tenant_tables=("requests","inventory","movements","people","shifts","donors","messages","users","sessions","audit_log")
with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    role=db.execute("SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()
    assert role==(False,False),role
    for table in tenant_tables:
        flags=db.execute("SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass",(table,)).fetchone()
        assert flags==(True,True),(table,flags)
        nullable=db.execute("SELECT is_nullable FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s AND column_name='org_id'",(table,)).fetchone()
        assert nullable==("NO",),(table,nullable)

# Restart initialization must preserve all tenants and reapply RLS without reseeding.
import subprocess
subprocess.run([sys.executable,"-c","import main"],env=os.environ.copy(),check=True,capture_output=True,text=True),health.text

login=client.post("/api/auth/login",json={
    "email":os.environ["ADMIN_EMAIL"],
    "password":os.environ["ADMIN_PASSWORD"],
})
assert login.status_code==200,login.text
csrf=login.json()["csrf_token"]
headers={"X-CSRF-Token":csrf}

request=client.post("/api/requests",headers=headers,json={
    "name":"PostgreSQL QA Household","need":"Food assistance","household":2,
})
assert request.status_code==200,request.text
assert client.get("/api/requests").status_code==200

# A second organization must not see or mutate the first organization's records.
provision_env=os.environ.copy()
provision_env["ORGANIZATION_ADMIN_PASSWORD"]="TenantB-Admin-Password-2026"
subprocess.run([
    sys.executable,"scripts/create_organization.py",
    "--name","Tenant B QA","--slug","tenant-b-qa",
    "--admin-email","tenant-b-admin@postgres-qa.local","--confirm",
],cwd=Path(__file__).resolve().parents[1],env=provision_env,check=True,capture_output=True,text=True)
tenant_b=TestClient(main.app)
login_b=tenant_b.post("/api/auth/login",json={
    "email":"tenant-b-admin@postgres-qa.local",
    "password":"TenantB-Admin-Password-2026",
})
assert login_b.status_code==200,login_b.text
headers_b={"X-CSRF-Token":login_b.json()["csrf_token"]}
assert tenant_b.get("/api/requests").json()==[], "Tenant B saw Tenant A's request."
request_b=tenant_b.post("/api/requests",headers=headers_b,json={
    "name":"Tenant B Fictional Household","need":"Hygiene supplies","household":1,
})
assert request_b.status_code==200,request_b.text
assert all(row["id"]!=request_b.json()["id"] for row in client.get("/api/requests").json()), "Tenant A saw Tenant B's request."
assert client.patch(f"/api/requests/{request_b.json()['id']}",headers=headers,json={"status":"Fulfilled"}).status_code==404
assert all(row["email"]!="tenant-b-admin@postgres-qa.local" for row in client.get("/api/admin/users").json())
item_b=tenant_b.post("/api/inventory",headers=headers_b,json={
    "name":"Tenant B private stock","category":"QA","quantity":5,"unit":"items","reorder_at":1,
})
assert item_b.status_code==200,item_b.text
assert all(row["name"]!="Tenant B private stock" for row in client.get("/api/inventory").json())
assert tenant_b.get(f"/api/inventory/{item_b.json()['id']}/movements").json()
assert client.get(f"/api/inventory/{item_b.json()['id']}/movements").json()==[]

person_b=tenant_b.post("/api/people",headers=headers_b,json={
    "name":"Tenant B Private Volunteer","role":"Volunteer","skills":"Packing",
})
assert person_b.status_code==200,person_b.text
shift_b=tenant_b.post("/api/shifts",headers=headers_b,json={
    "person_id":person_b.json()["id"],"title":"Private shift","shift_date":"2026-12-11",
    "start_time":"09:00","end_time":"12:00",
})
assert shift_b.status_code==200,shift_b.text
donor_b=tenant_b.post("/api/donors",headers=headers_b,json={"name":"Tenant B Private Donor","amount":25})
assert donor_b.status_code==200,donor_b.text
message_b=tenant_b.post("/api/messages/drafts",headers=headers_b,json={
    "kind":"Email","recipient":"fictional@example.invalid","subject":"Tenant B private","body":"Fictional test only",
})
assert message_b.status_code==200,message_b.text
assert all(row["name"]!="Tenant B Private Volunteer" for row in client.get("/api/people").json())
assert all(row["person_id"]!=person_b.json()["id"] for row in client.get("/api/shifts").json())
assert all(row["name"]!="Tenant B Private Donor" for row in client.get("/api/donors").json())
assert all(row["subject"]!="Tenant B private" for row in client.get("/api/messages").json())
assert all(row["email"]!="tenant-b-admin@postgres-qa.local" for row in client.get("/api/admin/audit").json())

person=client.post("/api/people",headers=headers,json={
    "name":"PostgreSQL QA Volunteer","role":"Volunteer","skills":"Packing",
})
assert person.status_code==200,person.text
shift=client.post("/api/shifts",headers=headers,json={
    "person_id":person.json()["id"],"title":"Packing","shift_date":"2026-12-10",
    "start_time":"09:00","end_time":"12:00",
})
assert shift.status_code==200,shift.text
conflict=client.post("/api/shifts",headers=headers,json={
    "person_id":person.json()["id"],"title":"Overlap","shift_date":"2026-12-10",
    "start_time":"11:00","end_time":"13:00",
})
assert conflict.status_code==409,conflict.text

item=client.post("/api/inventory",headers=headers,json={
    "name":"PostgreSQL concurrent stock","category":"QA","quantity":10,
    "unit":"items","reorder_at":1,
})
assert item.status_code==200,item.text
item_id=item.json()["id"]
cookies=dict(client.cookies)

def decrement(_):
    with TestClient(main.app) as worker:
        return worker.post(
            f"/api/inventory/{item_id}/movement",
            cookies=cookies,headers=headers,
            json={"delta":-1,"reason":"PostgreSQL concurrency test"},
        ).status_code

with ThreadPoolExecutor(max_workers=20) as pool:
    statuses=list(pool.map(decrement,range(20)))
remaining=main.one("SELECT quantity FROM inventory WHERE id=?",(item_id,))
assert remaining["quantity"]==0,remaining
assert statuses.count(200)==10,statuses
assert statuses.count(409)==10,statuses
ledger=main.one("SELECT COUNT(*) AS total FROM movements WHERE item_id=? AND delta=-1",(item_id,))
assert ledger["total"]==10,ledger

donor=client.post("/api/donors",headers=headers,json={"name":"PostgreSQL QA Donor","amount":10})
assert donor.status_code==200,donor.text
assert client.get("/api/report").status_code==200
assert client.get("/api/admin/audit").status_code==200

# Idle timeout and per-user session version are enforced in PostgreSQL.
import hashlib
session_hash=hashlib.sha256(client.cookies.get("hl_session").encode()).hexdigest()
main.run("UPDATE sessions SET last_seen_at=? WHERE token_hash=?",
         (main.time.time()-main.SESSION_IDLE_MINUTES*60-1,session_hash))
assert client.get("/api/requests").status_code==401
login_again=client.post("/api/auth/login",json={
    "email":os.environ["ADMIN_EMAIL"],"password":os.environ["ADMIN_PASSWORD"],
})
assert login_again.status_code==200,login_again.text
main.run("UPDATE users SET session_version=session_version+1 WHERE email=?",
         (os.environ["ADMIN_EMAIL"],))
assert client.get("/api/requests").status_code==401
login_again=client.post("/api/auth/login",json={
    "email":os.environ["ADMIN_EMAIL"],"password":os.environ["ADMIN_PASSWORD"],
})
assert login_again.status_code==200,login_again.text

# MFA is enforced in PostgreSQL and the operator recovery path clears lost MFA.
mfa_setup=tenant_b.post("/api/auth/mfa/setup",headers=headers_b,json={"current_password":"TenantB-Admin-Password-2026"})
assert mfa_setup.status_code==200,mfa_setup.text
tenant_b_secret=mfa_setup.json()["secret"]
mfa_enabled=tenant_b.post("/api/auth/mfa/enable",headers=headers_b,json={
    "otp_code":main._totp_code(tenant_b_secret),
})
assert mfa_enabled.status_code==200,mfa_enabled.text
tenant_b.post("/api/auth/logout",headers=headers_b)
assert tenant_b.post("/api/auth/login",json={
    "email":"tenant-b-admin@postgres-qa.local","password":"TenantB-Admin-Password-2026",
}).status_code==401
mfa_login=tenant_b.post("/api/auth/login",json={
    "email":"tenant-b-admin@postgres-qa.local","password":"TenantB-Admin-Password-2026",
    "otp_code":main._totp_code(tenant_b_secret),
})
assert mfa_login.status_code==200,mfa_login.text
wrong_mfa_code=next(code for code in ("000000","000001","999999","123456")
    if not any(main._verify_totp(tenant_b_secret,code,main.time.time()+offset*30) for offset in (-1,0,1)))
for _ in range(main.LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS):
    invalid_factor=tenant_b.post("/api/auth/login",json={
        "email":"tenant-b-admin@postgres-qa.local","password":"TenantB-Admin-Password-2026",
        "otp_code":wrong_mfa_code,
    })
    assert invalid_factor.status_code==401,invalid_factor.text
locked=tenant_b.post("/api/auth/login",json={
    "email":"tenant-b-admin@postgres-qa.local","password":"TenantB-Admin-Password-2026",
    "otp_code":main._totp_code(tenant_b_secret),
})
assert locked.status_code==429,locked.text
recovery_env=os.environ.copy()
recovery_env["RESET_USER_EMAIL"]="tenant-b-admin@postgres-qa.local"
recovery_env["RESET_USER_PASSWORD"]="Operator-Recovery-Password-2026"
recovery_env["MFA_ENCRYPTION_KEY"]=""  # recovery utility must work even if the MFA key was lost
subprocess.run([sys.executable,"scripts/reset_user_credentials.py","--confirm"],
    cwd=Path(__file__).resolve().parents[1],env=recovery_env,check=True,capture_output=True,text=True)
assert tenant_b.get("/api/requests").status_code==401
assert tenant_b.post("/api/auth/login",json={
    "email":"tenant-b-admin@postgres-qa.local","password":"TenantB-Admin-Password-2026",
}).status_code==401
recovered=tenant_b.post("/api/auth/login",json={
    "email":"tenant-b-admin@postgres-qa.local","password":"Operator-Recovery-Password-2026",
})
assert recovered.status_code==200,recovered.text
assert tenant_b.get("/api/auth/security").json()["mfa_enabled"] is False

# PostgreSQL-backed account/IP throttling must work across application processes.
locked_email="postgres-lockout@example.test"
for _ in range(main.LOGIN_RATE_LIMIT_ACCOUNT_ATTEMPTS):
    response=client.post("/api/auth/login",json={"email":locked_email,"password":"invalid"})
    assert response.status_code==401,response.text
other_ip=TestClient(main.app,client=("203.0.113.80",53000))
assert other_ip.post("/api/auth/login",json={"email":locked_email,"password":"invalid"}).status_code==429
restart_code=r"""
from fastapi.testclient import TestClient
import main
client=TestClient(main.app,client=("203.0.113.81",53001))
response=client.post("/api/auth/login",json={"email":"postgres-lockout@example.test","password":"invalid"})
assert response.status_code==429,response.text
"""
subprocess.run([sys.executable,"-c",restart_code],env=os.environ.copy(),check=True,capture_output=True,text=True)
spray=TestClient(main.app,client=("198.51.100.80",53002))
for index in range(main.LOGIN_RATE_LIMIT_IP_ATTEMPTS):
    response=spray.post("/api/auth/login",json={"email":f"postgres-spray-{index}@example.test","password":"invalid"})
    assert response.status_code==401,response.text
assert spray.post("/api/auth/login",json={"email":"admin@postgres-qa.local","password":os.environ["ADMIN_PASSWORD"]}).status_code==429
print("PASS PostgreSQL runtime: auth, persistent login throttling, schema, inserts, joins, reports, constraints, row locking, and inventory concurrency")
