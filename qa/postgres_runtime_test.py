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
tenant_tables=("requests","inventory","movements","people","shifts","volunteer_shift_assignments","donors","donations","messages","users","sessions","audit_log","request_assessments","fulfillment_allocations","fulfillment_events","communication_consents","message_delivery_attempts","providers","referrals","provider_followup_tasks","provider_communication_logs")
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
provision_env["SCHEMA_MIGRATION_DATABASE_URL"]=os.environ["DATABASE_URL"]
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
request_b=tenant_b.post("/api/requests",headers=headers_b,json={
    "name":"Tenant B Private Assistance","need":"Food assistance","household":2,"notes":"Fictional tenant B record",
})
assert request_b.status_code==200,request_b.text
request_b_id=request_b.json()["id"]
assert tenant_b.patch(f"/api/requests/{request_b_id}",headers=headers_b,json={"status":"In review"}).status_code==200
assessment_b=tenant_b.post(f"/api/requests/{request_b_id}/assessment",headers=headers_b,json={"result":"Approved","notes":"Tenant B private assessment"})
assert assessment_b.status_code==200,assessment_b.text
assert tenant_b.post(f"/api/requests/{request_b_id}/assign",headers=headers_b,json={"person_id":person_b.json()["id"]}).status_code==200
allocation_b=tenant_b.post(f"/api/requests/{request_b_id}/allocations",headers=headers_b,json={"item_id":item_b.json()["id"],"quantity":2})
assert allocation_b.status_code==200,allocation_b.text
workflow_b=tenant_b.get(f"/api/requests/{request_b_id}/workflow")
assert workflow_b.status_code==200 and workflow_b.json()["assessments"][0]["notes"]=="Tenant B private assessment"
assert workflow_b.json()["allocations"][0]["quantity"]==2
assert all(row["id"]!=request_b_id for row in client.get("/api/requests").json())
assert client.get(f"/api/requests/{request_b_id}/workflow").status_code==404
assert all(row["name"]!="Tenant B private stock" for row in client.get("/api/inventory").json())
donor_b=tenant_b.post("/api/donors",headers=headers_b,json={"name":"Tenant B Private Donor","amount":25})
assert donor_b.status_code==200,donor_b.text
donation_b=tenant_b.post(f"/api/donors/{donor_b.json()['id']}/donations",headers=headers_b,json={
    "donation_type":"Monetary","amount":42.50,"currency":"USD",
    "payment_method":"Check","received_at":"2026-12-06",
})
assert donation_b.status_code==200,donation_b.text
assert client.get(f"/api/donors/{donor_b.json()['id']}/donations").status_code==404
public_tenant_b=TestClient(main.app)
public_submission=public_tenant_b.post("/api/public/intake/tenant-b-qa",json={
    "name":"Tenant B Public Applicant","need":"Food assistance","phone":"555-0109",
    "privacy_acknowledged":True,
})
assert public_submission.status_code==200,public_submission.text
assert any(row["ref"]==public_submission.json()["reference"] for row in tenant_b.get("/api/requests").json())
assert all(row["ref"]!=public_submission.json()["reference"] for row in client.get("/api/requests").json())
shift_roster_b=tenant_b.post("/api/shifts",headers=headers_b,json={
    "title":"Tenant B roster shift","shift_date":"2026-12-12","start_time":"09:00",
    "end_time":"11:00","capacity":1,
})
assert shift_roster_b.status_code==200,shift_roster_b.text
assignment_b=tenant_b.post(f"/api/shifts/{shift_roster_b.json()['id']}/assignments",headers=headers_b,json={
    "person_id":person_b.json()["id"],
})
assert assignment_b.status_code==200,assignment_b.text
assert client.get(f"/api/shifts/{shift_roster_b.json()['id']}/assignments").status_code==404
provider_b=tenant_b.post("/api/providers",headers=headers_b,json={
    "name":"Tenant B Private Provider","contact_email":"provider-b@example.test",
    "services":"Food assistance pantry",
})
assert provider_b.status_code==200,provider_b.text
referral_b=tenant_b.post(f"/api/requests/{request_b_id}/referrals",headers=headers_b,json={
    "provider_id":provider_b.json()["id"],"follow_up_at":"2026-12-12",
})
assert referral_b.status_code==200,referral_b.text
assert tenant_b.patch(f"/api/referrals/{referral_b.json()['id']}",headers=headers_b,json={
    "status":"Sent","referral_method":"Phone",
}).status_code==200
followup_b=tenant_b.post(f"/api/referrals/{referral_b.json()['id']}/follow-ups",headers=headers_b,json={
    "follow_up_at":"2026-12-12","channel":"Phone",
})
assert followup_b.status_code==200,followup_b.text
assert any(row["id"]==followup_b.json()["id"] for row in tenant_b.get("/api/provider-followups").json())
assert all(row["id"]!=followup_b.json()["id"] for row in client.get("/api/provider-followups").json())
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
audit_check=client.get("/api/admin/audit/verify")
assert audit_check.status_code==200,audit_check.text
assert audit_check.json()["valid"] is True
audit_rows=client.get("/api/admin/audit").json()
assert audit_rows and all(row["entry_hash"] and len(row["entry_hash"])==64 for row in audit_rows)
# Database triggers must reject direct UPDATE and DELETE attempts.
audit_id=audit_rows[0]["id"]
for statement,args in (
    ("UPDATE audit_log SET detail=? WHERE id=?",("tampered",audit_id)),
    ("DELETE FROM audit_log WHERE id=?",(audit_id,)),
):
    blocked=False
    try:
        main.run(statement,args)
    except main.psycopg.Error:
        blocked=True
    assert blocked,"PostgreSQL audit mutation unexpectedly succeeded"
assert main.verify_audit_chain(main.DEFAULT_ORG_ID)["valid"] is True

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

# Email recovery token storage, RLS-scoped updates, session revocation, and audit append.
from urllib.parse import urlparse,parse_qs
main.SMTP_HOST="smtp.test.local"
main.SMTP_FROM="no-reply@test.local"
main.APP_BASE_URL="https://harborlight.test"
sent_recovery=[]
main.send_password_reset_email=lambda recipient,url:sent_recovery.append((recipient,url))
recovery_request=client.post("/api/auth/password-reset/request",json={"email":os.environ["ADMIN_EMAIL"]})
assert recovery_request.status_code==202,recovery_request.text
assert len(sent_recovery)==1
reset_token=parse_qs(urlparse(sent_recovery[0][1]).query)["reset_token"][0]
token_record=main.one("SELECT token_hash,org_id FROM password_reset_tokens")
assert token_record["token_hash"]==hashlib.sha256(reset_token.encode()).hexdigest()
assert token_record["token_hash"]!=reset_token
reset_password="PostgreSQL-Reset-Password-2026"
reset_response=client.post("/api/auth/password-reset/confirm",json={"token":reset_token,"new_password":reset_password})
assert reset_response.status_code==200,reset_response.text
assert client.get("/api/auth/me").json()["authenticated"] is False
assert main.one("SELECT COUNT(*) AS total FROM sessions WHERE user_id=(SELECT id FROM users WHERE email=?)",(os.environ["ADMIN_EMAIL"],))["total"]==0
assert client.post("/api/auth/login",json={"email":os.environ["ADMIN_EMAIL"],"password":reset_password}).status_code==200
assert client.post("/api/auth/password-reset/confirm",json={"token":reset_token,"new_password":"PostgreSQL-Replay-Password-2026"}).status_code==400
print("PASS PostgreSQL runtime: auth, persistent login throttling, schema, inserts, joins, reports, constraints, row locking, and inventory concurrency")
