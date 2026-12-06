"""Organization provisioning password policy tests."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.create_organization import valid_admin_password


class OrganizationProvisioningPolicyTests(unittest.TestCase):
    def test_password_below_production_minimum_is_rejected(self):
        self.assertFalse(valid_admin_password("A" * 15))

    def test_password_at_production_minimum_is_accepted(self):
        self.assertTrue(valid_admin_password("A" * 16))

    def test_password_at_maximum_is_accepted(self):
        self.assertTrue(valid_admin_password("A" * 200))

    def test_password_above_maximum_is_rejected(self):
        self.assertFalse(valid_admin_password("A" * 201))

    def test_empty_password_is_rejected(self):
        self.assertFalse(valid_admin_password(""))


if __name__ == "__main__":
    unittest.main()
