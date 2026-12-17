"""API regression tests for the currently committed Harborlight implementation.
Run: python -m unittest discover -s qa -p 'test_*.py'
Uses a temporary SQLite database and fictional records only.
"""
import os, tempfile, unittest
from pathlib import Path

_DB = tempfile.NamedTemporaryFile(prefix="harborlight-ci-", suffix=".db", delete=False)
_DB.close()
os.environ["DATABASE_PATH"] = _DB.name
os.environ["APP_ENV"] = "development"
os.environ["AUTH_DISABLED"] = "true"
os.environ["COOKIE_SECURE"] = "false"
os.environ["SEED_DEMO_DATA"] = "true"

from fastapi.testclient import TestClient
import main

class HarborlightAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._prev_auth_disabled = main.AUTH_DISABLED
        cls._prev_db = main.DB
        main.AUTH_DISABLED = True
        main.DB = Path(_DB.name)
        main.init()
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        main.AUTH_DISABLED = cls._prev_auth_disabled
        main.DB = cls._prev_db

    def test_health_and_frontend(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)
        self.assertEqual(self.client.get("/static/styles.css").status_code, 200)

    def test_intake_lifecycle(self):
        r = self.client.post("/api/requests", json={"name":"QA Fictional","need":"Food assistance","household":2,"urgency":"Standard"})
        self.assertEqual(r.status_code, 200, r.text)
        item = r.json()
        self.assertEqual(item["status"], "New")
        u = self.client.patch(f"/api/requests/{item['id']}", json={"status":"In review","assigned_to":"QA staff"})
        self.assertEqual(u.status_code, 200, u.text)
        self.assertEqual(u.json()["status"], "In review")
        self.assertEqual(self.client.get("/api/requests").status_code, 200)

    def test_public_beneficiary_intake(self):
        page=self.client.get("/intake/harborlight-default")
        self.assertEqual(page.status_code,200,page.text)
        self.assertIn("Request assistance",page.text)
        self.assertIn('name="privacy_acknowledged"',page.text)
        self.assertIn('name="website"',page.text)
        config=self.client.get("/api/public/intake/harborlight-default")
        self.assertEqual(config.status_code,200,config.text)
        self.assertIn("Food assistance",config.json()["categories"])
        self.assertNotIn("email",config.json())
        invalid=self.client.post("/api/public/intake/harborlight-default",json={
            "name":"QA Applicant","need":"Food assistance","household":1,"email":"not-an-email"
        })
        self.assertEqual(invalid.status_code,422,invalid.text)
        missing_acknowledgement=self.client.post("/api/public/intake/harborlight-default",json={
            "name":"QA Applicant","need":"Food assistance","household":1,"phone":"555-0102"
        })
        self.assertEqual(missing_acknowledgement.status_code,422,missing_acknowledgement.text)
        missing_contact=self.client.post("/api/public/intake/harborlight-default",json={
            "name":"QA Applicant","need":"Food assistance","household":1,"privacy_acknowledged":True
        })
        self.assertEqual(missing_contact.status_code,422,missing_contact.text)
        honeypot=self.client.post("/api/public/intake/harborlight-default",json={
            "name":"QA Bot Submission","need":"Food assistance","household":1,
            "phone":"555-0199","privacy_acknowledged":True,"website":"spam.example"
        })
        self.assertEqual(honeypot.status_code,200,honeypot.text)
        self.assertRegex(honeypot.json()["reference"],r"^HL-[A-F0-9]{8}$")
        submitted=self.client.post("/api/public/intake/harborlight-default",json={
            "name":"QA Public Applicant","need":"Food assistance","household":3,
            "phone":"555-0102","urgency":"Urgent","notes":"Fictional test request.",
            "privacy_acknowledged":True
        })
        self.assertEqual(submitted.status_code,200,submitted.text)
        result=submitted.json()
        self.assertRegex(result["reference"],r"^HL-[A-F0-9]{8}$")
        self.assertNotIn("name",result)
        self.assertNotIn("email",result)
        requests=self.client.get("/api/requests")
        self.assertTrue(any(x["ref"]==result["reference"] and x["name"]=="QA Public Applicant" for x in requests.json()))
        self.assertFalse(any(x["name"]=="QA Bot Submission" for x in requests.json()))
        case=next(x for x in requests.json() if x["ref"]==result["reference"])
        workflow=self.client.get(f"/api/requests/{case['id']}/workflow")
        self.assertEqual(workflow.status_code,200,workflow.text)
        self.assertTrue(any(e["event_type"]=="Public intake privacy notice acknowledged" for e in workflow.json()["events"]))
        self.assertEqual(self.client.get("/api/public/intake/unknown-organization").status_code,404)
        self.assertEqual(self.client.post("/api/public/intake/unknown-organization",json={
            "name":"QA Applicant","need":"Food assistance","phone":"555-0102","privacy_acknowledged":True
        }).status_code,404)

    def test_inventory_ledger_and_nonnegative_guard(self):
        r = self.client.post("/api/inventory", json={"name":"QA Rice","category":"Dry goods","quantity":8,"unit":"bags","reorder_at":2,"location":"QA shelf"})
        self.assertEqual(r.status_code, 200, r.text)
        iid = r.json()["id"]
        self.assertEqual(self.client.post(f"/api/inventory/{iid}/movement",json={"delta":5,"reason":"Received"}).status_code,200)
        self.assertEqual(self.client.post(f"/api/inventory/{iid}/movement",json={"delta":-4,"reason":"Distributed"}).status_code,200)
        self.assertEqual(self.client.post(f"/api/inventory/{iid}/movement",json={"delta":-99,"reason":"Invalid"}).status_code,409)
        self.assertEqual(self.client.get(f"/api/inventory/{iid}/movements").status_code,200)
        self.assertEqual(self.client.get("/api/inventory").status_code,200)

    def test_people_and_shift(self):
        p=self.client.post("/api/people",json={"name":"QA Volunteer","role":"Volunteer","availability":"Weekends","skills":"Packing"})
        self.assertEqual(p.status_code,200,p.text)
        sid=p.json()["id"]
        s=self.client.post("/api/shifts",json={"person_id":sid,"title":"Packing","shift_date":"2026-12-10","start_time":"09:00","end_time":"12:00","location":"Pantry"})
        self.assertEqual(s.status_code,200,s.text)
        self.assertEqual(self.client.get("/api/shifts").status_code,200)
        overlap=self.client.post("/api/shifts",json={"person_id":sid,"title":"Conflicting shift","shift_date":"2026-12-10","start_time":"11:00","end_time":"13:00"})
        self.assertEqual(overlap.status_code,409,overlap.text)

    def test_volunteer_roster_capacity_and_attendance(self):
        people=[]
        for name in ("QA Volunteer A","QA Volunteer B","QA Volunteer C"):
            result=self.client.post("/api/people",json={"name":name,"role":"Volunteer","availability":"Weekends","skills":"Food distribution"})
            self.assertEqual(result.status_code,200,result.text)
            people.append(result.json()["id"])
        shift=self.client.post("/api/shifts",json={
            "title":"QA Food Distribution","shift_date":"2026-12-20","start_time":"09:00",
            "end_time":"12:00","location":"Community pantry","capacity":2,"required_skills":"Food distribution"
        })
        self.assertEqual(shift.status_code,200,shift.text)
        sid=shift.json()["id"]
        a=self.client.post(f"/api/shifts/{sid}/assignments",json={"person_id":people[0]})
        b=self.client.post(f"/api/shifts/{sid}/assignments",json={"person_id":people[1]})
        self.assertEqual(a.status_code,200,a.text)
        self.assertEqual(b.status_code,200,b.text)
        full=self.client.post(f"/api/shifts/{sid}/assignments",json={"person_id":people[2]})
        self.assertEqual(full.status_code,409,full.text)
        aid=a.json()["id"]
        skipped=self.client.patch(f"/api/shift-assignments/{aid}",json={"status":"Completed"})
        self.assertEqual(skipped.status_code,409,skipped.text)
        confirmed=self.client.patch(f"/api/shift-assignments/{aid}",json={"status":"Confirmed"})
        self.assertEqual(confirmed.status_code,200,confirmed.text)
        checked=self.client.patch(f"/api/shift-assignments/{aid}",json={"status":"Checked in"})
        self.assertEqual(checked.status_code,200,checked.text)
        self.assertTrue(checked.json()["check_in_at"])
        completed=self.client.patch(f"/api/shift-assignments/{aid}",json={"status":"Completed"})
        self.assertEqual(completed.status_code,200,completed.text)
        self.assertTrue(completed.json()["check_out_at"])
        overlap_shift=self.client.post("/api/shifts",json={
            "title":"QA Overlap","shift_date":"2026-12-20","start_time":"10:00",
            "end_time":"13:00","location":"Community pantry","capacity":3
        })
        self.assertEqual(overlap_shift.status_code,200,overlap_shift.text)
        overlap=self.client.post(f"/api/shifts/{overlap_shift.json()['id']}/assignments",json={"person_id":people[1]})
        self.assertEqual(overlap.status_code,409,overlap.text)
        cancelled=self.client.patch(f"/api/shifts/{sid}",json={"status":"Cancelled"})
        self.assertEqual(cancelled.status_code,200,cancelled.text)
        self.assertEqual(cancelled.json()["status"],"Cancelled")
        self.assertEqual(self.client.get(f"/api/shifts/{sid}/assignments").status_code,200)

    def test_donor_and_reporting(self):
        d=self.client.post("/api/donors",json={"name":"QA Donor","donor_type":"Individual","contribution":"Food","amount":25,"last_gift":"2026-12-01"})
        self.assertEqual(d.status_code,200,d.text)
        self.assertEqual(self.client.get("/api/donors").status_code,200)
        report=self.client.get("/api/report")
        self.assertEqual(report.status_code,200,report.text)
        self.assertIn("total_requests",report.json())

    def test_donation_ledger_and_acknowledgement(self):
        donor=self.client.post("/api/donors",json={"name":"QA Ledger Donor","donor_type":"Individual"})
        self.assertEqual(donor.status_code,200,donor.text)
        donor_id=donor.json()["id"]
        gift=self.client.post(f"/api/donors/{donor_id}/donations",json={
            "donation_type":"Monetary","amount":125.50,"currency":"USD",
            "payment_method":"Check","received_at":"2026-12-06",
            "restricted_purpose":"Food pantry","notes":"Fictional test gift"
        })
        self.assertEqual(gift.status_code,200,gift.text)
        gift_id=gift.json()["id"]
        self.assertRegex(gift.json()["receipt_ref"],r"^DON-[A-F0-9]{8}$")
        self.assertEqual(gift.json()["acknowledgement_status"],"Pending")
        invalid=self.client.patch(f"/api/donations/{gift_id}/acknowledgement",json={"status":"Acknowledged","note":""})
        self.assertEqual(invalid.status_code,400,invalid.text)
        ack=self.client.patch(f"/api/donations/{gift_id}/acknowledgement",json={
            "status":"Acknowledged","note":"Thank-you letter mailed by staff."
        })
        self.assertEqual(ack.status_code,200,ack.text)
        self.assertEqual(ack.json()["acknowledgement_status"],"Acknowledged")
        ledger=self.client.get(f"/api/donors/{donor_id}/donations")
        self.assertEqual(ledger.status_code,200,ledger.text)
        self.assertEqual(len(ledger.json()),1)
        directory=self.client.get("/api/donors")
        item=next(x for x in directory.json() if x["id"]==donor_id)
        self.assertEqual(item["donation_count"],1)
        self.assertEqual(item["lifetime_amount"],125.5)
        invalid_kind=self.client.post(f"/api/donors/{donor_id}/donations",json={
            "donation_type":"Crypto","amount":5,"received_at":"2026-12-06"
        })
        self.assertEqual(invalid_kind.status_code,422,invalid_kind.text)
        in_kind=self.client.post(f"/api/donors/{donor_id}/donations",json={
            "donation_type":"In-kind","amount":0,"received_at":"2026-12-06",
            "in_kind_description":"Two boxes of canned food"
        })
        self.assertEqual(in_kind.status_code,200,in_kind.text)
        self.assertEqual(in_kind.json()["payment_method"],"In-kind")

    def test_local_ai_draft_and_message_approval(self):
        triage=self.client.post("/api/ai/triage",json={"text":"We have no food tonight and need groceries"})
        self.assertEqual(triage.status_code,200,triage.text)
        self.assertTrue(triage.json().get("urgency"))
        draft=self.client.post("/api/ai/draft",json={"context":"Acknowledge pantry inquiry"})
        self.assertEqual(draft.status_code,200,draft.text)
        saved=self.client.post("/api/messages/drafts",json={"kind":"Intake","recipient":"fictional@example.test","subject":"Follow up","body":draft.json()["draft"]})
        self.assertEqual(saved.status_code,200,saved.text)
        mid=saved.json()["id"]
        approved=self.client.post(f"/api/messages/{mid}/approve",json={"approved_by":"QA reviewer"})
        self.assertEqual(approved.status_code,200,approved.text)
        self.assertEqual(approved.json()["status"],"Approved")
        self.assertEqual(self.client.get("/api/messages").status_code,200)

    def test_live_staff_assistant_and_weekly_metrics(self):
        a=self.client.post("/api/assistant",json={"question":"How many urgent requests are open?"})
        self.assertEqual(a.status_code,200,a.text)
        self.assertEqual(a.json()["source"],"live Harborlight database")
        w=self.client.post("/api/ai/weekly-report",json={})
        self.assertEqual(w.status_code,200,w.text)
        self.assertIn("resources_distributed_7d",w.json()["data"])
        self.assertIn("urgent_open_requests",w.json()["data"])


    def test_external_provider_referral_lifecycle(self):
        case=self.client.post("/api/requests",json={"name":"QA Referral Case","need":"Food assistance","household":2})
        self.assertEqual(case.status_code,200,case.text)
        rid=case.json()["id"]
        provider=self.client.post("/api/providers",json={
            "name":"QA Community Food Network","contact_email":"referrals@example.test",
            "services":"Food assistance groceries pantry","service_areas":"North district",
            "eligibility":"Residents in service area; staff must verify current criteria."
        })
        self.assertEqual(provider.status_code,200,provider.text)
        pid=provider.json()["id"]
        matches=self.client.get(f"/api/providers/match/{rid}")
        self.assertEqual(matches.status_code,200,matches.text)
        self.assertEqual(matches.json()["matches"][0]["provider"]["id"],pid)
        draft=self.client.post(f"/api/requests/{rid}/referrals",json={
            "provider_id":pid,"follow_up_at":"2026-12-05","notes":"Share minimum necessary information only after authorization."
        })
        self.assertEqual(draft.status_code,200,draft.text)
        refid=draft.json()["id"]
        sent=self.client.patch(f"/api/referrals/{refid}",json={"status":"Sent","referral_method":"Phone"})
        self.assertEqual(sent.status_code,200,sent.text)
        accepted=self.client.patch(f"/api/referrals/{refid}",json={"status":"Accepted"})
        self.assertEqual(accepted.status_code,200,accepted.text)
        denied=self.client.patch(f"/api/referrals/{refid}",json={"status":"Completed","assistance_verified":False,"outcome_note":"Not verified"})
        self.assertEqual(denied.status_code,400,denied.text)
        complete=self.client.patch(f"/api/referrals/{refid}",json={
            "status":"Completed","assistance_verified":True,
            "outcome_note":"Staff confirmed the household received the referred food support."
        })
        self.assertEqual(complete.status_code,200,complete.text)
        self.assertEqual(complete.json()["status"],"Completed")
        history=self.client.get(f"/api/requests/{rid}/workflow")
        self.assertEqual(history.status_code,200,history.text)
        self.assertTrue(any("External referral completed" in event["event_type"] for event in history.json()["events"]))
        self.assertEqual(len(self.client.get(f"/api/requests/{rid}/referrals").json()),1)

    def test_provider_validation_and_referral_state_guards(self):
        case=self.client.post("/api/requests",json={"name":"QA State Case","need":"Housing support"})
        rid=case.json()["id"]
        self.assertEqual(self.client.post("/api/providers",json={"name":"Missing services"}).status_code,400)
        provider=self.client.post("/api/providers",json={"name":"QA Housing Support","services":"Housing support"})
        pid=provider.json()["id"]
        draft=self.client.post(f"/api/requests/{rid}/referrals",json={"provider_id":pid})
        refid=draft.json()["id"]
        self.assertEqual(self.client.patch(f"/api/referrals/{refid}",json={"status":"Completed","assistance_verified":True,"outcome_note":"Unverified shortcut"}).status_code,409)
        self.assertEqual(self.client.patch(f"/api/referrals/{refid}",json={"status":"Sent","referral_method":"Email"}).status_code,200)
        self.assertEqual(self.client.patch(f"/api/referrals/{refid}",json={"status":"Draft"}).status_code,409)
        self.assertEqual(self.client.patch(f"/api/providers/{pid}",json={"active":False}).status_code,200)
        self.assertEqual(self.client.post(f"/api/requests/{rid}/referrals",json={"provider_id":pid}).status_code,400)


    def test_provider_followup_and_privacy_safe_email_draft(self):
        case=self.client.post("/api/requests",json={"name":"QA Private Person","email":"private-person@example.test","need":"Food assistance"})
        self.assertEqual(case.status_code,200,case.text)
        rid=case.json()["id"]
        provider=self.client.post("/api/providers",json={
            "name":"QA Follow-up Provider","contact_email":"provider-contact@example.test",
            "services":"Food assistance"
        })
        self.assertEqual(provider.status_code,200,provider.text)
        referral=self.client.post(f"/api/requests/{rid}/referrals",json={"provider_id":provider.json()["id"]})
        self.assertEqual(referral.status_code,200,referral.text)
        refid=referral.json()["id"]
        sent=self.client.patch(f"/api/referrals/{refid}",json={"status":"Sent","referral_method":"Email"})
        self.assertEqual(sent.status_code,200,sent.text)
        scheduled=self.client.post(f"/api/referrals/{refid}/follow-ups",json={
            "follow_up_at":"2026-12-01","channel":"Phone","notes":"Call provider main line."
        })
        self.assertEqual(scheduled.status_code,200,scheduled.text)
        tasks=self.client.get("/api/provider-followups?status=open")
        self.assertEqual(tasks.status_code,200,tasks.text)
        self.assertTrue(any(x["id"]==scheduled.json()["id"] for x in tasks.json()))
        completed=self.client.patch(f"/api/provider-followups/{scheduled.json()['id']}",json={
            "status":"Completed","outcome":"Provider confirmed referral was received; response pending."
        })
        self.assertEqual(completed.status_code,200,completed.text)
        self.assertEqual(completed.json()["status"],"Completed")
        draft=self.client.post(f"/api/referrals/{refid}/communications/draft",json={})
        self.assertEqual(draft.status_code,200,draft.text)
        self.assertEqual(draft.json()["status"],"Draft")
        self.assertFalse(draft.json().get("sent",False))
        logs=self.client.get(f"/api/referrals/{refid}/communications")
        self.assertEqual(logs.status_code,200,logs.text)
        self.assertEqual(len(logs.json()),1)
        self.assertEqual(logs.json()[0]["message_status"],"Draft")
        messages=self.client.get("/api/messages")
        message=next(x for x in messages.json() if x["id"]==draft.json()["message_id"])
        self.assertNotIn("QA Private Person",message["body"])
        self.assertNotIn("private-person@example.test",message["body"])
        self.assertIn("intentionally excludes beneficiary",message["body"])

    def test_provider_followup_validation(self):
        case=self.client.post("/api/requests",json={"name":"QA Follow-up Validation","need":"Housing support"})
        provider=self.client.post("/api/providers",json={"name":"QA Housing Provider","contact_email":"housing@example.test","services":"Housing support"})
        referral=self.client.post(f"/api/requests/{case.json()['id']}/referrals",json={"provider_id":provider.json()["id"]})
        refid=referral.json()["id"]
        self.assertEqual(self.client.post(f"/api/referrals/{refid}/follow-ups",json={"follow_up_at":"bad-date","channel":"Phone"}).status_code,400)
        self.assertEqual(self.client.post(f"/api/referrals/{refid}/follow-ups",json={"follow_up_at":"2026-12-10","channel":"Phone"}).status_code,409)
        self.assertEqual(self.client.post(f"/api/referrals/{refid}/communications/draft",json={}).status_code,409)
        self.assertEqual(self.client.patch("/api/provider-followups/99999",json={"status":"Completed","outcome":"No contact"}).status_code,404)

    def test_csv_export(self):
        r=self.client.get("/api/export/requests")
        self.assertEqual(r.status_code,200,r.text)
        self.assertIn("text/csv",r.headers.get("content-type",""))

    @classmethod
    def tearDownClass(cls):
        try: Path(_DB.name).unlink(missing_ok=True)
        except OSError: pass

if __name__=="__main__":
    unittest.main(verbosity=2)
