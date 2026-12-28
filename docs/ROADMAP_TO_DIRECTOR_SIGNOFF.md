# Harborlight — Roadmap to Pantry Director & Legal Sign-Off

**Goal:** Bring Harborlight to 100% engineering completion — clean, modular, live-verified, and fully tested across `qa/` and `tests/` — so the ONLY remaining prerequisites before switching off `PILOT MODE — Fictional Data Only` are external Pantry Director, Partner, and Legal/Security sign-offs.

---

## Completed Engineering Foundation (Merged to `main`)
- **PR-E1 — Codex Acceptance Fixes (`a974704`..`e6834a0`):** Reconciled proxy pickups & delivery inventory debits, non-circular End-of-Day Closeout variance math, unified Core/TEFAP/Operational reporting parity, verified ECS release script (`scripts/deploy_verified_ecs_release.sh`), 32-workflow voice acceptance matrix (`qa/test_voice_acceptance_matrix.py`), and full `tests/` isolation.
- **PR-E2 — Voice Continuity, Subpage Mic Restart & Ops Alignment (Current PR):**
  - Fixed `_preservingLiveMic` across speculative pre-navigation (`#home` → `#households`), dynamic `barEl` caption/wave binding, extended intake silence patience (`5.2s`), and `InvalidStateError` retry on subpage mic taps (`static/voice_accessibility.js`).
  - Added Playwright Chromium regression test for continuous listening across speculative navigation + subpage mic restart (`qa/test_voice_ribbon_browser.py`).
  - Bumped `static/index.html` and `static/sw.js` cache versions (`v=20261228voiceLive21`) so live users receive the latest build stamp and voice engine immediately.
  - Aligned `.github/workflows/backup.yml` and `.github/workflows/restore-drill.yml` to use existing GitHub repo secrets (`DATABASE_URL`, `BACKUP_BUCKET_NAME`, `BACKUP_KMS_KEY_ARN`, `BACKUP_ROLE_ARN`, `RESTORE_ROLE_ARN`).

---

## Remaining Engineering PRs (4-Phase Zero-Regression Modularization)

Every phase uses the **Facade Pattern** (keeping top-level modules as thin re-export facades so zero imports, scripts, or monkeypatched tests break) and requires **100% green `pytest qa/` + `pytest tests/` + JS checks + live URL verification** before moving to the next phase:

| PR | Phase | Target Monolith(s) | Modular Package Structure | Status |
|---|---|---|---|---|
| **PR-M1** | **Phase 1: Core DB & Server** | `main.py` (3,752 lines) | `server/db.py`, `server/audit.py`, `server/auth.py`, `server/middleware.py`, `server/routers/*` + thin `main.py` facade | **Next** |
| **PR-M2** | **Phase 2: Pantry Operations** | `st_josephs_ops.py` (4,272 lines) | `st_josephs/` (`schema.py`, `rbac.py`, `households.py`, `deliveries.py`, `inventory_lots.py`, `bags.py`, `expenses.py`, `reports.py`, `safeguards.py`) + thin `st_josephs_ops.py` facade | Queued |
| **PR-M3** | **Phase 3: Voice & Smart Workflows** | `voice_accessibility.py` (5,133 lines), `smart_workflows.py` (2,608 lines) | `voice_pkg/` (`nlu.py`, `registry.py`, `executor.py`, `routes.py`) & `smart_workflows_pkg/` + thin facades | Queued |
| **PR-M4** | **Phase 4: Frontend Modularization** | `static/app.js` (2,558 lines), `static/voice_accessibility.js` (1,713 lines) | Modular `static/js/` (`api.js`, `auth.js`, `views/*`) + updated `index.html`/`sw.js` cache-busters + Playwright E2E | Queued |

---

## Final External / Human Sign-Off Gates (Non-Code Prerequisites Before Real Beneficiary PII)

Once **PR-E2** and **PR-M1..PR-M4** are merged and live-verified, only these external/human items remain:

1. **GitHub Actions / ECS Ops Credentials (Operator Action):**
   - Set GitHub Secret `BACKUP_ENCRYPTION_KEY` (Fernet key) and GitHub Repo Variable `BACKUP_AUTOMATION_ENABLED=true`, then run `backup.yml` and `restore-drill.yml` once to record live RTO/RPO evidence.
   - Configure live `SMTP_HOST`/`SMTP_FROM` (and optional SMS credentials) + off-host immutable `audit_log` replication target on the ECS `harborlight-prod` task definition.
2. **Pantry Director Sign-Off (`docs/st-josephs/decisions-needed.md`):**
   - Approve eligibility policy, service-area rules, proxy expiry, Best-By policy, retention schedule, browser `SpeechRecognition` consent policy, and deferred workflows list.
   - Provision & MFA-enroll a second active Administrator for continuity.
3. **Physical-Device & 55–80+ Volunteer Walkthrough (`docs/st-josephs/ELDER_CONTINUITY_AND_FIELD_VALIDATION.md`):**
   - Complete 10-minute uncoached fictional-data walkthrough on physical iPhone/iPad/Android in a real pantry room.
4. **Partner & Legal / Security Sign-Off:**
   - Feeding America / receiving food bank template approval (currently `partner_certified: false`).
   - Independent third-party security review / penetration test & legal sign-off on `docs/THREAT_MODEL.md` and `docs/PRIVACY_DATA_MAP.md`.
