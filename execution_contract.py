"""Harborlight PR 1.12: Execution contract.

Enforces the repository's pre-implementation execution contract:
- Live git baseline (branch, HEAD SHA, recent commits, merged PR IDs)
- Canonical root/docs file discovery with exact casing
- CI workflow inspection and known Bandit B310 (urllib.request.urlopen) check
- Live capability matrix (frontend screens, API routes, DB/migrations, auth/permissions, integrations, tests)
- PR duplication guard to map proposed PRs against existing history
- Structured pre-implementation audit report covering all 8 mandatory first actions
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request

REPO_ROOT = Path(__file__).resolve().parent

router = APIRouter(
    prefix="/api/platform/execution-contract",
    tags=["execution-contract"],
)

PR_ID_PATTERN = re.compile(r"\bPR\s+([A-Za-z]?\d+(?:\.\d+)?)\b", re.IGNORECASE)


def _require_authenticated(request: Request, m) -> Optional[Dict[str, Any]]:
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and not user:
        raise HTTPException(401, "Authentication required.")
    return user


def _run_git(args: List[str]) -> Optional[str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        return None
    return None


def get_git_baseline(limit: int = 25) -> Dict[str, Any]:
    """Fetch current branch, exact HEAD SHA, recent commits, and existing PR IDs."""
    branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"]) or "unknown"
    head_sha = _run_git(["rev-parse", "HEAD"]) or "unknown"
    log_raw = _run_git(["log", f"-n{max(1, min(limit, 100))}", "--pretty=format:%h %s"]) or ""

    recent_commits: List[Dict[str, str]] = []
    merged_pr_ids: List[str] = []
    seen_prs = set()

    for line in log_raw.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(" ", 1)
        sha = parts[0]
        subject = parts[1] if len(parts) > 1 else ""
        recent_commits.append({"sha": sha, "subject": subject})
        for match in PR_ID_PATTERN.finditer(subject):
            pr_code = f"PR {match.group(1).upper()}"
            if pr_code not in seen_prs:
                seen_prs.add(pr_code)
                merged_pr_ids.append(pr_code)

    return {
        "branch": branch,
        "head_sha": head_sha,
        "git_available": head_sha != "unknown",
        "recent_commit_count": len(recent_commits),
        "recent_commits": recent_commits,
        "existing_pr_ids": merged_pr_ids,
    }


def check_pr_duplication(
    proposed_pr_id: str,
    existing_pr_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Map a proposed PR identifier against existing history to prevent duplicate PRs."""
    normalized = proposed_pr_id.strip().upper()
    if not normalized.startswith("PR "):
        normalized = f"PR {normalized}"

    if existing_pr_ids is None:
        existing_pr_ids = get_git_baseline(limit=50)["existing_pr_ids"]

    existing_upper = {p.upper() for p in existing_pr_ids}
    is_duplicate = normalized in existing_upper

    return {
        "proposed_pr_id": normalized,
        "is_duplicate": is_duplicate,
        "existing_pr_count": len(existing_pr_ids),
        "recommendation": (
            "Map to existing history and choose the next unused PR identifier."
            if is_duplicate
            else "Identifier is unused in recent commit history; safe to proceed."
        ),
    }


def inspect_canonical_docs() -> Dict[str, Any]:
    """Identify actual names and exact casing of key repository documents."""
    candidates = {
        "readme": ["README.md", "readme.md"],
        "project_log": ["knowledge/log.md", "CHANGELOG.md"],
        "design_system": ["DESIGN.md", "knowledge/app/ui_design_system.md"],
        "qa_report": ["QA_REPORT.md"],
        "deployment_checklist": ["DEPLOYMENT_CHECKLIST.md"],
        "repository_truth": ["docs/REPOSITORY_TRUTH.md"],
    }

    discovered: Dict[str, Optional[str]] = {}
    for key, rel_paths in candidates.items():
        found: Optional[str] = None
        for rel in rel_paths:
            full = REPO_ROOT / rel
            if full.is_file():
                found = rel
                break
        discovered[key] = found

    root_markdown = sorted(
        p.name for p in REPO_ROOT.iterdir() if p.is_file() and p.suffix.lower() == ".md"
    )
    docs_dir = REPO_ROOT / "docs"
    docs_files = (
        sorted(p.name for p in docs_dir.iterdir() if p.is_file())
        if docs_dir.is_dir()
        else []
    )

    return {
        "canonical_files": discovered,
        "root_markdown_files": root_markdown,
        "docs_files": docs_files,
        "all_core_docs_present": bool(discovered["readme"] and discovered["design_system"]),
    }


