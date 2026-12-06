"""PostgreSQL runtime integration test; requires DATABASE_URL to a disposable test DB."""
import os
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient

if not os.getenv("DATABASE_URL"):
    raise SystemExit("DATABASE_URL is required for the PostgreSQL integration test.")

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import main

client=TestClient(main.app)
health=client.get("/api/health")
assert health.status_code==200 and health.json()["database"]=="PostgreSQL",health.text

login=client.post("/api/auth/login",json={
    "email":os.environ["ADMIN_EMAIL"],
    "password":os.environ["ADMIN_PASSWORD"],
})
assert login.status_code==200,login.text
csrf=login.json()["csrf_token"]
headers={"X-CSRF-Token":csrf}

request=client.post("/api/requests",headers=headers,json={
    "name":"PostgreSQL QA Household","need":"Food assistance","household":2,
})
assert request.status_code==200,request.text
assert client.get("/api/requests").status_code==200

person=client.post("/api/people",headers=headers,json={
    "name":"PostgreSQL QA Volunteer","role":"Volunteer","skills":"Packing",
})
assert person.status_code==200,person.text
shift=client.post("/api/shifts",headers=headers,json={
    "person_id":person.json()["id"],"title":"Packing","shift_date":"2026-12-10",
    "start_time":"09:00","end_time":"12:00",
})
assert shift.status_code==200,shift.text
conflict=client.post("/api/shifts",headers=headers,json={
    "person_id":person.json()["id"],"title":"Overlap","shift_date":"2026-12-10",
    "start_time":"11:00","end_time":"13:00",
})
assert conflict.status_code==409,conflict.text

item=client.post("/api/inventory",headers=headers,json={
    "name":"PostgreSQL concurrent stock","category":"QA","quantity":10,
    "unit":"items","reorder_at":1,
})
assert item.status_code==200,item.text
item_id=item.json()["id"]
cookies=dict(client.cookies)

def decrement(_):
    with TestClient(main.app) as worker:
        return worker.post(
            f"/api/inventory/{item_id}/movement",
            cookies=cookies,headers=headers,
            json={"delta":-1,"reason":"PostgreSQL concurrency test"},
        ).status_code

with ThreadPoolExecutor(max_workers=20) as pool:
    statuses=list(pool.map(decrement,range(20)))
remaining=main.one("SELECT quantity FROM inventory WHERE id=?",(item_id,))
assert remaining["quantity"]==0,remaining
assert statuses.count(200)==10,statuses
assert statuses.count(409)==10,statuses
ledger=main.one("SELECT COUNT(*) AS total FROM movements WHERE item_id=? AND delta=-1",(item_id,))
assert ledger["total"]==10,ledger

donor=client.post("/api/donors",headers=headers,json={"name":"PostgreSQL QA Donor","amount":10})
assert donor.status_code==200,donor.text
assert client.get("/api/report").status_code==200
assert client.get("/api/admin/audit").status_code==200
print("PASS PostgreSQL runtime: auth, schema, inserts, joins, reports, constraints, row locking, and inventory concurrency")
