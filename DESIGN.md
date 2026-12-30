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
- **Font Family:** `"Segoe UI", system-ui, -apple-system, BlinkMacSystemFont, Arial, sans-serif` (restrained 600–700 weights, zero bubbly styling)
- **Scale:** `23px–27px` page headings, `18px–19px` section/row titles, `16px–17px` body & controls, `15px` helper metadata.
- **Radii:** `6px–8px` crisp corners on cards, panels, modals, and tiles; `5px–6px` on buttons & inputs; `4px` status pills.
- **Spacing & Touch Targets:** Minimum `48px` primary touch targets (`>= 44px` enforced across all iPhone 17 Pro portrait/landscape checks), `3px` high-contrast `:focus-visible` outlines, and focus return on dialog close.
- **Identity Preservation:** Keep the distinctive colorful Bento Home dashboard, rotating scenic mountain backgrounds, and unified 3-tier **Opaque Frosted Glass** system (`static/graphite.css` + `static/graphite.js`):
  - **Tier 1 (Outer Shell — Homepage `.bento-home`, Sign-In `.auth-card`, Sub-Page `main#content`):** `rgba(255, 255, 255, 0.66)` with `backdrop-filter: blur(18px) saturate(135%)`, `1px solid rgba(255, 255, 255, 0.78)`, `22px` radius, and soft elevation (`0 14px 36px rgba(17, 34, 29, 0.16)`).
  - **Tier 2 (Inner Sub-Page Cards, Action Bars, Overviews, Lists & Tabs):** Complementary luminous frost `rgba(255, 255, 255, 0.84)` with `blur(12px) saturate(125%)`, `14px` radius, and inner specular edge — delivering ~94.5% effective white luminance (>12:1 WCAG AAA contrast) for older users while keeping the scenic glow around the frame.
  - **Tier 3 (Pop-Up Panels / `dialog#modal`):** Complementary high-clarity frosted glass (`rgba(255, 255, 255, 0.88)`, `blur(22px) saturate(140%)`, `20px` radius) over a frosted pine-tinted backdrop scrim (`rgba(17, 34, 29, 0.36)`, `blur(8px)`), with a translucent header band and centered `40x40` close button.
  - **Accessibility Fallback:** `@media (prefers-reduced-transparency: reduce), (prefers-contrast: more)` automatically switches all glass surfaces to solid `#ffffff` with high-contrast borders and no blur.
  - Position **Settings** full-width above **Needs your attention**; keep **Sign out** exclusively in Settings (account-only Settings for non-admin Volunteers and Delivery Drivers, reachable via `< Home` or top-bar `Settings` link).
- **Subpage Standardization:** Every subpage uses a transparent header inside the glass pane, borderless left-aligned `< Home` link, clear action strip, labeled search with 1-tap empty-search **Clear** recovery, single-chevron `hl-disclosure` sections, and top-right sticky `X` close buttons on all dialogs.

## 4. Core Views & Ergonomic Flows (ST-00..ST-13 & Elderly-Friendly Bento Redesign)
1. **Home (`#home`)**: Clean bento-grid dashboard keeping Harborlight's `'Plus Jakarta Sans'` typography and Calm Daylight forest-green palette:
   - Header with Harborlight lighthouse emblem, `St. Joseph's, Big Bear`, live date, `Signed in: Director/Volunteer`, and a 1-tap **`Aa Larger Text`** comfort toggle (`19px` base / `52px` buttons).
   - Dynamic greeting (`Good morning` / `Good afternoon` / `Good evening` + `What would you like to do today?`).
   - Unified action grid: Deep Pine hero **`Households & Intake`** (`Check in a neighbor, give food bags, or add a new household`), followed by crisp architectural white cards for **`Receive donation`**, **`Distribution`**, **`Inventory`**, **`Volunteers`**, **`Reports & money`**, **`Contacts`**, **`Needs your attention`**, and **`Settings`** (no duplicate `Households` tile).