def inspect_ci_workflows() -> Dict[str, Any]:
    """Inspect .github/workflows definitions and detect security/test gates."""
    wf_dir = REPO_ROOT / ".github" / "workflows"
    workflows: List[Dict[str, Any]] = []

    if wf_dir.is_dir():
        for wf_path in sorted(wf_dir.iterdir()):
            if wf_path.suffix.lower() not in (".yml", ".yaml") or not wf_path.is_file():
                continue
            text = wf_path.read_text(encoding="utf-8", errors="replace")
            workflows.append(
                {
                    "file": wf_path.name,
                    "has_bandit": "bandit" in text.lower(),
                    "has_pytest": "pytest" in text.lower(),
                    "line_count": len(text.splitlines()),
                }
            )

    return {
        "workflow_dir_present": wf_dir.is_dir(),
        "workflow_count": len(workflows),
        "workflows": workflows,
    }


def check_known_ci_findings() -> Dict[str, Any]:
    """Check for the known Bandit B310 (urllib.request.urlopen) finding in main.py."""
    main_py = REPO_ROOT / "main.py"
    urlopen_lines: List[int] = []

    if main_py.is_file():
        for idx, line in enumerate(main_py.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if "urllib.request.urlopen" in stripped or "urlopen(" in stripped:
                urlopen_lines.append(idx)

    return {
        "finding_id": "B310",
        "target_file": "main.py",
        "status": "present" if urlopen_lines else "remediated",
        "matching_lines": urlopen_lines,
    }


def _collect_route_paths(app) -> List[str]:
    paths: List[str] = []

    def _walk(routes, prefix: str = "") -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path:
                paths.append(f"{prefix}{path}")
            nested = getattr(route, "original_router", None)
            if nested is not None:
                ctx = getattr(route, "include_context", None)
                sub_prefix = getattr(ctx, "prefix", "") if ctx is not None else ""
                _walk(getattr(nested, "routes", []), prefix=f"{prefix}{sub_prefix}")
            elif hasattr(route, "routes") and route.routes:
                _walk(route.routes, prefix=prefix)

    _walk(getattr(app, "routes", []))
    return sorted(set(paths))


def build_capability_matrix(app) -> Dict[str, Any]:
    """Build a capability matrix covering frontend, API, DB, permissions, integrations, and tests."""
    import main as m

    route_paths = _collect_route_paths(app)
    api_routes = [p for p in route_paths if p.startswith("/api/")]
    ui_routes = [p for p in route_paths if not p.startswith("/api/") and not p.startswith("/openapi")]

    static_dir = REPO_ROOT / "static"
    static_assets = (
        sorted(p.name for p in static_dir.iterdir() if p.is_file())
        if static_dir.is_dir()
        else []
    )

    qa_dir = REPO_ROOT / "qa"
    test_files = (
        sorted(p.name for p in qa_dir.iterdir() if p.is_file() and p.suffix == ".py")
        if qa_dir.is_dir()
        else []
    )

    api_domains: Dict[str, int] = {}
    for path in api_routes:
        parts = [p for p in path.split("/") if p]
        domain = parts[1] if len(parts) > 1 else "root"
        api_domains[domain] = api_domains.get(domain, 0) + 1

    db_url = os.environ.get("DATABASE_URL", "").strip()
    db_backend = "postgresql" if db_url.lower().startswith(("postgres://", "postgresql://")) else "sqlite"

    return {
        "frontend_screens": {
            "ui_route_count": len(ui_routes),
            "static_asset_count": len(static_assets),
            "static_assets": static_assets,
        },
        "api_routes": {
            "total_api_routes": len(api_routes),
            "domains": dict(sorted(api_domains.items())),
        },
        "database_models_and_migrations": {
            "backend": db_backend,
            "database_changes_module_present": (REPO_ROOT / "database_changes.py").is_file(),
        },
        "permissions_and_auth": {
            "auth_enabled": not bool(m.AUTH_DISABLED),
            "security_modules_present": [
                name
                for name in ("security_ops.py", "security_correctness.py", "tenant_ownership.py")
                if (REPO_ROOT / name).is_file()
            ],
        },
        "integrations": {
            "ai_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
            "movingon_module_present": (REPO_ROOT / "movingon_integration.py").is_file(),
            "communications_module_present": (REPO_ROOT / "communications_consent.py").is_file(),
            "referrals_module_present": (REPO_ROOT / "referrals_partner_network.py").is_file(),
        },
        "tests": {
            "qa_test_file_count": len(test_files),
            "sample_test_files": test_files[:15],
        },
    }


def build_mandatory_first_actions(app) -> List[Dict[str, Any]]:
    """Evaluate all 8 mandatory first actions from the Execution Contract."""
    git_info = get_git_baseline()
    docs_info = inspect_canonical_docs()
    ci_info = inspect_ci_workflows()
    b310_info = check_known_ci_findings()
    matrix = build_capability_matrix(app)

    return [
        {
            "step": 1,
            "action": "Fetch current default branch and exact HEAD SHA",
            "status": "completed" if git_info["git_available"] else "attention_required",
            "evidence": {"branch": git_info["branch"], "head_sha": git_info["head_sha"]},
        },
        {
            "step": 2,
            "action": "Inspect root files and identify actual names/casing of canonical docs",
            "status": "completed" if docs_info["all_core_docs_present"] else "attention_required",
            "evidence": docs_info["canonical_files"],
        },
        {
            "step": 3,
            "action": "Verify module documentation and root markdown inventory",
            "status": "completed" if len(docs_info["root_markdown_files"]) > 0 else "attention_required",
            "evidence": {"root_markdown_count": len(docs_info["root_markdown_files"])},
        },
        {
            "step": 4,
            "action": "Inspect recent commits and merged PR identifiers to prevent duplicates",
            "status": "completed" if git_info["recent_commit_count"] > 0 else "attention_required",
            "evidence": {"existing_pr_ids": git_info["existing_pr_ids"]},
        },
        {
            "step": 5,
            "action": "Inspect CI workflow definitions and security/test gates",
            "status": "completed" if ci_info["workflow_count"] > 0 else "attention_required",
            "evidence": {"workflow_count": ci_info["workflow_count"]},
        },
        {
            "step": 6,
            "action": "Build live capability matrix across frontend, API, DB, auth, integrations, and tests",
            "status": "completed",
            "evidence": {
                "api_route_count": matrix["api_routes"]["total_api_routes"],
                "qa_test_file_count": matrix["tests"]["qa_test_file_count"],
            },
        },
        {
            "step": 7,
            "action": "Verify known CI static analysis finding (Bandit B310 urlopen)",
            "status": "completed" if b310_info["status"] == "remediated" else "attention_required",
            "evidence": b310_info,
        },
        {
            "step": 8,
            "action": "Publish structured pre-implementation audit report",
            "status": "completed",
            "evidence": {"endpoint": "/api/platform/execution-contract/audit-report"},
        },
    ]


def build_audit_report(app) -> Dict[str, Any]:
    """Assemble the full pre-implementation execution contract audit report."""
    actions = build_mandatory_first_actions(app)
    all_completed = all(a["status"] == "completed" for a in actions)

    return {
        "contract": "PR 1.12 — Execution contract",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ready_for_feature_work": all_completed,
        "git_baseline": get_git_baseline(),
        "canonical_docs": inspect_canonical_docs(),
        "ci_workflows": inspect_ci_workflows(),
        "known_ci_findings": check_known_ci_findings(),
        "capability_matrix": build_capability_matrix(app),
        "mandatory_first_actions": actions,
    }


@router.get("/status")
def execution_contract_status(request: Request) -> Dict[str, Any]:
    import main as m

    _require_authenticated(request, m)
    actions = build_mandatory_first_actions(request.app)
    return {
        "contract": "PR 1.12 — Execution contract",
        "ready_for_feature_work": all(a["status"] == "completed" for a in actions),
        "mandatory_first_actions": actions,
    }


@router.get("/capability-matrix")
def execution_contract_capability_matrix(request: Request) -> Dict[str, Any]:
    import main as m

    _require_authenticated(request, m)
    return build_capability_matrix(request.app)


@router.get("/audit-report")
def execution_contract_audit_report(request: Request) -> Dict[str, Any]:
    import main as m

    _require_authenticated(request, m)
    return build_audit_report(request.app)


@router.get("/pr-check")
def execution_contract_pr_check(
    request: Request,
    pr_id: str = Query(..., min_length=1, max_length=32),
) -> Dict[str, Any]:
    import main as m

    _require_authenticated(request, m)
    return check_pr_duplication(pr_id)
