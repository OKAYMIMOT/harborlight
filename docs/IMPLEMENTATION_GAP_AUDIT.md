# Harborlight Implementation Gap Audit (PR-00)

Date: 2026-12-18  
Repository: `https://github.com/OKAYMIMOT/harborlight`  
Canonical Runtime: `main.py` (`uvicorn main:app`), `static/index.html`, `static/app.js`, `static/styles.css`

## 1. Baseline Verification
- Frontend syntax check (`node --check static/app.js`): **PASS**
- Pytest suite (`pytest qa/ -q`): **343 passed, 3 failed** (baseline before PR-01..PR-13)
  1. `qa/test_connectivity_resilience.py::test_resilience_ui_and_frontend_assets`: expected `href="/resilience"` in `static/index.html` (link was moved into Settings during PR SPEC-01).
  2. `qa/test_pr_d1_ui_accessibility.py::test_static_index_has_task_based_navigation_and_keyboard_support`: asserted legacy 9-link navigation labels instead of the consolidated 7-link Director-First navigation.
  3. `qa/test_workflow_action_pins.py::WorkflowActionPinTests::test_all_workflow_actions_use_full_commit_shas`: `.github/workflows/cd-ecr.yml` referenced mutable tags (`@v4`, `@v2`, `@master`) instead of 40-character commit SHAs.
- Browser E2E (`qa/browser_e2e.py`): Outdated selectors from pre-SPEC-01 UI (`Overview`, `Impact reports`, `#staffAssistantForm`, `[data-view="requests"]`). Must be updated to cover Director-First UI and all new workflows.

## 2. Capability Classification Matrix

| PR | Capability | Status | Existing Implementation to Reuse | Gaps to Implement |
|---|---|---|---|---|
| **PR-00** | Repository Audit | **Complete (this PR)** | `docs/CAPABILITY_MATRIX.md`, `docs/REPOSITORY_TRUTH.md` | Created `docs/IMPLEMENTATION_GAP_AUDIT.md` and root `log.md`; documented baseline test failures. |
| **PR-01** | Shared Design System | **Partial** | `static/styles.css` (CSS variables, 44px controls, 16px text, `.ui-state` banners, `:focus-visible`), `<dialog id="modal">` | Standardize all modals/dialogs, replace native `prompt()`/`confirm()` with accessible styled dialogs where appropriate, refine loading/empty/error/success states, verify 200% zoom reflow, update `DESIGN.md`. |
| **PR-02** | Director Home Screen | **Partial** | `static/app.js` `#home` view (Welcome banner, Today's Activity, 4 Quick Actions, Needs Attention, Today's Volunteer Schedule) | Add deterministic data-grounded Daily Briefing card, pending requests & today's donations metrics, and direct record-level links on every attention item. |
| **PR-03** | Global Search | **Missing** | Local client-side filter `#reqSearch` on Households only | Add org- and role-scoped `GET /api/search?q=...` across households/requests, inventory, donors, donations, volunteers, and shifts; add keyboard-accessible topbar Global Search (`/` / `Ctrl+K`) with direct navigation. |
| **PR-04** | Universal Action Launcher | **Missing** | Home 4-button Quick Actions only | Add clearly labelled **"What would you like to do?"** launcher control in topbar and Home linking directly to existing workflows without duplicating forms or business logic. |
| **PR-05** | Grounded AI Assistant | **Partial** | `POST /api/assistant` in `main.py` (injection sanitization, PII redaction, live DB aggregates, `AI_MODE=local` default, Gemini gated) | Extend `/api/assistant` to cover shortages (on-hand/reserved/available), donations, daily activity, and approved Knowledge Center citations with source context & timestamps; restore easy-to-use Pantry Assistant UI drawer/modal. |
| **PR-06** | Natural-Language Operations | **Missing** | Existing `/api/requests`, `/api/inventory/{iid}/movement`, `/api/donors/{id}/donations` services & audit logging | Add `POST /api/assistant/nl-draft` (structured draft preview from plain English) and `POST /api/assistant/nl-confirm` (explicit human confirmation + idempotency + existing validation & audit log; zero direct AI DB writes, zero eligibility/denial decisions). |
| **PR-07** | Proactive Attention Queue | **Partial** | Client-side 4-rule checks on Home | Add org-scoped `attention_dismissals` table (RLS + runtime grants), deterministic `GET /api/attention-queue` (overdue requests, incomplete records, potential duplicates, low stock, pending donations, unassigned shifts), and safe dismiss/snooze/restore endpoints with history. Never auto-merge beneficiary records. |
| **PR-08** | Optional Voice Input | **Missing** | None | Add optional Web Speech API speech-to-text in Pantry Assistant & NL input; display editable transcript before submission; never auto-execute spoken commands; never retain/upload audio. |
| **PR-09** | Inventory Intelligence | **Partial** | `inventory`, `movements`, `fulfillment_allocations`, `GET /api/inventory` (on-hand/reserved/available) | Add `PATCH /api/inventory/{iid}` for configurable thresholds, `GET /api/inventory/intelligence` with 7d/30d consumption and estimate-only forecasts gated on >=3 historical distribution movements; surface in Inventory & Donations UI. |
| **PR-10** | Approved Knowledge Center | **Missing** | Static `knowledge/` markdown files only | Add org-scoped `knowledge_documents` table (RLS + runtime grants), admin CRUD + staff search API (`/api/knowledge`), publication status & update dates, exact citation in AI Assistant, and Knowledge Center UI. Never ingest beneficiary records. |
| **PR-11** | Daily Briefing & Reporting | **Partial** | `GET /api/report` (7d), `POST /api/ai/weekly-report`, Reports UI (period buttons only changed label) | Add deterministic `GET /api/reports/summary` supporting Today, This Week, This Month, This Year, and Custom ranges with incomplete-data labels; wire real recalculation + daily/weekly/monthly summaries + printable/PDF report in Reports UI. |
| **PR-12** | Accessibility Validation | **Partial** | `qa/test_pr_d1_ui_accessibility.py` | Complete representative non-technical director workflow & accessibility checks (keyboard, focus, contrast, 200% zoom, responsive); publish `docs/ACCESSIBILITY_VALIDATION_REPORT.md` and expand `qa/browser_e2e.py`. |
| **PR-13** | Production Readiness | **Partial** | `docs/PRODUCTION_READINESS_CHECKLIST.md`, `docs/THREAT_MODEL.md`, `docs/PRIVACY_DATA_MAP.md`, `scripts/grant_runtime_permissions.py` | Update PostgreSQL runtime grants & RLS for new tables, run full verification matrix (pytest, auth, privacy, MFA, audit, backup, concurrency, browser E2E, bandit, pip-audit), document remaining external sign-off gates honestly. |

## 3. Security, Privacy & Non-Goal Guardrails
- Preserve authentication, RBAC, tenant isolation (`org_id` + PostgreSQL forced RLS), CSRF tokens, TOTP MFA, tamper-evident SHA-256 audit log, atomic inventory concurrency, and encrypted backup integrity.
- Keep `AI_MODE=local` by default; never enable external model processing without documented nonprofit privacy/vendor approval.
- Never allow AI direct database writes, automated eligibility decisions, automated aid denial, or automatic beneficiary record merging.
- Use fictional test data only throughout development and verification.
