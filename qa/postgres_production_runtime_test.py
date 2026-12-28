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
# Reconcile a dispatched route using the candidate's restricted runtime identity.
packages = new_client.post("/api/st-josephs/package-batches", headers=new_headers, json={"prepared_qty": 4})
assert packages.status_code == 200, packages.text
schedule = new_client.post(
    "/api/st-josephs/deliveries", headers=new_headers,
    json={"delivery_address": "987 Fictional Way", "assigned_volunteer": "courier@example.invalid", "package_quantity": 2},
)
assert schedule.status_code == 200, schedule.text
delivery_url = f"/api/st-josephs/deliveries/{schedule.json()['id']}"


def dispatch_fixture(_):
    return new_client.patch(delivery_url, headers=new_headers, json={"status": "out_for_delivery", "idempotency_key": "pg-dispatch-fixture"})


with ThreadPoolExecutor(max_workers=2) as pool:
    dispatches = list(pool.map(dispatch_fixture, range(2)))
assert [dispatch.status_code for dispatch in dispatches] == [200, 200], [dispatch.text for dispatch in dispatches]
assert sum(bool(dispatch.json().get("idempotent_replay")) for dispatch in dispatches) == 1
for returned in (2, 0):
    failure = new_client.post(
        delivery_url + "/exception", headers=new_headers,
        json={"reason": "Fictional missed route", "return_bags_to_stock": True},
    )
    assert failure.status_code == 200 and failure.json()["returned_bags"] == returned, failure.text
stock = new_client.get("/api/inventory").json()
bag = next(item for item in stock if item["name"] == "Standard Household Bag")
assert len(stock) == 1 and bag["quantity"] == 4, stock
ledger = new_client.get(f"/api/inventory/{bag['id']}/movements").json()
assert sorted(row["delta"] for row in ledger) == [-2, 2, 4], ledger
reconciled = new_client.post(
    "/api/st-josephs/eod-closeout", headers=new_headers,
    json={"counts": [{"item_id": bag["id"], "opening_quantity": 0, "closing_quantity": 4}]},
)
assert reconciled.status_code == 200 and reconciled.json()["reconciled"], reconciled.text
print("PASS PostgreSQL dispatch replay, single return credit, and physical closeout")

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

# Deep-dive St. Joseph's & platform workflow coverage under restricted PostgreSQL + forced RLS:
# 1. Inventory lot receiving (exercises RETURNING id + sj_inventory_ledger FK)
lot_resp = client.post("/api/st-josephs/inventory/receive", headers=headers, json={
    "source_type": "donated", "donor_or_vendor": "Fictional Mountain Market",
    "item_name": "Canned Black Beans", "category": "Food", "quantity": 24, "unit": "cans",
    "best_by_date": "2027-06-30", "inspection_status": "accepted",
})
assert lot_resp.status_code == 200 and lot_resp.json().get("id"), lot_resp.text

# 2. General Household Bags + Rotating Bag Plans
# A new empty pantry must reject a check-in before any prepared bags exist.
bag_payload = {
    "household_name": "Fictional Bag Family", "household_size": 3, "bag_quantity": 1, "note": "PG QA bag test",
}
bag_stock = next((row for row in client.get("/api/inventory").json()
                  if row["name"].lower() in ("standard household bag", "general household bag")), None)
assert bag_stock is None or bag_stock["quantity"] == 0, bag_stock
blocked_bags = client.post("/api/st-josephs/give-bags", headers=headers, json=bag_payload)
assert blocked_bags.status_code == 409, blocked_bags.text
assert not any(row["name"] == bag_payload["household_name"] for row in client.get("/api/requests").json())
# Record three already-prepared fictional bags for the walk-in, proxy, and delivery through the package batch workflow,
# which creates both the prepared batch and its matching inventory stock.
bag_added = client.post("/api/st-josephs/package-batches", headers=headers, json={
    "package_type": bag_stock["name"] if bag_stock else "Standard Household Bag",
    "prepared_qty": 3,
})
assert bag_added.status_code == 200, bag_added.text
bag_id = next(row["id"] for row in client.get("/api/inventory").json()
              if row["name"].lower() in ("standard household bag", "general household bag"))
