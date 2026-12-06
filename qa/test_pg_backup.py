"""Tests for PostgreSQL-native encrypted backup and restoration."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet

from scripts.pg_backup import create_pg_backup
from scripts.pg_restore import restore_pg_backup


class PgBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="harborlight-pg-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.key = Fernet.generate_key().decode("utf-8")
        self.prev_key = os.environ.get("BACKUP_ENCRYPTION_KEY")
        os.environ["BACKUP_ENCRYPTION_KEY"] = self.key
        self.addCleanup(self._restore_env)
        self.backup_role_check = patch("scripts.pg_backup.validate_backup_role").start()
        self.addCleanup(patch.stopall)

    def _restore_env(self) -> None:
        if self.prev_key is None:
            os.environ.pop("BACKUP_ENCRYPTION_KEY", None)
        else:
            os.environ["BACKUP_ENCRYPTION_KEY"] = self.prev_key

    def test_encrypted_backup_and_restore_round_trip(self) -> None:
        backup_file = self.root / "pg.enc"
        sample_dump = b"PGDMP-fictional-postgresql-custom-dump-bytes"

        def fake_pg_dump(cmd, capture_output, text):
            out_idx = cmd.index("--file") + 1
            Path(cmd[out_idx]).write_bytes(sample_dump)
            return type("Res", (), {"returncode": 0, "stderr": "", "stdout": ""})()

        restored_bytes = []

        def fake_pg_restore(cmd, capture_output, text):
            restored_bytes.append(Path(cmd[-1]).read_bytes())
            return type("Res", (), {"returncode": 0, "stderr": "", "stdout": ""})()

        with patch("scripts.pg_backup.subprocess.run", side_effect=fake_pg_dump):
            create_pg_backup("postgresql://localhost/harborlight", backup_file)
            self.assertTrue(backup_file.exists())
            self.assertNotIn(b"PGDMP", backup_file.read_bytes())

            with self.assertRaises(FileExistsError):
                create_pg_backup("postgresql://localhost/harborlight", backup_file)

            create_pg_backup("postgresql://localhost/harborlight", backup_file, overwrite=True)

        with self.assertRaises(RuntimeError):
            restore_pg_backup(backup_file, "postgresql://localhost/harborlight", confirm=False)

        with patch("scripts.pg_restore.subprocess.run", side_effect=fake_pg_restore):
            restore_pg_backup(backup_file, "postgresql://localhost/harborlight", confirm=True)
        self.assertEqual(restored_bytes, [sample_dump])

    def test_wrong_key_and_tampered_backup_rejected(self) -> None:
        backup_file = self.root / "pg.enc"

        def fake_pg_dump(cmd, capture_output, text):
            out_idx = cmd.index("--file") + 1
            Path(cmd[out_idx]).write_bytes(b"PGDMP-sample")
            return type("Res", (), {"returncode": 0, "stderr": "", "stdout": ""})()

        with patch("scripts.pg_backup.subprocess.run", side_effect=fake_pg_dump):
            create_pg_backup("postgresql://localhost/harborlight", backup_file)

        os.environ["BACKUP_ENCRYPTION_KEY"] = Fernet.generate_key().decode("utf-8")
        with self.assertRaises(ValueError):
            restore_pg_backup(backup_file, "postgresql://localhost/harborlight", confirm=True)

        os.environ["BACKUP_ENCRYPTION_KEY"] = self.key
        backup_file.write_bytes(backup_file.read_bytes()[:-10] + b"corrupted!")
        with self.assertRaises(ValueError):
            restore_pg_backup(backup_file, "postgresql://localhost/harborlight", confirm=True)


if __name__ == "__main__":
    unittest.main()
