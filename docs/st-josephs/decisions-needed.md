# St. Joseph's Food Pantry — Organizational Decisions Needed (PR-00)

**Date:** 2026-12-18  
**Status:** Open items requiring confirmation from St. Joseph's Food Pantry leadership before hardcoding policy rules.

| # | Area | Decision / Document Needed | Interim Harborlight Behavior |
|---|---|---|---|
| 1 | **Eligibility Form (PR-05)** | Obtain St. Joseph's actual approved paper eligibility & income verification form and income thresholds (if any). | Configurable form fields and review statuses (`awaiting_review`, `approved`, `not_approved`, `additional_info_required`, `renewal_required`); **zero hardcoded income thresholds**. |
| 2 | **Service Area / County & ZIP (PR-02)** | Confirm whether St. Joseph's restricts service to specific counties/ZIP codes (e.g., San Bernardino County / Big Bear Valley) or serves any ZIP with reporting only. | Normalize and validate ZIP format (5-digit or ZIP+4) and capture county; **do not hard-block** out-of-area ZIPs until policy is confirmed. |
| 3 | **Neighbor Pickup Authorization (PR-06)** | Confirm whether St. Joseph's requires a signed paper proxy form, ID verification, and/or an authorization expiration period. | Support optional expiration date, verification status, and printable authorization form. |
| 4 | **Food Safety / Best-By Policy (PR-10)** | Confirm St. Joseph's approved food safety extension rules for best-by vs. use-by/expiration dates. | Track `best_by_date`, `sell_by_date`, and `use_by_date` separately; strictly block `expired`, `quarantined`, and `recalled` lots on backend without automatically treating all `best_by_date` items as unsafe. |
| 5 | **General Household Bag Recipes (PR-11)** | Confirm whether Standard Household Bags use fixed item recipes or variable mixed contents. | Support both package-count tracking (default for variable bags) and optional recipe-based inventory deduction. |
| 6 | **Holiday Distribution Policies (PR-13)** | Confirm registration/eligibility rules and dates for Easter, Thanksgiving, and Christmas distributions. | Fully configurable event dates, package types, and planned quantities; no hardcoded dates or eligibility rules. |
| 7 | **Feeding America / Partner Reporting (PR-15)** | Obtain actual partner reporting template, reporting period, field definitions, and submission format. | Configurable mapping and export preview; explicitly marked **not partner-certified** until validated by the receiving organization. |
| 8 | **Image & Document Retention (PR-05, PR-18..20)** | Confirm retention/deletion schedule for uploaded eligibility documents, food photos, and receipts. | Restricted backend access, audit logging, and configurable retention policy; no beneficiary PII sent to external AI services. |
