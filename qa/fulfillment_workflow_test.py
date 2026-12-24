"""End-to-end request assessment, assignment, stock reservation, and fulfillment."""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-fulfillment-"))
env=os.environ.copy()
env.update({
 "DATABASE_PATH":str(td/"fulfillment.db"),
 "APP_ENV":"development",
 "AUTH_DISABLED":"false",
 "COOKIE_SECURE":"false",
 "ADMIN_EMAIL":"fulfillment-admin@test.local",
 "ADMIN_PASSWORD":"Fulfillment-Test-Admin-Password-2026",
 "SEED_DEMO_DATA":"false",
})
code=r'''
from fastapi.testclient import TestClient
import main
client=TestClient(main.app)
login=client.post("/api/auth/login",json={"email":"fulfillment-admin@test.local","password":"Fulfillment-Test-Admin-Password-2026"})
assert login.status_code==200,login.text
headers={"X-CSRF-Token":login.json()["csrf_token"]}
person=client.post("/api/people",headers=headers,json={"name":"Fictional Case Worker","role":"Volunteer","skills":"Distribution"})
assert person.status_code==200,person.text
item=client.post("/api/inventory",headers=headers,json={"name":"Fictional food box","category":"Food","quantity":10,"unit":"boxes","reorder_at":2})
assert item.status_code==200,item.text
item_id=item.json()["id"]
def create_request(name):
    response=client.post("/api/requests",headers=headers,json={"name":name,"need":"Food assistance","household":3,"urgency":"Standard","notes":"Fictional QA record"})
    assert response.status_code==200,response.text
    return response.json()
first=create_request("Fictional Household One")
rid=first["id"]
timeline=client.get(f"/api/requests/{rid}/workflow").json()
assert timeline["events"] and timeline["events"][-1]["event_type"]=="Intake received"
bypass=client.patch(f"/api/requests/{rid}",headers=headers,json={"status":"Ready"})
assert bypass.status_code==409,"A request reached Ready without an approved assessment."
null_status=client.patch(f"/api/requests/{rid}",headers=headers,json={"status":None})
assert null_status.status_code==400,"A null status bypassed workflow validation."
review=client.patch(f"/api/requests/{rid}",headers=headers,json={"status":"In review"})
assert review.status_code==200,review.text
assessment=client.post(f"/api/requests/{rid}/assessment",headers=headers,json={"result":"Approved","notes":"Eligibility verified using fictional QA data."})
assert assessment.status_code==200,assessment.text
assert assessment.json()["request"]["status"]=="Ready"
assigned=client.post(f"/api/requests/{rid}/assign",headers=headers,json={"person_id":person.json()["id"]})
assert assigned.status_code==200 and assigned.json()["assigned_to"]=="Fictional Case Worker"
reservation=client.post(f"/api/requests/{rid}/allocations",headers=headers,json={"item_id":item_id,"quantity":4})
assert reservation.status_code==200,reservation.text
allocation_id=reservation.json()["id"]
inventory=next(row for row in client.get("/api/inventory").json() if row["id"]==item_id)
assert inventory["quantity"]==10 and inventory["reserved_quantity"]==4 and inventory["available_quantity"]==6,inventory
oversubscribe=client.post(f"/api/requests/{rid}/allocations",headers=headers,json={"item_id":item_id,"quantity":7})
assert oversubscribe.status_code==409,oversubscribe.text
manual_depletion=client.post(f"/api/inventory/{item_id}/movement",headers=headers,json={"delta":-7,"reason":"manual adjustment"})
assert manual_depletion.status_code==409,"Manual stock movement consumed reserved stock."
second=create_request("Fictional Household Two")
rid2=second["id"]
client.patch(f"/api/requests/{rid2}",headers=headers,json={"status":"In review"})
client.post(f"/api/requests/{rid2}/assessment",headers=headers,json={"result":"Approved","notes":"Approved fictional second request."})
client.post(f"/api/requests/{rid2}/assign",headers=headers,json={"person_id":person.json()["id"]})
extra=client.post(f"/api/requests/{rid2}/allocations",headers=headers,json={"item_id":item_id,"quantity":2})
assert extra.status_code==200,extra.text
cancel=client.delete(f"/api/requests/{rid2}/allocations/{extra.json()['id']}",headers=headers)
assert cancel.status_code==200,cancel.text
assert next(row for row in client.get("/api/inventory").json() if row["id"]==item_id)["available_quantity"]==6
complete=client.post(f"/api/requests/{rid}/fulfill",headers=headers,json={"note":"Four food boxes handed to the fictional household."})
assert complete.status_code==200,complete.text
assert complete.json()["status"]=="Fulfilled"
assert client.post(f"/api/requests/{rid}/fulfill",headers=headers,json={"note":"Duplicate completion attempt."}).status_code==409
assert client.patch(f"/api/requests/{rid}",headers=headers,json={"status":"Cancelled"}).status_code==409
after=next(row for row in client.get("/api/inventory").json() if row["id"]==item_id)
assert after["quantity"]==6 and after["reserved_quantity"]==0 and after["available_quantity"]==6,after
movements=client.get(f"/api/inventory/{item_id}/movements").json()
assert any(x["delta"]==-4 and x["reason"]=="Request fulfillment" for x in movements),movements
history=client.get(f"/api/requests/{rid}/workflow").json()
assert any(x["event_type"]=="Assessment recorded" for x in history["events"])
assert any(x["event_type"]=="Resources reserved" for x in history["events"])
assert any(x["event_type"]=="Fulfillment completed" for x in history["events"])
assert history["allocations"][0]["status"]=="Fulfilled"
# Service-only cases are supported but still require assessment and assignment.
service=create_request("Fictional Referral Household")
service_id=service["id"]
client.patch(f"/api/requests/{service_id}",headers=headers,json={"status":"In review"})
client.post(f"/api/requests/{service_id}/assessment",headers=headers,json={"result":"Approved"})
client.post(f"/api/requests/{service_id}/assign",headers=headers,json={"person_id":person.json()["id"]})
service_done=client.post(f"/api/requests/{service_id}/fulfill",headers=headers,json={"service_only":True,"note":"Referral information provided to fictional household."})
assert service_done.status_code==200 and service_done.json()["status"]=="Fulfilled",service_done.text
# Cancellation releases reserved stock without decrementing inventory.
cancelled=create_request("Fictional Cancelled Household")
cancelled_id=cancelled["id"]
client.patch(f"/api/requests/{cancelled_id}",headers=headers,json={"status":"In review"})
client.post(f"/api/requests/{cancelled_id}/assessment",headers=headers,json={"result":"Approved"})
client.post(f"/api/requests/{cancelled_id}/assign",headers=headers,json={"person_id":person.json()["id"]})
held=client.post(f"/api/requests/{cancelled_id}/allocations",headers=headers,json={"item_id":item_id,"quantity":2})
assert held.status_code==200
before=next(row for row in client.get("/api/inventory").json() if row["id"]==item_id)["quantity"]
closed=client.patch(f"/api/requests/{cancelled_id}",headers=headers,json={"status":"Cancelled"})
assert closed.status_code==200 and closed.json()["status"]=="Cancelled"
after_cancel=next(row for row in client.get("/api/inventory").json() if row["id"]==item_id)
assert after_cancel["quantity"]==before and after_cancel["reserved_quantity"]==0
assert client.get(f"/api/requests/{cancelled_id}/workflow").json()["allocations"][0]["status"]=="Cancelled"
print("PASS intake, review, assessment, assignment, reservation, stock protection, fulfillment, service-only completion, cancellation release, and event timeline")
'''
try:
    result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(result.stdout,end="")
    if result.returncode:
        print(result.stderr);raise SystemExit(result.returncode)
finally:
    shutil.rmtree(td,ignore_errors=True)
