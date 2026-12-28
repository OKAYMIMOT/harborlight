# Harborlight Voice-First Adaptive Accessibility — Audit, Architecture & Privacy Review (VA-00)

- **Baseline Commit:** `72df41e` (`main`)
- **Repository:** `https://github.com/OKAYMIMOT/harborlight`
- **Production:** `https://harborlightpantry.com`
- **Primary Pilot:** St. Joseph's Food Pantry, Big Bear City, California (multi-tenant architecture via `org_id` + tenant vocabulary/flags/locale)
- **Explicit Scope Exclusion:** **Section 11 (Combined Camera + Voice Input) is strictly excluded.** Existing receipt-photo camera capture (`st_josephs_ops.py` receipt photo endpoints) remains independent and untouched; no camera route accepts audio and no voice route triggers camera scanning.

## 1. Existing Runtime Audit (HEAD `72df41e`)

| Area | Existing Module / Route | Observed Behavior | Reuse Strategy |
|---|---|---|---|
| Core App & Shifts | `main.py` (`/api/shifts`, `/api/shifts/{id}/assignments`, `/api/inventory`) | SQLite/PostgreSQL canonical tables, session auth + CSRF + `org_id` tenant scoping | Reuse `shifts`, `volunteer_shift_assignments`, `inventory`, `movements`, `audit_log` |
| St. Joseph's Ops | `st_josephs_ops.py` (`/api/st-josephs/*`) | 8-role RBAC (`director`, `intake_staff`, `inventory_staff`, `distribution_volunteer`, `delivery_volunteer`, `volunteer_coordinator`, `finance_staff`, `partner_auditor`), households, visits, neighbor pickups, deliveries, inventory lots, package batches, needs, expenses | Reuse `_resolve_role`, `_require_permission`, `ROLE_PERMISSIONS`, and canonical write handlers directly on confirmation |
| NL Drafts | `director_intelligence.py` (`/api/assistant/nl-draft`, `/nl-confirm`, `/nl-cancel`) | Regex-based draft/confirm/cancel with `nl_action_drafts` table & idempotency | Preserve intact for existing Assistant modal; add typed, versioned `/api/voice/*` draft + counting session contracts with revision checks & expiry |
| AI Safety | `ai_operations.py` | `detect_and_sanitize_injection`, `minimize_pii_for_provider`, advisory labeling | Reuse `detect_and_sanitize_injection` and `minimize_pii_for_provider` on all voice transcripts |
| Smart Workflows | `smart_workflows.py` (`/api/assist/*`) | California ZIP lookup (`CA_ZIP_LOOKUP`), item aliases, 10s undo, tap budgets | Reuse `CA_ZIP_LOOKUP` for Big Bear / San Bernardino ZIP city/county prefill |
| Frontend Speech | `static/app.js` (`attachVoiceInput`), `static/smart_workflows_ui.js` (`speakText`) | Basic `SpeechRecognition` on 3 text boxes (hardcoded `en-US`, no draft binding, no structured review); device `speechSynthesis` for "Read it to me" | Replace ad-hoc voice bindings with reusable `VoiceController` + `SpeechAdapter` + `VoiceToForm` review UI + user-controlled preferences |

### Baseline Test Observation
- `tests/test_role_privacy_access.py`: 100% passing.
- `tests/test_smart_workflows_sm00_sm14.py`: 9/10 passing; `test_sm04_sm05_sm06_donation_inventory_and_needs` fails pre-existing because `receive_inventory` enforces food safety by setting `available_quantity = 0.0` on already-expired `use_by_date` lots, so `use-first` (`available_quantity > 0`) does not list zero-available lots. Safety rule preserved.

## 2. Canonical Workflow & Role Permission Matrix

