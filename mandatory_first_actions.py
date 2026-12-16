"""Harborlight PR 1.13: Mandatory first actions.

Implements live baseline repository audit and pre-feature-work verification:
1. Current default branch and exact HEAD SHA inspection.
2. Root and canonical documentation discovery with exact filenames/casing.
3. Module and project documentation inventory.
4. Recent commit history inspection.
5. CI workflow definitions and security-gate inspection.
6. Live capability matrix (frontend screens, API routes, DB/migrations,
   permissions, integrations, and tests).
7. Local static-analysis / Bandit B310 (`urllib.request.urlopen`) check.
8. Structured JSON and Markdown audit report publication.
"""
from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

REPO_ROOT = Path(__file__).resolve().parent

router = APIRouter(
    prefix="/api/platform/mandatory-first-actions",
    tags=["mandatory-first-actions"],
)

CANONICAL_DOC_PATTERNS = {
    "readme": ("README.md", "readme.md", "Readme.md"),
    "project_log": ("knowledge/log.md", "CHANGELOG.md", "docs/PROJECT_LOG.md"),
    "architecture": (
        "docs/ARCHITECTURE.md",
        "docs/REPOSITORY_TRUTH.md",
        "knowledge/app/ui_design_system.md",
    ),
    "roadmap": ("docs/ROADMAP.md", "DEPLOYMENT_CHECKLIST.md"),
    "handoff": ("docs/HANDOFF.md", "DESIGN.md"),
}


def _require_authenticated(request: Request, m) -> Optional[Dict[str, Any]]:
    user = getattr(request.state, "user", None)
    if not m.AUTH_DISABLED and not user:
        raise HTTPException(401, "Authentication required.")
    return user


def _run_git(args: List[str], cwd: Path = REPO_ROOT) -> Optional[str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def inspect_git_baseline(repo_root: Path = REPO_ROOT, commit_limit: int = 10) -> Dict[str, Any]:
    """Fetch current branch, exact HEAD SHA, and recent commits."""
    branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root) or "unknown"
    head_sha = _run_git(["rev-parse", "HEAD"], cwd=repo_root) or "unknown"
    short_sha = _run_git(["rev-parse", "--short", "HEAD"], cwd=repo_root) or "unknown"
    raw_log = _run_git(
        ["log", f"-n{max(1, min(commit_limit, 50))}", "--pretty=format:%H|%h|%s"],
        cwd=repo_root,
    )
    recent_commits: List[Dict[str, str]] = []
    if raw_log:
        for line in raw_log.splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                recent_commits.append(
                    {"sha": parts[0], "short_sha": parts[1], "subject": parts[2]}
                )
    return {
        "branch": branch,
        "head_sha": head_sha,
        "short_sha": short_sha,
        "recent_commits": recent_commits,
        "git_available": head_sha != "unknown",
    }


def discover_canonical_documents(repo_root: Path = REPO_ROOT) -> Dict[str, Any]:
    """Inspect root and doc folders to identify exact names/casing of key documents."""
    root_files = sorted(
        p.name for p in repo_root.iterdir() if p.is_file()
    ) if repo_root.exists() else []

    categories: Dict[str, List[Dict[str, Any]]] = {}
    for category, candidates in CANONICAL_DOC_PATTERNS.items():
        found: List[Dict[str, Any]] = []
        for rel in candidates:
            target = repo_root / rel
            if target.is_file():
                found.append(
                    {
                        "path": rel,
                        "exact_name": target.name,
                        "size_bytes": target.stat().st_size,
                    }
                )
        categories[category] = found

    all_markdown_docs: List[str] = []
    for folder in (repo_root, repo_root / "docs", repo_root / "knowledge"):
        if folder.is_dir():
            for md in sorted(folder.glob("*.md")):
                all_markdown_docs.append(str(md.relative_to(repo_root)).replace("\\", "/"))

    return {
        "root_file_count": len(root_files),
        "root_markdown_files": [f for f in root_files if f.lower().endswith(".md")],
        "canonical_documents": categories,
        "discovered_markdown_docs": sorted(set(all_markdown_docs)),
    }


