import py_compile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
APP_MODULES = [
    "main.py",
    "resource_coordination.py",
    "audit_replication.py",
    "impact_reporting.py",
    "pilot_sandbox.py",
    "smart_fulfillment.py",
    "smart_intake.py",
    "sms_notifications.py",
]
FRONTEND_SCRIPTS = [
    "static/app.js",
    "static/public-intake.js",
    "static/pilot_ui.js",
]


class CIRecoveryTests(unittest.TestCase):
    def test_all_root_python_modules_compile(self):
        for module_name in APP_MODULES:
            module_path = ROOT / module_name
            self.assertTrue(module_path.is_file(), f"Missing application module: {module_name}")
            py_compile.compile(str(module_path), doraise=True)

    def test_ci_workflow_covers_all_app_modules_and_frontend_scripts(self):
        ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        for module_name in APP_MODULES:
            self.assertIn(module_name, ci_text, f"{module_name} missing from CI workflow")
        for script_path in FRONTEND_SCRIPTS:
            self.assertTrue((ROOT / script_path).is_file(), f"Missing frontend script: {script_path}")
            self.assertIn(script_path, ci_text, f"{script_path} missing from CI workflow")

    def test_main_app_mounts_core_routes_and_ui_views(self):
        import main

        route_paths = {getattr(route, "path", None) for route in main.app.routes}
        for expected in ("/", "/intake/{org_slug}", "/api/health"):
            self.assertIn(expected, route_paths, f"Expected route {expected} not mounted in main.app")