bags_resp = client.post("/api/st-josephs/give-bags", headers=headers, json=bag_payload)
assert bags_resp.status_code == 200 and bags_resp.json()["taken_from_batches"] == 1, bags_resp.text
assert next(row for row in client.get("/api/inventory").json() if row["id"] == bag_id)["quantity"] == 2
assert client.get("/api/st-josephs/rotating-bag-plans").status_code == 200

# 3. Household, Eligibility Review, Neighbor Authorization & Neighbor Proxy Pickup (all RETURNING id)
sj_hh = client.post("/api/st-josephs/households", headers=headers, json={
    "primary_contact": "Fictional Eligibility Neighbor", "household_size": 4,
    "county": "San Bernardino", "zip_code": "92315", "phone": "555-0102",
})
assert sj_hh.status_code == 200 and sj_hh.json().get("id"), sj_hh.text
sj_hh_id = sj_hh.json()["id"]
elig = client.post("/api/st-josephs/eligibility", headers=headers, json={
    "household_id": sj_hh_id, "status": "approved", "notes": "Fictional PG review",
})
assert elig.status_code == 200 and elig.json().get("id"), elig.text
nauth = client.post("/api/st-josephs/neighbor-authorizations", headers=headers, json={
    "household_id": sj_hh_id, "representative_name": "Fictional Proxy Neighbor",
    "authorization_details": "Signed fictional proxy", "expires_on": "2027-12-31",
})
assert nauth.status_code == 200 and nauth.json().get("id"), nauth.text
npickup = client.post("/api/st-josephs/neighbor-pickups", headers=headers, json={
    "authorization_id": nauth.json()["id"], "package_type": "standard_bag", "package_quantity": 1,
})
assert npickup.status_code == 200 and npickup.json().get("visit_id"), npickup.text
assert npickup.json().get("representative_counted_as_recipient") is False

# 4. Expenses, CSV Export, Contacts, Partner Export & Volunteer RBAC Denial
exp = client.post("/api/st-josephs/expenses", headers=headers, json={
    "vendor": "Fictional Produce Co", "category": "Food Purchase",
    "amount": 42.50, "purpose": "PG QA expense",
})
assert exp.status_code == 200 and exp.json().get("id"), exp.text
exp_csv = client.get("/api/st-josephs/expenses/export.csv")
assert exp_csv.status_code == 200 and "Fictional Produce Co" in exp_csv.text
contact = client.post("/api/st-josephs/contacts", headers=headers, json={
    "organization_name": "Fictional Rotary Club", "contact_name": "Alex Donor",
    "category": "donor", "email": "rotary@example.invalid",
})
assert contact.status_code == 200 and contact.json().get("id"), contact.text
partner_exp = client.post("/api/st-josephs/reports/partner-export", headers=headers, json={
    "partner_name": "Feeding America Test", "period_start": "2026-12-01", "period_end": "2026-12-31",
})
assert partner_exp.status_code == 200 and partner_exp.json().get("export_id") and partner_exp.json().get("partner_certified") is False, partner_exp.text

