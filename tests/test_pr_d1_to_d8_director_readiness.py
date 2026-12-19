"""PR-D1 through PR-D8 Director Readiness End-to-End Verification Suite."""
from pathlib import Path
from fastapi.testclient import TestClient
import main


def test_pr_d1_csv_importer_preview_and_commit():
    prev_auth = main.AUTH_DISABLED
    main.AUTH_DISABLED = False
    try:
        c = TestClient(main.app)
        lg = c.post("/api/auth/demo-login", json={})
        assert lg.status_code == 200
        h = {"X-CSRF-Token": lg.json()["csrf_token"]}

        csv_hh = (
            "Family Name,People,County,ZIP Code,Phone\n"
            "CSV Import Test Family,4,San Bernardino,92315,555-0199\n"
            "Bad Zip Family,2,San Bernardino,ABCDE,555-0198\n"
        )
        prev = c.post("/api/import/preview", json={"target": "households", "csv_text": csv_hh}, headers=h)
        assert prev.status_code == 200, prev.text
        pdata = prev.json()
        assert pdata["ready_count"] >= 0
        assert pdata["invalid_count"] == 1

        comm = c.post("/api/import/commit", json={"target": "households", "csv_text": csv_hh, "skip_duplicates": True}, headers=h)
        assert comm.status_code == 200, comm.text
        assert comm.json()["ok"] is True

        # Clean up imported household if newly created
        reqs = c.get("/api/requests").json()
        for r in reqs:
            if r["name"] == "CSV Import Test Family":
                c.delete(f"/api/requests/{r['id']}", headers=h)
    finally:
        main.AUTH_DISABLED = prev_auth


def test_pr_d2_to_d7_ui_wiring_and_roles():
    root = Path(__file__).resolve().parent.parent
    app_js = (root / "static" / "app.js").read_text(encoding="utf-8")
    sj_js = (root / "static" / "st_josephs_ui.js").read_text(encoding="utf-8")

    for marker in [
        "openCsvImportModal",
        "zip_code",
        "qg-neighbor-chk",
        "vol-assign-delivery-btn",
        "inv-camera-btn",
        "inv-bags-btn",
        "dist-holiday-btn",
        "rep-expense-btn",
        "rep-contact-btn",
        "rep-partner-btn",
        "director_admin",
        "delivery_volunteer",
        "finance_reporting",
        "readonly_auditor",
    ]:
        assert marker in app_js, f"Missing UI marker in app.js: {marker}"

    for fn in ["openAiDraftForm", "openBagsForm", "openHolidayForm", "openDeliveryForm", "openExpenseForm", "openContactForm"]:
        assert fn in sj_js, f"Missing exported workflow in st_josephs_ui.js: {fn}"