2. **Households & Intake (`#households`)**: Unified single screen with `← Back to Home` bar, instant search by name or phone, **`+ Add New Neighbor`** (2-step intake + bag count), and 1-tap **`Check In / Give Bags`**, **Edit**, and **Details** on every household card.
3. **Distribution (`#distribution`)**: `← Back to Home` bar, quick pickup/proxy recording, **Bag Station** daily reconcile (`Built / Given / On Hand`), and **Holiday Campaigns** (`Easter`, `Thanksgiving`, `Christmas`) live counts.
4. **Inventory & Donations (`#inventory`)**: `← Back to Home` bar, stock table with 1-tap **Adjust** modal, **Food Safety & Expiration Lots** (soonest-expiring first, expired/quarantined/recalled blocked across all consumption paths + 1-tap **Quarantine / Recall / Write Off** with reason), **Trace Donation** (bidirectional donor ↔ lot trace), **Needs List** (1-sheet donor-safe printable), and **Receive Donation**.
5. **Volunteers (`#volunteers`)**: `← Back to Home` bar, **Home Deliveries (Driver Stops)** with 1-tap `Out for Delivery` / `Delivered` / `Couldn't Deliver` (zero income info), Volunteer Directory, and Shift Schedule.
6. **Reports & Money (`#reports`)**: `← Back to Home` bar, period filters (`Today`, `This Week`, `This Month`, `This Year`, Custom), Partner / Feeding America PDF & CSV exports, and **Money, Budget & Receipts** (expense log, receipt confirmation, and no-receipt reason).
7. **Contacts (`#contacts`)**: `← Back to Home` bar, searchable **Organizations & Contacts Directory** (donor, partner, vendor, church, agency) with 1-click Add & CSV Import.
8. **Settings (`#settings`, admin-only)**: `← Back to Home` bar, System/Security status, MFA, 2-role UI (`Admin` / `Volunteer`) administration, **Safeguards & AI Governance** (server-locked Simple Mode, External AI Vendor Approval toggle, Build/Commit SHA stamp, `PILOT MODE — Fictional Data Only` banner), **End-of-Day Closeout**, **Expense Change Approvals**, and Privacy Export/Redaction.


## 5. Smart Workflows Layer (SM-00 through SM-14)
- **Shared Flow Runner (`static/smart_workflows_ui.js`)**: One question per screen (`Step 2 of 3`), prefilled safe defaults, `Back` and `Home` always in the same place, `"Not this"` manual escape path, tap & time instrumentation, and a **10-second Undo bar** for reversible saves.
- **Elder-Friendly Help Layer (SM-11)**: Persistent topbar **`Help me`** (plain two-sentence next step), **`Read it to me`** (device `speechSynthesis`, zero external service), green **`PRACTICE MODE`** banner for risk-free volunteer training, and remembered **`Aa Larger Text`** toggle.
- **3-to-4 Tap Guided Tasks**: Returning neighbor check-in (3 taps), new neighbor with automatic California ZIP-to-city/county lookup (4 taps), donation receiving with donor pattern, `"Usually brings"`, recall stop-check, and storage suggestion (4 taps), inventory use-first pull list (2 taps), monthly partner report guide (3 taps), and Director **Smart Suggestions & Quality** controls (per-rule kill switches, shadow mode, acceptance rates, tap budget medians).
- **Attention Feed Cap**: Home `Needs your attention` card is strictly ranked and capped at 3 items.


## 6. Voice-First Adaptive Accessibility Layer (VA-00 through VA-11)
- **Calm Daylight Frosted Glass Voice Bar (`static/voice_accessibility.css` + `static/voice_accessibility.js`)**: Mounted harmoniously on Home and every operational subpage (`#households`, `#distribution`, `#inventory`, `#volunteers`, `#reports`).
- **Primary Touch Target**: `54px` Deep Pine (`#164236`) **`Tap to speak`** button with microphone icon, plus visible **`Stop`**, **`Cancel`**, inline editable transcript input, **`Count Session`** (on Inventory), and **`Comfort`** preferences trigger.
- **Explicit Review & Zero Auto-Commit**: Every spoken command populates a high-contrast review card with source badges (`From speech`, `Verified record`, `Missing`, `Needs review`), disambiguation candidates, and a single clear confirmation button matching the canonical operation.
- **Adaptive Support Levels (Presentation Only)**: `Guided` (one unresolved question at a time), `Assisted` (contextual tips & clickable examples), and `Independent` (compact bar), paired with user-controlled `Standard` / `Large` / `Extra Large` text scaling, speech language, pause tolerance, optional readback (off by default; private data opt-in), and Reduced Motion.
- **Strict Scope Boundary**: Combined camera + voice (Section 11) is permanently excluded; receipt-photo camera capture remains independent.


