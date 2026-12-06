"""Privacy data-control integration tests. Fictional records only."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

_DB = tempfile.NamedTemporaryFile(prefix="harborlight-privacy-", suffix=".db", delete=False)
_DB.close()
os.environ["DATABASE_PATH"] = _DB.name
os.environ["APP_ENV"] = "development"
os.environ["AUTH_DISABLED"] = "true"
os.environ["COOKIE_SECURE"] = "false"
os.environ["SEED_DEMO_DATA"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
import main

class PrivacyControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)
        created = cls.client.post("/api/requests", json={
            "name": "Fictional Subject",
            "need": "Food assistance",
            "household": 3,
            "phone": "555-010-0199",
            "email": "subject@example.test",
            "urgency": "Urgent",
            "notes": "Fictional private circumstances",
        })
        if created.status_code != 200:
            raise AssertionError(created.text)
        cls.request_id = created.json()["id"]
        item=cls.client.post("/api/inventory",json={"name":"Fictional privacy-test food box","category":"Food","quantity":4,"unit":"boxes","reorder_at":1})
        if item.status_code!=200:raise AssertionError(item.text)
        main.run("INSERT INTO request_assessments(request_id,result,notes,assessed_by,created_at,org_id) VALUES(?,?,?,?,?,?)",
                 (cls.request_id,"Approved","Fictional Subject disclosed a private circumstance.","privacy-admin@test.local",main.stamp(),main.DEFAULT_ORG_ID))
        main.run("INSERT INTO fulfillment_allocations(request_id,item_id,quantity,status,created_by,created_at,org_id) VALUES(?,?,?,'Reserved',?,?,?)",
                 (cls.request_id,item.json()["id"],1,"privacy-admin@test.local",main.stamp(),main.DEFAULT_ORG_ID))
        main.run("INSERT INTO fulfillment_events(request_id,event_type,note,actor,created_at,org_id) VALUES(?,?,?,?,?,?)",
                 (cls.request_id,"Assessment recorded","Fictional Subject requires confidential support.","privacy-admin@test.local",main.stamp(),main.DEFAULT_ORG_ID))

    def test_export_returns_only_requested_record_and_is_no_store(self):
        response = self.client.get(f"/api/admin/privacy/requests/{self.request_id}/export")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        record = response.json()["record"]
        self.assertEqual(record["name"], "Fictional Subject")
        self.assertEqual(record["email"], "subject@example.test")
        self.assertEqual(record["need"], "Food assistance")
        self.assertEqual(response.json()["assessments"][0]["result"], "Approved")
        self.assertIn("Fictional Subject", response.json()["assessments"][0]["notes"])
        self.assertEqual(response.json()["allocations"][0]["quantity"], 1)
        self.assertIn("Fictional Subject", response.json()["events"][-1]["note"])

    def test_redaction_requires_explicit_confirmation_and_reference(self):
        missing = self.client.post(f"/api/admin/privacy/requests/{self.request_id}/redact", json={
            "confirm": False, "verification_reference": "case-ref-123"
        })
        self.assertEqual(missing.status_code, 400)
        short = self.client.post(f"/api/admin/privacy/requests/{self.request_id}/redact", json={
            "confirm": True, "verification_reference": "short"
        })
        self.assertEqual(short.status_code, 400)

    def test_redaction_removes_direct_identifiers_and_preserves_operational_fields(self):
        response = self.client.post(f"/api/admin/privacy/requests/{self.request_id}/redact", json={
            "confirm": True, "verification_reference": "verified-case-ref-2026-001"
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(set(response.json()["redacted_fields"]), {
            "ref", "name", "phone", "email", "notes", "follow_up",
            "assessment_notes", "workflow_event_notes"
        })
        record = self.client.get(f"/api/admin/privacy/requests/{self.request_id}/export").json()["record"]
        self.assertEqual(record["name"], "Redacted individual")
        self.assertEqual(record["email"], "")
        self.assertEqual(record["phone"], "")
        self.assertEqual(record["notes"], "")
        self.assertEqual(record["need"], "Food assistance")
        self.assertEqual(record["urgency"], "Urgent")
        self.assertEqual(record["household"], 3)
        self.assertEqual(record["status"], "New")
        exported=self.client.get(f"/api/admin/privacy/requests/{self.request_id}/export").json()
        self.assertEqual(exported["assessments"][0]["notes"], "")
        self.assertEqual(exported["events"][-1]["note"], "Redacted for privacy")
        audit = main.query("SELECT action,detail FROM audit_log WHERE action='PRIVACY_REDACT_ASSISTANCE_REQUEST'")
        self.assertEqual(len(audit), 1)
        self.assertNotIn("Fictional Subject", audit[0]["detail"])
        self.assertNotIn("subject@example.test", audit[0]["detail"])
        self.assertNotIn("555-010-0199", audit[0]["detail"])
        self.assertTrue(main.verify_audit_chain(main.DEFAULT_ORG_ID)["valid"])

    def test_z_redaction_is_not_replayable(self):
        response = self.client.post(f"/api/admin/privacy/requests/{self.request_id}/redact", json={
            "confirm": True, "verification_reference": "verified-case-ref-2026-001"
        })
        self.assertEqual(response.status_code, 409)

    @classmethod
    def tearDownClass(cls):
        try:
            Path(_DB.name).unlink(missing_ok=True)
        except OSError:
            pass

if __name__ == "__main__":
    unittest.main(verbosity=2)
