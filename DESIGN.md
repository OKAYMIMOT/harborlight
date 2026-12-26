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
- **Radii:** `10px–12px` architectural panels, cards & tiles, `14px` modals, `8px` buttons & inputs, `999px` status badges only.
- **Spacing:** `20px–24px` panel padding, `18px` vertical rhythm between panels, `16px` form grid gaps.
- **Anti-Bubble / Civic Professionalism:** No neon rainbow bento tiles or muddy translucent glassmorphism. Home uses one Deep Pine (`#153C32`) primary hero tile (**Households & Intake**) anchored above crisp white architectural cards (`#FFFFFF`, `1.5px` `#CFDCD5` border, `3px` muted top accent bar, tinted `8px` icon badge, and dark `#11221D` ink).

## 4. Core Views & Ergonomic Flows (ST-00..ST-13 & Elderly-Friendly Bento Redesign)
1. **Home (`#home`)**: Clean bento-grid dashboard keeping Harborlight's `'Plus Jakarta Sans'` typography and Calm Daylight forest-green palette:
   - Header with Harborlight lighthouse emblem, `St. Joseph's, Big Bear`, live date, `Signed in: Director/Volunteer`, and a 1-tap **`Aa Larger Text`** comfort toggle (`19px` base / `52px` buttons).
   - Dynamic greeting (`Good morning` / `Good afternoon` / `Good evening` + `What would you like to do today?`).
   - Unified action grid: Deep Pine hero **`Households & Intake`** (`Check in a neighbor, give food bags, or add a new household`), followed by crisp architectural white cards for **`Receive donation`**, **`Distribution`**, **`Inventory`**, **`Volunteers`**, **`Reports & money`**, **`Contacts`**, **`Needs your attention`**, and **`Settings`** (no duplicate `Households` tile).
2. **Households & Intake (`#households`)**: Unified single screen with `← Back to Home` bar, instant search by name or phone, **`+ Add New Neighbor`** (2-step intake + bag count), and 1-tap **`Check In / Give Bags`**, **Edit**, and **Details** on every household card.
3. **Distribution (`#distribution`)**: `← Back to Home` bar, quick pickup/proxy recording, **Bag Station** daily reconcile (`Built / Given / On Hand`), and **Holiday Campaigns** (`Easter`, `Thanksgiving`, `Christmas`) live counts.
4. **Inventory & Donations (`#inventory`)**: `← Back to Home` bar, stock table with 1-tap **Adjust** modal, **Expiration Lots** (soonest-expiring first, expired blocked from reservation + 1-click **Write Off** with reason), **Trace Donation** (bidirectional donor ↔ lot trace), **Needs List** (1-sheet donor-safe printable), **Scan with Camera**, and **Receive Donation**.
5. **Volunteers (`#volunteers`)**: `← Back to Home` bar, **Home Deliveries (Driver Stops)** with 1-tap `Out for Delivery` / `Delivered` / `Couldn't Deliver` (zero income info), Volunteer Directory, and Shift Schedule.
6. **Reports & Money (`#reports`)**: `← Back to Home` bar, period filters (`Today`, `This Week`, `This Month`, `This Year`, Custom), Partner / Feeding America PDF & CSV exports, and **Money, Budget & Receipts** (expense log, receipt confirmation, and no-receipt reason).
7. **Contacts (`#contacts`)**: `← Back to Home` bar, searchable **Organizations & Contacts Directory** (donor, partner, vendor, church, agency) with 1-click Add & CSV Import.
8. **Settings (`#settings`, admin-only)**: `← Back to Home` bar, **Larger Text** comfort toggle, System/Security status, MFA, St. Joseph's 6-role RBAC administration, and Privacy Export/Redaction.


## 5. Smart Workflows Layer (SM-00 through SM-14)
- **Shared Flow Runner (`static/smart_workflows_ui.js`)**: One question per screen (`Step 2 of 3`), prefilled safe defaults, `Back` and `Home` always in the same place, `"Not this"` manual escape path, tap & time instrumentation, and a **10-second Undo bar** for reversible saves.
- **Elder-Friendly Help Layer (SM-11)**: Persistent topbar **`Help me`** (plain two-sentence next step), **`Read it to me`** (device `speechSynthesis`, zero external service), green **`PRACTICE MODE`** banner for risk-free volunteer training, and remembered **`Aa Larger Text`** toggle.
- **3-to-4 Tap Guided Tasks**: Returning neighbor check-in (3 taps), new neighbor with automatic California ZIP-to-city/county lookup (4 taps), donation receiving with donor pattern, `"Usually brings"`, recall stop-check, and storage suggestion (4 taps), inventory use-first pull list (2 taps), monthly partner report guide (3 taps), and Director **Smart Suggestions & Quality** controls (per-rule kill switches, shadow mode, acceptance rates, tap budget medians).
- **Attention Feed Cap**: Home `Needs your attention` card is strictly ranked and capped at 3 items.
