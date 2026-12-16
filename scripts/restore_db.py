"""Restore a Fernet-encrypted Harborlight SQLite backup safely.

Example:
  python scripts/restore_db.py --input backups/harborlight.enc --destination ./harborlight.db --confirm

An existing destination is never replaced without --confirm. Before replacement,
it is moved to <destination>.pre-restore and retained as a rollback copy.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

load_dotenv()

MAGIC = b"HARBORLIGHT-SQLITE-BACKUP-V1\n"
REQUIRED_TABLES = {
    "organizations", "requests", "inventory", "movements", "people", "shifts",
    "donors", "messages", "users", "sessions", "audit_log",
}


def read_backup(path: Path, key: bytes) -> bytes:
    try:
        encrypted = path.read_bytes()
        decrypted = Fernet(key).decrypt(encrypted)
    except (InvalidToken, ValueError):
        raise ValueError("Backup decryption failed: incorrect key or damaged file.") from None
    if decrypted.startswith(MAGIC):
        try:
            metadata_bytes, database_bytes = decrypted[len(MAGIC):].split(b"\n", 1)
            metadata = json.loads(metadata_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Backup metadata is malformed.") from None
        if metadata.get("format") != "harborlight-sqlite-backup" or metadata.get("version") != 1:
            raise ValueError("Unsupported Harborlight backup format/version.")
        if metadata.get("database_bytes") != len(database_bytes):
            raise ValueError("Backup size validation failed.")
        digest = hashlib.sha256(database_bytes).hexdigest()
        if not hmac.compare_digest(digest, str(metadata.get("database_sha256", ""))):
            raise ValueError("Backup checksum validation failed.")
        return database_bytes
    # Backward compatibility with earlier Fernet-encrypted raw SQLite backups.
    return decrypted


def validate_database(path: Path) -> None:
    try:
        with contextlib.closing(sqlite3.connect(path, timeout=30)) as db:
            result = db.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise ValueError("SQLite integrity check failed.")
            tables = {
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            missing = REQUIRED_TABLES - tables
            if missing:
                raise ValueError("Backup schema validation failed; missing: " + ", ".join(sorted(missing)))
    except sqlite3.DatabaseError:
        raise ValueError("Decrypted file is not a valid SQLite database.") from None


def restore_backup(source: Path, destination: Path, confirm: bool = False) -> None:
    key = os.getenv("BACKUP_ENCRYPTION_KEY", "").strip().encode("ascii", "ignore")
    if not key:
        raise ValueError("BACKUP_ENCRYPTION_KEY is required.")
    try:
        Fernet(key)
    except (ValueError, TypeError):
        raise ValueError("BACKUP_ENCRYPTION_KEY is not a valid Fernet key.") from None

    source = source.expanduser().resolve(strict=True)
    destination = destination.expanduser().resolve()
    if not source.is_file():
        raise ValueError(f"Backup path is not a regular file: {source}")
    if source == destination:
        raise ValueError("Restore input and destination must be different files.")
    if destination.exists() and not confirm:
        raise FileExistsError("Destination exists; pass --confirm after taking a current backup.")

    database_bytes = read_backup(source, key)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".harborlight-restore-", suffix=".sqlite", dir=destination.parent)
    rollback = destination.with_name(destination.name + ".pre-restore")
    moved_original = False
    try:
        with os.fdopen(fd, "wb") as restored:
            restored.write(database_bytes)
            restored.flush()
            os.fsync(restored.fileno())
        validate_database(Path(temp_name))
        os.chmod(temp_name, 0o600)

        # Refuse to overwrite a previous rollback copy. Never silently discard it.
        if destination.exists():
            if rollback.exists():
                raise FileExistsError(f"Rollback file already exists: {rollback}; preserve or move it before restoring.")
            os.replace(destination, rollback)
            moved_original = True
        try:
            os.replace(temp_name, destination)
        except Exception:
            if moved_original and not destination.exists():
                os.replace(rollback, destination)
                moved_original = False
            raise
        try:
            dir_fd = os.open(destination.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
        print(f"Validated encrypted backup restored to: {destination}")
        if moved_original:
            print(f"Previous database retained at: {rollback}")
    finally:
        Path(temp_name).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Encrypted .enc backup file")
    parser.add_argument("--destination", default=os.getenv("DATABASE_PATH", "./harborlight.db"))
    parser.add_argument("--confirm", action="store_true", help="Allow replacement of an existing destination")
    args = parser.parse_args()
    try:
        restore_backup(Path(args.input), Path(args.destination), confirm=args.confirm)
    except (ValueError, FileExistsError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"Restore failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
