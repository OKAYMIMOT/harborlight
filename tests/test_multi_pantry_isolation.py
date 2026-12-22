"""Multi-pantry tenant data & UI branding isolation tests."""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_two_food_pantries_have_completely_isolated_data_and_branding(tmp_path):
    db_file = tmp_path / "multi_pantry_iso.db"
    import main as m

    orig_db, orig_auth, orig_mfa = m.DB, m.AUTH_DISABLED, m.MFA_REQUIRED_FOR_ADMINS
    try:
        m.DB = str(db_file)
        m.AUTH_DISABLED = False
        m.MFA_REQUIRED_FOR_ADMINS = False
        m.init()

        client_a = TestClient(m.app)
        client_b = TestClient(m.app)

        # Register Pantry A
        reg_a = client_a.post(
            "/api/auth/register-pantry",
            json={
                "pantry_name": "Valley Hope Food Pantry",
                "city_region": "Riverside, CA",
                "tagline": "Nourishing Valley Families",
                "primary_color": "#1b4965",
                "email": "director@valleyhope.org",
                "password": "ValleyPassword123!",
            },
        )
        assert reg_a.status_code == 201, reg_a.text
        csrf_a = reg_a.json()["csrf_token"]
        assert reg_a.json()["branding"]["primary_color"] == "#1b4965"

        # Register Pantry B
        reg_b = client_b.post(
            "/api/auth/register-pantry",
            json={
                "pantry_name": "Mountain Grace Pantry",
                "city_region": "Denver, CO",
                "tagline": "Neighbors Helping Neighbors",
                "primary_color": "#9a3412",
                "email": "director@mountaingrace.org",
                "password": "MountainPassword123!",
            },
        )
        assert reg_b.status_code == 201, reg_b.text
        csrf_b = reg_b.json()["csrf_token"]
        assert reg_b.json()["branding"]["primary_color"] == "#9a3412"

        # Pantry A creates a household, inventory item, delivery, and staff user
        hh_a = client_a.post(
            "/api/requests",
            json={
                "name": "Pantry A Family",
                "phone": "555-111-2222",
                "email": "a@example.org",
                "household": 3,
                "need": "Produce Box",
                "urgency": "Standard",
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert hh_a.status_code == 200, hh_a.text
        hh_a_id = hh_a.json()["id"]

        inv_a = client_a.post(
            "/api/inventory",
            json={"name": "Canned Peaches", "category": "Food", "quantity": 40, "unit": "cans", "reorder_at": 10, "location": "Shelf A"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert inv_a.status_code == 200, inv_a.text

        del_a = client_a.post(
            "/api/st-josephs/deliveries",
            json={
                "household_id": hh_a_id,
                "delivery_address": "100 Valley Rd, Riverside, CA",
                "assigned_volunteer": "driver@valleyhope.org",
                "package_type": "Household Bag",
                "package_quantity": 1,
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert del_a.status_code == 200, del_a.text

        user_a = client_a.post(
            "/api/admin/users",
            json={"email": "vol@valleyhope.org", "password": "VolPassword123!", "role": "staff"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert user_a.status_code == 200, user_a.text

        # Verify Pantry B sees ZERO of Pantry A's data
        assert client_b.get("/api/requests").json() == []
        assert client_b.get("/api/inventory").json() == []
        assert client_b.get("/api/st-josephs/deliveries").json()["deliveries"] == []
        assert client_b.get(f"/api/requests/{hh_a_id}/workflow").status_code == 404
        b_users = client_b.get("/api/admin/users").json()
        assert len(b_users) == 1
        assert b_users[0]["email"] == "director@mountaingrace.org"
        b_report = client_b.get("/api/report").json()
        assert b_report["total_requests"] == 0
        assert b_report["inventory"] == []
        b_export = client_b.get("/api/export/requests")
        assert b_export.status_code == 200
        assert "Pantry A Family" not in b_export.text

        # Verify separate UI branding & customization
        upd_b = client_b.patch(
            "/api/pantry/branding",
            json={"org_name": "Mountain Grace Community Pantry", "primary_color": "#5b21b6", "tagline": "Fresh Food Daily"},
            headers={"X-CSRF-Token": csrf_b},
        )
        assert upd_b.status_code == 200, upd_b.text
        assert upd_b.json()["org_name"] == "Mountain Grace Community Pantry"
        assert upd_b.json()["primary_color"] == "#5b21b6"

        # Pantry A's branding is completely unaffected
        me_a = client_a.get("/api/auth/me").json()
        assert me_a["branding"]["org_name"] == "Valley Hope Food Pantry"
        assert me_a["branding"]["primary_color"] == "#1b4965"
        assert me_a["branding"]["city_region"] == "Riverside, CA"
    finally:
        m.DB = orig_db
        m.AUTH_DISABLED = orig_auth
        m.MFA_REQUIRED_FOR_ADMINS = orig_mfa


def test_scale_upgrades_media_isolation_branded_url_and_workspace_switcher(tmp_path):
    import base64
    db_file = tmp_path / "scale_upgrades.db"
    media_dir = tmp_path / "media"
    import main as m
    import object_storage as os_mod

    orig_db, orig_auth, orig_mfa, orig_media = m.DB, m.AUTH_DISABLED, m.MFA_REQUIRED_FOR_ADMINS, os_mod.MEDIA_ROOT
    try:
        m.DB = str(db_file)
        m.AUTH_DISABLED = False
        m.MFA_REQUIRED_FOR_ADMINS = False
        os_mod.MEDIA_ROOT = media_dir.resolve()
        m.init()

        c_a = TestClient(m.app)
        c_b = TestClient(m.app)

        reg_a = c_a.post(
            "/api/auth/register-pantry",
            json={
                "pantry_name": "Sunrise Pantry",
                "city_region": "Portland, OR",
                "primary_color": "#1b4965",
                "email": "admin@sunrise.org",
                "password": "SunrisePassword123!",
            },
        )
        assert reg_a.status_code == 201, reg_a.text
        csrf_a = reg_a.json()["csrf_token"]
        slug_a = reg_a.json()["org_slug"]
        org_a_id = reg_a.json()["org_id"]

        reg_b = c_b.post(
            "/api/auth/register-pantry",
            json={
                "pantry_name": "Harbor Hope Pantry",
                "city_region": "Seattle, WA",
                "primary_color": "#5b21b6",
                "email": "admin@harborhope.org",
                "password": "HarborPassword123!",
            },
        )
        assert reg_b.status_code == 201, reg_b.text
        csrf_b = reg_b.json()["csrf_token"]
        org_b_id = reg_b.json()["org_id"]

        # 1. Scale readiness endpoint
        sr = c_a.get("/api/admin/scale-readiness")
        assert sr.status_code == 200
        assert sr.json()["multi_pantry_ready"] is True
        assert sr.json()["tenant_count"] >= 2

        # 2. Tenant-isolated media storage for receipt photo (tiny valid 1x1 PNG)
        tiny_png = "data:image/png;base64," + base64.b64encode(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        ).decode()
        exp = c_a.post(
            "/api/st-josephs/expenses",
            json={
                "vendor": "Fresh Mart",
                "amount": 42.50,
                "category": "Food Purchase",
                "receipt_image_data": tiny_png,
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert exp.status_code == 200, exp.text
        exps = c_a.get("/api/st-josephs/expenses").json()["expenses"]
        receipt_url = exps[0]["receipt_image_data"]
        assert receipt_url.startswith(f"/api/media/org_{org_a_id}/receipts/")
        assert c_a.get(receipt_url).status_code == 200
        # Pantry B MUST be blocked (403) from Pantry A's receipt photo!
        assert c_b.get(receipt_url).status_code == 403

        # 4. Branded per-pantry login URL & public branding endpoint
        pub_client = TestClient(m.app)
        assert pub_client.get(f"/p/{slug_a}").status_code == 200
        pub_b = pub_client.get(f"/api/public/pantry/{slug_a}")
        assert pub_b.status_code == 200
        assert pub_b.json()["org_name"] == "Sunrise Pantry"
        assert pub_b.json()["primary_color"] == "#1b4965"

        # 5. Multi-pantry volunteer membership & workspace switcher
        r1 = c_a.post(
            "/api/admin/users",
            json={"email": "shared.vol@example.org", "password": "SharedVolPassword123!", "role": "staff"},
            headers={"X-CSRF-Token": csrf_a},
        )
        assert r1.status_code == 200, r1.text
        r2 = c_b.post(
            "/api/admin/users",
            json={"email": "shared.vol@example.org", "password": "IgnoredPassword123!", "role": "staff"},
            headers={"X-CSRF-Token": csrf_b},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json().get("linked_existing_user") is True

        c_vol = TestClient(m.app)
        login_v = c_vol.post("/api/auth/login", json={"email": "shared.vol@example.org", "password": "SharedVolPassword123!"})
        assert login_v.status_code == 200, login_v.text
        vol_csrf = login_v.json()["csrf_token"]

        ws = c_vol.get("/api/auth/workspaces").json()
        ws_ids = {w["org_id"] for w in ws["workspaces"]}
        assert org_a_id in ws_ids and org_b_id in ws_ids

        sw = c_vol.post(
            "/api/auth/switch-workspace",
            json={"org_id": org_b_id},
            headers={"X-CSRF-Token": vol_csrf},
        )
        assert sw.status_code == 200, sw.text
        assert sw.json()["org_id"] == org_b_id
        assert sw.json()["branding"]["org_name"] == "Harbor Hope Pantry"
        assert c_vol.get("/api/auth/me").json()["org_id"] == org_b_id
    finally:
        m.DB = orig_db
        m.AUTH_DISABLED = orig_auth
        m.MFA_REQUIRED_FOR_ADMINS = orig_mfa
        os_mod.MEDIA_ROOT = orig_media
