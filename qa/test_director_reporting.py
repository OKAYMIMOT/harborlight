"""Tests for PR 1.11 — 3.11 Reporting and director dashboard."""
from __future__ import annotations

import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import director_reporting as dr
import main as m


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_director_reporting.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", True)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    m.init()
    with TestClient(m.app) as c:
        yield c


@pytest.fixture()
def auth_client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_director_reporting_auth.db"
    monkeypatch.setattr(m, "DB", db_file)
    monkeypatch.setattr(m, "DATABASE_URL", "")
    monkeypatch.setattr(m, "AUTH_DISABLED", False)
    monkeypatch.setenv("SEED_DEMO_DATA", "false")
    m.init()
    with TestClient(m.app) as c:
        yield c


def _create_session_cookie(email: str, role: str) -> str:
    org_id = m.DEFAULT_ORG_ID
    with m.connect() as c:
        cur = c.execute(
            "INSERT INTO users(email, password_hash, role, active, org_id) VALUES(?, ?, ?, 1, ?)",
            (email, "hash", role, org_id),
        )
        uid = cur.lastrowid
        raw_token = secrets.token_urlsafe(24)
        token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        now_ts = time.time()
        c.execute(
            "INSERT INTO sessions(token_hash, user_id, expires, csrf, org_id, created_at, last_seen_at, session_version) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, 1)",
            (token_hash, uid, now_ts + 3600, "csrf-tok", org_id, now_ts, now_ts),
        )
    return raw_token


def test_metric_definitions_documented(client: TestClient):
    r = client.get("/api/director-reporting/metric-definitions")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["count"] == len(dr.METRIC_DEFINITIONS)
    keys = {d["key"] for d in data["definitions"]}
    entities = {d["entity"] for d in data["definitions"]}
    # Must explicitly distinguish requests, households, people, visits, distributions
    assert {"requests", "households", "people", "visits", "distributions"}.issubset(entities)
    assert "service_delivery.households_served" in keys
    assert "service_delivery.people_served" in keys
    assert "service_delivery.visits_count" in keys
    assert "service_delivery.distributions_completed" in keys
    for d in data["definitions"]:
        assert d["definition"]
        assert d["formula"]
        assert d["denominator"]
        assert d["unit"]