### Live 1,000-Household Pilot Sign-In Entry & Root Service Worker (2026-12-29)
- **Sign-In Live Pilot Button (`static/app.js`, `main.py`, `pilot_1000_seed.py`):**
  - Replaced legacy demo preview (`DEMO_PREVIEW_ENABLED=false`, `/api/auth/demo-login` → `404`) with a dedicated, isolated **"Launch Live Pilot (1,000 Households · 2,000 People)"** secondary button (`#hl-pilot-login`, crisp pine-tinted border, live loading feedback) backed by `POST /api/auth/pilot-login` into its own PostgreSQL RLS tenant (`harborlight-pilot-1000`).
  - Dynamically renders crisp, legible itemized PNG grocery receipts (`render_itemized_receipt_png`) for pilot expenses so receipt viewing and PDF/CSV exports mirror real pantry operations.
- **Root Service Worker & Cache Alignment (`main.py`, `static/sw.js`, `static/index.html`):**
  - Served `/sw.js` at root with `Service-Worker-Allowed: /` and `Cache-Control: no-cache`, with `SHELL_ASSETS` synced directly to `static/index.html` (`app.js?v=pilot1k_v1`).

### Finalized Harborlight Identity: Figtree, Velvet Plum & Amber + Subtle Muted Stripe Tactile Press, Modern Sleek Lighthouse Icon & Emerald Save Glow (2026-12-28 Final)
- **Typography (`static/index.html`, `static/graphite.css`):**
  - Switched site-wide to **`Figtree`** (`400`/`500`/`600`/`700`) via `--hl-font-family` across every page, heading, modal, card, and button (including `1-Tap Check In` / `Express 1-Tap` parity).
- **Unified Velvet Plum & Amber Assistant + Subtle Muted Stripe Tactile Press Button System (`static/graphite.css`, `static/voice_accessibility.css`):**
  - **Harborlight Assistant Panel (`--hl-beacon-panel-gradient`):** `linear-gradient(112deg, #221724 0%, #382232 54%, #613926 100%)` with drifting **Warm Copper** aurora light (`rgba(234,122,60,.50)` / `rgba(251,191,116,.36)`), copper rim (`rgba(234,140,80,.40)`), and **7. Deep Forest Quiet + Deep Pine Save Glow** (`72%` dark forest wash `rgba(20,38,32,.72) → rgba(28,59,48,.72) → rgba(37,82,64,.72)` + subtle moving Deep Pine aurora `rgba(52,168,124,.34)` / `rgba(110,212,170,.24)`, `0.55s` fade-in, `3.5s` hold, `1.6s` smooth fade-back to Velvet Plum & Amber).
  - **Focus Rings, Scrollbars & Modal Close Button:** Zero blue browser focus rings anywhere (replaced with subtle `#613926` warm border highlight on active inputs); sleek `6px` nearly-invisible trackless scrollbars site-wide; perfectly square `36×36px` rounded-square modal `X` close button.
  - **Pilot Intake Bag Rule:** Unified **1 bag per person in the household** across Returning Neighbor 1-Tap Check-In, Smart Check-In, `+ Add New Neighbor`, and Harborlight Voice Assistant Check-In (always adjustable).
  - **All Linked Primary Buttons / Active Tabs / Save (`--hl-beacon-gradient` — Subtle Muted):** `linear-gradient(112deg, #1e181f 0%, #2c232a 56%, #3c2e28 100%)` (hover `#1a151b → #271f25 → #352823`) with a subtle `2px` bottom press ledge (`translateY(1px)` on `:active`).
  - **Secondary / Edit / Danger Buttons & Daily Overview `View ›`**: Crisp white **Stripe Tactile Press** (`1px` charcoal/terracotta/coral borders, `9px` radius, `inset 0 -2px 0` press ledge).
  - **Subpage & Daily Overview Cards**: Warm espresso (`#3b2a1c`) Left Accent Stripe on `.simple-row-card`, `.shift-card`, and `.home-shift-row`; Main Menu Bento Dashboard colors preserved unchanged.
- **Modern Sleek Lighthouse Brand Icon & Charcoal Window Bar (`static/favicon.*`, `static/harborlight-logo-256.png`, `static/manifest.json`, `static/app.js`):**
  - Replaced all SVGs, PNGs (`32/64/180/256/512`), and multi-size `favicon.ico` with the modern sleek minimalist **Lighthouse with glowing golden lantern & twin warm beams** on `#14151a`.
  - Window `theme-color` set to Charcoal Grey (`#222226`) across `index.html`, `manifest.json`, and `app.js`.
