# Harborlight full-site QA and release verification

Manual mobile audits only; ordinary CI remains enabled. Use fictional fixtures in a fresh database for every mutation. Production checks are read-only public demo checks.

- Record expected heading/selector, actual URL, screenshots, console errors and failed API route/method/status per view. No pass merely because a generic heading appears.
- Accessibility: local axe initialization through Playwright, production CSP unchanged. Preserve functional evidence if scan fails; record incomplete scans. Inspect 48px primary controls, contrast, focus and screen-reader behavior.
- Native iOS: preboot exact simulator, headless XCUITest, extended startup timeout; preserve stage and detailed error, do not claim compatibility when browser setup fails.
- Physical Samsung: remote lab when available, not simulated One UI.
- Critical data: backend assertions for intake, stock, donations, delivery status, reports, audit trail, permissions, offline replay and tenant separation.
- UI: login/register/recovery/invitation/MFA, every workspace, input validation, modal close/cancel, tab state, back navigation, browser reload and error recovery. Test director, designated admin, volunteer and delivery access separately once permissions contract is implemented.
- Additional coverage required: native camera/QR, offline network loss and conflicts, approved visual baselines, Lighthouse, VoiceOver/TalkBack and older-user acceptance. These are not certified.
- Release gate: current commit green in ordinary CI including PostgreSQL migration/restore, successful target device runs, verify production build after deployment. Never suppress server or accessibility errors to get a pass.
