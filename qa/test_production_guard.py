"""Verify that the development reconstruction cannot start in production mode."""
import os, subprocess, sys, unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class ProductionGuardTests(unittest.TestCase):
    def test_production_startup_fails_closed(self):
        env=os.environ.copy()
        env.update({"APP_ENV":"production","DATABASE_PATH":str(ROOT/"qa"/"must-not-create.db"),"AUTH_DISABLED":"false","COOKIE_SECURE":"true"})
        result=subprocess.run([sys.executable,"-c","import main"],cwd=ROOT,env=env,text=True,capture_output=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("development-only",result.stderr)

if __name__=="__main__": unittest.main(verbosity=2)