def test_dashboard_reconciles_with_source_records(client: TestClient):
    org_id = m.DEFAULT_ORG_ID
    now = datetime.now(timezone.utc).replace(microsecond=0)
    t_in_1 = (now - timedelta(days=2)).isoformat().replace("+00:00", "Z")
    t_in_2 = (now - timedelta(days=1)).isoformat().replace("+00:00", "Z")
    t_old = (now - timedelta(days=45)).isoformat().replace("+00:00", "Z")
    shift_date = (now - timedelta(days=1)).strftime("%Y-%m-%d")

    with m.connect() as c:
        # 3 requests in period from 2 distinct households:
        # - Alice (household=4) has 2 Fulfilled requests (same household, 2 visits)
        # - Bob (household=2) has 1 Partially Fulfilled request
        # - Carol (household=3) has 1 New Urgent request (aged 2 days > 24h) with no phone/email
        # - Old request outside 30-day window
        c.execute(
            "INSERT INTO requests(ref,name,phone,email,household,need,urgency,status,created_at,updated_at,org_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("REQ-1", "Alice Rivera", "555-0101", "alice@example.org", 4, "Groceries", "Standard", "Fulfilled", t_in_1, t_in_1, org_id),
        )
        req1_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            "INSERT INTO requests(ref,name,phone,email,household,need,urgency,status,created_at,updated_at,org_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("REQ-2", "Alice Rivera", "555-0101", "alice@example.org", 4, "Produce", "Standard", "Fulfilled", t_in_2, t_in_2, org_id),
        )
        c.execute(
            "INSERT INTO requests(ref,name,phone,email,household,need,urgency,status,created_at,updated_at,org_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("REQ-3", "Bob Chen", "555-0102", "", 2, "Baby Formula", "Standard", "Partially Fulfilled", t_in_2, t_in_2, org_id),
        )
        c.execute(
            "INSERT INTO requests(ref,name,phone,email,household,need,urgency,status,created_at,updated_at,org_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("REQ-4", "Carol Diaz", "", "", 3, "Emergency Food", "Urgent", "New", t_in_1, t_in_1, org_id),
        )
        c.execute(
            "INSERT INTO requests(ref,name,phone,email,household,need,urgency,status,created_at,updated_at,org_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("REQ-OLD", "Old Household", "555-9999", "", 5, "Groceries", "Standard", "Fulfilled", t_old, t_old, org_id),
        )

        # Inventory: 2 items (1 low-stock, 1 healthy)
        c.execute(
            "INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",
            ("Canned Beans", "Pantry", 40, "cans", 10, "Main", t_in_2, org_id),
        )
        item1_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            "INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",
            ("Baby Formula", "Infant", 3, "tins", 5, "Main", t_in_2, org_id),
        )
        item2_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]

        # Fulfillment allocations: 1 Fulfilled (12 units Pantry), 1 Reserved (4 units Infant)
        c.execute(
            "INSERT INTO fulfillment_allocations(request_id,item_id,quantity,status,created_at,fulfilled_at,org_id) VALUES(?,?,?,?,?,?,?)",
            (req1_id, item1_id, 12, "Fulfilled", t_in_1, t_in_1, org_id),
        )
        c.execute(
            "INSERT INTO fulfillment_allocations(request_id,item_id,quantity,status,created_at,org_id) VALUES(?,?,?,?,?,?)",
            (req1_id, item2_id, 4, "Reserved", t_in_2, org_id),
        )

        # Donations: 1 Monetary ($250.50), 1 In-kind
        c.execute("INSERT INTO donors(name,donor_type,org_id) VALUES('Local Grocer','Business',?)", (org_id,))
        donor_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            "INSERT INTO donations(donor_id,receipt_ref,donation_type,amount,received_at,acknowledgement_status,created_at,org_id) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (donor_id, "DON-1", "Monetary", 250.50, t_in_1, "Acknowledged", t_in_1, org_id),
        )
        c.execute(
            "INSERT INTO donations(donor_id,receipt_ref,donation_type,amount,received_at,acknowledgement_status,created_at,org_id) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (donor_id, "DON-2", "In-kind", 0, t_in_2, "Pending", t_in_2, org_id),
        )

        # Volunteers: 1 shift, 1 completed assignment (3.5 hours)
        c.execute("INSERT INTO people(name,role,org_id) VALUES('Sam Vol','Volunteer',?)", (org_id,))
        person_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            "INSERT INTO shifts(person_id,title,shift_date,start_time,end_time,location,status,capacity,org_id) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (person_id, "Morning Distribution", shift_date, "09:00", "12:30", "Main", "Completed", 2, org_id),
        )
        shift_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        cin = (now - timedelta(days=1, hours=4)).isoformat().replace("+00:00", "Z")
        cout = (now - timedelta(days=1, hours=0, minutes=30)).isoformat().replace("+00:00", "Z")
        c.execute(
            "INSERT INTO volunteer_shift_assignments(shift_id,person_id,status,check_in_at,check_out_at,created_at,org_id) "
            "VALUES(?,?,?,?,?,?,?)",
            (shift_id, person_id, "Completed", cin, cout, t_in_2, org_id),
        )

        # Referrals: 1 Sent (unconfirmed), 1 Completed (confirmed service)
        c.execute(
            "INSERT INTO providers(name,services,created_at,updated_at,org_id) VALUES('Utility Aid','Utilities',?,?,?)",
            (t_in_1, t_in_1, org_id),
        )
        prov_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            "INSERT INTO referrals(request_id,provider_id,status,created_at,updated_at,org_id) VALUES(?,?,?,?,?,?)",
            (req1_id, prov_id, "Sent", t_in_1, t_in_1, org_id),
        )
        c.execute(
            "INSERT INTO referrals(request_id,provider_id,status,created_at,updated_at,completed_at,org_id) VALUES(?,?,?,?,?,?,?)",
            (req1_id, prov_id, "Completed", t_in_2, t_in_2, t_in_2, org_id),
        )

    r = client.get("/api/director-reporting/dashboard", params={"tz": "UTC"})
    assert r.status_code == 200, r.text
    d = r.json()

    # Entity separation & reconciliation
    assert d["entity_counts"]["requests"] == 4  # REQ-1..REQ-4 (REQ-OLD excluded)
    assert d["entity_counts"]["households_requesting"] == 3  # Alice, Bob, Carol
    assert d["entity_counts"]["people_requesting"] == 9  # 4 + 2 + 3
    assert d["entity_counts"]["households_served"] == 2  # Alice + Bob (Carol is New)
    assert d["entity_counts"]["people_served"] == 6  # Alice(4) + Bob(2) — Alice NOT double-counted!
    assert d["entity_counts"]["visits"] == 3  # REQ-1, REQ-2, REQ-3
    assert d["entity_counts"]["distributions"] == 3

    # Requests & aging
    assert d["requests"]["new_count"] == 1
    assert d["requests"]["unresolved_count"] == 2  # Bob (Partially Fulfilled) + Carol (New)
    assert d["requests"]["status_breakdown"]["Fulfilled"] == 2
    assert d["requests"]["status_breakdown"]["Partially Fulfilled"] == 1
    assert d["requests"]["status_breakdown"]["New"] == 1

    # Service delivery
    assert d["service_delivery"]["total_units_distributed"] == 12
    assert d["service_delivery"]["resource_categories"]["Pantry"] == 12
    assert d["service_delivery"]["partial_fulfillment_count"] == 1
    assert d["service_delivery"]["partial_fulfillment_rate_pct"] == 33.3
    assert d["service_delivery"]["unmet_demand_count"] == 1

    # Inventory
    assert d["inventory"]["total_skus"] == 2
    assert d["inventory"]["on_hand_units"] == 43
    assert d["inventory"]["reserved_units"] == 4
    assert d["inventory"]["low_stock_count"] == 1

    # Donations
    assert d["donations"]["total_count"] == 2
    assert d["donations"]["monetary_count"] == 1
    assert d["donations"]["in_kind_count"] == 1
    assert d["donations"]["monetary_total_usd"] == 250.5

    # Volunteers
    assert d["volunteers"]["shifts_count"] == 1
    assert d["volunteers"]["assignments_count"] == 1
    assert d["volunteers"]["hours_logged"] == 3.5

    # Referrals (distinguishes sent vs confirmed)
    assert d["referrals"]["total_count"] == 2
    assert d["referrals"]["sent_unconfirmed_count"] == 1
    assert d["referrals"]["confirmed_service_count"] == 1

    # Exceptions
    assert d["exceptions"]["urgent_requests_aged_over_24h"] == 1
    assert d["exceptions"]["low_stock_items"] == 1
    assert d["exceptions"]["requests_missing_contact_info"] == 1


