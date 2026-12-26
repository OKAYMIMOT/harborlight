"""Smoke-test Harborlight with a restricted non-owner PostgreSQL runtime role."""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import main
from scripts.recover_admin_mfa import recover_admin_mfa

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
# The original mobile test used SQLite; exercise live-dashboard routes under
# the actual non-owner PostgreSQL identity and production security settings.
assert client.post("/api/auth/demo-login").status_code == 404
for route in ("/api/st-josephs/home","/api/st-josephs/rotating-bag-plans",
              "/api/st-josephs/needs","/api/st-josephs/inventory/lots",
              "/api/st-josephs/package-batches","/api/st-josephs/contacts",
              "/api/st-josephs/expenses","/api/st-josephs/expenses/summary",
              "/api/assist/intake/suggest","/api/attention-queue"):
    response = client.get(route)
    assert response.status_code == 200, (route,response.status_code,response.text[:500])
# Persisted movement and replay record must commit or roll back together.
item = client.post("/api/inventory", headers=headers, json={
    "name": "Fictional QA Beans", "category": "Food", "quantity": 10, "unit": "cans",
})
assert item.status_code == 200
iid = item.json()["id"]
movement_path = f"/api/inventory/{iid}/movement"
retry_key = str(uuid4())
keyed_headers = {**headers, "Idempotency-Key": retry_key}
delta = {"delta": 2, "reason": "Fictional QA receipt"}

def submit_movement():
    return client.post(movement_path, headers=keyed_headers, json=delta)

def verify_stock(quantity, adjustments):
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute("SELECT set_config('app.current_org_id', %s, true)", (str(main.DEFAULT_ORG_ID),))
        assert db.execute("SELECT quantity FROM inventory WHERE id=%s", (iid,)).fetchone() == (quantity,)
        ledger = db.execute("SELECT delta FROM movements WHERE item_id=%s ORDER BY id", (iid,)).fetchall()
        assert ledger == [(10,)] + [(2,)] * adjustments

verify_stock(10, 0)
# A simulated failure after the stock write must leave the operation retryable.
with patch("connectivity_resilience.save_result", side_effect=RuntimeError("fixture rollback")):
    try:
        submit_movement()
    except RuntimeError as error:
        assert str(error) == "fixture rollback"
    else:
        raise AssertionError("Fixture did not interrupt the transaction")
verify_stock(10, 0)
with ThreadPoolExecutor(max_workers=2) as pool:
    responses = list(pool.map(lambda _: submit_movement(), range(2)))
assert [r.status_code for r in responses] == [200, 200]
assert sorted(r.headers["X-Idempotency-Replayed"] for r in responses) == ["false", "true"]
assert responses[0].json() == responses[1].json()
assert responses[0].json()["quantity"] == 12
verify_stock(12, 1)
replayed = submit_movement()
assert replayed.status_code == 200 and replayed.headers["X-Idempotency-Replayed"] == "true"
assert client.post(movement_path, headers=keyed_headers, json={**delta, "delta": 3}).status_code == 409
assert client.post(movement_path, headers={"Idempotency-Key": retry_key}, json=delta).status_code == 403
anonymous = TestClient(main.app, base_url="https://harborlight.test")
assert anonymous.post(movement_path, headers=keyed_headers, json=delta).status_code == 401
with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    db.execute("SELECT set_config('app.current_org_id', %s, true)", (str(main.DEFAULT_ORG_ID),))
    assert db.execute("SELECT action_state FROM idempotency_records WHERE idempotency_key=%s", (retry_key,)).fetchall() == [("saved",)]
    db.execute("SELECT set_config('app.current_org_id', '-1', true)")
    assert db.execute("SELECT 1 FROM idempotency_records WHERE idempotency_key=%s", (retry_key,)).fetchone() is None
    assert db.execute("SELECT 1 FROM inventory WHERE id=%s", (iid,)).fetchone() is None
verify_stock(12, 1)
assert main.PASSWORD_MIN_LENGTH>=8
short_staff=client.post("/api/admin/users",headers=headers,json={
    "email":"short-password@example.invalid","password":"A"*(main.PASSWORD_MIN_LENGTH-1),"role":"staff",
})
assert short_staff.status_code==400 and str(main.PASSWORD_MIN_LENGTH) in short_staff.json()["detail"],short_staff.text
valid_staff=client.post("/api/admin/users",headers=headers,json={
    "email":"valid-password@example.invalid","password":"A"*max(16,main.PASSWORD_MIN_LENGTH),"role":"staff",
})
assert valid_staff.status_code==200,valid_staff.text
staff_client = TestClient(main.app, base_url="https://harborlight.test")
staff_login = staff_client.post("/api/auth/login", json={
    "email": "valid-password@example.invalid", "password": "A" * max(16, main.PASSWORD_MIN_LENGTH),
})
assert staff_login.status_code == 200
staff_headers = {"X-CSRF-Token": staff_login.json()["csrf_token"], "Idempotency-Key": retry_key}
assert staff_client.get(f"/api/resilience/idempotency/{retry_key}").json()["action_state"] == "not_found"
assert staff_client.post(movement_path, headers=staff_headers, json=delta).status_code == 409
verify_stock(12, 1)
short_change=client.post("/api/auth/change-password",headers=headers,json={
    "current_password":os.environ["ADMIN_PASSWORD"],"new_password":"A"*(main.PASSWORD_MIN_LENGTH-1),
})
assert short_change.status_code==400 and str(main.PASSWORD_MIN_LENGTH) in short_change.json()["detail"],short_change.text

