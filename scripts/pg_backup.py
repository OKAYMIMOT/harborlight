"""Create an encrypted, consistent PostgreSQL backup of Harborlight.

Environment:
  BACKUP_DATABASE_URL       PostgreSQL backup-role connection string (preferred)
  DATABASE_URL              Application PostgreSQL connection string (fallback)
  BACKUP_ENCRYPTION_KEY     Fernet key; keep it separate from backup files

Usage:
  python scripts/pg_backup.py --output backups/harborlight-pg-2026-12-04.enc
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet


def get_fernet_key() -> bytes:
    key = os.environ.get("BACKUP_ENCRYPTION_KEY", "").strip()
    if not key:
        raise ValueError("BACKUP_ENCRYPTION_KEY must be set.")
    Fernet(key.encode("utf-8"))
    return key.encode("utf-8")


def create_pg_backup(
    database_url: str,
    destination: Path,
    overwrite: bool = False,
    pg_dump_bin: str = "pg_dump",
) -> None:
    if not database_url:
        raise ValueError("DATABASE_URL must be set.")
    if destination.exists() and not overwrite:
        raise FileExistsError(f"Backup already exists: {destination} (pass --overwrite to replace)")

    key = get_fernet_key()
    fernet = Fernet(key)
    destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="harborlight-pg-backup-") as tmp:
        dump_path = Path(tmp) / "harborlight.dump"
        result = subprocess.run(
            [
                pg_dump_bin,
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--file",
                str(dump_path),
                database_url,
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {result.stderr.strip() or result.stdout.strip()}")

        raw_bytes = dump_path.read_bytes()
        envelope = {
            "format": "harborlight-pg-backup",
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "payload_b64": base64.b64encode(raw_bytes).decode("ascii"),
        }
        encrypted = fernet.encrypt(json.dumps(envelope).encode("utf-8"))

        tmp_out = destination.with_suffix(destination.suffix + ".tmp")
        tmp_out.write_bytes(encrypted)
        tmp_out.replace(destination)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an encrypted PostgreSQL backup.")
    parser.add_argument("--output", required=True, help="Output .enc backup file path")
    parser.add_argument("--database-url", default=os.environ.get("BACKUP_DATABASE_URL", os.environ.get("DATABASE_URL", "")), help="PostgreSQL backup-role URL (defaults to BACKUP_DATABASE_URL, then DATABASE_URL)")
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing backup file")
    args = parser.parse_args()

    create_pg_backup(args.database_url, Path(args.output), overwrite=args.overwrite)
    print(f"Encrypted PostgreSQL backup created: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
