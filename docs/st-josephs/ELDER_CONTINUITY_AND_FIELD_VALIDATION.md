# Elder Volunteer Continuity, Field Validation & Physical-Device Protocol

**Status:** Pilot Readiness Pack — Fictional Data Only  
**Scope:** Real-world validation with 55–80+ food pantry directors and volunteers (Part 2 §1–§5)

---

## 1. Question-First, Jargon-Free 10-Minute Walkthrough (Fictional Data Only)

Lead with daily pantry friction — **never** pitch "software" or use technical jargon (no "API", "database", "sync", "RBAC", "NLU").

1. **Opening (2 min):** *"When the morning line gets busy, what takes the longest to write down or double-check?"*
2. **Guided Fictional Tasks (6 min, 1 task at a time):**
   - **Task A (Bag Handoff):** Give 2 General Household Bags to fictional family *"Rivera Family (4 people)"* and verify remaining bag count.
   - **Task B (Receive Food):** Log a fictional donation of *"12 cans of soup"* with a Best-By date.
   - **Task C (Voice Assist — Optional, Fictional Data Only):** Tap the microphone, say *"Received 12 cans of soup"*, review the confirmation card, edit quantity to `14`, then tap **Save**.
   - **Task D (Manual Fallback):** Deny microphone permission (or switch to manual) and verify all daily pantry tiles work identically.
3. **Debrief (2 min):** *"What felt confusing, too small to read, or slower than paper?"*

### Real Human Outcomes Scorecard (No Synthetic Benchmarks)

| Volunteer (Age Band) | Device | Task A (sec / errors / assists) | Task B (sec / errors / assists) | Task C Voice (sec / errors / assists) | vs. Paper Baseline | Fatigue (1–5) | Confidence (1–5) | Notes |
|---|---|---|---|---|---|---|---|---|
| Fictional Pilot #1 | | | | | | | | |
| Fictional Pilot #2 | | | | | | | | |

---

## 2. Printed Downtime / Paper-Fallback Sheet

When internet, power, or browser devices are unavailable, record distributions on paper and reconcile into Harborlight once service returns.

- **Pantry Date:** `____-__-__`  
- **Downtime Window:** `__:__` to `__:__`  
- **Named Reconciliation Owner:** `_______________________`  
- **Reconciled Into Harborlight Timestamp:** `____-__-__ __:__`  
- **Second Director / Witness Initials:** `_______`

| Time | Household Name | Household Size | Bags Given | Neighbor Pickup? (Name) | Recorded By | Entered in Harborlight? |
|---|---|---|---|---|---|---|
| | | | | | | [ ] |
| | | | | | | [ ] |
| | | | | | | [ ] |

---

## 3. Second-Director Continuity Checklist

Prevent single-person dependency:
- [ ] Train at least **two** Directors/Admins on daily bag handoffs, End-of-Day Closeout, Food Safety Lots (Quarantine/Recall/Write-Off), and Expense Approvals.
- [ ] Verify both Admins have active MFA + offline recovery codes stored in the pantry's physical lockbox.
- [ ] Rehearse the printed paper-fallback sheet reconciliation with both Directors.

---

## 4. Physical-Device Accessibility & Noisy-Room Test Protocol

> **Important Technical Boundary:** Hardware `echoCancellation`/`noiseSuppression` and 300–3400 Hz SNR heuristics are **NOT** speaker identification. Background chatter in a crowded pantry can still trigger valid commands. Always require explicit Review & Save confirmation before any write.

> **Important Privacy Boundary:** Browser-native `SpeechRecognition` may route audio through Apple or Google servers even when `AI_MODE=local` and `external_speech_provider_enabled=False`. Do **not** speak real beneficiary PII until formal vendor review and written consent are completed.

Test on physical devices (not emulators alone):
- [ ] **iPhone (Safari)** — VoiceOver, 200% zoom, mic denied state, Stop vs. Cancel draft preservation.
- [ ] **iPad (Safari)** — Landscape + Portrait orientation, 44px+ touch targets, keyboard navigation.
- [ ] **Android Phone (Chrome)** — TalkBack, **Android soft-keyboard login tap behavior**, 200% zoom, offline banner + Sync Now.
- [ ] **Noisy Room Test** — Crowded room chatter, regional accents, Spanglish, long mid-sentence pauses (`allowShortAnswer`), ambiguous household names/numbers, and strict manual/voice RBAC parity.

---

## 5. Deferred Field Workflows — Director Confirmation Worksheet

Confirm with St. Joseph's / pantry directors whether each intentionally pruned workflow should **remain deferred** or be **promoted to MVP**:

| Workflow | Current Status | Director Decision (Defer / Promote to MVP) | Owner & Target Date |
|---|---|---|---|
| **Holiday packages** (Easter / Thanksgiving / Christmas) | Backend API present; hidden from primary 2-tab daily nav | [ ] Defer  [ ] MVP | |
| **Monthly staple restock ordering** | Needs list API present; ordering workflow deferred | [ ] Defer  [ ] MVP | |
| **Shop / cereal code pasting** | Deferred (no barcode/OCR required in core simple mode) | [ ] Defer  [ ] MVP | |
| **Homebound neighbor-to-"picker-upper" pre-arrival coordination** | Proxy pickup form supported; pre-arrival messaging deferred | [ ] Defer  [ ] MVP | |
| **Camera + Voice combined workflow** | **Permanently excluded (Section 11)** | Confirmed excluded (`camera_voice_combined_enabled=False`) | |
