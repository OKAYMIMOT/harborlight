# DESIGN.md — Harborlight 2.0 (St. Joseph's Food Pantry, Big Bear)

## 1. Design Philosophy — "Calm, Tactile, Unmistakable" (PR SPEC-01 — Big Bear Director-First Experience)
Harborlight is built for non-technical food pantry directors and rotating community volunteers (including older adults using desktop or tablet screens during busy food drives). Every screen prioritizes:
- **High legibility:** `16px` base font, `1.55` line height, `tabular-nums` KPIs, WCAG AAA text contrast (`#11221D` on `#FFFFFF`).
- **Effortless touch/click targets:** `46px` minimum height on all buttons, inputs, selects, and navigation links, with `18px–22px` gaps between form sections.
- **Zero visual noise:** Minimal topbar (only `Workspace online`, user email, `Sign out`), clean 6-item sidebar, and an already-opened plain-English **"What would you like to do?"** chat on Home.
- **Unmistakable actions:** Harborlight Pine Green (`#164236`) for primary actions, soft slate for secondary, soft red (`#FEF2F2` / `#B91C1C`) for destructive Delete actions.

## 2. Design Tokens (Calm Daylight Theme)

| Token | Value | Usage |
|---|---|---|
| `--bg` | `#F6F7F4` | Warm sage-alabaster page canvas |
| `--surface` | `#FFFFFF` | Cards, panels, modals, inputs |
| `--surface-subtle` | `#F4F7F5` | Subtle callouts, secondary button fill, hover rows |
| `--border` | `#DCE4DF` | Crisp card, table, and input dividers |
| `--ink` | `#11221D` | Primary foreground text (15:1 contrast) |
| `--ink-soft` | `#475A54` | Labels, helper copy, metadata (7:1 contrast) |
| `--pine` | `#164236` | Primary brand, CTAs, active indicators |
| `--pine-hover` | `#103229` | Primary CTA hover |
| `--pine-soft` | `#E9F2EE` | Soft brand tint, user chat bubbles |
| `--sidebar-bg` | `#12352B` | Deep pine navigation rail |
| `--danger` | `#B91C1C` | Delete / error text |
| `--danger-bg` | `#FEF2F2` | Delete button & error state fill |
| `--warning` | `#92400E` | Low stock / attention text |
| `--warning-bg` | `#FFFBEB` | Low stock / attention fill |
| `--success` | `#065F46` | Fulfilled / online / saved text |
| `--success-bg` | `#ECFDF5` | Fulfilled / online / saved fill |

## 3. Typography & Spacing
- **Font Family:** `'Plus Jakarta Sans', 'Inter', system-ui, -apple-system, sans-serif`
- **Scale:** `24px` page title, `19px` panel headings, `16px` body, `15.5px` inputs & buttons, `14px` form labels.
- **Radii:** `16px` panels & cards, `18px` modals, `12px` buttons & inputs, `999px` status pills.
- **Spacing:** `24px` panel padding, `22px` vertical rhythm between panels, `20px` form grid gaps.

## 4. Core Views & Ergonomic Flows
1. **Home (`#home`)**: Welcome status banner, already-opened plain-English **"What would you like to do?"** chat (questions + 1-click confirmed edits + Voice), Today's Activity KPIs, Needs Attention, Today's Volunteer Schedule, and Live Ledger Priorities.
2. **Households (`#households`)**: Searchable directory persisted in DB with 3 clear row buttons: **Give Food** (1-click pickup without duplicating the household), **Details & History** (clean summary + timeline + collapsible More Options), and **Delete** (with confirmation).
3. **Distribution (`#distribution`)**: Quick food distribution form + recent distributions table.
4. **Inventory & Donations (`#inventory`)**: Stock table with 1-tap **Adjust** modal (`+ Add` / `− Remove` toggle, `1 / 5 / 10 / 25` quick buttons, live total preview, pre-selected Reason), **Threshold**, **Receive Donation**, and Food Safety & Restock Watch.
5. **Volunteers (`#volunteers`)**: Directory, Shift Schedule, Attendance & Hours, and Today's Volunteer Task Checklist.
6. **Reports (`#reports`)**: Period filter (`Today`, `This Week`, `This Month`, `This Year`, Custom), deterministic totals, Print/PDF export, and Reconciled Daily Closeout.
7. **Settings (`#settings`, admin-only)**: System/Security status, MFA, Staff Account Administration, and Privacy Export/Redaction.
