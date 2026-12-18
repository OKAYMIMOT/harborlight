# Harborlight — Known Limitations & Consolidation Register (PR 1.15 / PR A2)

This document records verified limitations, reproducible steps for partial/environment-gated flows, and duplicate or overlapping implementations identified before consolidation.

Paired with live API endpoint `GET /api/audit/limitations` in [`capability_audit.py`](../capability_audit.py).

---

## 1. Environment-Gated & Partial Capabilities (Reproducible Steps)

### LIM-001: Simulated Email & SMS Delivery
- **Capability:** Communications & Consent (`partial`)
- **Behavior:** Without `SMTP_HOST` / `RESEND_API_KEY` / `POSTMARK_API_TOKEN` (email) or `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` / `TWILIO_FROM_NUMBER` (SMS), outbound messages are recorded in `simulated` mode and are not delivered to external recipients.
- **Reproducible Steps:**
  1. Unset all email and SMS provider environment variables.
  2. Start the app and authenticate as admin.
  3. Call `GET /api/platform/truth` or `GET /api/audit/demo-readiness` — confirm `email_delivery_mode == "simulated"` and `sms_delivery_mode == "simulated"`.
- **Next PR Adjustment:** Keep communications labeled `simulated` in demos until staging provider credentials and webhook signature verification are tested end-to-end.

### LIM-002: Deterministic AI Fallback Without Live LLM Key
- **Capability:** AI Functions (`partial`)
- **Behavior:** When `GEMINI_API_KEY` and `OPENAI_API_KEY` are unset, AI endpoints (`/api/ai/triage`, `/api/ai/resource-matches/{rid}`, `/api/ai-ops/*`) execute deterministic fallback logic. Live LLM latency, token limits, and model output variance are not exercised in offline test runs.
- **Reproducible Steps:**
  1. Unset `GEMINI_API_KEY` and `OPENAI_API_KEY`.
  2. Call `POST /api/ai/triage` as authenticated staff.
  3. Observe deterministic fallback response with human-approval guardrail intact.

### LIM-003: PostgreSQL Forced RLS & S3 Backup/Restore Drills
- **Capability:** Database Migrations, Backup/Restore & Object Storage (`partial`)
- **Behavior:** Local development and default `pytest` runs use SQLite (`DATABASE_URL=""`). PostgreSQL-specific Row-Level Security (`qa/postgres_*_test.py`) and live AWS S3 backup/restore drills require a live PostgreSQL instance and AWS credentials.
- **Reproducible Steps:**
  1. Run `pytest qa/postgres_runtime_test.py` without `DATABASE_URL` pointing to PostgreSQL.
  2. Observe PostgreSQL-only tests skip or require a live Postgres server.

### LIM-004: Browser E2E Coverage
- **Capability:** Browser Behavior & Responsive UI (`partial`)
- **Behavior:** `qa/browser_e2e.py` requires a running server and Playwright browser binaries; it is not executed in lightweight unit-test-only runs.
- **Reproducible Steps:**
  1. Run `uvicorn main:app --port 8000`.
  2. Execute `python qa/browser_e2e.py` with Playwright installed to verify desktop/mobile rendering and interactive flows.

---

## 2. Duplicate / Overlapping Implementations Identified Before Consolidation

Per PR A2 acceptance criteria, the following overlapping modules are documented so future consolidation PRs can merge them safely without breaking existing routes or tests:

| Area | Overlapping Modules | Overlap Description | Recommended Consolidation Path |
|---|---|---|---|
| **Intake & Households** | `main.py` (`/api/requests`, `/api/public/intake/{org_slug}`), `smart_intake.py`, `household_intake.py` | Core intake routes live in `main.py` while structured household identity, duplicate detection, and smart extraction live in separate routers. | Keep `main.py` routes as compatibility shims; delegate persistence and duplicate detection to `household_intake.py`. |
| **Fulfillment & Distribution** | `main.py` (`/api/requests/{rid}/fulfill`), `smart_fulfillment.py`, `distribution_fulfillment.py` | Request fulfillment exists in `main.py`, smart matching in `smart_fulfillment.py`, and session/package fulfillment in `distribution_fulfillment.py`. | Unify stock deduction and idempotency ledger under `distribution_fulfillment.py` + `food_inventory.py`. |
| **Communications** | `main.py` (`/api/messages/*`), `sms_notifications.py`, `communications_consent.py` | Message drafting/sending in `main.py`, SMS simulation in `sms_notifications.py`, and per-channel consent/templates in `communications_consent.py`. | Route all outbound email/SMS checks through `communications_consent.py` consent gate. |
| **Referrals & Network** | `resource_coordination.py`, `resource_network.py`, `referrals_partner_network.py` | Three routers model partner organizations and resource referrals across different PR iterations. | Consolidate canonical partner directory and consent-gated referral lifecycle into `referrals_partner_network.py`. |
| **Reporting** | `main.py` (`/api/report`), `impact_reporting.py`, `director_reporting.py` | Basic summary report in `main.py`, impact metrics in `impact_reporting.py`, and reconciled director dashboard in `director_reporting.py`. | Delegate `/api/report` aggregation to `director_reporting.py` metric definitions. |
| **Repository Audit / Truth** | `repo_truth.py`, `evidence_verification.py`, `mandatory_first_actions.py`, `execution_contract.py`, `capability_audit.py` | Governance and audit endpoints added incrementally across Phase A PRs. | Keep read-only audit endpoints stable; unify shared status enums in `platform_core/` during Phase C cleanup. |


---

## PR SPEC-01 Notes (2026-12-18)
- Date-range filter buttons on the Reports page update the reporting period header and printable report metadata; server-side `/api/report` currently aggregates all recorded requests with 7-day stock movement windows.
- Practical in-person usability testing with an older, nontechnical director should be conducted on a live deployment before declaring full production readiness.
