# Deployment checklist — CURRENTLY BLOCKED

Harborlight's current committed reconstruction is a local development prototype. Production startup is intentionally blocked until security controls are implemented.

## Verified for development
- [x] Source code and static interface are committed to the private GitHub repository.
- [x] GitHub Actions CI installs dependencies.
- [x] Dependency audit passes for the pinned runtime dependencies.
- [x] Python and JavaScript syntax checks pass.
- [x] API regression suite passes.
- [ ] Browser E2E verified in a normal browser/CI environment (local browser navigation was blocked by execution policy).

## Mandatory before any deployment
- [ ] Implement authentication, session security, CSRF protection, role-based authorization, and account recovery.
- [ ] Enforce authorization on all API routes and exports.
- [ ] Add comprehensive audit logging and review coverage.
- [ ] Implement encrypted backup/restore and demonstrate a restore drill.
- [ ] Complete privacy/legal review, retention/deletion/export policies, incident response, and nonprofit approval.
- [ ] Add real outbound communications integration only with explicit approval gates and delivery/opt-out controls.
- [ ] Complete accessibility, browser, security, and concurrency/load testing.
- [ ] Migrate to managed PostgreSQL and add tenant isolation before multi-organization operation.
- [ ] Establish monitoring, operational ownership, and deployment rollback procedures.

## Explicit restrictions
- Do not enter real beneficiary or donor data.
- Do not deploy the current build to Render or another public host.
- Do not bypass the production startup guard.
- Render account/browser functionality is not part of the current test scope.

The Render blueprint has been removed to prevent accidental provisioning. The Dockerfile remains as packaging scaffolding, but its production-mode startup is expected to fail closed. Do not use it to deploy this build.