- **83px (`+7px`) Harborlight Assistant, Aligned Mic Icon, Uniform Lighter Spotlight & Intelligent Voice Flow (`static/voice_accessibility.css`, `static/voice_accessibility.js`):**
  - Assistant panel height set to `83px`, horizontal padding `17px` (`33px` icon centerline aligned with all Bento icons below), uniform lighter dark-blur Spotlight (`rgba(18,16,14,.56)` backdrop + `rgba(255,255,255,.14)` frosted pane veil + `opacity: .34` / `brightness(.58)` / `blur(3.5px)`), 5.5s patient initial wait before speaking, tap-mic-to-update directly (removed redundant `Speak to update` button), and First+Last name immediate early-stop.

### Plus Jakarta Sans, Linear Obsidian + Outlined Ghost Buttons, Layered Frosted Glass & Immersive Spotlight Harborlight Assistant (2026-12-28 Evening)
- **Site-Wide Typography (`static/index.html`, `static/graphite.css`):**
  - Switched globally to **`Plus Jakarta Sans`** (`400`/`500`/`600` calm weights, refined negative heading tracking, antialiased rendering) across every page, subpage, modal, and list.
- **Linear Obsidian + Outlined Ghost Button System (`static/graphite.css`):**
  - **Primary buttons & active tabs**: Sleek **Linear Obsidian** (`linear-gradient(180deg, #27272a 0%, #18181b 100%)`, subtle `inset 0 1px 0 rgba(255,255,255,.16)` specular rim, `9px` radius, `500` weight).
  - **Secondary / Edit / Danger buttons**: **Style 4 Outlined Ghost** (`background: transparent`, `1.5px` precision borders — Obsidian `#27272a`, Terracotta `#9a3412`, Coral-Red `#b91c1c`).
- **Layered Frosted Glass & Daily Overview Option C (`static/graphite.css`, `static/app.js`, `static/styles.css`):**
  - Interior panels (`.panel`, `.subpage-shell`, `.simple-more`) use lighter frosted glass (`rgba(255,255,255,.54)` + `blur(14px) saturate(130%)`) cleanly separated from the outer glass pane behind them; individual cards sit at `rgba(255,255,255,.84)`.
  - **Daily Overview** uses **Option C** soft pastel wash + `4px` Bento-matched left accent stripes with natural dark text colors and zero glow on the red `!` icon; top `#hl-pilot-banner` removed.
  - **Home Bento** swapped **Distribution** (`#9d174d` Deep Berry) and **Reports & money** (`#822f12` Deep Terracotta); **`Show`** and **`Home`** use centered `17px` SVG chevron arrows.
- **Immersive Warm-Amber Harborlight Assistant & Spotlight Focus Mode (`static/voice_accessibility.css`, `static/voice_accessibility.js`):**
  - Fixed `76px` height across all pages/states, `30px` mic icon matching Home tiles, `"Tap to speak"` subtitle, zero hover flash, `"Try again"` removed, warm espresso standby (`#2f251d` → `#3e3024`), calm slow (`9.5s`/`12s`) listening glow (`#241b15` → `#32251b`), warm amber interior accents & smooth `1.3s` saved fade-back, direct subpage auto-navigation from `#home` (no Home dropdown), and darkened + blurred **Spotlight Focus Mode** (`rgba(10,8,6,.74)`, `blur(3.5px)` on background pane) until **Save** or **Cancel** dissolves the dim (`0.75s`).

### Dark Aurora Harborlight Assistant, Frosted Search Dropdown & Refined Palette (2026-12-28)
- **Harborlight Assistant Dark Aurora Bar (`static/voice_accessibility.css`, `static/voice_accessibility.js`):**
  - Renamed from "Speak to Harborlight" to **`Harborlight Assistant`** with a welcoming contextual subtitle, anti-aliased `3px` breathing sound bars, and a clean borderless line-art **`Try again`** icon (`22px`, `stroke-width="1.9"`, replacing "Start over").
  - Rendered on a dark obsidian/espresso surface (`#1a1613` → `#26201b`) with a permanently alive golden-amber aurora wave (`hlAuroraDriftA`/`hlAuroraDriftB`) that slows down (`9.5s`/`12s`) and glows gently, subtly warmer when tapped to speak (`[data-state="listening"]`) for a calm, elder-friendly feel.
  - Strict **2.5-second silence cutoff** and no post-task relistening; `.hl-voice-confirm-btn` (`Go There` / `Save`) carries a crisp `2px` white bottom edge shadow (`inset 0 -2px 0 rgba(255,255,255,.88)`), while primary `#164236` buttons site-wide carry a subtle `1px` white bottom edge shadow.
