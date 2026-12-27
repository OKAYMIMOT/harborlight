"""Verify creating shifts, editing name/date/time/capacity, capacity guard, and inline assignments."""
import importlib
import os
import tempfile
from fastapi.testclient import TestClient


def test_shift_create_edit_and_inline_assignments():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        old_env = {k: os.environ.get(k) for k in ("DATABASE_PATH", "AUTH_DISABLED", "DATABASE_URL", "APP_ENV", "SEED_DEMO_DATA")}
        try:
            os.environ["DATABASE_PATH"] = os.path.join(td, "shifts.db")
            os.environ["AUTH_DISABLED"] = "true"
            os.environ.pop("DATABASE_URL", None)
            os.environ["APP_ENV"] = "development"
            os.environ["SEED_DEMO_DATA"] = "false"
            import main
            importlib.reload(main)
            client = TestClient(main.app)

            p1 = client.post("/api/people", json={"name": "Pat Miller", "role": "Intake Volunteer"}).json()
            p2 = client.post("/api/people", json={"name": "Sam Chen", "role": "Delivery Driver"}).json()

            created = client.post(
                "/api/shifts",
                json={"title": "Morning Pantry", "shift_date": "2026-12-28", "start_time": "09:00", "end_time": "12:00", "capacity": 3},
            )
            assert created.status_code == 200, created.text
            sid = created.json()["id"]

            # Edit name, date, time, and capacity
            edited = client.patch(
                f"/api/shifts/{sid}",
                json={"title": "Community Drive", "shift_date": "2026-12-29", "start_time": "10:00", "end_time": "13:30", "capacity": 5},
            )
            assert edited.status_code == 200, edited.text
            body = edited.json()
            assert body["title"] == "Community Drive"
            assert body["shift_date"] == "2026-12-29"
            assert body["start_time"] == "10:00"
            assert body["end_time"] == "13:30"
            assert body["capacity"] == 5

            # Assign two volunteers and verify GET /api/shifts returns inline assignments
            assert client.post(f"/api/shifts/{sid}/assignments", json={"person_id": p1["id"]}).status_code == 200
            assert client.post(f"/api/shifts/{sid}/assignments", json={"person_id": p2["id"]}).status_code == 200

            shifts = client.get("/api/shifts").json()
            hit = next(s for s in shifts if s["id"] == sid)
            assert len(hit["assignments"]) == 2
            assert {a["person_name"] for a in hit["assignments"]} == {"Pat Miller", "Sam Chen"}

            # Cannot shrink capacity below currently assigned count
            too_small = client.patch(f"/api/shifts/{sid}", json={"capacity": 1})
            assert too_small.status_code == 409

            # Cancelling shift still works
            cancelled = client.patch(f"/api/shifts/{sid}", json={"status": "Cancelled"})
            assert cancelled.status_code == 200
            assert cancelled.json()["status"] == "Cancelled"
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
