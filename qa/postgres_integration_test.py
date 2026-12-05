"""PostgreSQL adapter and SQLite migration integration test.

Run with DATABASE_URL pointing to an empty disposable PostgreSQL database.
Uses fictional records only.
"""
import os
import sqlite3
import tempfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database import IS_POSTGRES, SQLITE_SCHEMA
if not IS_POSTGRES:
    raise SystemExit("DATABASE_URL must point to PostgreSQL for this integration test.")

from scripts.migrate_sqlite_to_postgres import migrate

with tempfile.TemporaryDirectory(prefix="harborlight-pg-migration-") as temp:
    source = Path(temp) / "source.sqlite"
    with sqlite3.connect(source) as db:
        db.executescript(SQLITE_SCHEMA)
        db.execute(
            "INSERT INTO requests(ref,name,need,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("HL-PGTEST", "Fictional QA household", "Food assistance", "2026-12-04T00:00:00Z", "2026-12-04T00:00:00Z"),
        )
        db.execute(
            "INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at) VALUES(?,?,?,?,?,?,?)",
            ("QA rice", "Dry goods", 12, "bags", 3, "QA shelf", "2026-12-04T00:00:00Z"),
        )
    counts = migrate(source)
    assert counts["requests"] == 1 and counts["inventory"] == 1, counts

# Import only after migration; this verifies the actual FastAPI application uses PG.
os.environ.setdefault("AUTH_DISABLED", "true")
os.environ.setdefault("SEED_DEMO_DATA", "false")
import main
from fastapi.testclient import TestClient

client = TestClient(main.app)
health = client.get("/api/health")
assert health.status_code == 200 and health.json()["database"] == "PostgreSQL", health.text
requests = client.get("/api/requests")
assert requests.status_code == 200 and any(x["ref"] == "HL-PGTEST" for x in requests.json())
inventory = client.get("/api/inventory")
item = next(x for x in inventory.json() if x["name"] == "QA rice")
movement = client.post(f"/api/inventory/{item['id']}/movement", json={"delta": -2, "reason": "PostgreSQL integration test"})
assert movement.status_code == 200, movement.text
assert movement.json()["quantity"] == 10
assert client.get(f"/api/inventory/{item['id']}/movements").status_code == 200

# Exercise fulfillment tables and atomic stock consumption on PostgreSQL.
request_id = next(x["id"] for x in requests.json() if x["ref"] == "HL-PGTEST")
reservation = client.post(
    f"/api/requests/{request_id}/fulfillment/reservations",
    json={"inventory_item_id": item["id"], "quantity": 3},
)
assert reservation.status_code == 200, reservation.text
person = client.post("/api/people", json={"name": "PG QA Volunteer", "role": "Volunteer"})
assert person.status_code == 200, person.text
delivery = client.post(
    f"/api/requests/{request_id}/fulfillment/delivery",
    json={"assigned_person_id": person.json()["id"], "scheduled_date": "2026-12-05",
          "start_time": "10:00", "end_time": "11:00", "location": "QA route"},
)
assert delivery.status_code == 200, delivery.text
completed = client.patch(
    f"/api/fulfillment/deliveries/{delivery.json()['id']}",
    json={"status": "Completed", "outcome": "Fictional PostgreSQL QA delivery"},
)
assert completed.status_code == 200, completed.text
assert completed.json()["status"] == "Completed"
fulfillment = client.get(f"/api/requests/{request_id}/fulfillment")
assert fulfillment.status_code == 200
assert fulfillment.json()["request"]["status"] == "Fulfilled"
assert fulfillment.json()["reservations"][0]["status"] == "Consumed"
remaining = client.get("/api/inventory").json()
assert next(x for x in remaining if x["id"] == item["id"])["quantity"] == 7
print("PASS PostgreSQL fulfillment reservation, scheduling, delivery, inventory deduction and closure")

print("PASS PostgreSQL schema migration, data preservation, FastAPI reads/writes, inventory transaction and health reporting")
