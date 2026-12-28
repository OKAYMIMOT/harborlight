from contextlib import closing
"""Encrypted backup/restore integration test using fictional local data only."""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
td = Path(tempfile.mkdtemp(prefix="hl-backup-test-"))
db = td / "source database.db"
backup = td / "backup.enc"
restored = td / "restored.db"
key = Fernet.generate_key().decode()
env = os.environ.copy()
env.update({
    "DATABASE_PATH": str(db),
    "BACKUP_ENCRYPTION_KEY": key,
    "APP_ENV": "development",
    "AUTH_DISABLED": "false",
    "ADMIN_EMAIL": "backup-test@example.test",
    "ADMIN_PASSWORD": "Backup-Test-Password-2026",
    "SEED_DEMO_DATA": "true",
})

def run(*args, environment=env, expect=0):
    result = subprocess.run(
        [sys.executable, *map(str, args)],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
    )
    if (result.returncode == 0) != (expect == 0):
        raise AssertionError(
            f"Command returned {result.returncode}, expected {expect}.\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result

try:
    run("-c", "import main")
    with closing(sqlite3.connect(db)) as conn, conn:
        original_inventory = conn.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
        original_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    # Create encrypted snapshot and verify it is not plaintext SQLite.
    created = run(ROOT / "scripts/backup_db.py", "--output", backup)
    assert backup.exists() and backup.stat().st_size > 100
    assert not backup.read_bytes().startswith(b"SQLite format 3")
    assert "Encrypted backup created" in created.stdout

    # Default behavior must never silently overwrite an existing backup.
    run(ROOT / "scripts/backup_db.py", "--output", backup, expect=2)
    run(ROOT / "scripts/backup_db.py", "--output", backup, "--overwrite")

    # Restore into a new path, then verify database integrity and row counts.
    run(ROOT / "scripts/restore_db.py", "--input", backup, "--destination", restored)
    with closing(sqlite3.connect(restored)) as conn, conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM inventory").fetchone()[0] == original_inventory
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == original_users

    # Existing destination requires explicit confirmation and retains rollback.
    existing = td / "existing.db"
    with closing(sqlite3.connect(existing)) as conn, conn:
        conn.execute("CREATE TABLE preserve_me (value TEXT)")
        conn.execute("INSERT INTO preserve_me VALUES ('original database')")
    run("scripts/restore_db.py", "--input", backup, "--destination", existing, expect=2)
    run("scripts/restore_db.py", "--input", backup, "--destination", existing, "--confirm")
    rollback = existing.with_name(existing.name + ".pre-restore")
    assert rollback.exists()
    with closing(sqlite3.connect(rollback)) as conn, conn:
        assert conn.execute("SELECT value FROM preserve_me").fetchone()[0] == "original database"
    with closing(sqlite3.connect(existing)) as conn, conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    # Wrong key and damaged ciphertext must be rejected without creating output.
    wrong_env = env.copy()
    wrong_env["BACKUP_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    wrong_target = td / "wrong-key.db"
    run("scripts/restore_db.py", "--input", backup, "--destination", wrong_target, environment=wrong_env, expect=2)
    assert not wrong_target.exists()

    damaged = td / "damaged.enc"
    damaged.write_bytes(backup.read_bytes()[:-12] + b"damaged-data")
    damaged_target = td / "damaged.db"
    run("scripts/restore_db.py", "--input", damaged, "--destination", damaged_target, expect=2)
    assert not damaged_target.exists()

    # Invalid encryption key is rejected before reading/writing database data.
    invalid_env = env.copy()
    invalid_env["BACKUP_ENCRYPTION_KEY"] = "not-a-fernet-key"
    run(ROOT / "scripts/backup_db.py", "--output", td / "invalid.enc", environment=invalid_env, expect=2)

    print("PASS encrypted snapshot, overwrite protection, restore, integrity/schema validation, rollback retention, wrong-key and corruption rejection")
finally:
    shutil.rmtree(td, ignore_errors=True)
