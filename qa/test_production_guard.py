"""Verify production mode fails closed on insecure configuration."""
import os, subprocess, sys, unittest, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class ProductionGuardTests(unittest.TestCase):
    def run_import(self,extra):
        env=os.environ.copy();db=Path(tempfile.gettempdir())/"harborlight-guard-must-not-create.db"
        env.update({"APP_ENV":"production","DATABASE_PATH":str(db),"AUTH_DISABLED":"false","COOKIE_SECURE":"true","ADMIN_PASSWORD":"Strong-Production-Password-2026"})
        env.update(extra)
        return subprocess.run([sys.executable,"-c","import main"],cwd=ROOT,env=env,text=True,capture_output=True)
    def test_missing_admin_password_fails(self):
        r=self.run_import({"ADMIN_PASSWORD":""})
        self.assertNotEqual(r.returncode,0);self.assertIn("ADMIN_PASSWORD",r.stderr)
    def test_disabled_auth_fails(self):
        r=self.run_import({"AUTH_DISABLED":"true"})
        self.assertNotEqual(r.returncode,0);self.assertIn("AUTH_DISABLED",r.stderr)
    def test_insecure_cookie_fails(self):
        r=self.run_import({"COOKIE_SECURE":"false"})
        self.assertNotEqual(r.returncode,0);self.assertIn("COOKIE_SECURE",r.stderr)
    def test_missing_dedicated_rate_limit_secret_fails(self):
        r=self.run_import({"LOGIN_RATE_LIMIT_SECRET":""})
        self.assertNotEqual(r.returncode,0);self.assertIn("LOGIN_RATE_LIMIT_SECRET",r.stderr)
    def test_missing_transactional_email_configuration_fails(self):
        r=self.run_import({
            "LOGIN_RATE_LIMIT_SECRET":"dedicated-production-rate-limit-secret-2026",
            "MFA_ENCRYPTION_KEY":"MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            "SMTP_HOST":"",
            "SMTP_FROM":"",
            "APP_BASE_URL":"",
        })
        self.assertNotEqual(r.returncode,0);self.assertIn("SMTP_HOST",r.stderr)
if __name__=="__main__":unittest.main(verbosity=2)
