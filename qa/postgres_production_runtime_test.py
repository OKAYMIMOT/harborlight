"""Smoke-test Harborlight with a restricted non-owner PostgreSQL runtime role."""
import os
import sys
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import main

assert main.APP_ENV=="production"
client=TestClient(main.app,base_url="https://harborlight.test")
health=client.get("/api/health")
assert health.status_code==200 and health.json()["database"]=="PostgreSQL",health.text
ready=client.get("/api/health/ready")
assert ready.status_code==200,ready.text
login=client.post("/api/auth/login",json={
    "email":os.environ["ADMIN_EMAIL"],
    "password":os.environ["ADMIN_PASSWORD"],
})
assert login.status_code==200,login.text
assert login.json()["mfa_enrollment_required"] is True,login.json()
me=client.get("/api/auth/me")
assert me.status_code==200 and me.json()["mfa_enrollment_required"] is True,me.text
headers={"X-CSRF-Token":login.json()["csrf_token"]}
restricted=client.get("/api/requests")
assert restricted.status_code==403 and restricted.json().get("mfa_enrollment_required"),restricted.text
setup=client.post("/api/auth/mfa/setup",headers=headers,json={"password":os.environ["ADMIN_PASSWORD"]})
assert setup.status_code==200,setup.text
secret=setup.json()["secret"]
confirmation=client.post("/api/auth/mfa/confirm",headers=headers,json={"totp_code":main._totp_code(secret)})
assert confirmation.status_code==200,confirmation.text
assert len(confirmation.json()["recovery_codes"])==10
disable=client.post("/api/auth/mfa/disable",headers=headers,json={})
assert disable.status_code==403,disable.text
listing=client.get("/api/requests")
assert listing.status_code==200,listing.text
assert main.PASSWORD_MIN_LENGTH==16
short_staff=client.post("/api/admin/users",headers=headers,json={
    "email":"short-password@example.invalid","password":"A"*15,"role":"staff",
})
assert short_staff.status_code==400 and "16" in short_staff.json()["detail"],short_staff.text
valid_staff=client.post("/api/admin/users",headers=headers,json={
    "email":"valid-password@example.invalid","password":"A"*16,"role":"staff",
})
assert valid_staff.status_code==200,valid_staff.text
short_change=client.post("/api/auth/change-password",headers=headers,json={
    "current_password":os.environ["ADMIN_PASSWORD"],"new_password":"A"*15,
})
assert short_change.status_code==400 and "16" in short_change.json()["detail"],short_change.text
created=client.post("/api/requests",headers=headers,json={
    "name":"Restricted Runtime QA Household","need":"Food assistance","household":2,
})
assert created.status_code==200,created.text
assert any(row["id"]==created.json()["id"] for row in client.get("/api/requests").json())

with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    role=db.execute("SELECT rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit FROM pg_roles WHERE rolname=current_user").fetchone()
    assert role==(False,False,False,False,False),role
    owner=db.execute("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='requests'::regclass").fetchone()[0]
    assert owner!=db.execute("SELECT current_user").fetchone()[0],owner
    blocked=False
    try:
        db.execute("ALTER TABLE requests DISABLE ROW LEVEL SECURITY")
    except psycopg.errors.InsufficientPrivilege:
        blocked=True
    assert blocked,"Runtime role unexpectedly has permission to disable tenant RLS."
    db.rollback()

assert main.verify_audit_chain(main.DEFAULT_ORG_ID)["valid"] is True
print("PASS production startup with non-owner NOBYPASSRLS runtime role, forced RLS, mandatory administrator MFA enrollment, read/write API, and append-only audit.")
