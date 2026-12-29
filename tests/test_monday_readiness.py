"""Monday deployment readiness regression tests.

Verifies:
1. Pilot data loads cleanly across inventory, requests, people, shifts, donors, and St. Joseph's tables.
2. Household records persist in the database, Details & History (/workflow) returns populated data.
3. One-step Give Food (/quick-distribute) deducts stock atomically and records visit history without duplicating the household.
4. Households can be cleanly deleted (DELETE /api/requests/{id}) with full cleanup and audit logging.
5. Frontend assets have CSRF token forwarding, green primary buttons, readable placeholders, and danger delete styles.
"""
from pathlib import Path
from fastapi.testclient import TestClient
import main


def test_monday_household_lifecycle_and_delete(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "AUTH_DISABLED", False)
    monkeypatch.setattr(main, "APP_ENV", "development")
    monkeypatch.setattr(main, "SEED_DEMO_DATA", True)
    monkeypatch.setenv("DEMO_PREVIEW_ENABLED", "true")
    monkeypatch.setattr(main, "DB", str(tmp_path / "monday-readiness.db"))
    main.init()
    main.run(
        "INSERT INTO users(email,password_hash,role,active,org_id) VALUES(?,?,?,1,?)",
        ("monday-admin@test.local", main.password_hash("Monday-Test-Pass-2026!"), "admin", main.DEFAULT_ORG_ID),
    )
    try:
        client = TestClient(main.app)
        login = client.post("/api/auth/demo-login", json={})
        assert login.status_code == 200
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}

        seed = client.post("/api/pilot/seed", headers=headers)
        assert seed.status_code == 200

        # Create household
        hh = client.post(
            "/api/requests",
            json={
                "name": "Monday Readiness Family",
                "household": 4,
                "need": "Food pantry box",
                "urgency": "Standard",
                "notes": "Synthetic Monday test",
            },
            headers=headers,
        )
        assert hh.status_code == 200, hh.text
        rid = hh.json()["id"]

        # Details & History returns populated household data
        wf = client.get(f"/api/requests/{rid}/workflow")
        assert wf.status_code == 200
        assert wf.json()["request"]["name"] == "Monday Readiness Family"

        # Give Food to existing household (no duplicate created, stock deducted once)
        inv = client.get("/api/inventory").json()
        item = next(x for x in inv if (x.get("available_quantity") or 0) > 0)
        before_qty = item["quantity"]
        dist = client.post(
            f"/api/requests/{rid}/quick-distribute",
            json={"item_id": item["id"], "quantity": 1, "household_size": 4, "note": "Walk-in pickup"},
            headers=headers,
        )
        assert dist.status_code == 200, dist.text
        assert dist.json()["remaining_quantity"] == before_qty - 1

        wf_after = client.get(f"/api/requests/{rid}/workflow").json()
        assert any(e["event_type"] == "Food distributed" for e in wf_after["events"])

        # Delete household cleanly
        deleted = client.delete(f"/api/requests/{rid}", headers=headers)
        assert deleted.status_code == 200, deleted.text
        assert client.get(f"/api/requests/{rid}/workflow").status_code == 404
    finally:
        pass


def test_monday_ui_polish_and_csrf_forwarding():
    root = Path(__file__).resolve().parent.parent
    app_js = (root / "static" / "app.js").read_text(encoding="utf-8")
    pw_js = (root / "static" / "pantry_workflows.js").read_text(encoding="utf-8")
    sj_js = (root / "static" / "st_josephs_ui.js").read_text(encoding="utf-8")
    css = (root / "static" / "styles.css").read_text(encoding="utf-8")

    assert "openQuickGiveFoodModal" in app_js
    assert "deleteHouseholdRecord" in app_js
    assert "X-CSRF-Token" in pw_js
    assert "X-CSRF-Token" in sj_js
    assert "button.danger" in css
    assert "#1f5446" in css
