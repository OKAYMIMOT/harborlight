"""Tests for PostgreSQL-native encrypted backup and restoration."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import backup_postgres  # noqa: E402
import restore_postgres  # noqa: E402


class PostgresBackupTests(unittest.TestCase):
    def setUp(self):
        self.key = Fernet.generate_key().decode("ascii")
        self.env = patch.dict(os.environ, {"BACKUP_ENCRYPTION_KEY": self.key}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_requires_confirm_for_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            backup_path = Path(tmp) / "pg.enc"
            backup_path.write_bytes(b"placeholder")
            with self.assertRaises(RuntimeError):
                restore_postgres.restore_postgres_backup(
                    backup_path,
                    "postgresql://postgres:postgres@localhost:5432/harborlight",
                    confirm=False,
                )

    def test_backup_and_restore_roundtrip_with_mocked_pg_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            backup_path = Path(tmp) / "harborlight-pg.enc"
            fake_dump = b"PGDMP-TEST-CUSTOM-DUMP-PAYLOAD"

            def fake_run(cmd, capture_output=True, text=True):
                if cmd[0] == "pg_dump":
                    file_arg = next(arg for arg in cmd if arg.startswith("--file="))
                    Path(file_arg.split("=", 1)[1]).write_bytes(fake_dump)
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                if cmd[0] == "pg_restore":
                    restored_bytes = Path(cmd[-1]).read_bytes()
                    self.assertEqual(restored_bytes, fake_dump)
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                raise AssertionError(f"Unexpected command: {cmd}")

            with patch("backup_postgres.subprocess.run", side_effect=fake_run), patch(
                "restore_postgres.subprocess.run", side_effect=fake_run
            ):
                backup_postgres.create_postgres_backup(
                    "postgres://user:pass@localhost:5432/harborlight",
                    backup_path,
                )
                self.assertTrue(backup_path.is_file())
                restore_postgres.restore_postgres_backup(
                    backup_path,
                    "postgresql://user:pass@localhost:5432/harborlight_restored",
                    confirm=True,
                )

    def test_wrong_key_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            backup_path = Path(tmp) / "harborlight-pg.enc"
            with patch(
                "backup_postgres.subprocess.run",
                side_effect=lambda cmd, **_: (
                    Path(next(a for a in cmd if a.startswith("--file=")).split("=", 1)[1]).write_bytes(b"PGDMP"),
                    subprocess.CompletedProcess(cmd, 0, stdout="", stderr=""),
                )[1],
            ):
                backup_postgres.create_postgres_backup(
                    "postgresql://user:pass@localhost:5432/harborlight",
                    backup_path,
                )
            wrong_key = Fernet.generate_key().decode("ascii")
            with patch.dict(os.environ, {"BACKUP_ENCRYPTION_KEY": wrong_key}):
                with self.assertRaises(ValueError):
                    restore_postgres.restore_postgres_backup(
                        backup_path,
                        "postgresql://user:pass@localhost:5432/harborlight",
                        confirm=True,
                    )

    @unittest.skipUnless(
        os.getenv("DATABASE_URL", "").startswith(("postgres://", "postgresql://"))
        and shutil.which("pg_dump")
        and shutil.which("pg_restore"),
        "Requires live PostgreSQL DATABASE_URL plus pg_dump and pg_restore",
    )
    def test_live_postgres_backup_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            backup_path = Path(tmp) / "live-pg.enc"
            db_url = os.environ["DATABASE_URL"]
            backup_postgres.create_postgres_backup(db_url, backup_path)
            restore_postgres.restore_postgres_backup(db_url, backup_path) if False else restore_postgres.restore_postgres_backup(
                backup_path, db_url, confirm=True
            )


if __name__ == "__main__":
    unittest.main()
