# Harborlight — Repository Truth & Capability Inventory (PR 1.8)

**Principle:** Treat current source code, mounted routes, tests, and runtime configuration as the authoritative implementation truth over stale plans or assumptions.

This document is paired with the live introspection module [`repo_truth.py`](../repo_truth.py) mounted at `GET /api/platform/truth` and `GET /api/platform/truth/defects`.

---

## 1. Canonical Status Definitions

Per `ENVIOR_HARBORLIGHT_PERSONA.md`:

- **implemented**: Code exists in the repository.
- **tested**: Automated tests were executed and passed in the local or CI environment.
- **verified**: Behavior was directly observed in the relevant target environment.
- **simulated**: Behavior was exercised with mock or fictional services/data.
- **partially_implemented**: Partial implementation exists; remaining gaps are documented.
- **blocked**: A dependency, environment, or approval prevents completion.
- **not_implemented**: Capability does not exist yet.
- **production_ready**: Only after all applicable production gates and sign-offs have passed.

---

## 2. Capability & Evidence Inventory

| Capability | Status | Authoritative Evidence | Notes / Limitations |
| --- | --- | --- | --- |
| Core Intake, Requests & Fulfillment | `tested` | `main.py`, `smart_intake.py`, `smart_fulfillment.py`, `qa/fulfillment_workflow_test.py` | SQLite tests pass locally; PostgreSQL RLS requires a live PostgreSQL instance. |
| Multi-Tenant Security, Partner Tokens & Audit Checkpoints | `tested` | `security_ops.py`, `audit_replication.py`, `qa/test_phase2_security_ops.py` | Off-host NDJSON export & checkpoints tested; live AWS S3 immutable replication requires AWS deployment. |
| Reusable Platform Core (Memberships, Org Config, Module Registry) | `tested` | `platform_core/`, `qa/test_platform_architecture.py` | Server-side module enforcement implemented; Windows SQLite teardown handle lock tracked in `DEF-001`. |
| MovingOn Integration Gateway & Donation Lifecycle | `tested` | `movingon_integration.py`, `qa/test_movingon_integration.py` | Signed webhooks, idempotency, and donation-to-inventory conversion unit-tested; live cross-service delivery not yet verified. |
| Resource Distribution & Nonprofit Network | `tested` | `resource_network.py`, `qa/test_resource_network.py` | Implemented; valuation assertion drift tracked in `DEF-002`. |
| Email Communications Delivery | `simulated` | `qa/communications_delivery_test.py`, `docs/COMMUNICATIONS_DELIVERY.md` | Reported as `simulated` unless SMTP/provider credentials are configured and verified. |
| SMS Notifications Delivery | `simulated` | `sms_notifications.py` | Simulation-only until live carrier credentials and opt-out webhooks are verified (`DEF-003`). |
| AI Intake & Resource Matching Assistance | `tested` | `smart_intake.py`, `qa/ai_intake_resource_matching_test.py` | Runs in `deterministic_fallback` unless an AI provider key is configured; human approval remains mandatory. |
| Pilot-in-a-Box Fictional Sandbox | `simulated` | `pilot_sandbox.py` | Generates fictional records only. |
| Repository Truth & Capability Registry | `tested` | `repo_truth.py`, `qa/test_repo_truth.py` | Live route & runtime introspection at `/api/platform/truth`; never leaks secrets. |
| Production Certification & Sign-Off | `blocked` | `docs/PRODUCTION_EVIDENCE_REGISTER.md`, `docs/NONPROFIT_SIGN_OFF_PACKET.md` | Requires independent security/privacy review, live PostgreSQL backup/restore drill, and operational sign-off. |

---

## 3. Outstanding Defects Register

| ID | Severity | Status | Area | Evidence | Remediation |
| --- | --- | --- | --- | --- | --- |
| `DEF-001` | medium | open | `qa/test_platform_architecture.py` | `PermissionError [WinError 32]` during Windows temp SQLite cleanup. | Close SQLite connections and collect handles before temp directory removal. |
| `DEF-002` | medium | open | `qa/test_resource_network.py` | Valuation assertion mismatch (`1250.0 != 600.0`). | Isolate SQLite DB state per test. |
| `DEF-003` | low | open | `sms_notifications.py` | No live carrier credentials or signed delivery webhook tests. | Keep SMS labeled `simulated` until live provider integration is verified. |
| `DEF-004` | high | open | `qa/postgres_*_test.py` | Local SQLite-only runs cannot prove PostgreSQL forced RLS. | Execute PostgreSQL test suite in CI or disposable PostgreSQL container before production sign-off. |