def inspect_ci_workflows(repo_root: Path = REPO_ROOT) -> Dict[str, Any]:
    """Inspect all GitHub Actions workflow definitions in .github/workflows."""
    workflows_dir = repo_root / ".github" / "workflows"
    workflows: List[Dict[str, Any]] = []
    if workflows_dir.is_dir():
        for wf in sorted(workflows_dir.iterdir()):
            if wf.suffix.lower() not in (".yml", ".yaml") or not wf.is_file():
                continue
            text = wf.read_text(encoding="utf-8", errors="replace")
            name_match = re.search(r"^name:\s*(.+)$", text, flags=re.MULTILINE)
            wf_name = name_match.group(1).strip().strip("'\"") if name_match else wf.stem
            has_bandit = "bandit" in text.lower()
            has_pytest = "pytest" in text.lower()
            workflows.append(
                {
                    "file": f".github/workflows/{wf.name}",
                    "name": wf_name,
                    "has_bandit_gate": has_bandit,
                    "has_pytest_gate": has_pytest,
                    "size_bytes": wf.stat().st_size,
                }
            )
    return {
        "workflow_count": len(workflows),
        "workflows": workflows,
    }


def inspect_bandit_b310_status(repo_root: Path = REPO_ROOT) -> Dict[str, Any]:
    """Check whether the known Bandit B310 (urllib.request.urlopen) finding exists in main.py."""
    main_py = repo_root / "main.py"
    findings: List[Dict[str, Any]] = []
    if main_py.is_file():
        for idx, line in enumerate(
            main_py.read_text(encoding="utf-8", errors="replace").splitlines(),
            start=1,
        ):
            if "urlopen(" in line and not line.lstrip().startswith("#"):
                findings.append({"file": "main.py", "line": idx, "snippet": line.strip()})
    return {
        "rule": "B310",
        "target_file": "main.py",
        "remediated": len(findings) == 0,
        "finding_count": len(findings),
        "findings": findings,
    }


def _collect_route_paths(app) -> List[str]:
    paths: List[str] = []

    def _walk(routes, prefix: str = "") -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if path:
                paths.append(f"{prefix}{path}")
            nested_router = getattr(route, "original_router", None)
            if nested_router is not None:
                ctx = getattr(route, "include_context", None)
                sub_prefix = getattr(ctx, "prefix", "") if ctx is not None else ""
                _walk(getattr(nested_router, "routes", []), prefix=f"{prefix}{sub_prefix}")
            elif hasattr(route, "routes") and route.routes:
                _walk(route.routes, prefix=prefix)

    _walk(getattr(app, "routes", []))
    return sorted(set(paths))


