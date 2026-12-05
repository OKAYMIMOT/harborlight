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
        cls.client = TestClient(main.app)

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

    def test_donor_and_reporting(self):
        d=self.client.post("/api/donors",json={"name":"QA Donor","donor_type":"Individual","contribution":"Food","amount":25,"last_gift":"2026-12-01"})
        self.assertEqual(d.status_code,200,d.text)
        self.assertEqual(self.client.get("/api/donors").status_code,200)
        report=self.client.get("/api/report")
        self.assertEqual(report.status_code,200,report.text)
        self.assertIn("total_requests",report.json())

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
        self.assertEqual(a.json()["source"],"local database aggregates; Claude disabled or unavailable")
        w=self.client.post("/api/ai/weekly-report",json={})
        self.assertEqual(w.status_code,200,w.text)
        self.assertIn("resources_distributed_7d",w.json()["data"])
        self.assertIn("urgent_open_requests",w.json()["data"])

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