# Provisioning uses isolated tenants and includes membership, session and audit in one commit.
new_pantry = {"pantry_name": "Fictional Citrus Pantry", "email": "citrus@qa.invalid",
              "password": "Fictional-Citrus-2026!", "primary_color": "#124578"}
registration_url = "/api/auth/register-pantry"
def pantry_client():
    return TestClient(main.app, base_url="https://harborlight.test")

with patch.dict(os.environ, {"PANTRY_REGISTRATION_ENABLED": "false"}):
    assert pantry_client().post(registration_url, json=new_pantry).status_code == 403
with patch("main.append_audit_event", side_effect=RuntimeError("fixture rollback")):
    failed = TestClient(main.app, base_url="https://harborlight.test", raise_server_exceptions=False)
    assert failed.post(registration_url, json=new_pantry).status_code == 500
    assert "hl_session" not in failed.cookies

def register_fixture(_):
    applicant = pantry_client()
    return applicant, applicant.post(registration_url, json=new_pantry)

with ThreadPoolExecutor(max_workers=2) as pool:
    attempts = list(pool.map(register_fixture, range(2)))
assert sorted(r.status_code for _, r in attempts) == [201, 409]
new_client, registered = next((c, r) for c, r in attempts if r.status_code == 201)
assert registered.json()["org_slug"] == "fictional-citrus-pantry"
assert registered.json()["branding"]["primary_color"] == "#124578"
assert registered.json()["mfa_enrollment_required"] is True
assert new_client.get("/api/inventory").status_code == 403
new_headers = {"X-CSRF-Token": registered.json()["csrf_token"]}
setup = new_client.post("/api/auth/mfa/setup", headers=new_headers, json={"password": new_pantry["password"]})
assert setup.status_code == 200
confirm = new_client.post("/api/auth/mfa/confirm", headers=new_headers, json={"totp_code": main._totp_code(setup.json()["secret"])})
assert confirm.status_code == 200
assert new_client.get("/api/resilience/idempotency/" + retry_key).json()["action_state"] == "not_found"
assert new_client.post(movement_path, headers={**new_headers,"Idempotency-Key":retry_key}, json=delta).status_code == 404
old_brand = client.get("/api/pantry/branding").json()
changed = new_client.patch("/api/pantry/branding", headers=new_headers, json={"primary_color":"#113355","org_id":main.DEFAULT_ORG_ID})
assert changed.status_code == 200 and changed.json()["primary_color"] == "#113355"
assert client.get("/api/pantry/branding").json() == old_brand
challenged = pantry_client().post("/api/auth/login", json={"email":new_pantry["email"], "password":new_pantry["password"]})
assert challenged.status_code == 200 and challenged.json()["mfa_required"]
with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    org_id = registered.json()["org_id"]
    db.execute("SELECT set_config('app.current_org_id', %s, true)", (str(org_id),))
    assert db.execute("SELECT count(*) FROM organizations WHERE name=%s", (new_pantry["pantry_name"],)).fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM users WHERE org_id=%s AND email=%s", (org_id,new_pantry["email"])).fetchone() == (1,)
    assert db.execute("SELECT role,status FROM organization_memberships WHERE org_id=%s", (org_id,)).fetchall() == [("admin","active")]
    assert db.execute("SELECT count(*) FROM audit_log WHERE action='pantry_registered' AND org_id=%s", (org_id,)).fetchone() == (1,)
assert main.verify_audit_chain(main.DEFAULT_ORG_ID)["valid"]
verify_stock(12,1)

recovery_password="RecoveryAdminPassword2026!"
recovery_user=client.post("/api/admin/users",headers=headers,json={
    "email":"mfa-recovery-admin@example.invalid","password":recovery_password,"role":"admin",
})
assert recovery_user.status_code==200,recovery_user.text
recovery_client=TestClient(main.app,base_url="https://harborlight.test")
recovery_login=recovery_client.post("/api/auth/login",json={
    "email":"mfa-recovery-admin@example.invalid","password":recovery_password,
})
assert recovery_login.status_code==200 and recovery_login.json()["mfa_enrollment_required"],recovery_login.text
recovery_headers={"X-CSRF-Token":recovery_login.json()["csrf_token"]}
recovery_setup=recovery_client.post("/api/auth/mfa/setup",headers=recovery_headers,json={"password":recovery_password})
assert recovery_setup.status_code==200,recovery_setup.text
recovery_confirm=recovery_client.post(
    "/api/auth/mfa/confirm",headers=recovery_headers,
    json={"totp_code":main._totp_code(recovery_setup.json()["secret"])},
)
assert recovery_confirm.status_code==200,recovery_confirm.text
with psycopg.connect(os.environ["SCHEMA_MIGRATION_DATABASE_URL"]) as migration:
    org_slug=migration.execute(
        "SELECT slug FROM organizations WHERE id=%s",(main.DEFAULT_ORG_ID,)
    ).fetchone()[0]