- **Updated Home Bento Tile Palette & Daily Overview Badge (`static/graphite.css`, `static/app.js`):**
  - **Receive donation**: Cobalt Blue (`#1d4ed8`); **Distribution**: Deep Berry (`#9d174d`); **Inventory**: Royal Purple (`#6d28d9`); **Volunteers**: Deep Teal (`#0f766e`); **Reports & money**: Deep Terracotta (`#822f12`).
  - Daily Overview attention badge refined to **`Needs Attention (N)`** in muted coral-red (`#dc4c4c`, `font-weight: 500`).
- **Frosted Recommended Matches & Tightened Delivery Cards (`static/graphite.css`, `static/app.js`):**
  - `#reqSearchSuggest` (`.hl-suggest-row`) explicitly excluded from the global dark-green button rule, rendering frosted-white rows with soft sage hover and crisp pills.
  - Distribution delivery stop cards tightened (`flex: 0 0 auto` on `.del-stop-card .simple-row-main`) with top-right status pills and single-row inline assign buttons + driver dropdown.

### Warm Espresso Voice Ribbon, 2 Wide Top + 3×2 Home Bento & Site-Wide Volunteer Design System (2026-12-27)
- **Voice AI Assistant (4 Pillars + Semantic EOU & Speculative Pre-Nav):** The dashboard voice command is a single full-width **Warm Espresso (`#2c2520`)** **Speak to Harborlight** panel with warm amber accents (`#fcd34d` waveform, `rgba(245,158,11,0.22)` mic orb) inside the Bento grid and on all operational subpages (`#households`, `#distribution`, `#inventory`, `#volunteers`, `#reports`, `#contacts`), featuring:
  1. Near-field active-speaker isolation (`echoCancellation`/`noiseSuppression`/`autoGainControl`, 300–3400 Hz vocal-band SNR vs. adaptive ambient noise floor, `maxAlternatives=5` domain re-ranking, pure background chatter rejection).
  2. Complete Volunteer & Admin workflow coverage (**32 allowlisted canonical workflows** + live read-only operational Q&A, zero writes before explicit confirmation, permanent Section 11 camera+voice exclusion).
  3. Semantic End-of-Utterance (EOU) silence detection (`1.4s` complete / `5.2s+` open), non-interrupting speculative pre-execution (`_speculativePrepare` prefetches & navigates while keeping `SpeechRecognition` alive), compact `44px` `Start over` header, 2-column aligned review card, and glitch-free **"Speak to update"** (`allowShortAnswer: true`) before human sign-off.
  4. Multi-signal scored plain-English conversational & command NLU: 3-pass household name extraction (with residual slot-elimination), elongated hesitation/disfluency/self-correction scrubbing (`ummmm`, `uhhhh`, `"3, actually 4"`), expanded accent/ASR homophones, spoken currency/numbers/dates, and live tenant entity grounding.
- **Canonical PR #95 Unified Panel Widths & 2 Wide Top + 3×2 Home Bento:**
  - Home and every subpage share identical container widths: `860px` on Desktop, `min(860px, calc(100vw - 32px))` on Tablet, and `calc(100% - 24px)` (`max-width: 460px`) on Mobile Phone.
  - Home Bento uses a 6-column desktop/tablet grid: **Households & Intake** + **Receive donation** side-by-side (`span 3` each) on top, followed by 2 clean rows of 3 (`span 2` each: **Distribution**, **Inventory**, **Volunteers**, **Reports & money**, **Contacts**, **Settings**), all `108px` stacked height with unified `20px`/`650` titles and `30px` icons (`2×4` equal `92px` grid on mobile `<=720px`).
  - **Daily Overview** attention badge (`2 items need attention`) uses burnt-orange (`#b45309` fill, white text, `#92400e` border) matching the `!` **Needs your attention** icon; `< Home` uses dark pine (`#0d2b22`, weight `700`).
