"""Tests for admin-only sensitive PII access, driver-scoped delivery routes, and volunteer role isolation."""
from __future__ import annotations

from fastapi.testclient import TestClient


def _login(client: TestClient, email: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


def test_admin_volunteer_and_driver_privacy_isolation(tmp_path):
    db_file = tmp_path / "privacy_roles.db"
    import main as m

    orig_db, orig_auth, orig_mfa, orig_email, orig_pw = (
        m.DB,
        m.AUTH_DISABLED,
        m.MFA_REQUIRED_FOR_ADMINS,
        m.ADMIN_EMAIL,
        m.ADMIN_PASSWORD,
    )
    try:
        m.DB = str(db_file)
        m.AUTH_DISABLED = False
        m.MFA_REQUIRED_FOR_ADMINS = False
        m.ADMIN_EMAIL = "admin@harborlight.test"
        m.ADMIN_PASSWORD = "AdminPass123!"
        m.init()
        m.run(
            "INSERT INTO users(email,password_hash,role,active,org_id) VALUES(?,?,?,1,?)",
            ("admin@harborlight.test", m.password_hash("AdminPass123!"), "admin", m.DEFAULT_ORG_ID),
        )
        client = TestClient(m.app)

        # 1. Admin logs in and creates a household with sensitive phone & email
        admin_csrf = _login(client, "admin@harborlight.test", "AdminPass123!")
        me_admin = client.get("/api/auth/me").json()
        assert me_admin["role"] == "admin"
        assert me_admin["sj_role"] == "director"

        hh = client.post(
            "/api/requests",
            json={
                "name": "Vulnerable Family A",
                "phone": "555-999-1234",
                "email": "familya@example.org",
                "household": 4,
                "need": "Weekly Food Box",
                "urgency": "Standard",
                "notes": "Homebound",
            },
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert hh.status_code == 200, hh.text
        hh_id = hh.json()["id"]

        # Create a staff volunteer account (intake_staff) and a delivery driver account (delivery_volunteer)
        r_vol = client.post(
            "/api/admin/users",
            json={"email": "vol@harborlight.test", "password": "VolPassword123!", "role": "staff"},
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert r_vol.status_code == 200, r_vol.text
        client.post(
            "/api/st-josephs/rbac/assign",
            json={"user_email": "vol@harborlight.test", "role": "intake_staff"},
            headers={"X-CSRF-Token": admin_csrf},
        )

        r_drv = client.post(
            "/api/admin/users",
            json={"email": "driver1@harborlight.test", "password": "DrvPassword123!", "role": "staff"},
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert r_drv.status_code == 200, r_drv.text
        client.post(
            "/api/st-josephs/rbac/assign",
            json={"user_email": "driver1@harborlight.test", "role": "delivery_volunteer"},
            headers={"X-CSRF-Token": admin_csrf},
        )

        packed = client.post("/api/st-josephs/package-batches", json={"prepared_qty": 3}, headers={"X-CSRF-Token": admin_csrf})
        assert packed.status_code == 200
        # Admin schedules two deliveries: one for driver1, one for driver2
        d1 = client.post(
            "/api/st-josephs/deliveries",
            json={
                "household_id": hh_id,
                "delivery_address": "101 Pine St, Big Bear, CA 92315",
                "delivery_instructions": "Leave at porch",
                "assigned_volunteer": "driver1@harborlight.test",
                "package_type": "Household Bag",
                "package_quantity": 1,
            },
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert d1.status_code == 200, d1.text
        d1_id = d1.json()["id"]

        d2 = client.post(
            "/api/st-josephs/deliveries",
            json={
                "household_id": hh_id,
                "delivery_address": "202 Oak Ave, Big Bear, CA 92315",
                "delivery_instructions": "Ring bell",
                "assigned_volunteer": "driver2@harborlight.test",
                "package_type": "Household Bag",
                "package_quantity": 2,
            },
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert d2.status_code == 200, d2.text
        d2_id = d2.json()["id"]

        # Admin sees full PII and all deliveries
        admin_reqs = client.get("/api/requests").json()
        assert any(r["phone"] == "555-999-1234" and r["email"] == "familya@example.org" for r in admin_reqs)
        admin_dels = client.get("/api/st-josephs/deliveries").json()["deliveries"]
        assert len(admin_dels) == 2
        assert client.get("/api/export/requests").status_code == 200

        # 2. General volunteer logs in: PII redacted, no delivery addresses, no CSV export
        client.post("/api/auth/logout", json={}, headers={"X-CSRF-Token": admin_csrf})
        vol_csrf = _login(client, "vol@harborlight.test", "VolPassword123!")
        me_vol = client.get("/api/auth/me").json()
        assert me_vol["role"] == "staff"
        assert me_vol["sj_role"] == "intake_staff"

        vol_reqs = client.get("/api/requests").json()
        assert len(vol_reqs) >= 1
        for r in vol_reqs:
            assert r["phone"] == ""
            assert r["email"] == ""
            assert r.get("pii_redacted") is True
        assert client.get("/api/st-josephs/deliveries").status_code == 403
        assert client.get("/api/export/requests").status_code == 403

        # 3. Delivery driver logs in: ONLY sees their own assigned stop, cannot access /api/requests or other drivers' stops
        client.post("/api/auth/logout", json={}, headers={"X-CSRF-Token": vol_csrf})
        drv_csrf = _login(client, "driver1@harborlight.test", "DrvPassword123!")
        me_drv = client.get("/api/auth/me").json()
        assert me_drv["sj_role"] == "delivery_volunteer"

        drv_dels = client.get("/api/st-josephs/deliveries").json()["deliveries"]
        assert len(drv_dels) == 1
        assert drv_dels[0]["id"] == d1_id
        assert drv_dels[0]["delivery_address"] == "101 Pine St, Big Bear, CA 92315"

        # Driver can update their own delivery status
        upd_own = client.patch(
            f"/api/st-josephs/deliveries/{d1_id}",
            json={"status": "out_for_delivery"},
            headers={"X-CSRF-Token": drv_csrf},
        )
        assert upd_own.status_code == 200, upd_own.text

        # Driver CANNOT update another driver's delivery
        upd_other = client.patch(
            f"/api/st-josephs/deliveries/{d2_id}",
            json={"status": "delivered"},
            headers={"X-CSRF-Token": drv_csrf},
        )
        assert upd_other.status_code == 403

        # Driver CANNOT access household directory or CSV exports
        assert client.get("/api/requests").status_code == 403
        assert client.get("/api/export/requests").status_code == 403
    finally:
        m.DB = orig_db
        m.AUTH_DISABLED = orig_auth
        m.MFA_REQUIRED_FOR_ADMINS = orig_mfa
        m.ADMIN_EMAIL = orig_email
        m.ADMIN_PASSWORD = orig_pw
