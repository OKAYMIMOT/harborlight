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
