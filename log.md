# Harborlight Operations Engineering Log

## 2026-12-18 — PR-00: Repository Audit & Baseline Verification
- Audited `main.py`, `static/index.html`, `static/app.js`, `static/styles.css`, `router_registry.py`, `scripts/grant_runtime_permissions.py`, `.github/workflows/`, and `qa/`.
- Published [docs/IMPLEMENTATION_GAP_AUDIT.md](docs/IMPLEMENTATION_GAP_AUDIT.md) classifying PR-00 through PR-13 against existing functionality.
- Baseline `pytest qa/ -q`: 343 passed, 3 failed (`test_connectivity_resilience.py`, `test_pr_d1_ui_accessibility.py`, `test_workflow_action_pins.py`).
- Identified outdated pre-SPEC-01 selectors in `qa/browser_e2e.py` to be updated alongside PR-01..PR-12.

## 2026-12-18 — PR-01 through PR-13: Harborlight Intelligence & Director-First Usability Implementation
- **PR-01 (Shared Design System):** Standardized modal dialogs, `.ui-state` banners, `44px` controls, `16px` text, `:focus-visible` focus rings, and 200% zoom reflow in `static/styles.css`; updated `DESIGN.md`.
- **PR-02 (Director Home Screen):** Added live data-grounded Daily Briefing, pending requests & today's donations metrics, and direct record-level links for every attention item in `static/app.js`.
- **PR-03 (Global Search):** Added org-scoped, auth-enforced, audited `GET /api/search` in `director_intelligence.py` and keyboard-accessible topbar search (`/` / `Ctrl+K`) in `static/index.html` and `static/app.js`.
- **PR-04 (Universal Action Launcher):** Added **"What would you like to do?"** launcher control in topbar and Home linking directly to existing workflows without duplicating forms.
- **PR-05 (Grounded AI Assistant):** Extended `POST /api/assistant` in `main.py` with live inventory shortages, donations, daily activity, source timestamps, and approved Knowledge Center citations while keeping `AI_MODE=local` by default.
- **PR-06 (Natural-Language Operations):** Added `nl_action_drafts` table (org-scoped + RLS + runtime grants), `POST /api/assistant/nl-draft`, `POST /api/assistant/nl-confirm`, and `POST /api/assistant/nl-cancel` with structured previews, explicit human confirmation, idempotency, audit logging, and strict refusal of eligibility/denial/merge instructions.
- **PR-07 (Proactive Attention Queue):** Added `attention_dismissals` table (org-scoped + RLS + runtime grants), deterministic `GET /api/attention-queue`, and dismiss/snooze/restore endpoints with history (no automatic beneficiary merging).
- **PR-08 (Optional Voice Input):** Added Web Speech API voice input in `static/app.js` displaying recognized text for review/edit before submission, never auto-executing and never retaining audio; updated `Permissions-Policy` to `microphone=(self)`.
- **PR-09 (Inventory Intelligence):** Added `PATCH /api/inventory/{iid}` and `GET /api/inventory/intelligence` exposing On-Hand/Reserved/Available, 30-day usage, and estimate-only demand forecasts gated on >=3 historical outbound movements; wired into Inventory & Donations UI.
- **PR-10 (Approved Knowledge Center):** Added `knowledge_documents` table (org-scoped + RLS + runtime grants), admin-managed `/api/knowledge` CRUD + staff search, PII guard, starter SOPs, AI citations, and Knowledge Center UI tab.
- **PR-11 (Daily Briefing & Reporting):** Added deterministic `GET /api/reports/summary` for Today, This Week, This Month, This Year, and Custom ranges with incomplete-data notes; wired real recalculation, Weekly Operations Snapshot, and Printable/PDF output in Reports UI.
- **PR-12 & PR-13 (Accessibility & Production Readiness):** Published `docs/ACCESSIBILITY_VALIDATION_REPORT.md`, pinned all `.github/workflows/cd-ecr.yml` actions to 40-char commit SHAs, updated `scripts/grant_runtime_permissions.py`, added `qa/test_director_intelligence.py`, and updated `qa/browser_e2e.py`.