def build_capability_matrix(app, repo_root: Path = REPO_ROOT) -> Dict[str, Any]:
    """Build a live capability matrix covering UI, APIs, DB, permissions, integrations, and tests."""
    route_paths = _collect_route_paths(app)
    api_routes = [p for p in route_paths if p.startswith("/api/")]
    ui_routes = [
        p for p in route_paths if not p.startswith("/api/") and not p.startswith("/openapi")
    ]

    static_dir = repo_root / "static"
    frontend_screens = (
        sorted(f"static/{p.name}" for p in static_dir.glob("*.html"))
        if static_dir.is_dir()
        else []
    )

    qa_dir = repo_root / "qa"
    test_files = (
        sorted(f"qa/{p.name}" for p in qa_dir.glob("*.py") if p.name != "__init__.py")
        if qa_dir.is_dir()
        else []
    )

    api_groups: Dict[str, int] = {}
    for route in api_routes:
        parts = [seg for seg in route.split("/") if seg]
        group = "/".join(parts[:2]) if len(parts) >= 2 else route
        api_groups[f"/{group}"] = api_groups.get(f"/{group}", 0) + 1

    db_modules = [
        name
        for name in ("database_changes.py", "tenant_ownership.py", "audit_replication.py")
        if (repo_root / name).is_file()
    ]
    permission_modules = [
        name
        for name in ("security_correctness.py", "security_ops.py", "tenant_ownership.py")
        if (repo_root / name).is_file()
    ]
    integration_modules = [
        name
        for name in (
            "integration_design.py",
            "movingon_integration.py",
            "referrals_partner_network.py",
            "communications_consent.py",
            "sms_notifications.py",
            "ai_operations.py",
        )
        if (repo_root / name).is_file()
    ]

    return {
        "frontend_screens": {
            "count": len(frontend_screens),
            "files": frontend_screens,
            "ui_routes": ui_routes,
        },
        "api_routes": {
            "total_count": len(api_routes),
            "groups": dict(sorted(api_groups.items())),
        },
        "database_models_and_migrations": {
            "modules": db_modules,
            "has_database_changes_governance": "database_changes.py" in db_modules,
        },
        "permissions": {
            "modules": permission_modules,
            "has_tenant_ownership": "tenant_ownership.py" in permission_modules,
            "has_security_correctness": "security_correctness.py" in permission_modules,
        },
        "integrations": {
            "count": len(integration_modules),
            "modules": integration_modules,
        },
        "tests": {
            "count": len(test_files),
            "files": test_files,
        },
    }


def run_mandatory_first_actions_audit(app, repo_root: Path = REPO_ROOT) -> Dict[str, Any]:
    """Execute all 8 mandatory first actions and return a structured audit report."""
    git_baseline = inspect_git_baseline(repo_root=repo_root)
    docs_info = discover_canonical_documents(repo_root=repo_root)
    ci_info = inspect_ci_workflows(repo_root=repo_root)
    bandit_b310 = inspect_bandit_b310_status(repo_root=repo_root)
    capability_matrix = build_capability_matrix(app, repo_root=repo_root)
    audit_doc_present = (repo_root / "docs" / "MANDATORY_FIRST_ACTIONS_AUDIT.md").is_file()

    checklist = [
        {
            "step": 1,
            "action": "Fetch current default branch and exact HEAD SHA",
            "status": "complete" if git_baseline["git_available"] else "attention",
            "evidence": f"{git_baseline['branch']} @ {git_baseline['short_sha']}",
        },
        {
            "step": 2,
            "action": "Inspect root files and identify exact names/casing of key docs",
            "status": "complete" if docs_info["root_file_count"] > 0 else "attention",
            "evidence": f"{docs_info['root_file_count']} root files, {len(docs_info['discovered_markdown_docs'])} markdown docs",
        },
        {
            "step": 3,
            "action": "Inventory canonical and module documentation",
            "status": "complete" if len(docs_info["discovered_markdown_docs"]) > 0 else "attention",
            "evidence": ", ".join(docs_info["discovered_markdown_docs"][:5]) or "none",
        },
        {
            "step": 4,
            "action": "Inspect recent commits and merged PR history",
            "status": "complete" if len(git_baseline["recent_commits"]) > 0 else "attention",
            "evidence": f"{len(git_baseline['recent_commits'])} recent commits inspected",
        },
        {
            "step": 5,
            "action": "Inspect CI workflow definitions",
            "status": "complete" if ci_info["workflow_count"] > 0 else "attention",
            "evidence": f"{ci_info['workflow_count']} workflows found",
        },
        {
            "step": 6,
            "action": "Build live capability matrix",
            "status": "complete" if capability_matrix["api_routes"]["total_count"] > 0 else "attention",
            "evidence": (
                f"{capability_matrix['api_routes']['total_count']} API routes, "
                f"{capability_matrix['frontend_screens']['count']} screens, "
                f"{capability_matrix['tests']['count']} test files"
            ),
        },
        {
            "step": 7,
            "action": "Verify Bandit B310 (urlopen) static analysis status",
            "status": "complete" if bandit_b310["remediated"] else "attention",
            "evidence": (
                "No urllib.request.urlopen findings in main.py"
                if bandit_b310["remediated"]
                else f"{bandit_b310['finding_count']} urlopen findings in main.py"
            ),
        },
        {
            "step": 8,
            "action": "Publish mandatory first actions audit report",
            "status": "complete" if audit_doc_present else "attention",
            "evidence": (
                "docs/MANDATORY_FIRST_ACTIONS_AUDIT.md present"
                if audit_doc_present
                else "docs/MANDATORY_FIRST_ACTIONS_AUDIT.md missing"
            ),
        },
    ]

    completed_count = sum(1 for item in checklist if item["status"] == "complete")
    return {
        "pr": "PR 1.13",
        "title": "Mandatory first actions",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": {
            "completed_steps": completed_count,
            "total_steps": len(checklist),
            "all_complete": completed_count == len(checklist),
        },
        "git_baseline": git_baseline,
        "documents": docs_info,
        "ci_workflows": ci_info,
        "bandit_b310_check": bandit_b310,
        "capability_matrix": capability_matrix,
        "checklist": checklist,
    }


