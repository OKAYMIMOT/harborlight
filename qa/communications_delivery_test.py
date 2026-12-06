"""Consent-gated outbound email tests with a mocked SMTP transport."""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-comms-"))
env=os.environ.copy()
env.update({
 "DATABASE_PATH":str(td/"communications.db"),
 "APP_ENV":"development",
 "AUTH_DISABLED":"false",
 "COOKIE_SECURE":"false",
 "ADMIN_EMAIL":"communications-admin@test.local",
 "ADMIN_PASSWORD":"Communications-Test-Password-2026",
 "SEED_DEMO_DATA":"false",
 "OUTBOUND_EMAIL_ENABLED":"true",
 "SMTP_HOST":"smtp.test.local",
 "SMTP_PORT":"2525",
 "SMTP_FROM":"Harborlight <noreply@example.test>",
 "SMTP_USE_SSL":"false",
 "SMTP_TIMEOUT_SECONDS":"5",
})
code=r'''
from fastapi.testclient import TestClient
import main

class FakeSMTP:
    sent=[]
    fail=False
    def __init__(self,*args,**kwargs):pass
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def ehlo(self):return (250,b"ok")
    def starttls(self,**kwargs):return (220,b"ready")
    def login(self,*args):return (235,b"ok")
    def send_message(self,message):
        FakeSMTP.sent.append(message)
        if FakeSMTP.fail:raise RuntimeError("mock SMTP failure")
        return {}

main.smtplib.SMTP=FakeSMTP
client=TestClient(main.app)
login=client.post("/api/auth/login",json={"email":"communications-admin@test.local","password":"Communications-Test-Password-2026"})
assert login.status_code==200,login.text
headers={"X-CSRF-Token":login.json()["csrf_token"]}

def draft(recipient,subject):
    r=client.post("/api/messages/drafts",headers=headers,json={
        "kind":"Email","recipient":recipient,"subject":subject,"body":"Fictional test message only."
    })
    assert r.status_code==200,r.text
    mid=r.json()["id"]
    approved=client.post(f"/api/messages/{mid}/approve",headers=headers,json={"approved_by":"spoofed-approver@example.invalid"})
    assert approved.status_code==200,approved.text
    assert approved.json()["approved_by"]=="communications-admin@test.local",approved.json()
    return mid

first=draft("person@example.test","Approved test email")
blocked=client.post(f"/api/messages/{first}/send",headers=headers,json={})
assert blocked.status_code==409,blocked.text

unverified=client.post("/api/admin/communications/consent",headers=headers,json={
    "recipient":"person@example.test","channel":"email","status":"opted_in",
    "consent_source":"Fictional QA record","verified":False
})
assert unverified.status_code==400,unverified.text

opt_in=client.post("/api/admin/communications/consent",headers=headers,json={
    "recipient":"person@example.test","channel":"email","status":"opted_in",
    "consent_source":"Fictional signed preference form","verified":True
})
assert opt_in.status_code==200,opt_in.text
assert "person@example.test" not in str(main.query("SELECT * FROM communication_consents"))

sent=client.post(f"/api/messages/{first}/send",headers=headers,json={})
assert sent.status_code==200,sent.text
assert sent.json()["status"]=="Accepted by SMTP"
assert sent.json()["delivery_confirmed"] is False
assert len(FakeSMTP.sent)==1
message_state=next(row for row in client.get("/api/messages",headers=headers).json() if row["id"]==first)
assert message_state["delivery_status"]=="Accepted",message_state
assert FakeSMTP.sent[0]["To"]=="person@example.test"
assert client.post(f"/api/messages/{first}/send",headers=headers,json={}).status_code==409
attempt=main.one("SELECT status,recipient_hash,error_code FROM message_delivery_attempts WHERE message_id=?",(first,))
assert attempt["status"]=="Accepted"
assert attempt["recipient_hash"]==opt_in.json()["recipient_hash"]
assert "person@example.test" not in str(attempt)

second=draft("optout@example.test","Opt-out test")
opt_out=client.post("/api/admin/communications/consent",headers=headers,json={
    "recipient":"optout@example.test","channel":"email","status":"opted_out",
    "consent_source":"Fictional opt-out request","verified":False
})
assert opt_out.status_code==200,opt_out.text
blocked_optout=client.post(f"/api/messages/{second}/send",headers=headers,json={})
assert blocked_optout.status_code==409,blocked_optout.text

third=draft("disabled@example.test","Disabled send test")
client.post("/api/admin/communications/consent",headers=headers,json={
    "recipient":"disabled@example.test","channel":"email","status":"opted_in",
    "consent_source":"Fictional signed preference form","verified":True
})
main.OUTBOUND_EMAIL_ENABLED=False
disabled=client.post(f"/api/messages/{third}/send",headers=headers,json={})
assert disabled.status_code==503,disabled.text

fourth=draft("failure@example.test","Failed SMTP test")
client.post("/api/admin/communications/consent",headers=headers,json={
    "recipient":"failure@example.test","channel":"email","status":"opted_in",
    "consent_source":"Fictional signed preference form","verified":True
})
main.OUTBOUND_EMAIL_ENABLED=True
FakeSMTP.fail=True
failed=client.post(f"/api/messages/{fourth}/send",headers=headers,json={})
assert failed.status_code==502,failed.text
failed_attempt=main.one("SELECT status,error_code FROM message_delivery_attempts WHERE message_id=?",(fourth,))
assert failed_attempt=={"status":"Failed","error_code":"RuntimeError"},failed_attempt

invalid=client.post("/api/admin/communications/consent",headers=headers,json={
    "recipient":"not-an-email","channel":"email","status":"opted_out",
    "consent_source":"Fictional test","verified":False
})
assert invalid.status_code==400
assert main.verify_audit_chain(main.DEFAULT_ORG_ID)["valid"]
print("PASS verified opt-in gate, opt-out suppression, admin-only send, disabled-by-default control, SMTP acceptance semantics, duplicate prevention, failed-attempt logging, and recipient-hash-only consent storage")
'''
try:
 result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
 print(result.stdout,end="")
 if result.returncode:
  print(result.stderr);raise SystemExit(result.returncode)
finally:
 shutil.rmtree(td,ignore_errors=True)
