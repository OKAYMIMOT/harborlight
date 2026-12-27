# Harborlight — Universal & St. Joseph's Food Pantry Persona Story PRD

**Product:** Harborlight ([https://harborlightpantry.com](https://harborlightpantry.com)) — St. Joseph's Simple Mode & International Multi-Pantry Mode  
**Repository:** https://github.com/OKAYMIMOT/harborlight  
**Updated:** 2026-12-26

---

## A Day in the Life Across Harborlight's Real-World Users

### 1. Morning Opening & Receipt Capture — Margaret (Pantry Director, St. Joseph's Simple Mode)
Margaret opens **Saint Joseph's Food Pantry** on her tablet in clean **St. Joseph's Simple Mode**, framed by the hourly Big Bear mountain background and frosted-glass bento tiles.
- **Zero-Friction Startup & Verified Mobile Ergonomics:** Verified end-to-end on real **iPhone 17 Pro (iOS 26.5 Mobile Safari & Playwright WebKit, commit `e0e6b91`)** and **Galaxy S25 Ultra** viewports (`0` horizontal overflow, `>=44px` touch targets, `0` WCAG AA violations, `0` HTTP 500s, `Intake` cleanly anchored at the top of Home, and crisp popup modals with no distracting focus rings). Even if the tablet or phone sat idle overnight or a deployment just rolled out, Harborlight silently refreshes her session CSRF token, enforces idempotent stock updates so retries never double-count, and uses traceable soft-archive/deactivate flows so records are never silently destroyed.
- **Truthful Daily Oversight:** Her Home screen opens directly with **Today's Activity** (color-coded clickable KPI cards), **Today's Volunteer Schedule**, and an amber `!` alert badge on **Needs your attention** pointing straight to low Baby Formula, Cooking Oil, expiring lots, and pending receipts.
- **Live Camera Receipt OCR:** Back from a morning grocery run, Margaret taps **Reports & Money → + Record Expense / Receipt → Take Photo**. The live device camera opens inline; she snaps the paper receipt, Gemini Vision OCR auto-fills Store/Vendor, Amount, Category, and Items Bought, and after her 1-tap confirmation, the receipt image is saved in tenant-isolated storage and embedded directly in her downloadable **Expenses CSV** and printable **PDF Receipts Report**.

### 2. Stockroom Receiving & Bag Packing — David (Floor & Stockroom Volunteer)
A local grocer drops off canned goods and staples.
- **Live Camera & Barcode Scanning:** David uses **Scan with Camera** (or the global Open Food Facts **Barcode Scanner**) on his phone to count items and check printed **Best-By / Sell-By / Use-By / Infant** dates. Expired or Infant Use-By lots are strictly blocked on the server (`HTTP 409`) so unsafe food can never be handed out.
- **2-Tap Stock Updates & 4-Week Rotating Bags:** Updating shelf counts takes 2 taps in **Adjust Stock** (`+ / −`, live preview, right-aligned on mobile). Under the **1–4 Week Rotating Bag Plan**, Week 1's shared base staples carry into Weeks 2–4 alongside weekly rotating specials so neighbors receive both consistency and variety.

### 3. Busy Distribution Check-In — David & Returning Neighbors (Privacy-First)
Thirty neighbors arrive at the front table.
- David taps the single Deep Pine **Households & Intake** hero button, sees unserved neighbors right at the top, locates returning neighbor Maria Gonzalez in seconds (or taps **+ Add New Neighbor** for a 2-step new neighbor intake including today's bag count), selects `2 Bags`, and taps **Check in**.
- **Clean Queue Separation & Privacy by Default:** As soon as Maria is checked in, she moves automatically to **`✓ Checked In Today`** at the bottom of the list marked with **`✓ Checked in · 2 bags`**, keeping the top of the list focused on neighbors still waiting. David never sees Maria's phone number, home address, income, or eligibility status—those fields are redacted at the backend for non-admin roles.
- **Zero Inventory Drift & Safety Net:** Handing out General Bags automatically subtracts every specific item and quantity from the active week's **Weekly General Household Bag Builder** recipe out of shelf inventory and FEFO lots, shows a clean confirmation (`Checked in Maria Gonzalez (2 household bags).`), and offers a **10-second Undo** bar.

### 4. Mountain & Rural Home Deliveries — Hannah (Volunteer Delivery Driver, Offline-Capable)
Margaret opens **Distribution — Home Deliveries**, sees unassigned stops and each driver's live stop count in the top filter pills, and assigns two homebound senior deliveries to Hannah in **1 tap** using Hannah's quick-assign driver chip (or **Assign All Unassigned** for a full route).
- **Role-Tailored, Privacy-Scoped Phone View:** Hannah signs in on her phone and lands straight on **My Deliveries**, showing **only** her two assigned stops—never admin dashboards, finances, or any other family's contact info.
- **Offline Dead-Zone Resilience:** Driving into a Big Bear mountain dead zone, Hannah taps one-tap Maps directions and marks a stop **Out for delivery** and **Delivered** offline. Harborlight's installable PWA queues the idempotent updates in IndexedDB and syncs them automatically the moment cell signal returns—updating household history without counting Hannah as a recipient.

### 5. Worldwide Pantry Operations — Amina (International Pantry Coordinator, London)
Across the world, Amina taps **Register your pantry** on the clean Harborlight sign-in screen.
- **10-Second Atomic Isolated Launch:** She creates **London Hope Pantry** in one atomic, forced-RLS-safe transaction (provisioning her pantry, administrator account, membership, TOTP MFA gate, and audit event together) with its own branded `/p/london-hope-pantry` URL, custom logo/colors, **GBP (`£`)**, metric units (`kg`), UK postal codes (`SW1A 1AA`), and **English / Arabic (full RTL)** support—completely isolated via `org_id` and PostgreSQL Row-Level Security from St. Joseph's data.
- **Self-Serve Team Onboarding & Zero-PII Grant Packs:** Amina sends one-time `/invite/{token}` links to her volunteers, tracks optional dietary flags (`halal`, `vegetarian`, `infant_formula`), and at month-end exports a reconciled, zero-PII **UK Trussell Trust Grant Pack**—while Margaret in Big Bear clicks **Settings → St. Joseph's Simple Mode** to keep her local pantry completely uncluttered.