def test_date_boundaries_and_timezone_filtering(client: TestClient):
    org_id = m.DEFAULT_ORG_ID
    # Insert a request at 2026-06-15T03:00:00Z:
    # - In UTC: falls on 2026-06-15
    # - In -08:00 (Pacific Standard): falls on 2026-06-14 at 19:00
    with m.connect() as c:
        c.execute(
            "INSERT INTO requests(ref,name,household,need,status,created_at,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",
            ("REQ-TZ", "TZ Household", 2, "Food", "New", "2026-06-15T03:00:00Z", "2026-06-15T03:00:00Z", org_id),
        )

    # Query 2026-06-14 in UTC -> should NOT include REQ-TZ
    r_utc = client.get(
        "/api/director-reporting/dashboard",
        params={"start_date": "2026-06-14", "end_date": "2026-06-14", "tz": "UTC"},
    )
    assert r_utc.status_code == 200
    assert r_utc.json()["requests"]["total_in_period"] == 0

    # Query 2026-06-14 in -08:00 -> SHOULD include REQ-TZ
    r_pst = client.get(
        "/api/director-reporting/dashboard",
        params={"start_date": "2026-06-14", "end_date": "2026-06-14", "tz": "-08:00"},
    )
    assert r_pst.status_code == 200
    assert r_pst.json()["requests"]["total_in_period"] == 1
    assert r_pst.json()["period"]["timezone"] == "-08:00"

    # Invalid range (start > end) -> 400
    r_bad = client.get(
        "/api/director-reporting/dashboard",
        params={"start_date": "2026-06-20", "end_date": "2026-06-10"},
    )
    assert r_bad.status_code == 400

    # Invalid timezone -> 400
    r_tz = client.get("/api/director-reporting/dashboard", params={"tz": "Mars/Olympus"})
    assert r_tz.status_code == 400


