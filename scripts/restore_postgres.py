"""Restore a Fernet-encrypted Harborlight PostgreSQL backup safely.

Example:
  python scripts/restore_postgres.py --input backups/harborlight-pg.enc --database-url postgresql://... --confirm
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import subprocess
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

load_dotenv()

MAGIC = b"HARBORLIGHT-PG-BACKUP-V1\n"


def encryption_key() -> bytes:
    value = os.getenv("BACKUP_ENCRYPTION_KEY", "").strip().encode("ascii", "ignore")
    if not value:
        raise ValueError("BACKUP_ENCRYPTION_KEY is required.")
    try:
        Fernet(value)
    except (ValueError, TypeError):
        raise ValueError("BACKUP_ENCRYPTION_KEY is not a valid Fernet key.") from None
    return value


def normalize_postgres_url(url: str) -> str:
    value = url.strip()
    if value.startswith("postgres://"):
        return "postgresql://" + value[len("postgres://"):]
    return value


def read_postgres_backup(path: Path, key: bytes) -> bytes:
    try:
        encrypted = path.read_bytes()
        decrypted = Fernet(key).decrypt(encrypted)
    except (InvalidToken, ValueError):
        raise ValueError("Backup decryption failed: incorrect key or damaged file.") from None
    if not decrypted.startswith(MAGIC):
        raise ValueError("Unsupported PostgreSQL backup header.")
    try:
        metadata_bytes, dump_bytes = decrypted[len(MAGIC):].split(b"\n", 1)
        metadata = json.loads(metadata_bytes.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Backup metadata is malformed.") from None
    if metadata.get("format") != "harborlight-pg-backup" or metadata.get("version") != 1:
        raise ValueError("Unsupported Harborlight PostgreSQL backup format/version.")
    if metadata.get("dump_bytes") != len(dump_bytes):
        raise ValueError("Backup size validation failed.")
    digest = hashlib.sha256(dump_bytes).hexdigest()
    if not hmac.compare_digest(digest, str(metadata.get("dump_sha256", ""))):
        raise ValueError("Backup checksum validation failed.")
    return dump_bytes


def restore_postgres_backup(source: Path, database_url: str, confirm: bool = False) -> None:
    if not confirm:
        raise RuntimeError("Refusing to restore PostgreSQL database without --confirm.")
    key = encryption_key()
    db_url = normalize_postgres_url(database_url)
    if not db_url.startswith("postgresql://"):
        raise ValueError("DATABASE_URL must be a postgresql:// or postgres:// URL.")

    source = source.expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError(f"Backup path is not a regular file: {source}")

    dump_bytes = read_postgres_backup(source, key)
    dump_fd, dump_tmp_name = tempfile.mkstemp(prefix=".harborlight-pg-restore-", suffix=".dump", dir=source.parent)
    os.close(dump_fd)
    try:
        Path(dump_tmp_name).write_bytes(dump_bytes)
        result = subprocess.run(
            ["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges", f"--dbname={db_url}", dump_tmp_name],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"pg_restore failed: {result.stderr.strip() or result.stdout.strip()}")
    finally:
        if os.path.exists(dump_tmp_name):
            os.unlink(dump_tmp_name)


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore an encrypted PostgreSQL backup of Harborlight.")
    parser.add_argument("--input", required=True, help="Encrypted backup file path")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--confirm", action="store_true", help="Confirm overwriting the target database")
    args = parser.parse_args()

    if not args.database_url:
        raise ValueError("DATABASE_URL is required (via env or --database-url).")
    restore_postgres_backup(Path(args.input), args.database_url, confirm=args.confirm)
    print(f"PostgreSQL database restored from {Path(args.input).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
