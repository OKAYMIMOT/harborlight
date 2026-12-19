# Harborlight — Big Bear Food Pantry Persona Story PRD

**Product:** Harborlight — Simple daily operations for a community food pantry  
**Updated:** 2026-12-18

---

## A Day in the Life: Elena (Director) & Sam (Volunteer)

### 8:30 AM — Opening the Pantry (Home)
Elena opens Harborlight on the pantry desktop. Instead of a generic hardcoded "Pantry Open & Ready" message, **Home** shows truthful system connectivity (`Harborlight connected`) alongside live ledger-backed priorities:
- 1 incoming donation awaiting inspection
- 2 essential items running low
- Today's volunteer task checklist

Each alert links directly to the screen that resolves it.

### 9:00 AM — Receiving & Inspecting a Donation (Food & Donations)
A local market drops off 25 cans of black beans. Elena enters the donation once in **Food & Donations**, inspects the cans, accepts 20 good cans, and rejects 5 dented cans. When she posts the receipt to inventory:
- Exactly 20 cans post once to the canonical `food_inventory` ledger and lot table (retrying or double-clicking cannot double-post).
- If a lot is later flagged `Quarantined`, `Recalled`, or `Expired`, Harborlight blocks allocation server-side so no volunteer can accidentally distribute it.
- Elena clicks **Print Most Needed Items** to share a clean, dated restock list with community donors.

### 10:30 AM — Serving Households, Neighbor Pickups & Deliveries (Households & Visits / People & Deliveries)
Sam, a weekly volunteer, checks in a returning family in Big Bear (`San Bernardino` / `92315`). Using **Guided Household Check-In & Distribution**:
1. Sam searches by name or code and selects the existing household (never silently creating a duplicate; possible duplicates trigger a human review warning).
2. Sam records the people-served snapshot for that visit and distributes a **Standard Household Bag** — or records an **Authorized Neighbor Pickup** for a homebound neighbor (without counting the neighbor as a recipient).
3. For a senior who cannot travel, Elena assigns **Marcus** (Delivery Volunteer) to a delivery task; Marcus sees only his assigned delivery and marks it `Delivered` upon completion.

### 1:00 PM — General Bags, Holiday Prep & Expenses (Food & Donations / Reports & Admin)
Volunteers record a batch of prepared **General Household Bags** (or **Thanksgiving / Christmas / Easter** holiday packages) without itemizing every single can, while Elena logs a pantry grocery purchase with receipt OCR draft confirmation and updates the **Organization Contact Directory**.

### 3:30 PM — End-of-Day Closeout & Partner Reporting (Reports & Admin)
Elena opens **Reports**, reviews the **Reconciled Daily Summary** (distinguishing unique households, visits, individuals served, and packages distributed), previews partner/Feeding America exports, clicks **Record End-of-Day Closeout** (without double-deducting stock), and prints the report for the St. Joseph's binder. For live walkthroughs, clicking **Load Pilot Data** populates all example households, inventory, shifts, donors, and St. Joseph's records in one click under Harborlight's unified forest-green interface.
