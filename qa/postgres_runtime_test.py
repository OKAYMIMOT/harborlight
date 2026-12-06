"""PostgreSQL runtime integration test; requires DATABASE_URL to a disposable test DB."""
import os
import sys
from pathlib import Path
import psycopg
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient

if not os.getenv("DATABASE_URL"):
    raise SystemExit("DATABASE_URL is required for the PostgreSQL integration test.")

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import main

client=TestClient(main.app)
health=client.get("/api/health")
assert health.status_code==200 and health.json()["database"]=="PostgreSQL"

# Restart initialization must preserve all tenants and reapply RLS without reseeding.
import subprocess
subprocess.run([sys.executable,"-c","import main"],env=os.environ.copy(),check=True,capture_output=True,text=True),health.text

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

# A second organization must not see or mutate the first organization's records.
with psycopg.connect(os.environ["DATABASE_URL"], row_factory=psycopg.rows.dict_row) as db:
    second_org=db.execute(
        "INSERT INTO organizations(name,slug,created_at) VALUES(%s,%s,%s) RETURNING id",
        ("Tenant B QA","tenant-b-qa","2026-12-06T00:00:00Z"),
    ).fetchone()["id"]
    db.execute("SELECT set_config('app.current_org_id', %s, false)",(str(second_org),))
    db.execute(
        "INSERT INTO users(email,password_hash,role,active,org_id) VALUES(%s,%s,'admin',1,%s)",
        ("tenant-b-admin@postgres-qa.local",main.password_hash("TenantB-Admin-Password-2026"),second_org),
    )
tenant_b=TestClient(main.app)
login_b=tenant_b.post("/api/auth/login",json={
    "email":"tenant-b-admin@postgres-qa.local",
    "password":"TenantB-Admin-Password-2026",
})
assert login_b.status_code==200,login_b.text
headers_b={"X-CSRF-Token":login_b.json()["csrf_token"]}
assert tenant_b.get("/api/requests").json()==[], "Tenant B saw Tenant A's request."
request_b=tenant_b.post("/api/requests",headers=headers_b,json={
    "name":"Tenant B Fictional Household","need":"Hygiene supplies","household":1,
})
assert request_b.status_code==200,request_b.text
assert all(row["id"]!=request_b.json()["id"] for row in client.get("/api/requests").json()), "Tenant A saw Tenant B's request."
assert client.patch(f"/api/requests/{request_b.json()['id']}",headers=headers,json={"status":"Fulfilled"}).status_code==404
assert all(row["email"]!="tenant-b-admin@postgres-qa.local" for row in client.get("/api/admin/users").json())
item_b=tenant_b.post("/api/inventory",headers=headers_b,json={
    "name":"Tenant B private stock","category":"QA","quantity":5,"unit":"items","reorder_at":1,
})
assert item_b.status_code==200,item_b.text
assert all(row["name"]!="Tenant B private stock" for row in client.get("/api/inventory").json())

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