recovery_result=recover_admin_mfa(
    os.environ["SCHEMA_MIGRATION_DATABASE_URL"],
    org_slug,
    "mfa-recovery-admin@example.invalid",
    "INC-2026-RECOVERY-01",
    "operations-lead",
    "executive-approver",
    "Offline identity verification completed using approved independent records.",
    confirm=True,
)
assert recovery_result["sessions_revoked"]>=1,recovery_result
with psycopg.connect(os.environ["SCHEMA_MIGRATION_DATABASE_URL"]) as audit_db:
    audit_db.execute(
        "SELECT set_config('app.current_org_id', %s, true)",
        (str(main.DEFAULT_ORG_ID),),
    )
    recovery_audit=audit_db.execute(
        "SELECT detail FROM audit_log WHERE org_id=%s AND action=%s ORDER BY id DESC LIMIT 1",
        (main.DEFAULT_ORG_ID,"ADMIN_MFA_OFFLINE_RECOVERY"),
    ).fetchone()
assert recovery_audit and f"target_user_id={recovery_result['user_id']}" in recovery_audit[0],recovery_audit
assert main.verify_audit_chain(main.DEFAULT_ORG_ID)["valid"] is True
assert recovery_client.get("/api/auth/me").json()["authenticated"] is False
recovery_relogin=recovery_client.post("/api/auth/login",json={
    "email":"mfa-recovery-admin@example.invalid","password":recovery_password,
})
assert recovery_relogin.status_code==200 and recovery_relogin.json()["mfa_enrollment_required"],recovery_relogin.text
recovery_restricted=recovery_client.get("/api/requests")
assert recovery_restricted.status_code==403 and recovery_restricted.json().get("mfa_enrollment_required"),recovery_restricted.text

created=client.post("/api/requests",headers=headers,json={
    "name":"Restricted Runtime QA Household","need":"Food assistance","household":2,
})
assert created.status_code==200,created.text
created_rid=created.json()["id"]
assert any(row["id"]==created_rid for row in client.get("/api/requests").json())

# Traceable soft-archive / void flows must succeed under least-privilege runtime (no table DELETE grants).
archived_req=client.delete(f"/api/requests/{created_rid}",headers=headers)
assert archived_req.status_code==200 and archived_req.json().get("archived") is True,archived_req.text
assert not any(row["id"]==created_rid for row in client.get("/api/requests").json())
assert any(row["id"]==created_rid and row["status"]=="Archived" for row in client.get("/api/requests?include_archived=true").json())

created_vol=client.post("/api/people",headers=headers,json={
    "name":"Restricted Runtime QA Volunteer","role":"Distribution","email":"qa-vol@example.invalid",
})
assert created_vol.status_code==200,created_vol.text
vol_id=created_vol.json()["id"]
assert any(row["id"]==vol_id for row in client.get("/api/people").json())
deactivated_vol=client.delete(f"/api/people/{vol_id}",headers=headers)
assert deactivated_vol.status_code==200 and deactivated_vol.json().get("archived") is True,deactivated_vol.text
assert not any(row["id"]==vol_id for row in client.get("/api/people").json())
assert any(row["id"]==vol_id and row["status"]=="Inactive" for row in client.get("/api/people?include_inactive=true").json())

# Atomic donor + donation write and admin user membership creation/sync under restricted runtime.
qa_donor=client.post("/api/donors",headers=headers,json={"name":"Fictional PG Donor","donor_type":"Food donor"})
assert qa_donor.status_code==200,qa_donor.text
qa_donation=client.post(f"/api/donors/{qa_donor.json()['id']}/donations",headers=headers,json={
    "donation_type":"Monetary","amount":50.0,"currency":"USD","payment_method":"Card","received_at":"2026-12-26",
})
assert qa_donation.status_code==200,qa_donation.text
with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    db.execute("SELECT set_config('app.current_org_id', %s, true)", (str(main.DEFAULT_ORG_ID),))
    assert db.execute("SELECT last_gift FROM donors WHERE id=%s", (qa_donor.json()["id"],)).fetchone() == ("2026-12-26",)
    assert db.execute(
        "SELECT role,status FROM organization_memberships WHERE org_id=%s AND user_id=%s",
        (main.DEFAULT_ORG_ID, valid_staff.json()["id"]),
    ).fetchone() == ("staff", "active")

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
