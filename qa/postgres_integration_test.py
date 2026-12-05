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
print("PASS PostgreSQL schema migration, data preservation, FastAPI reads/writes, inventory transaction and health reporting")
