"""Guard against startup code disabling forced PostgreSQL tenant isolation."""
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class TenantRlsStartupGuardTests(unittest.TestCase):
    def test_application_startup_does_not_disable_row_level_security(self):
        source=(ROOT/"main.py").read_text(encoding="utf-8")
        self.assertNotIn("DISABLE ROW LEVEL SECURITY",source)
        self.assertNotIn("NO FORCE ROW LEVEL SECURITY",source)

if __name__=="__main__":
    unittest.main(verbosity=2)
