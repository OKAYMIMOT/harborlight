---
type: Architecture Component
title: UI Design System & Interaction Contracts
description: Visual tokens, typography scale, SVG navigation, semantic status pills, and Chromium E2E selector contracts for the Harborlight web UI.
resource: static/styles.css
tags: [frontend, css, design-system, accessibility, e2e]
status: stable
generated:
  by: antigravity-cli
  at: 2026-12-08T12:12:00-08:00
---

# UI Design System & Interaction Contracts

## Visual System (`static/styles.css`)
* **Theme & Backdrop**: Golden-hour frosted glassmorphism over `static/bg-sunset.jpg` (`rgba(26, 21, 16, 0.58)` glass cards with `backdrop-filter: blur(22px) saturate(140%)`, warm hairline borders `rgba(255, 255, 255, 0.14)`, and warm gold accents `#e0b984` / `#c99c63` with high-contrast dark espresso text `#1c1611` on primary buttons).
* **Typography**: `DM Sans` body + `Playfair Display` serif hero headings + `Space Grotesk` (`500`, `-0.035em`) brand wordmark + `tabular-nums` on KPI metrics.
* **Shell & Navigation**: Floating frosted `.sidebar` with minimal gold `.brand-mark` bars, clickable `.kpi-link` Overview cards, full-width `.user-chip` email pill, high-contrast amber `.notice`/`.warning` banners, and collapsible mobile drawer.
* **Semantic Pills**: `pill(val)` in `static/app.js` maps status and urgency strings to high-contrast dark-glass `.pill` classes (`urgent`, `standard`, `ready`, `new`, `fulfilled`, `in-review`/`warn`).
* **Multilingual Public Intake (`static/intake.html` + `static/public-intake.js`)**: Shared frosted-glass tokens with a live `English | Español` language switcher (plus `?lang=es` and browser-language auto-detection) while preserving backend schema values.
* **Operational Shortcuts (`static/app.js`)**: Walk-in QR/Kiosk modal, returning neighbor live search & Repeat visit pre-fill, printable Delivery/Pickup Manifest, Family Box Bundle & Low-Stock Restock Checklist, Today's Shift Briefing with `$33.49/hr` volunteer valuation, proactive Referral Follow-up Nudge banner, and Downloadable/Printable Board & Grant Impact Reports.

## Preserved E2E Selector Contracts (`qa/browser_e2e.py`)
All UI updates must preserve these IDs, attributes, and headings verified by CI:
* Public intake: `#public-intake-form`, `#public-success`, `#reference-number`, heading `"Request assistance"`.
* Auth: `#hl-login`, `#hl-login-form`, `#hl-forgot-password`, `#hl-mfa-field`, `#hl-login-error`, `#hl-logout`.
* Navigation & views: `#page-title`, `[data-view="overview|requests|inventory|people|donors|messages|reports|providers|privacy"]`.
* Reports & assistant: `#staffAssistantForm`, `#staffQuestion`, `#staffAnswer`, `#weeklyBriefButton`, `#weeklyBriefText`.

## 2026-12-13 — Editorial Light Theme & $0 Local Pilot Workflow (PR-HL-5)
- **Editorial Light Theme:** Warm cream/paper canvas (`#f7f5f0`, `#f5f2eb`) paired with sage-green primary accents (`#315c4b`), styled `<dialog id="modal">` forms, and toast notifications (zero native `prompt()`/`alert()` in MFA/auth flows).
- **$0 Local Pilot Workflow:** Run FastAPI + SQLite locally and expose via `cloudflared` tunnel for zero-cost nonprofit pilots; keep AWS KMS/S3 Terraform for Stage 2 production.
