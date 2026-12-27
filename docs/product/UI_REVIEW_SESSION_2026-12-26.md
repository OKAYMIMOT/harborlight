# Harborlight — Mobile UI/UX review and implementation handoff
**Date:** December 26, 2026 (Los Angeles)  
**Product:** Harborlight, harborlightpantry.com  
**Owner direction:** Mobile/tablet first; elderly volunteers and directors must navigate and complete routine tasks without confusion. Keep the distinctive colorful Bento dashboard, scenic rotating mountain backgrounds and translucent glass panels; do not flatten the identity into a generic admin console.

## Approved product changes
- Retain the dashboard tile colors, icons, order and familiar navigation. Remove the redundant Households & Intake description. Use a system/Segoe UI font stack, restrained 600–700 weights, readable 16–17 px control/body copy, clear 23–27 px page headings and 6–8 px corners instead of bubbly typography. Keep primary touch controls around 48 px high and visible focus indicators.
- Position Settings above Needs your attention, both full width. Sign out belongs in Settings only; use a centered exit icon with accessible text. For non-admins use an account-only Settings page; driver/auditor workspaces link to their account settings without expanding access to other screens.
- Standardize subpages: transparent header in the scenic glass pane (no dark graphite bar), borderless left-aligned < Home link, simple title, action strip, relevant metrics/search, readable lists, consistent controls. Preserve each module's particular tasks, role filters and privacy boundaries.
- Intake: dedicated labeled neighbor search with magnifier; name or phone for admin, name for volunteers. Remove the waiting KPI/divider. Show households served and bags given today. Move household CSV import to admin Settings; enforce that restriction for server preview and commit, not only in the UI.
- Inventory: item count, low stock count, clear labeled search and combined low-stock filter; retain receive donation, prepare bags, add item and stock adjustments.
- Dashboard schedule: show all volunteer names, time ranges and status as readable stacked rows without sideways scrolling. Expandable activity controls keep their text and single arrow together.
- All 12 disclosure templates: wrap lengthy titles separately from Open/Close or Show/Hide, one chevron, clear state, no duplicate arrows or action wrapping. Preserve keyboard and native details semantics.
- Dialogs: top-right X is an explicit button; close and cancel also work. Keep X above scrollable content; avoid reopening household details if the loading dialog was dismissed.
- Pending requests: single canonical filtered record list supplies the pending card, urgent total, attention row and modal title/body. Fulfilled, cancelled and deleted records are excluded. Invalidate request/report/inventory caches after bag distribution; fetch current request records on home render. On the local demo, simulate successful fulfill/cancel/delete to exercise the 3 → 2 → 1 → 0 regression.

## Production integration
Port only reviewed production markup, styles, presentation code, permissions and tests. The standalone review **Harborlight_Graphite_Review.html** is Library version 12 and uses fictional in-memory data, network isolation and a fixed mobile-width preview. Never deploy its mock fetch/auth APIs, fake records, demo-only width or preview wrapper. Production preserves real authentication, tenant isolation, existing endpoints, storage, background scheduler and role-specific access.
- Changes: static/app.js, static/styles.css, static/index.html, static/graphite.css, static/graphite.js, static/st_josephs_ui.js, smart_importer.py, CI and QA tests.
- Account-only Settings for volunteers is a safety adaptation because removing the global logout would otherwise strand users. Restricted roles remain restricted; admin settings requests must never fire for a volunteer.
- Import authorization is enforced in both preview and commit. Existing non-household import behavior is not broadened.
- Existing inventory search combines with the low-stock toggle; production uses its normal responsive widths (not the demo's forced 390px).

## Validation and release gates
- Local review: eight inline scripts parsed; 12 disclosures validated structurally; JavaScript simulated X/footer close and pending count through fulfilment, cancellation and deletion. No actual browser rendering verification in the review environment.
- Candidate: frontend syntax and focused Node regressions pass; Python syntax and targeted staff/admin importer access check pass. Browser E2E test selectors updated for Settings sign-out. CI must run all established checks prior to merge, and ECS rollout/live asset verification before claiming deployment success. The candidate is not proof of production success.
- No real pantry data was modified for testing. No database migration is required by this change.
- Next agent: confirm CI and CD results plus running production build; test iPhone narrow portrait/landscape and tablet, admin and volunteer/assigned-driver roles. Check all 7 workspace tabs, settings account logout, every dialog X (including camera cleanup and scrolling), focus return, all 12 disclosure states, search + low stock combination, privacy boundaries and pending count after actual test-record fulfil/cancel/delete. Use fictional staging fixtures; never delete a genuine household to test. Check for horizontal overflow, HTTP 500s, missing assets and layout regressions. Keep the dashboard visual identity fixed during subsequent bug work.
