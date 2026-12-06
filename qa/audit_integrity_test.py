"""Tamper-evident audit-chain integration tests using an isolated SQLite database."""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-audit-"))
env=os.environ.copy()
env.update({"DATABASE_PATH":str(td/"audit.db"),"APP_ENV":"development","AUTH_DISABLED":"false","COOKIE_SECURE":"false","ADMIN_EMAIL":"audit-admin@test.local","ADMIN_PASSWORD":"Audit-Admin-Password-2026","SEED_DEMO_DATA":"false"})
code=r'''
from fastapi.testclient import TestClient
import main,sqlite3
client=TestClient(main.app)
login=client.post("/api/auth/login",json={"email":"audit-admin@test.local","password":"Audit-Admin-Password-2026"})
assert login.status_code==200,login.text
csrf=login.json()["csrf_token"]
headers={"X-CSRF-Token":csrf}
created=client.post("/api/requests",headers=headers,json={"name":"Fictional audit QA","need":"Food"})
assert created.status_code==200,created.text
verified=client.get("/api/admin/audit/verify")
assert verified.status_code==200,verified.text
assert verified.json()["valid"] is True
assert verified.json()["checked"]>=1
rows=client.get("/api/admin/audit")
assert rows.status_code==200 and rows.json()
assert all(row["entry_hash"] and len(row["entry_hash"])==64 for row in rows.json())
assert main.verify_audit_chain(main.DEFAULT_ORG_ID)["valid"] is True
# The database itself rejects mutation and deletion, not just the HTTP API.
try:
    main.run("UPDATE audit_log SET detail=? WHERE id=? ",("tampered",rows.json()[0]["id"]))
    raise AssertionError("Audit update unexpectedly succeeded")
except sqlite3.IntegrityError:
    pass
try:
    main.run("DELETE FROM audit_log WHERE id=?",(rows.json()[0]["id"],))
    raise AssertionError("Audit deletion unexpectedly succeeded")
except sqlite3.IntegrityError:
    pass
assert main.verify_audit_chain(main.DEFAULT_ORG_ID)["valid"] is True
print("PASS SQLite audit hash chain, admin verification endpoint, and database-enforced append-only protection")
'''
try:
    result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
    print(result.stdout,end="")
    if result.returncode:
        print(result.stderr)
        raise SystemExit(result.returncode)
finally:
    shutil.rmtree(td,ignore_errors=True)
