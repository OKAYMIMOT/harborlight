"""Verify inventory stock remains nonnegative under concurrent decrements."""
import os,tempfile,subprocess,sys,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];td=Path(tempfile.mkdtemp(prefix="hl-concurrency-"));db=td/"test.db"
env=os.environ.copy();env.update({"DATABASE_PATH":str(db),"APP_ENV":"development","AUTH_DISABLED":"false","COOKIE_SECURE":"false","ADMIN_EMAIL":"admin@qa.local","ADMIN_PASSWORD":"Concurrency-Test-Password-2026","SEED_DEMO_DATA":"false"})
code=r'''
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
import main
c=TestClient(main.app)
l=c.post("/api/auth/login",json={"email":"admin@qa.local","password":"Concurrency-Test-Password-2026"});csrf=l.json()["csrf_token"];cookies=dict(c.cookies)
item=c.post("/api/inventory",headers={"X-CSRF-Token":csrf},json={"name":"Concurrent stock","category":"QA","quantity":10}).json()
def remove(_):
    with TestClient(main.app) as client:
        return client.post(f"/api/inventory/{item['id']}/movement",cookies=cookies,headers={"X-CSRF-Token":csrf},json={"delta":-1,"reason":"QA"}).status_code
with ThreadPoolExecutor(max_workers=20) as pool:statuses=list(pool.map(remove,range(20)))
remaining=main.one("SELECT quantity FROM inventory WHERE id=?",(item["id"],))["quantity"]
assert remaining==0,(remaining,statuses)
assert statuses.count(200)==10,statuses
assert statuses.count(409)==10,statuses
assert main.one("SELECT COUNT(*) n FROM movements WHERE item_id=? AND delta=-1",(item["id"],))["n"]==10
print("PASS concurrent decrements: 10 successful, 10 safely rejected, no negative stock")
'''
try:
    r=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(r.stdout,end="")
    if r.returncode:print(r.stderr);raise SystemExit(r.returncode)
finally:shutil.rmtree(td,ignore_errors=True)
