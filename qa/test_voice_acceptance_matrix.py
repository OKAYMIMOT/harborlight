"""Check authentication, role permissions and the confirmation gate for every voice workflow."""
from fastapi.testclient import TestClient

from qa.final_pantry_stress_test import _setup_isolated_db, _teardown_isolated_db
from st_josephs_ops import ROLE_PERMISSIONS
from voice_accessibility import WORKFLOW_REGISTRY


def test_voice_workflows_require_authorized_session_and_explicit_confirmation():
    admin, main, _, state = _setup_isolated_db()
    password = main.ADMIN_PASSWORD
    sessions = []
    try:
        login = admin.post("/api/auth/login", json={"email": main.ADMIN_EMAIL, "password": password})
        assert login.status_code == 200
        admin_headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        configured = admin.put(
            "/api/voice/flags",
            json={"voice_enabled": True, "allowed_workflows": list(WORKFLOW_REGISTRY)},
            headers=admin_headers,
        )
        assert configured.status_code == 200
        assert len(WORKFLOW_REGISTRY) == 33

        for role in ROLE_PERMISSIONS:
            if role == "director":
                sessions.append((role, admin, admin_headers))
                continue
            email = f"{role}@voice-audit.example.test"
            account = admin.post(
                "/api/admin/users", headers=admin_headers,
                json={"email": email, "password": password, "role": "staff"},
            )
            assert account.status_code == 200, account.text
            assigned = admin.post(
                "/api/st-josephs/rbac/assign", headers=admin_headers,
                json={"user_email": email, "role": role},
            )
            assert assigned.status_code == 200, assigned.text
            session = TestClient(main.app)
            staff_login = session.post("/api/auth/login", json={"email": email, "password": password})
            assert staff_login.status_code == 200 and staff_login.json()["sj_role"] == role
            sessions.append((role, session, {"X-CSRF-Token": staff_login.json()["csrf_token"]}))

        with TestClient(main.app) as anonymous:
            for workflow_id, workflow in WORKFLOW_REGISTRY.items():
                is_count = workflow_id == "counting_session"
                path = "/api/voice/counting-sessions" if is_count else "/api/voice/draft"
                payload = None if is_count else {"workflow_id": workflow_id, "transcript": workflow["example_prompt"]}
                assert anonymous.post(path, json=payload).status_code == 401, workflow_id
                for role, session, headers in sessions:
                    expected = set(workflow["required_permissions"]).issubset(ROLE_PERMISSIONS[role])
                    result = session.post(path, headers=headers, json=payload)
                    assert result.status_code == (200 if expected else 403), (workflow_id, role, result.text)
                    if expected:
                        draft = result.json()
                        if not is_count:
                            assert draft["workflow_id"] == workflow_id
                        id_key = "session_id" if is_count else "draft_id"
                        refused = session.post(
                            f"{path}/{draft[id_key]}/confirm", headers=headers,
                            json={"confirmed": False, "revision": draft["revision"]},
                        )
                        assert refused.status_code == 400 and "confirm" in refused.text.lower(), (workflow_id, role)
    finally:
        for _, session, _ in sessions:
            if session is not admin:
                session.close()
        admin.close()
        _teardown_isolated_db(state)
