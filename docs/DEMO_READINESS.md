# Harborlight — Demo Readiness Assessment (PR 1.15 / PR A2)

Paired with live API endpoint `GET /api/audit/demo-readiness` in [`capability_audit.py`](../capability_audit.py).

---

## 1. Overall Demo Readiness Verdict

**Status:** `ready_for_local_demo` (with documented simulated external integrations)

Harborlight is ready for a **local or sandboxed live demonstration** of core food pantry and community relief workflows (intake, case assessment, inventory/FEFO, donations, distribution/fulfillment, volunteers, referrals, reporting, and security/audit controls). It is **not** yet certified for unattended multi-tenant production traffic until live PostgreSQL RLS, SMTP/Twilio credentials, and S3 backup/restore drills are verified in a staging environment.

---

## 2. Pre-Demo Checklist

| Check | Requirement | Current State | Verification Command / Endpoint |
|---|---|---|---|
| **Application Boot** | FastAPI app starts cleanly with all routers mounted | Ready | `GET /api/health` and `GET /api/health/ready` |
| **Authentication & CSRF** | Auth enabled, session cookies + CSRF token enforced | Ready | `POST /api/auth/login` -> `GET /api/auth/me` |
| **Demo / Fictional Data** | Pilot-in-a-Box sandbox generates clearly labeled fictional data | Ready (`simulated`) | `pilot_sandbox.py` / `SEED_DEMO_DATA=true` |
| **Core Operational Flows** | Intake -> Assessment -> Inventory -> Allocation -> Fulfillment -> Report | Verified locally | `pytest qa/fulfillment_workflow_test.py qa/end_to_end_operational_test.py` |
| **Audit Trail Integrity** | Hash-chained audit log passes verification | Verified locally | `GET /api/admin/audit/verify` |
| **Communications Disclosure** | Presenter discloses Email/SMS are in `simulated` mode unless provider keys are configured | Documented | `GET /api/audit/demo-readiness` |
| **AI Disclosure** | Presenter discloses AI runs in `deterministic_fallback` unless `GEMINI_API_KEY` is configured | Documented | `GET /api/audit/demo-readiness` |
| **Capability & Limitation Docs** | `CAPABILITY_MATRIX.md`, `KNOWN_LIMITATIONS.md`, `DEMO_READINESS.md` up to date | Present | `GET /api/audit/capabilities` |

---

## 3. Recommended 5-Minute Demo Script

1. **Public Intake:** Open `/intake/harborlight` and submit a fictional household request.
2. **Staff Login & Triage:** Sign in at `/` as staff/admin, open the incoming request, run AI triage (note deterministic fallback if offline), and record a case assessment.
3. **Inventory & Food Safety:** Show inventory stock and lot/expiry tracking; demonstrate that a quarantined lot cannot be allocated.
4. **Fulfillment & Reporting:** Allocate stock, fulfill the request, and open the Director/Impact report to show updated totals.
5. **Governance & Audit:** Call `GET /api/admin/audit/verify` and `GET /api/audit/capabilities` to show live, evidence-backed operational transparency.


---

## PR SPEC-01 — Big Bear Director-First UI Readiness (2026-12-18)
- Simplified 7-item navigation verified in `static/index.html` and `static/app.js`.
- Minimum 16px body font and 44px+ click targets applied in `static/styles.css`.
- Legacy hash routes (`#overview`, `#requests`, `#donors`, `#people`, `#privacy`) preserved via `VIEW_ALIASES`.
- Automated pytest verification added in `tests/test_pr_spec_01_director_ui.py`.
