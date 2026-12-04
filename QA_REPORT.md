# QA report — committed repository state

## Scope

This report describes the reconstructed source currently committed to `main`, not the earlier archived Harborlight V2 build. The implementation has core local workflows but is a development prototype.

## Checks added

- Python bytecode compilation.
- JavaScript syntax validation.
- API regression tests covering health/UI asset delivery, assistance intake lifecycle, inventory ledger and negative-stock rejection, people and shift creation, donor creation, reporting, local triage/drafting, message approval records, and CSV export.
- Dependency vulnerability audit with pip-audit.

## Known limitations

- Authentication and authorization are not implemented in this committed reconstruction. The backend therefore refuses to start in production mode.
- No email/SMS provider is connected; approval records do not send messages.
- No encrypted backup/restore workflow is included in this committed source set.
- Browser E2E was not verified here. The Playwright attempt was blocked by the execution environment with `ERR_BLOCKED_BY_ADMINISTRATOR` on localhost navigation.
- CI results must be checked in the GitHub Actions run after the workflow commit. A workflow definition is not evidence of a passing run.

## Release decision

**Not production-ready.** Use fictional test data only. Do not process real beneficiary or donor records until security, privacy, legal, operational, and independent testing requirements are completed.
