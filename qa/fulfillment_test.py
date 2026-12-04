"""End-to-end fulfillment workflow regression using a disposable SQLite database."""
import os
import tempfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory(prefix="harborlight-fulfillment-") as temp:
    os.environ["DATABASE_PATH"] = str(Path(temp) / "fulfillment.sqlite")
    os.environ["AUTH_DISABLED"] = "true"
    os.environ["SEED_DEMO_DATA"] = "false"
    import main
    from fastapi.testclient import TestClient

    client = TestClient(main.app)

    request = client.post("/api/requests", json={
        "name": "Fictional QA household", "need": "Food assistance",
        "household": 3, "urgency": "Urgent"
    })
    assert request.status_code == 200, request.text
    rid = request.json()["id"]

    item = client.post("/api/inventory", json={
        "name": "QA pantry box", "category": "Food", "quantity": 8,
        "unit": "boxes", "reorder_at": 1, "location": "QA shelf"
    })
    assert item.status_code == 200, item.text
    iid = item.json()["id"]

    reserve = client.post(f"/api/requests/{rid}/fulfillment/reservations", json={
        "inventory_item_id": iid, "quantity": 5
    })
    assert reserve.status_code == 200, reserve.text
    assert reserve.json()["status"] == "Reserved"

    unavailable = client.post(f"/api/requests/{rid}/fulfillment/reservations", json={
        "inventory_item_id": iid, "quantity": 4
    })
    assert unavailable.status_code == 409, unavailable.text

    # Ordinary stock movements may not consume quantities already promised to households.
    blocked = client.post(f"/api/inventory/{iid}/movement", json={
        "delta": -4, "reason": "Should be blocked by reservation"
    })
    assert blocked.status_code == 409, blocked.text
    safe = client.post(f"/api/inventory/{iid}/movement", json={
        "delta": -3, "reason": "Unreserved stock distribution"
    })
    assert safe.status_code == 200 and safe.json()["quantity"] == 5, safe.text

    person = client.post("/api/people", json={
        "name": "QA Volunteer", "role": "Volunteer", "availability": "Weekdays"
    })
    assert person.status_code == 200, person.text
    pid = person.json()["id"]

    delivery = client.post(f"/api/requests/{rid}/fulfillment/delivery", json={
        "assigned_person_id": pid, "scheduled_date": "2026-12-05",
        "start_time": "10:00", "end_time": "11:00", "location": "QA route"
    })
    assert delivery.status_code == 200, delivery.text
    did = delivery.json()["id"]

    overlapping = client.post(f"/api/requests/{rid}/fulfillment/delivery", json={
        "assigned_person_id": pid, "scheduled_date": "2026-12-05",
        "start_time": "10:30", "end_time": "11:30", "location": "QA route"
    })
    assert overlapping.status_code == 409, overlapping.text

    started = client.patch(f"/api/fulfillment/deliveries/{did}", json={
        "status": "In Progress"
    })
    assert started.status_code == 200 and started.json()["status"] == "In Progress"

    completed = client.patch(f"/api/fulfillment/deliveries/{did}", json={
        "status": "Completed", "outcome": "Fictional QA delivery completed"
    })
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "Completed"

    stock = client.get("/api/inventory").json()
    qa_stock = next(row for row in stock if row["id"] == iid)
    assert qa_stock["quantity"] == 0, qa_stock

    detail = client.get(f"/api/requests/{rid}/fulfillment")
    assert detail.status_code == 200, detail.text
    assert detail.json()["request"]["status"] == "Fulfilled"
    assert detail.json()["reservations"][0]["status"] == "Consumed"
    assert [event["event_type"] for event in detail.json()["events"]] == [
        "resources_reserved", "delivery_scheduled", "delivery_in_progress", "delivery_completed"
    ]
    movements = client.get(f"/api/inventory/{iid}/movements").json()
    assert sum(row["delta"] for row in movements if row["delta"] < 0) == -8
    print("PASS fulfillment intake -> reservation -> assignment -> delivery -> inventory distribution -> closure and event history")
