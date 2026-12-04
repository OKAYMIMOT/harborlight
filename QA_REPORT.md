# QA report — committed repository state

**Verified commit:** `d7dac1276ed22c3b95695f5f3116d0b3c0e5346e`  
**GitHub Actions run:** [Harborlight CI #?](https://github.com/OKAYMIMOT/harborlight-nonprofit-ops/actions/runs/47389556068) — **SUCCESS**

## Checks completed in GitHub Actions

| Check | Result |
|---|---|
| Dependency installation | Passed |
| `pip-audit -r requirements.txt` | Passed; no known vulnerabilities reported for pinned runtime dependencies |
| Python compilation | Passed |
| JavaScript syntax | Passed |
| API regression suite | Passed; 7 API regression test methods plus a production-startup guard test covering core workflows |
| Overall workflow | Passed |

API regression coverage includes health and static assets, assistance request creation/status update, inventory movements and negative-stock prevention, people and shifts, donor records, reporting, local triage/draft, message approval records, and CSV export. Tests use temporary SQLite storage and fictional records.

## Known limitations and release decision

**Development prototype only — not production-ready.**

- Authentication, authorization, CSRF protection, and comprehensive audit controls are not implemented in the current reconstructed source. Production startup is deliberately blocked in `main.py`.
- The message approval endpoint records approval; it does not send email or SMS.
- Encrypted backup/restore is not present in the currently committed source set.
- Browser E2E is not verified. Playwright navigation to localhost was blocked by the execution environment with `ERR_BLOCKED_BY_ADMINISTRATOR`.
- Passing CI validates the current development build's regression surface; it does not establish production security, privacy, accessibility, or organizational approval.

Use fictional data only. Do not expose the development server publicly or process real beneficiary/donor information until all production blockers are resolved and independently reviewed.