## 2026-12-18 — Big Bear Food Pantry Roadmap (PR-00 through PR-14)
- Completed PR-00 baseline workflow map and canonical domain decisions (`docs/architecture/`).
- Integrated donation receiving (`donation_receiving.py`) with canonical `food_inventory` ledger/lots and server-side food-safety allocation blocks (`food_inventory.py`).
- Added canonical pantry operations facade (`pantry_operations.py`) for household search, visits, idempotent guided check-in/distribution, truthful Director Home, volunteer daily task checklist, end-of-day closeout, and reconciled daily summary report.
- Simplified navigation to 5 primary work areas, fixed topbar wrapping overlap, wired all 5 browser views via `static/pantry_workflows.js` with print layouts (`@media print`), and verified E2E + SQLite backup/restore drill (`tests/test_big_bear_roadmap_e2e.py`).


## 2026-12-18 — St. Joseph's Food Pantry Roadmap (PR-00 through PR-23), Camera Item Catalog & Mobile/Tablet UI
- **PR-00 Audit Docs:** Added `docs/st-josephs/workflow-map.md`, `docs/st-josephs/decisions-needed.md`, and `docs/st-josephs/current-state-test-baseline.md`.
- **Canonical St. Joseph's Operations (`st_josephs_ops.py`):** Implemented 8-role backend RBAC, County/ZIP household intake, repeat recognition, immutable historical visit snapshots, eligibility review, neighbor pickup, volunteer delivery, unified donation/purchase inventory with backend food-safety blocks, general household bags, donor-safe pantry needs list, holiday distributions (Easter/Thanksgiving/Christmas), reconciled & partner reporting, expenses, organization contacts, and Director Home priorities.
- **Camera Item Counter & Grouped Catalog:** Added `/api/st-josephs/ai/food-photo-upload`, `/api/st-josephs/ai/catalog/confirm`, and `/api/st-josephs/ai/catalog` with Gemini Vision integration, human-in-the-loop confirmation, and cumulative item grouping (`sj_camera_catalog`).
- **Phone, Tablet & Laptop UI (`static/st_josephs_ui.js`, `static/styles.css`):** Added responsive 44px touch controls, native rear-camera capture (`capture="environment"`), printable Donor Needs List and Neighbor Proxy forms, and verified all workflows in `tests/test_st_josephs_roadmap_pr01_pr23.py`.
- **Deployed:** Pushed to `origin/main` (`c47d45a`) triggering Harborlight CI and CD - Build & Push to ECR.


## 2026-12-20 — Hourly Scenic Big Bear Backgrounds & Saint Joseph's Top-Left Logo
- Added 5 optimized WebP scenic background assets under `static/backgrounds/` (`01-big-bear-mountain-view.webp` 217.9 KB, `02-forest-calm.webp` 212.2 KB, `03-sunrise-serenity.webp` 187.9 KB, `04-winter-wonderland.webp` 252.3 KB, `05-nature-accent.webp` 101.2 KB) plus `static/backgrounds/manifest.json` with documented provenance and focal points.
- Built isolated decorative dual-layer crossfade container (`#hl-scenic-bg`, `aria-hidden="true"`, `pointer-events: none`) and `static/scenic_backgrounds.js` controller:
  - 60-minute elapsed-time rotation (`index = floor(max(0, now - anchor) / 3600000) % 5`), single timer, visibility reconciliation, decode-before-swap, 800 ms crossfade (instant under `prefers-reduced-motion`), high-contrast override, workflow/modal/form deferral, and per-user preference isolation.
  - Added **1. Appearance** panel inside `#settings` (Rotate hourly, Keep one background with 5 previews, Plain background).
- Installed the Saint Joseph's Food Pantry mountain-cross logo (`static/saint-josephs-logo.png`) in the top-left header.
- Verified with `tests/test_scenic_backgrounds.py`, `tests/test_st_josephs_final_pr_and_ui.py`, `tests/test_smart_workflows_sm00_sm14.py`, and `qa/test_scenic_backgrounds_e2e.py`.
