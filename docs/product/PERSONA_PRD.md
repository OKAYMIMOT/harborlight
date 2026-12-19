# Harborlight — Big Bear Food Pantry Persona PRD

**Product:** Harborlight — Simple daily operations for a community food pantry  
**Repository:** https://github.com/OKAYMIMOT/harborlight  
**Updated:** 2026-12-18

---

## Primary Personas

### 1. Pantry Director ("Elena", non-technical operations lead)
- **Context:** Runs daily operations at Big Bear Food Pantry with a small team of staff and rotating community volunteers. Uses a desktop or tablet; limited time for complex software.
- **Core Jobs-to-be-Done:**
  - Open **Home** and immediately see what needs attention today (food-safety issues, donations awaiting inspection, low-stock items, volunteer coverage) without digging through multiple reports.
  - Ensure unsafe, expired, quarantined, or recalled food can never be distributed.
  - Keep inventory counts accurate across receiving, reservations, distributions, and end-of-day closeout.
  - Print a clean **Most Needed Items** list for donors and a reconciled **Daily Summary** report.
- **Pain Points Solved:** Duplicate data entry, paper chasing, hardcoded "ready" banners that hide real issues, and parallel spreadsheets/tables that disagree on stock counts.

### 2. Pantry Staff & Volunteers ("Sam", occasional volunteer with limited computer experience)
- **Context:** Helps 1–2 shifts per week sorting donations, stocking shelves, checking in households, and handing out food packages.
- **Core Jobs-to-be-Done:**
  - Find a returning household without accidentally creating a duplicate record.
  - Complete a guided check-in and distribution in one plain-language flow with clear saved/error confirmation.
  - See today's simple volunteer task checklist and mark tasks complete or flag issues.
- **Pain Points Solved:** Confusing developer jargon, multi-screen jumping, accidental double-clicks deducting stock twice, and unclear forms.

### 3. Delivery Volunteer ("Marcus", community driver)
- **Context:** Delivers food bags to homebound neighbors in Big Bear Valley who cannot travel to St. Joseph's Food Pantry.
- **Core Jobs-to-be-Done:**
  - See only his assigned deliveries and delivery instructions (never unrelated household income or eligibility records).
  - Mark deliveries as `Out for delivery`, `Delivered`, `Unsuccessful`, or `Returned` without being counted as a food recipient.
- **Pain Points Solved:** Paper route sheets, accidental exposure of private household info, and double-counting couriers as recipients.

---

## Problem Statements
1. **Fragmented Operations:** Legacy inventory, donation, household, and volunteer forms risked creating parallel records and inconsistent counts.
2. **Food Safety Enforcement:** Unstructured text filters could not reliably block expired, quarantined, or recalled lots from allocation, nor distinguish Best-By/Sell-By shelf-stable guidance from strict Use-By/Infant blocks.
3. **Volunteer & Older-User Friction:** Complex navigation, dark glass themes, cramped forms, and multi-step screens slowed down non-technical older directors and rotating volunteers.
4. **Trustworthy Daily Oversight & Unified Math:** Directors needed Harborlight 2.0 Calm Daylight clarity (`16px` base, `46px` touch targets, minimal topbar), 1-click **Give Food** & **Delete** on Households, 1-tap **Adjust Stock**, 1-click **CSV Spreadsheet Importer**, **Load / Delete Pilot Data** toggles, and unified cross-module math (Food Purchase Expenses → Inventory, Completed Deliveries → History, Needs → Live Stock, Unified Reports).
5. **Human-Controlled Voice, Chat & Live Camera AI:** Plain-English Voice + Home Chat (Gemini Q&A + Structured Tool-Calling with 1-click Confirm & Save) and live `getUserMedia` webcam food/date scanning must speed up entry while keeping humans in full control.
