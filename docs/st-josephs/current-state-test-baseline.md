# St. Joseph's Food Pantry — Current-State Test Baseline (PR-00)

**Date:** 2026-12-18  
**Command:** `.\.venv\Scripts\python.exe -m pytest tests -q --tb=no`  
**Working Directory:** `C:\Users\miles\harborlight`

## Baseline Results

- **Passed:** 159
- **Failed:** 0
- **Errors:** 0
- **Warnings:** 2 (Starlette/AnyIO deprecation warnings in `TestClient`)
- **Duration:** 10.67s

## Verification Notes

- All 25 test modules in `tests/` collected and passed cleanly.
- `C:\Users\miles\ENVIOR\project-inbox\discovery_loop_status.json` recorded `project_id: "harborlight"`, `stop_reason: "verified_success"`.
- This baseline will be re-run after every PR group to guarantee zero regressions.
