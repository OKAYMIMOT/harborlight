"""Cross-module Harborlight operations test using fictional records only.

Exercises anonymous public intake through staff review, resource fulfillment,
external provider referral and follow-up, donor gifts, and volunteer attendance.
"""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="harborlight-e2e-"))
env=os.environ.copy()
env.update({
    "DATABASE_PATH":str(td/"harborlight-e2e.db"),
    "APP_ENV":"development",
    "AUTH_DISABLED":"false",
    "COOKIE_SECURE":"false",
    "ADMIN_EMAIL":"e2e-admin@test.local",
    "ADMIN_PASSWORD":"Harborlight-E2E-Admin-Password-2026",
    "SEED_DEMO_DATA":"false",
})
code=r'''
from fastapi.testclient import TestClient
import main

staff=TestClient(main.app)
public=TestClient(main.app)
# Anonymous applicants can read the public form and submit, but cannot query staff APIs.
config=public.get("/api/public/intake/harborlight-default")
assert config.status_code==200,config.text
assert public.get("/intake/harborlight-default").status_code==200
assert public.get("/api/requests").status_code==401
submission=public.post("/api/public/intake/harborlight-default",json={
    "name":"Fictional E2E Applicant","need":"Food assistance","household":2,
    "email":"fictional-applicant@example.test","urgency":"Standard",
    "notes":"Fictional end-to-end test record.","privacy_acknowledged":True
})
assert submission.status_code==200,submission.text
reference=submission.json()["reference"]
assert "Fictional E2E Applicant" not in str(submission.json())
assert "fictional-applicant@example.test" not in str(submission.json())

login=staff.post("/api/auth/login",json={
    "email":"e2e-admin@test.local","password":"Harborlight-E2E-Admin-Password-2026"
})
assert login.status_code==200,login.text
headers={"X-CSRF-Token":login.json()["csrf_token"]}
case=next(x for x in staff.get("/api/requests").json() if x["ref"]==reference)
rid=case["id"]
assert case["status"]=="New"
assert staff.patch(f"/api/requests/{rid}",headers=headers,json={"status":"In review"}).status_code==200
assessment=staff.post(f"/api/requests/{rid}/assessment",headers=headers,json={
    "result":"Approved","notes":"Fictional QA review; eligibility manually verified."
})
assert assessment.status_code==200,assessment.text

# Staff assignment and inventory reservation feed the fulfillment workflow.
case_worker=staff.post("/api/people",headers=headers,json={
    "name":"Fictional E2E Case Worker","role":"Staff","skills":"Intake and distribution"
})
assert case_worker.status_code==200,case_worker.text
assigned=staff.post(f"/api/requests/{rid}/assign",headers=headers,json={"person_id":case_worker.json()["id"]})
assert assigned.status_code==200,assigned.text
stock=staff.post("/api/inventory",headers=headers,json={
    "name":"Fictional E2E food box","category":"Food","quantity":8,
    "unit":"boxes","reorder_at":1,"location":"QA shelf"
})
assert stock.status_code==200,stock.text
item_id=stock.json()["id"]
reservation=staff.post(f"/api/requests/{rid}/allocations",headers=headers,json={
    "item_id":item_id,"quantity":2
})
assert reservation.status_code==200,reservation.text

# Provider matching, referral, consent-safe email draft, and follow-up.
provider=staff.post("/api/providers",headers=headers,json={
    "name":"Fictional E2E Food Network","contact_name":"QA Contact",
    "contact_email":"provider@example.test","services":"Food assistance groceries pantry",
    "service_areas":"Fictional North District","eligibility":"Staff must verify current criteria."
})
assert provider.status_code==200,provider.text
matches=staff.get(f"/api/providers/match/{rid}")
assert matches.status_code==200 and matches.json()["matches"],matches.text
referral=staff.post(f"/api/requests/{rid}/referrals",headers=headers,json={
    "provider_id":provider.json()["id"],"follow_up_at":"2026-12-10",
    "notes":"Share minimum necessary information only after authorization."
})
assert referral.status_code==200,referral.text
refid=referral.json()["id"]
sent=staff.patch(f"/api/referrals/{refid}",headers=headers,json={
    "status":"Sent","referral_method":"Email"
})
assert sent.status_code==200,sent.text
accepted=staff.patch(f"/api/referrals/{refid}",headers=headers,json={"status":"Accepted"})
assert accepted.status_code==200,accepted.text
draft=staff.post(f"/api/referrals/{refid}/communications/draft",headers=headers,json={})
assert draft.status_code==200,draft.text
assert draft.json()["status"]=="Draft" and draft.json()["requires_consent_and_approval"] is True
messages=staff.get("/api/messages").json()
message=next(x for x in messages if x["id"]==draft.json()["message_id"])
assert message["status"]=="Draft"
assert "Fictional E2E Applicant" not in message["body"]
assert "fictional-applicant@example.test" not in message["body"]
followup=staff.post(f"/api/referrals/{refid}/follow-ups",headers=headers,json={
    "follow_up_at":"2026-12-10","channel":"Phone","notes":"Call provider to verify referral status."
})
assert followup.status_code==200,followup.text
completed_followup=staff.patch(f"/api/provider-followups/{followup.json()['id']}",headers=headers,json={
    "status":"Completed","outcome":"Provider confirmed referral was received."
})
assert completed_followup.status_code==200,completed_followup.text
referral_done=staff.patch(f"/api/referrals/{refid}",headers=headers,json={
    "status":"Completed","assistance_verified":True,
    "outcome_note":"Provider confirmed assistance was delivered to the fictional household."
})
assert referral_done.status_code==200,referral_done.text
history=staff.get(f"/api/referrals/{refid}/communications")
assert history.status_code==200 and history.json()

# Donor gift accounting and acknowledgement are recorded separately from payments.
donor=staff.post("/api/donors",headers=headers,json={
    "name":"Fictional E2E Donor","donor_type":"Individual","email":"donor@example.test"
})
assert donor.status_code==200,donor.text
gift=staff.post(f"/api/donors/{donor.json()['id']}/donations",headers=headers,json={
    "donation_type":"Monetary","amount":250.00,"currency":"USD",
    "payment_method":"Check","received_at":"2026-12-06",
    "restricted_purpose":"Food pantry","notes":"Fictional E2E gift"
})
assert gift.status_code==200,gift.text
ack=staff.patch(f"/api/donations/{gift.json()['id']}/acknowledgement",headers=headers,json={
    "status":"Acknowledged","note":"Fictional thank-you letter recorded as mailed."
})
assert ack.status_code==200 and ack.json()["acknowledgement_status"]=="Acknowledged"
donor_summary=next(x for x in staff.get("/api/donors").json() if x["id"]==donor.json()["id"])
assert donor_summary["lifetime_amount"]==250 and donor_summary["donation_count"]==1

# Volunteer scheduling, capacity, check-in, and completion.
volunteer=staff.post("/api/people",headers=headers,json={
    "name":"Fictional E2E Volunteer","role":"Volunteer","skills":"Food distribution"
})
assert volunteer.status_code==200,volunteer.text
shift=staff.post("/api/shifts",headers=headers,json={
    "title":"Fictional E2E Distribution Shift","shift_date":"2026-12-20",
    "start_time":"09:00","end_time":"12:00","location":"QA Pantry",
    "capacity":1,"required_skills":"Food distribution"
})
assert shift.status_code==200,shift.text
assignment=staff.post(f"/api/shifts/{shift.json()['id']}/assignments",headers=headers,json={
    "person_id":volunteer.json()["id"]
})
assert assignment.status_code==200,assignment.text
confirmed=staff.patch(f"/api/shift-assignments/{assignment.json()['id']}",headers=headers,json={"status":"Confirmed"})
assert confirmed.status_code==200,confirmed.text
checked_in=staff.patch(f"/api/shift-assignments/{assignment.json()['id']}",headers=headers,json={"status":"Checked in"})
assert checked_in.status_code==200 and checked_in.json()["check_in_at"]
checked_out=staff.patch(f"/api/shift-assignments/{assignment.json()['id']}",headers=headers,json={"status":"Completed"})
assert checked_out.status_code==200 and checked_out.json()["check_out_at"]

# Fulfill the original assistance request and verify all modules are connected by case history.
fulfilled=staff.post(f"/api/requests/{rid}/fulfill",headers=headers,json={
    "note":"Two fictional food boxes distributed to the applicant."
})
assert fulfilled.status_code==200,fulfilled.text
assert fulfilled.json()["status"]=="Fulfilled"
inventory=staff.get("/api/inventory").json()
food=next(x for x in inventory if x["id"]==item_id)
assert food["quantity"]==6 and food["reserved_quantity"]==0 and food["available_quantity"]==6,food
workflow=staff.get(f"/api/requests/{rid}/workflow").json()
events=[x["event_type"] for x in workflow["events"]]
for expected in ("Public intake received","Assessment recorded","Resources reserved","External referral drafted",
                 "External referral sent","External referral accepted","Provider follow-up scheduled",
                 "Provider follow-up completed","External referral completed","Fulfillment completed"):
    assert expected in events,(expected,events)
assert workflow["request"]["ref"]==reference
assert workflow["allocations"][0]["status"]=="Fulfilled"
# Public endpoints never reveal the request, workflow, donor, or volunteer records.
assert public.get("/api/requests").status_code==401
assert public.get(f"/api/requests/{rid}/workflow").status_code==401
print("PASS cross-module E2E: anonymous intake, staff review, assignment, inventory, provider referral/follow-up, privacy-safe draft, donor ledger, volunteer attendance, fulfillment, and case timeline")
'''
try:
    result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(result.stdout,end="")
    if result.returncode:
        print(result.stderr);raise SystemExit(result.returncode)
finally:
    shutil.rmtree(td,ignore_errors=True)
