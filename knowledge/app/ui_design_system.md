---
type: Architecture Component
title: UI Design System & Interaction Contracts
description: Visual tokens, typography scale, SVG navigation, semantic status pills, and Chromium E2E selector contracts for the Harborlight web UI.
resource: static/styles.css
tags: [frontend, css, design-system, accessibility, e2e]
status: stable
generated:
  by: antigravity-cli
  at: 2026-12-07T15:15:00-08:00
---

# UI Design System & Interaction Contracts

## Visual System (`static/styles.css`)
* **Palette**: Deep forest (`--forest: #153c32`, `--forest-2: #1f5446`), warm paper (`--paper: #f4f7f4`), clean white surfaces (`--surface: #ffffff`), and brushed gold accents (`--gold: #d4a857`).
* **Typography**: `DM Sans` (`14px` body, `13.5px` tables/inputs) paired with `Manrope` headings and `tabular-nums` on KPI metrics.
* **Shell**: Sticky frosted-glass `.topbar`, collapsible mobile `.sidebar` with `.sidebar-backdrop` dismissal, and `.table-wrap` horizontal scroll containers.
* **Semantic Pills**: `pill(val)` in `static/app.js` maps status and urgency strings to color-coded `.pill` classes (`urgent`, `cancelled`, `in-review`, `pending`, `ready`, `fulfilled`, `completed`, `active`, `inactive`).
* **Shared Public Intake Styling**: `static/intake.html` inherits the same `DM Sans` / `Manrope` typography and Harborlight tokens directly from `static/styles.css`.

## Preserved E2E Selector Contracts (`qa/browser_e2e.py`)
All UI updates must preserve these IDs, attributes, and headings verified by CI:
* Public intake: `#public-intake-form`, `#public-success`, `#reference-number`, heading `"Request assistance"`.
* Auth: `#hl-login`, `#hl-login-form`, `#hl-forgot-password`, `#hl-mfa-field`, `#hl-login-error`, `#hl-logout`.
* Navigation & views: `#page-title`, `[data-view="overview|requests|inventory|people|donors|messages|reports|providers|privacy"]`.
* Reports & assistant: `#staffAssistantForm`, `#staffQuestion`, `#staffAnswer`, `#weeklyBriefButton`, `#weeklyBriefText`.