# 5. Home Deliveries + Driver-Scoped RBAC (delivery_volunteer sees only assigned stops, 403 on requests & expenses)
driver_email = "pg-driver@example.invalid"
driver_pw = "Driver-PG-Password-2026!"
assert client.post("/api/admin/users", headers=headers, json={"email": driver_email, "password": driver_pw, "role": "staff"}).status_code == 200
assert client.post("/api/st-josephs/roles", headers=headers, json={"user_email": driver_email, "role": "delivery_volunteer"}).status_code == 200
deliv = client.post("/api/st-josephs/deliveries", headers=headers, json={
    "household_id": sj_hh_id, "delivery_address": "123 Fictional Pine Way",
    "assigned_volunteer": driver_email, "package_type": "standard_bag", "package_quantity": 1,
})
assert deliv.status_code == 200 and deliv.json().get("id"), deliv.text
deliv_id = deliv.json()["id"]
driver_client = TestClient(main.app, base_url="https://harborlight.test")
d_login = driver_client.post("/api/auth/login", json={"email": driver_email, "password": driver_pw})
assert d_login.status_code == 200
d_headers = {"X-CSRF-Token": d_login.json()["csrf_token"]}
assert driver_client.get("/api/requests").status_code == 403
assert driver_client.get("/api/st-josephs/expenses").status_code == 403
driver_stops = driver_client.get("/api/st-josephs/deliveries")
driver_stops_payload = driver_stops.json()
driver_stops_list = driver_stops_payload.get("deliveries", []) if isinstance(driver_stops_payload, dict) else driver_stops_payload
assert driver_stops.status_code == 200 and any(s["id"] == deliv_id for s in driver_stops_list), driver_stops.text
assert driver_client.patch(f"/api/st-josephs/deliveries/{deliv_id}/status", headers=d_headers, json={"status": "out_for_delivery"}).status_code == 200
assert driver_client.patch(f"/api/st-josephs/deliveries/{deliv_id}/status", headers=d_headers, json={"status": "delivered"}).status_code == 200

# 6. Volunteer Shifts (create, assign, check-in, check-out)
shift_vol = client.post("/api/people", headers=headers, json={"name": "Fictional Shift Helper", "role": "Volunteer", "email": "shift-helper@example.invalid"})
assert shift_vol.status_code == 200
shift = client.post("/api/shifts", headers=headers, json={
    "title": "Fictional Morning Pantry", "shift_date": "2026-12-27", "start_time": "09:00", "end_time": "12:00", "location": "Main Hall", "capacity": 4,
})
assert shift.status_code == 200, shift.text
assign = client.post(f"/api/shifts/{shift.json()['id']}/assignments", headers=headers, json={"person_id": shift_vol.json()["id"]})
assert assign.status_code == 200, assign.text
aid = assign.json()["id"]
assert client.patch(f"/api/shift-assignments/{aid}", headers=headers, json={"status": "Checked in"}).status_code == 200
assert client.patch(f"/api/shift-assignments/{aid}", headers=headers, json={"status": "Completed"}).status_code == 200

# 7. CSV Spreadsheet Importer (preview + commit)
csv_data = "Name,Category,Quantity,Unit\nFictional Imported Pasta,Food,15,boxes\n"
imp_prev = client.post("/api/import/preview", headers=headers, json={"target": "inventory", "csv_text": csv_data})
assert imp_prev.status_code == 200 and imp_prev.json()["ready_count"] == 1, imp_prev.text
imp_comm = client.post("/api/import/commit", headers=headers, json={"target": "inventory", "csv_text": csv_data})
assert imp_comm.status_code == 200 and imp_comm.json()["imported"] == 1, imp_comm.text

# 8. QR Pantry Card & Non-Admin Volunteer PII Redaction
qr_hh = client.post("/api/requests", headers=headers, json={
    "name": "Fictional QR Family", "phone": "555-0199", "email": "qr-family@example.invalid", "need": "Food box", "household": 2,
})
assert qr_hh.status_code == 200
card = client.get(f"/api/requests/{qr_hh.json()['id']}/pantry-card")
assert card.status_code == 200 and card.json().get("qr_token"), card.text
lookup = client.get(f"/api/requests/by-qr/{card.json()['qr_token']}")
assert lookup.status_code == 200 and lookup.json()["id"] == qr_hh.json()["id"]
staff_reqs = staff_client.get("/api/requests")
assert staff_reqs.status_code == 200
qr_for_staff = next(r for r in staff_reqs.json() if r["id"] == qr_hh.json()["id"])
assert qr_for_staff.get("phone") != "555-0199" and qr_for_staff.get("email") != "qr-family@example.invalid"
assert staff_client.get("/api/admin/users").status_code == 403
assert staff_client.get("/api/export/requests").status_code == 403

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
