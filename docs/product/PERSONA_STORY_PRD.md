# Harborlight — Big Bear Food Pantry Persona Story PRD

**Product:** Harborlight — Simple daily operations for a community food pantry  
**Updated:** 2026-12-18

---

## A Day in the Life: Elena (Director) & Sam (Volunteer)

### 8:30 AM — Opening the Pantry (Home — Harborlight 2.0 Calm Daylight)
Elena opens Harborlight on the pantry desktop. The calm, high-contrast daylight interface has a clean topbar (only `Workspace online`, her email, and `Sign out`), `16px` readable text, and an **already-opened "What would you like to do?" Voice & Text Chat** right on Home:
- She asks *"What items are low in stock?"* and gets an instant grounded answer from live PostgreSQL data via Google Gemini.
- She speaks *"Schedule shift Saturday Packing tomorrow 9:00 to 12:00"* — Harborlight transcribes cleanly (zero stutter), shows a 1-click **Confirm & Save** preview, and adds the shift directly to **Volunteers**.
- For live walkthroughs, she can click **Load Pilot Data** to populate example records and **Delete Pilot Data** right before going live with real families.

### 9:00 AM — Scanning Donations, Preparing Bags & Adjusting Stock (Inventory & Donations)
A local market drops off canned beans and soup. Elena clicks **Scan with Camera** — the live webcam viewfinder opens immediately, snaps a photo, counts the items, reads visible **Best-By / Sell-By / Use-By** dates (flagging Infant/Use-By expirations as blocked while noting shelf-stable Best-By guidance), and posts confirmed items straight into **Inventory**.
- Volunteers click **Prepare Bags** to log 20 **Standard Household Bags** in 2 clicks (automatically added to Inventory for distribution).
- Updating stock takes 2 taps with **Adjust Stock** (`+ Add` / `− Remove` toggle, `1 / 5 / 10 / 25` quick buttons, live total preview, pre-selected Reason).
- Existing Excel/Google Sheets binders migrate in 3 steps via **Import CSV** with automatic column mapping and duplicate warnings.

### 10:30 AM — Serving Households, Neighbor Pickups & Deliveries (Households & Volunteers)
Sam checks in a returning Big Bear (`San Bernardino` / `92315`) family:
1. Clicks **Give Food** directly on their existing row (never re-registering them or creating duplicates; mistaken records can be removed cleanly with **Delete**).
2. For a homebound neighbor, Sam checks **"Picked up by an authorized neighbor?"** so the neighbor is recorded without being counted as a recipient.
3. For a senior who cannot travel, Elena assigns **Marcus** (Delivery Volunteer); when Marcus marks it `Delivered`, Harborlight automatically logs the visit in the household's **Details & History** and **Reports**.

### 3:30 PM — End-of-Day Closeout, Expenses & Unified Reports (Reports & Admin)
Elena records a grocery receipt (food purchases automatically add stock into **Inventory**), manages **Holiday Drives** (Easter/Thanksgiving/Christmas) and **Organization Contacts**, and opens **Reports** — seeing one unified, reconciled roll-up (Households, Individuals, Visits, Distributions, General Bags Prepared, Deliveries Completed, Holiday Drives, Donations, and Pantry Expenses) ready to print or export for partner reporting.
