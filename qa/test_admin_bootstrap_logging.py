"""Ensure a configured bootstrap password is never written to startup logs."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class AdminBootstrapLoggingTests(unittest.TestCase):
    def test_configured_admin_password_is_not_logged(self):
        with tempfile.TemporaryDirectory(prefix="harborlight-bootstrap-log-") as tmp:
            password="Never-Log-This-Production-Password-2026"
            env=os.environ.copy()
            env.update({
                "APP_ENV":"development",
                "DATABASE_PATH":str(Path(tmp)/"bootstrap.db"),
                "AUTH_DISABLED":"false",
                "ADMIN_EMAIL":"bootstrap-admin@example.test",
                "ADMIN_PASSWORD":password,
                "SEED_DEMO_DATA":"false",
            })
            result=subprocess.run(
                [sys.executable,"-c","import main"],
                cwd=ROOT,env=env,text=True,capture_output=True,check=True,
            )
            self.assertNotIn(password,result.stdout)
            self.assertNotIn(password,result.stderr)
            self.assertIn("initial admin provisioned",result.stdout.lower())

if __name__=="__main__":
    unittest.main(verbosity=2)
