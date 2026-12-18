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

### 10:30 AM — Serving Households (Households & Visits)
Sam, a weekly volunteer, checks in a returning family. Using **Guided Household Check-In & Distribution**:
1. Sam searches by name or code and selects the existing household (never silently creating a duplicate).
2. Sam picks the available food items and quantity provided.
3. Sam clicks **Confirm Visit & Distribution** — Harborlight records the dated visit, deducts canonical stock exactly once, and shows a clear confirmation receipt.

### 1:00 PM — Coordinating Daily Tasks (Volunteers)
Sam checks **Today's Volunteer Task Checklist** under **Volunteers**, sees "Stock canned goods shelf", and clicks **Mark Complete**.

### 3:30 PM — End-of-Day Closeout & Summary (Reports)
Elena opens **Reports**, reviews the **Reconciled Daily Summary** (showing exact date range, generation timestamp, visits, unique households served, units received, and units distributed from the canonical ledger), clicks **Record End-of-Day Closeout** (which reconciles without double-deducting stock), and clicks **Print Report** for the pantry binder.
