"""Restore a Fernet-encrypted Harborlight PostgreSQL backup safely.

Usage:
  python scripts/pg_restore.py --input backups/harborlight-pg.enc --confirm
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


def get_fernet_key() -> bytes:
    key = os.environ.get("BACKUP_ENCRYPTION_KEY", "").strip()
    if not key:
        raise ValueError("BACKUP_ENCRYPTION_KEY must be set.")
    Fernet(key.encode("utf-8"))
    return key.encode("utf-8")


def read_pg_backup(source: Path, key: bytes) -> bytes:
    if not source.exists():
        raise FileNotFoundError(f"Backup file not found: {source}")
    fernet = Fernet(key)
    try:
        decrypted = fernet.decrypt(source.read_bytes())
    except InvalidToken as exc:
        raise ValueError("Backup decryption failed: invalid key or corrupted ciphertext.") from exc

    envelope = json.loads(decrypted.decode("utf-8"))
    if envelope.get("format") != "harborlight-pg-backup" or envelope.get("version") != 1:
        raise ValueError("Unsupported Harborlight PostgreSQL backup format/version.")

    raw_bytes = base64.b64decode(envelope["payload_b64"])
    expected_sha = envelope.get("sha256", "")
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if not expected_sha or actual_sha != expected_sha:
        raise ValueError("Backup SHA-256 checksum verification failed.")
    return raw_bytes


def restore_pg_backup(
    source: Path,
    database_url: str,
    confirm: bool = False,
    pg_restore_bin: str = "pg_restore",
) -> None:
    if not confirm:
        raise RuntimeError("Restore aborted: pass --confirm after taking a current backup.")
    if not database_url:
        raise ValueError("DATABASE_URL must be set.")

    key = get_fernet_key()
    raw_bytes = read_pg_backup(source, key)

    with tempfile.TemporaryDirectory(prefix="harborlight-pg-restore-") as tmp:
        dump_path = Path(tmp) / "harborlight.dump"
        dump_path.write_bytes(raw_bytes)
        result = subprocess.run(
            [
                pg_restore_bin,
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-acl",
                "--dbname",
                database_url,
                str(dump_path),
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"pg_restore failed: {result.stderr.strip() or result.stdout.strip()}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore an encrypted PostgreSQL backup.")
    parser.add_argument("--input", required=True, help="Encrypted .enc backup file")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""), help="PostgreSQL URL")
    parser.add_argument("--confirm", action="store_true", help="Confirm overwriting target database")
    args = parser.parse_args()

    restore_pg_backup(Path(args.input), args.database_url, confirm=args.confirm)
    print(f"Validated encrypted PostgreSQL backup restored from: {args.input}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
