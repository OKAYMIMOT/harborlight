"""Verify production mode fails closed on insecure configuration."""
import os, subprocess, sys, unittest, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class ProductionGuardTests(unittest.TestCase):
    def run_import(self,extra):
        env=os.environ.copy();db=Path(tempfile.gettempdir())/"harborlight-guard-must-not-create.db"
        env.update({
            "APP_ENV":"production","DATABASE_PATH":str(db),
            "DATABASE_URL":"postgresql://harborlight:unused@example.invalid:5432/harborlight",
            "AUTH_DISABLED":"false","COOKIE_SECURE":"true","MFA_REQUIRED_FOR_ADMINS":"true",
            "ADMIN_PASSWORD":"Strong-Production-Password-2026",
            "LOGIN_RATE_LIMIT_SECRET":"dedicated-production-rate-limit-secret-2026",
            "PUBLIC_INTAKE_RATE_LIMIT_SECRET":"dedicated-public-intake-rate-limit-secret-2026",
            "MFA_ENCRYPTION_KEY":"MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            "SMTP_HOST":"smtp.example.test","SMTP_FROM":"Harborlight <noreply@example.test>",
            "APP_BASE_URL":"https://harborlight.example.test","SEED_DEMO_DATA":"false",
        })
        env.update(extra)
        return subprocess.run([sys.executable,"-c","import main"],cwd=ROOT,env=env,text=True,capture_output=True)
    def test_runtime_does_not_require_schema_bootstrap_password(self):
        r=self.run_import({"ADMIN_PASSWORD":"","DATABASE_URL":""})
        self.assertNotEqual(r.returncode,0);self.assertIn("DATABASE_URL",r.stderr)
        self.assertNotIn("ADMIN_PASSWORD",r.stderr)
    def test_missing_postgresql_database_fails(self):
        r=self.run_import({"DATABASE_URL":""})
        self.assertNotEqual(r.returncode,0);self.assertIn("DATABASE_URL",r.stderr)
    def test_demo_data_enabled_fails(self):
        r=self.run_import({"SEED_DEMO_DATA":"true"})
        self.assertNotEqual(r.returncode,0);self.assertIn("SEED_DEMO_DATA",r.stderr)
    def test_missing_public_intake_secret_fails(self):
        r=self.run_import({"PUBLIC_INTAKE_RATE_LIMIT_SECRET":""})
        self.assertNotEqual(r.returncode,0);self.assertIn("PUBLIC_INTAKE_RATE_LIMIT_SECRET",r.stderr)
    def test_prod_alias_enforces_production_guard(self):
        r=self.run_import({"APP_ENV":"prod","DATABASE_URL":""})
        self.assertNotEqual(r.returncode,0);self.assertIn("DATABASE_URL",r.stderr)
    def test_unknown_environment_fails_closed(self):
        r=self.run_import({"APP_ENV":"production-ish"})
        self.assertNotEqual(r.returncode,0);self.assertIn("Unsupported APP_ENV",r.stderr)
    def test_admin_mfa_policy_is_mandatory(self):
        r=self.run_import({"MFA_REQUIRED_FOR_ADMINS":"false"})
        self.assertNotEqual(r.returncode,0);self.assertIn("MFA_REQUIRED_FOR_ADMINS",r.stderr)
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
        r=self.run_import({"SMTP_HOST":"","SMTP_FROM":"","APP_BASE_URL":""})
        self.assertNotEqual(r.returncode,0);self.assertIn("SMTP_HOST",r.stderr)
if __name__=="__main__":unittest.main(verbosity=2)