| Workflow ID | Canonical Action / Target | Required Permission | Allowed Roles | Personal Data Class | Manual Fallback |
|---|---|---|---|---|---|
| `returning_checkin` | `st_josephs_ops.record_visit` + `give_general_bags` / `record_neighbor_pickup` | `visits:write` + `households:read` | `director`, `intake_staff`, `distribution_volunteer` | Beneficiary PII (redacted candidates) | `#households` |
| `new_household` | `st_josephs_ops.create_household` | `households:write` | `director`, `intake_staff` | Beneficiary PII | `#households` |
| `inventory_count` | Stock count variance & authorized ledger reconciliation | `inventory:write` | `director`, `intake_staff`, `inventory_staff` | Operational (non-PII) | `#inventory` |
| `inventory_receive` | `st_josephs_ops.receive_inventory` | `inventory:write` | `director`, `intake_staff`, `inventory_staff` | Operational / Donor name | `#inventory` |
| `inventory_distribute` | Stock allocation / bag distribution (safety-checked) | `visits:write` | `director`, `intake_staff`, `distribution_volunteer` | Operational / Household ref | `#distribution` |
| `counting_session` | Multi-item session -> atomic ledger reconciliation | `inventory:write` | `director`, `intake_staff`, `inventory_staff` | Operational (non-PII) | `#inventory` |
| `donation_record` | `st_josephs_ops.receive_inventory(source_type="donated")` | `inventory:write` | `director`, `intake_staff`, `inventory_staff` | Operational / Donor name | `#inventory` |
| `bag_preparation` | `st_josephs_ops.create_package_batch` | `packages:write` | `director`, `intake_staff`, `inventory_staff`, `distribution_volunteer` | Operational (non-PII) | `#distribution` |
| `volunteer_shift` | Self-scoped shift check-in/out on `volunteer_shift_assignments` | `home:read` (actor-scoped) | All authenticated pantry roles with assigned shift | Volunteer schedule (self-only) | `#volunteers` |
| `assigned_delivery` | `st_josephs_ops.update_delivery_status` (driver-scoped) | `deliveries:update` | `director`, `intake_staff`, `delivery_volunteer` (assigned stops only) | Delivery address (self-assigned only, no voice disclosure of others) | `#volunteers` |
| `admin_expense` | `st_josephs_ops.create_expense` (no camera+voice) | `expenses:write` | `director`, `finance_staff` | Financial / Vendor | `#reports` |
| `pantry_needs` | `st_josephs_ops.create_need` | `needs:write` | `director`, `inventory_staff` | Operational (non-PII) | `#inventory` |
| `operational_help` | Read-only contextual guidance & allowlisted navigation | `home:read` | All authenticated roles | None | Topbar / Home |

## 3. Privacy, Provider Evaluation & Feature Flag Controls

- **Default Posture (Safe by Default):**
  - `external_speech_provider_enabled = False` (no unapproved third-party audio upload).
  - `external_llm_enabled = False` (100% deterministic server-side parsing for all numbers, units, dates, commands, and aliases; zero raw PII sent to remote LLMs).
  - `voice_enabled = True` only for local/browser capture with explicit user-initiated tap-to-speak and clear privacy notice; per-tenant kill switch (`PUT /api/voice/flags`) immediately disables voice without affecting manual/touch workflows.
  - **No raw audio retention** on client or server.
  - **Expiring drafts** (default 15 minutes) with automatic purge of expired transcript fragments.
  - **Zero PII in telemetry or logs**: `va_telemetry_events` records only `org_id`, `workflow_id`, `input_mode`, `outcome`, `duration_ms`, and `error_code`.
- **Browser Web Speech API Note:** Browser-native `SpeechRecognition` (Safari/Chrome) may transmit audio to Apple/Google speech services depending on OS/device settings. Therefore, **real beneficiary PII voice capture remains gated behind organizational privacy sign-off and explicit consent (`consent_version`)**; fictional-data pilot testing is permitted first.

## 4. Threat Model Summary

| Threat | Mitigation |
|---|---|
| Prompt injection / command escalation in speech | `detect_and_sanitize_injection()` blocks injection patterns; strict `WORKFLOW_REGISTRY` allowlist rejects arbitrary intents, routes, or fields. |
| Unauthorized write or privilege escalation | Role checked via `_resolve_role()` on draft creation AND re-verified at confirmation time; client-supplied `org_id`/roles ignored. |
| Unconfirmed or duplicate writes | Zero business mutations on `POST /api/voice/draft`; confirmation requires `confirmed=true`, matching `revision`, and `idempotency_key`; counting session utterances deduplicated by `event_id`. |
| Cross-tenant data leakage | Every SQL query filters by session `org_id`; household candidates, aliases, drafts, and counting sessions are strictly tenant-scoped. |
| Hallucinated / fabricated critical fields | Unclear quantities never default to `1`; month-only dates store `date_precision="month"` without inventing a day; unknown case sizes trigger explicit clarification. |
| Shared-device leakage | Logout clears active microphone streams, local voice drafts, and user-scoped UI state. |
| Sensitive readback in crowded pantry | `spoken_readback_enabled` and `private_readback_allowed` default to `false`; private fields (names, addresses, phone) are redacted from readback unless explicitly opted in. |
| Section 11 scope creep (Camera + Voice) | Explicit rejection of any combined camera/voice workflow; receipt-photo camera endpoints remain isolated and regression-tested. |