- **Site-Wide Volunteer Design System (Pine-Striped Cards + Earthy Mountain & Soft Sage Tint Buttons):**
  - Every subpage (`.simple-card-list > .simple-row-card` and `.shift-card`) renders distinct separated floating cards (`14px–18px` gap, `5px solid #164236` Deep Pine left stripe, soft elevation shadow) with clean rounded (`10px`) **Earthy Mountain + Soft Sage Tint** buttons (zero `2px` bottom inset borders):
    - **Primary actions** (`+ Create Shift`, `+ Assign Volunteer`, `Receive Donation`, `+ Build General Bags`, `Generate Grant Pack`, `Download Receipts PDF`): Deep Pine (`#164236`, white text)
    - **Edit / Adjust / Change actions** (`Edit Shift`, `Edit`, `Adjust`, `Change Driver`, `Reset for New Week`): Warm terracotta tint (`#fdf4ee`, `#9a3412` text, `#e6b89c` border)
    - **Positive / Secondary / Attendance / Delivery completion** (`Check In`, `Delivered`, `Details`, `Speak to update`, secondary buttons): Soft Sage Tint (`#e7f3ed`, `#144536` text, `#9fc6b6` border)
    - **Status pills** (`pill--success`, `pill--warning`, `pill--info`, `pill--danger`): High-contrast WCAG AA+ semantic tones.

---

## 2026-12-29 — Canonical Modal Close Button, Mobile Keyboard Viewport & Overscroll Hardening

- **Canonical Modal Close Button (`dialog#modal > form[method="dialog"] > button.close`)**:
  - Locked globally across Home, all Subpages, Desktop, Tablet, and Mobile (`<= 820px` / `pointer: coarse`):
  - Exact square geometry: `width: 40px`, `height: 40px`, `min-width: 40px`, `min-height: 40px`, `max-width: 40px`, `max-height: 40px`, `aspect-ratio: 1 / 1`, `border-radius: 10px`, `padding: 0`, `box-sizing: border-box`.
  - Surface: `rgba(255, 255, 255, 0.96)`, border `1px solid rgba(39, 39, 42, 0.16)`, shadow `0 2px 8px rgba(17, 34, 29, 0.10)`, icon `16px × 16px` (`#1f2937`).
  - Excluded from coarse-pointer and subpage `min-height: 48px` button rules so it never elongates vertically into a rectangle.
- **Mobile Virtual Keyboard Viewport Positioning (`hl-kb-open`)**:
  - `<meta name="viewport">` includes `interactive-widget=resizes-content`.
  - `syncMobileKeyboardViewport()` tracks `window.visualViewport` (`--hl-vvh`, `--hl-vv-top`) and toggles `hl-kb-open` on `<html>` / `<body>`.
  - When open on mobile, `dialog#modal[open]` pins to `top: calc(var(--hl-vv-top, 0px) + 8px)` with `max-height: calc(var(--hl-vvh, 50dvh) - 16px)` and smoothly scrolls active inputs into view above the keyboard.
- **Scenic Background Full-Bleed iOS 26 Safari Liquid Glass & Consistent Single-Layer Blur**:
  - All 5 scenic backgrounds use pre-blurred (`-soft.webp`) assets with `filter: none` in both `styles.css` and `graphite.css`, eliminating CSS double-blur or blur discrepancies.
  - On mobile/touch viewports (`<= 900px` or coarse pointer), `.hl-scenic-bg` is hidden (`display: none !important`) and `body.has-scenic-bg` remains transparent (`background-color: transparent; background-image: none`) so **`<html>` alone paints ONE continuous scenic canvas** (`min-height: calc(100lvh + 100px)`) with 100% identical scale and blur from the top status bar through the Sign-in/Home/subpage panels straight behind iOS 26 Safari's floating bottom Liquid Glass URL bar — eliminating the mid-viewport seam and over-zoomed blur caused by oversized `position: fixed` overlays.
  - On desktop viewports (`> 900px` fine pointer), `.hl-scenic-bg` uses exact viewport geometry (`inset: 0; width: 100%; height: 100%`) with zero negative-margin over-zoom so smooth 800ms crossfades match `<html>` at identical 1× scale.
  - `scenic_backgrounds.js` applies the active scene's `-soft.webp` and portrait top-edge `edgeColor` (`#3288de` for Big Bear Mountain View) to `<html>` on first paint and replaces `<meta name="theme-color">` on dynamic scene switches while keeping `<body>` transparent.
- **Mobile Subpage Polish**:
  - Households cards: full-width primary action (`Check In / Give Bags`) with clean side-by-side non-underlined `Edit` and `Details` buttons.
  - Reports period buttons (`Today`, `This Week`, `This Month`, `This Year`) highlight the active period (`aria-pressed="true"`).
  - Odd-count `.simple-kpi-strip` grids on mobile span the final card full-width (`grid-column: 1 / -1`).
  - Concise non-truncating mobile placeholders on Households search and Receive Donation modal.
