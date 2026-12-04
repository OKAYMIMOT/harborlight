# Changelog

## 2.0.1 — 2026-12-04
- Added API regression coverage for the committed reconstructed application.
- Reconciled README and QA documentation with the actual source currently in the repository.
- Added a production startup fail-closed guard because the current reconstruction does not yet implement authentication and authorization.
- Replaced vulnerable dependency pins and aligned FastAPI, Starlette, OpenTelemetry API, python-dotenv, and cryptography versions.
- Added GitHub Actions checks for dependency auditing, Python compilation, JavaScript syntax, and API regression tests.
- Verified GitHub Actions run 47389317792 successfully.

## 2.0.0 — Initial repository scaffolding
- Added the first application source, interface assets, and project documentation.
