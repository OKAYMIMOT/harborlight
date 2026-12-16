"""Local intake triage and resource-match regression tests using fictional records only."""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-ai-intake-"))
env=os.environ.copy()
env.update({
 "DATABASE_PATH":str(td/"ai-intake.db"),
 "APP_ENV":"development",
 "AUTH_DISABLED":"false",
 "COOKIE_SECURE":"false",
 "ADMIN_EMAIL":"ai-intake-admin@test.local",
 "ADMIN_PASSWORD":"AI-Intake-Test-Password-2026",
 "SEED_DEMO_DATA":"false",
})
code=r'''
from fastapi.testclient import TestClient
import main
client=TestClient(main.app)
login=client.post("/api/auth/login",json={"email":"ai-intake-admin@test.local","password":"AI-Intake-Test-Password-2026"})
assert login.status_code==200,login.text
headers={"X-CSRF-Token":login.json()["csrf_token"]}

triage=client.post("/api/ai/triage",headers=headers,json={
 "text":"Our family of 4 has no food tonight. Please text us about grocery assistance."
})
assert triage.status_code==200,triage.text
suggestion=triage.json()
assert suggestion["need"]=="Food assistance",suggestion
assert suggestion["urgency"]=="Urgent",suggestion
assert suggestion["household_size"]==4,suggestion
assert suggestion["requires_staff_review"] is True
assert suggestion["decision_authority"]=="human staff"
assert "Service area or location" in suggestion["missing_information"]
assert "no food tonight" not in str(suggestion).lower(),"Triage response unexpectedly repeated the source narrative."

ambiguous=client.post("/api/ai/triage",headers=headers,json={"text":"Need help"})
assert ambiguous.status_code==200
assert ambiguous.json()["need"]=="Other"
assert ambiguous.json()["household_size"] is None
assert "Household size" in ambiguous.json()["missing_information"]
assert client.post("/api/ai/triage",headers=headers,json={"text":""}).status_code==400

item=client.post("/api/inventory",headers=headers,json={
 "name":"Fictional rice and beans box","category":"Dry goods","quantity":10,"unit":"boxes","reorder_at":2
})
assert item.status_code==200,item.text
item_id=item.json()["id"]
request=client.post("/api/requests",headers=headers,json={
 "name":"Fictional household","need":"Food assistance","household":4,"notes":"Fictional QA request"
})
assert request.status_code==200,request.text
rid=request.json()["id"]

before=client.get(f"/api/ai/resource-matches/{rid}",headers=headers)
assert before.status_code==200,before.text
matches=before.json()["matches"]
assert matches and matches[0]["id"]==item_id,matches
assert matches[0]["available"]==10,matches
assert matches[0]["score"]>0
assert matches[0]["rationale"]
assert client.get("/api/inventory",headers=headers).json()[0]["quantity"]==10,"Matching must not mutate stock."

review=client.patch(f"/api/requests/{rid}",headers=headers,json={"status":"In review"})
assert review.status_code==200,review.text
assessment=client.post(f"/api/requests/{rid}/assessment",headers=headers,json={"result":"Approved","notes":"Fictional QA assessment."})
assert assessment.status_code==200,assessment.text
reservation=client.post(f"/api/requests/{rid}/allocations",headers=headers,json={"item_id":item_id,"quantity":4})
assert reservation.status_code==200,reservation.text

after=client.get(f"/api/ai/resource-matches/{rid}",headers=headers)
assert after.status_code==200
assert after.json()["matches"][0]["available"]==6,after.json()
inventory=client.get("/api/inventory",headers=headers).json()[0]
assert inventory["quantity"]==10 and inventory["reserved_quantity"]==4 and inventory["available_quantity"]==6,inventory

referral=client.post("/api/requests",headers=headers,json={
 "name":"Fictional referral household","need":"Referral","household":1
})
assert referral.status_code==200
no_match=client.get(f"/api/ai/resource-matches/{referral.json()['id']}",headers=headers)
assert no_match.status_code==200 and no_match.json()["matches"]==[]
assert client.get("/api/ai/resource-matches/999999",headers=headers).status_code==404
# Verify the optional Gemini transport without making a network request or exposing real data.
from unittest.mock import Mock, patch
import httpx
os.environ["AI_MODE"]="gemini"
os.environ["GEMINI_API_KEY"]="fictional-test-key"
os.environ["GEMINI_MODEL"]="gemini-2.5-flash"
fake_response=Mock()
fake_response.json.return_value={"candidates":[{"content":{"parts":[{"text":"Fictional operational summary."}]}}]}
with patch("httpx.post",return_value=fake_response) as send:
    generated,model=main._call_gemini("Fictional pantry test prompt.")
    assert generated=="Fictional operational summary.",generated
    assert model=="gemini-2.5-flash",model
    assert send.call_args.args[0].startswith("https://generativelanguage.googleapis.com/")
    assert send.call_args.kwargs["timeout"]==12
    assert send.call_args.kwargs["follow_redirects"] is False
    assert send.call_args.kwargs["headers"]["x-goog-api-key"]=="fictional-test-key"
fake_response.raise_for_status.assert_called_once()
os.environ["AI_MODE"]="local"
os.environ.pop("GEMINI_API_KEY",None)
print("PASS local triage, household extraction, missing-information prompts, staff-review guard, ranked inventory matches, reservation-aware availability, read-only matching, and referral fallback")
'''
try:
 result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
 print(result.stdout,end="")
 if result.returncode:
  print(result.stderr);raise SystemExit(result.returncode)
finally:
 shutil.rmtree(td,ignore_errors=True)