def render_audit_markdown(report: Dict[str, Any]) -> str:
    """Render the mandatory first actions audit report as Markdown."""
    git_info = report["git_baseline"]
    cap = report["capability_matrix"]
    lines = [
        "# Harborlight — Mandatory First Actions Audit Report (PR 1.13)",
        "",
        f"- **Generated At:** `{report['generated_at']}`",
        f"- **Branch:** `{git_info['branch']}`",
        f"- **HEAD SHA:** `{git_info['head_sha']}`",
        f"- **Checklist Progress:** {report['summary']['completed_steps']}/{report['summary']['total_steps']} complete",
        "",
        "## Checklist",
        "",
        "| Step | Action | Status | Evidence |",
        "| --- | --- | --- | --- |",
    ]
    for item in report["checklist"]:
        lines.append(
            f"| {item['step']} | {item['action']} | `{item['status']}` | {item['evidence']} |"
        )
    lines.extend(
        [
            "",
            "## Capability Matrix Summary",
            "",
            f"- **Frontend Screens:** {cap['frontend_screens']['count']}",
            f"- **Mounted API Routes:** {cap['api_routes']['total_count']}",
            f"- **DB Governance Modules:** {', '.join(cap['database_models_and_migrations']['modules']) or 'none'}",
            f"- **Permission Modules:** {', '.join(cap['permissions']['modules']) or 'none'}",
            f"- **Integration Modules:** {cap['integrations']['count']}",
            f"- **QA Test Files:** {cap['tests']['count']}",
            "",
            "## Bandit B310 Static Analysis Check",
            "",
            f"- **Remediated:** `{report['bandit_b310_check']['remediated']}`",
            f"- **Findings in `main.py`:** {report['bandit_b310_check']['finding_count']}",
        ]
    )
    return "\n".join(lines) + "\n"


@router.get("/audit")
def get_mandatory_first_actions_audit(request: Request):
    import main as m

    _require_authenticated(request, m)
    return run_mandatory_first_actions_audit(request.app)


@router.get("/capability-matrix")
def get_capability_matrix(request: Request):
    import main as m

    _require_authenticated(request, m)
    return build_capability_matrix(request.app)


@router.get("/checklist")
def get_mandatory_first_actions_checklist(request: Request):
    import main as m

    _require_authenticated(request, m)
    report = run_mandatory_first_actions_audit(request.app)
    return {"summary": report["summary"], "checklist": report["checklist"]}


@router.get("/report.md", response_class=PlainTextResponse)
def get_mandatory_first_actions_markdown(request: Request):
    import main as m

    _require_authenticated(request, m)
    report = run_mandatory_first_actions_audit(request.app)
    return PlainTextResponse(render_audit_markdown(report), media_type="text/markdown")
