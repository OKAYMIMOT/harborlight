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
- David taps **Intake** (green tile), locates returning neighbor Maria Gonzalez in seconds (or scans her zero-PII opaque **QR Pantry Card** `HLQ-…`), selects `2 Bags`, and taps **Save & Give Bags**.
- **Privacy by Default:** David never sees Maria's phone number, home address, income, or eligibility status—those fields are redacted at the backend for non-admin roles.
- **Zero Inventory Drift & Safety Net:** Handing out General Bags automatically subtracts every item in the active bag from shelf inventory, and a **10-second Undo** bar catches any accidental tap. For a neighbor picking up for a homebound senior, Harborlight records the verified authorized proxy without counting the proxy as a food recipient.

### 4. Mountain & Rural Home Deliveries — Hannah (Volunteer Delivery Driver, Offline-Capable)
Margaret assigns two homebound senior deliveries to Hannah under **Distribution (Home Deliveries)**.
- **Role-Tailored, Privacy-Scoped Phone View:** Hannah signs in on her phone and lands straight on **My Deliveries**, showing **only** her two assigned stops—never admin dashboards, finances, or any other family's contact info.
- **Offline Dead-Zone Resilience:** Driving into a Big Bear mountain dead zone, Hannah taps one-tap Maps directions and marks a stop **Out for delivery** and **Delivered** offline. Harborlight's installable PWA queues the idempotent updates in IndexedDB and syncs them automatically the moment cell signal returns—updating household history without counting Hannah as a recipient.

### 5. Worldwide Pantry Operations — Amina (International Pantry Coordinator, London)
Across the world, Amina taps **Register your pantry** on the clean Harborlight sign-in screen.
- **10-Second Atomic Isolated Launch:** She creates **London Hope Pantry** in one atomic, forced-RLS-safe transaction (provisioning her pantry, administrator account, membership, TOTP MFA gate, and audit event together) with its own branded `/p/london-hope-pantry` URL, custom logo/colors, **GBP (`£`)**, metric units (`kg`), UK postal codes (`SW1A 1AA`), and **English / Arabic (full RTL)** support—completely isolated via `org_id` and PostgreSQL Row-Level Security from St. Joseph's data.
- **Self-Serve Team Onboarding & Zero-PII Grant Packs:** Amina sends one-time `/invite/{token}` links to her volunteers, tracks optional dietary flags (`halal`, `vegetarian`, `infant_formula`), and at month-end exports a reconciled, zero-PII **UK Trussell Trust Grant Pack**—while Margaret in Big Bear clicks **Settings → St. Joseph's Simple Mode** to keep her local pantry completely uncluttered.
