# Harborlight — Mandatory First Actions Audit Report (PR 1.13)

- **Generated At:** `2026-12-16T22:58:12+00:00`
- **Branch:** `main`
- **HEAD SHA:** `8d8963f05a230aa1f8ae841c032d69777bb95ba7`
- **Checklist Progress:** 7/8 complete

## Checklist

| Step | Action | Status | Evidence |
| --- | --- | --- | --- |
| 1 | Fetch current default branch and exact HEAD SHA | `complete` | main @ 8d8963f |
| 2 | Inspect root files and identify exact names/casing of key docs | `complete` | 53 root files, 23 markdown docs |
| 3 | Inventory canonical and module documentation | `complete` | CHANGELOG.md, DEPLOYMENT_CHECKLIST.md, DESIGN.md, QA_REPORT.md, README.md |
| 4 | Inspect recent commits and merged PR history | `complete` | 10 recent commits inspected |
| 5 | Inspect CI workflow definitions | `complete` | 3 workflows found |
| 6 | Build live capability matrix | `complete` | 304 API routes, 2 screens, 59 test files |
| 7 | Verify Bandit B310 (urlopen) static analysis status | `attention` | 1 urlopen findings in main.py |
| 8 | Publish mandatory first actions audit report | `complete` | docs/MANDATORY_FIRST_ACTIONS_AUDIT.md present |

## Capability Matrix Summary

- **Frontend Screens:** 2
- **Mounted API Routes:** 304
- **DB Governance Modules:** database_changes.py, tenant_ownership.py, audit_replication.py
- **Permission Modules:** security_correctness.py, security_ops.py, tenant_ownership.py
- **Integration Modules:** 6
- **QA Test Files:** 59

## Bandit B310 Static Analysis Check

- **Remediated:** `False`
- **Findings in `main.py`:** 1
