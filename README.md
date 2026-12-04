# Harborlight — Community Pantry Operations

Harborlight is an early-stage, local-first operations prototype for a small community pantry. The current committed build contains a FastAPI/SQLite backend and a browser interface for assistance intake, inventory, volunteer/staff records, donor records, message drafting/approval records, and operational reporting.

## Important status: development prototype only

**This repository is not approved for production or real beneficiary/donor data.** The currently committed application source is a reconstructed implementation and does not yet contain the authentication, role enforcement, session management, CSRF protection, audit coverage, or encrypted backup/restore controls described in earlier Harborlight V2 design documents. Those features must not be assumed to exist merely because earlier draft documentation mentioned them.

To prevent accidental deployment, the current backend is configured to refuse startup when `APP_ENV=production`. Do not remove this guard until authentication and authorization are implemented and independently tested.

Use fictional records only. Do not expose the development server to the public internet.

## Current features

- Assistance intake: create requests, view the queue, and update workflow status/assignment.
- Inventory: create stock records, record positive/negative movements, preserve a movement ledger, and prevent stock from becoming negative.
- Team operations: create staff/volunteer records and schedule shifts.
- Donor directory: create and view donor records.
- Communications: generate a local template draft, save it, and record staff approval. The application does **not** send email or SMS; approval is a record, not a transmission.
- Impact reporting: request status counts, fulfillment totals/rate, need categories, inventory snapshot, and CSV export.
- Local rule-based triage suggestions. Suggestions are not eligibility, urgency, or service decisions.

## Local development

Requires Python 3.10+ and Node.js only for JavaScript syntax checks.

```bash
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload
```

Open `http://127.0.0.1:8000`. The app uses SQLite and creates fictional sample inventory on first run. Set `DATABASE_PATH` to a disposable local path when testing. Do not commit database files or secrets.

## Tests

```bash
python -m py_compile main.py qa/test_committed_app.py
node --check static/app.js
python -m unittest discover -s qa -p 'test_*.py' -v
pip-audit -r requirements.txt
```

GitHub Actions runs the same syntax and API regression checks plus the dependency audit on pushes to `main` and pull requests. The API tests use temporary SQLite storage and fictional records. Browser automation is not currently a passing CI gate: the previous Playwright attempt in this execution environment was blocked by browser policy when navigating to localhost. It must be rerun in a normal browser/CI environment before release.

## Production blockers

The following are required before this can be treated as an operational nonprofit product:

1. Implement and test authentication, secure session lifecycle, CSRF protection, role-based authorization, and admin account recovery.
2. Enforce authorization on every record endpoint, including donors, requests, inventory, exports, reports, and message approval.
3. Add comprehensive, tamper-resistant audit coverage for reads, writes, exports, approvals, and failed access.
4. Add encrypted backup/restore and prove recovery with scheduled restore drills.
5. Define privacy notice, lawful basis/consent, data minimization, retention, deletion/export, incident response, and vendor review with the nonprofit.
6. Add an actual outbound communications integration with approval gates, recipient validation, delivery logs, and opt-out handling; until then, messages remain drafts only.
7. Complete browser accessibility/device testing, independent security review, dependency remediation, and concurrency/load testing.
8. Replace single-instance SQLite with managed PostgreSQL and organization-level tenant isolation before multi-operator scale or multi-organization use.
9. Establish monitoring, backup ownership, operational support, and deployment/release controls.

## Data and AI safeguards

- Use fictional data only in this prototype.
- The current triage/draft behavior is local and rule/template-based; do not assume a remote AI provider is configured.
- Human staff must independently verify all suggestions.
- No automated decision may approve eligibility, promise services, or communicate a service commitment.
- Do not use this application as the authoritative record system until the blockers above are resolved and approved.

## Repository layout

- `main.py` — FastAPI backend and SQLite persistence.
- `static/` — browser application assets.
- `qa/test_committed_app.py` — API regression tests.
- `.github/workflows/ci.yml` — syntax, API, and dependency CI.
