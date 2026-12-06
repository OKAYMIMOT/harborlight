"""Offline MFA recovery command input validation tests."""
import unittest

from scripts.recover_admin_mfa import recover_admin_mfa


class OfflineMfaRecoveryValidationTests(unittest.TestCase):
    def call(self, **overrides):
        values = {
            "database_url": "postgresql://operator:secret@localhost/harborlight",
            "organization_slug": "example-nonprofit",
            "admin_email": "admin@example.org",
            "ticket_id": "SEC-2026-001",
            "approver_one": "operations-lead",
            "approver_two": "executive-approver",
            "reason": "Offline identity verification completed using approved records.",
            "confirm": True,
        }
        values.update(overrides)
        return recover_admin_mfa(**values)

    def test_explicit_confirmation_is_required(self):
        with self.assertRaisesRegex(ValueError, "explicit --confirm"):
            self.call(confirm=False)

    def test_only_postgresql_migration_url_is_accepted(self):
        with self.assertRaisesRegex(ValueError, "SCHEMA_MIGRATION_DATABASE_URL"):
            self.call(database_url="sqlite:///harborlight.db")

    def test_two_distinct_approvers_are_required(self):
        with self.assertRaisesRegex(ValueError, "Two distinct approvers"):
            self.call(approver_two="OPERATIONS-LEAD")

    def test_non_sensitive_reason_is_required(self):
        with self.assertRaisesRegex(ValueError, "20–500 character"):
            self.call(reason="lost device")

    def test_ticket_reference_is_validated(self):
        with self.assertRaisesRegex(ValueError, "ticket reference"):
            self.call(ticket_id="bad ticket reference with spaces")


if __name__ == "__main__":
    unittest.main()