def test_role_based_access_and_pii_minimized_exports(auth_client: TestClient):
    org_id = m.DEFAULT_ORG_ID
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with m.connect() as c:
        c.execute(
            "INSERT INTO requests(ref,name,phone,email,household,need,status,created_at,updated_at,org_id) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            ("REQ-PII", "Secret Beneficiary Name", "555-867-5309", "secret.pii@example.org", 3, "Groceries", "Fulfilled", now_iso, now_iso, org_id),
        )

    # Unauthenticated -> 401
    assert auth_client.get("/api/director-reporting/dashboard").status_code == 401
    assert auth_client.get("/api/director-reporting/export.csv").status_code == 401

    # Volunteer -> 403 on dashboard and exports
    vol_tok = _create_session_cookie("vol@harborlight.demo", "Volunteer")
    auth_client.cookies.set("hl_session", vol_tok)
    assert auth_client.get("/api/director-reporting/dashboard").status_code == 403
    assert auth_client.get("/api/director-reporting/export.csv").status_code == 403
    assert auth_client.get("/api/director-reporting/export.json").status_code == 403

    # Coordinator -> 200 on dashboard, 403 on exports
    coord_tok = _create_session_cookie("coord@harborlight.demo", "Coordinator")
    auth_client.cookies.set("hl_session", coord_tok)
    assert auth_client.get("/api/director-reporting/dashboard").status_code == 200
    assert auth_client.get("/api/director-reporting/export.csv").status_code == 403
    assert auth_client.get("/api/director-reporting/export.json").status_code == 403

    # Director -> 200 on dashboard and both exports, and NO PII in export output
    dir_tok = _create_session_cookie("director@harborlight.demo", "Director")
    auth_client.cookies.set("hl_session", dir_tok)
    r_json = auth_client.get("/api/director-reporting/export.json")
    assert r_json.status_code == 200, r_json.text
    assert r_json.json()["pii_included"] is False
    assert "Secret Beneficiary Name" not in r_json.text
    assert "555-867-5309" not in r_json.text
    assert "secret.pii@example.org" not in r_json.text

    r_csv = auth_client.get("/api/director-reporting/export.csv")
    assert r_csv.status_code == 200, r_csv.text
    assert "text/csv" in r_csv.headers["content-type"]
    assert "Secret Beneficiary Name" not in r_csv.text
    assert "555-867-5309" not in r_csv.text
    assert "secret.pii@example.org" not in r_csv.text
    assert "households_served" in r_csv.text


def test_volunteer_coverage_and_reconcile_endpoint(client: TestClient):
    org_id = m.DEFAULT_ORG_ID
    now = datetime.now(timezone.utc).replace(microsecond=0)
    t_now = now.isoformat().replace("+00:00", "Z")
    shift_date = now.strftime("%Y-%m-%d")

    with m.connect() as c:
        c.execute(
            "INSERT INTO requests(ref,name,household,need,status,created_at,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",
            ("REQ-REC", "Reconcile Family", 3, "Groceries", "New", t_now, t_now, org_id),
        )
        c.execute(
            "INSERT INTO inventory(name,category,quantity,unit,reorder_at,location,updated_at,org_id) VALUES(?,?,?,?,?,?,?,?)",
            ("Rice", "Grains", 25, "bags", 5, "Main", t_now, org_id),
        )
        c.execute("INSERT INTO people(name,role,org_id) VALUES('Vol A','Volunteer',?)", (org_id,))
        p1 = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute("INSERT INTO people(name,role,org_id) VALUES('Vol B','Volunteer',?)", (org_id,))
        p2 = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            "INSERT INTO shifts(person_id,title,shift_date,start_time,end_time,location,status,capacity,org_id) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (p1, "Afternoon Pantry", shift_date, "13:00", "16:00", "Main", "Scheduled", 4, org_id),
        )
        s_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute(
            "INSERT INTO volunteer_shift_assignments(shift_id,person_id,status,created_at,org_id) VALUES(?,?,?,?,?)",
            (s_id, p1, "Confirmed", t_now, org_id),
        )
        c.execute(
            "INSERT INTO volunteer_shift_assignments(shift_id,person_id,status,created_at,org_id) VALUES(?,?,?,?,?)",
            (s_id, p2, "Cancelled", t_now, org_id),
        )

    dash = client.get("/api/director-reporting/dashboard", params={"tz": "UTC"})
    assert dash.status_code == 200
    vols = dash.json()["volunteers"]
    assert vols["total_capacity"] == 4
    assert vols["filled_slots"] == 1  # Cancelled excluded
    assert vols["coverage_rate_pct"] == 25.0

    rec = client.get("/api/director-reporting/reconcile", params={"tz": "UTC"})
    assert rec.status_code == 200, rec.text
    rec_data = rec.json()
    assert rec_data["reconciled"] is True
    assert all(chk["matches"] is True for chk in rec_data["checks"])

    defs = client.get("/api/director-reporting/metric-definitions").json()
    keys = {d["key"] for d in defs["definitions"]}
    assert "volunteers.coverage_rate_pct" in keys
    assert "requests.avg_open_age_hours" in keys


def test_director_dashboard_ui_view(client: TestClient):
    r = client.get("/director-dashboard")
    assert r.status_code == 200, r.text
    assert "text/html" in r.headers["content-type"]
    body = r.text
    assert "Director Dashboard" in body
    assert "Skip to main content" in body
    assert 'aria-live="polite"' in body
    assert "/api/director-reporting/export.csv" in body
    assert "/api/director-reporting/export.json" in body
    assert 'id="tz-select"' in body
