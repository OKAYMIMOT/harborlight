"""Create a Fernet-encrypted, checksum-verified PostgreSQL backup of Harborlight.

Required environment:
  DATABASE_URL              PostgreSQL connection URL
  BACKUP_ENCRYPTION_KEY     Fernet key; keep it separate from backup files

Example:
  python scripts/backup_postgres.py --output backups/harborlight-pg.enc
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet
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


def create_postgres_backup(database_url: str, destination: Path, overwrite: bool = False) -> None:
    key = encryption_key()
    db_url = normalize_postgres_url(database_url)
    if not db_url.startswith("postgresql://"):
        raise ValueError("DATABASE_URL must be a postgresql:// or postgres:// URL.")

    destination = destination.expanduser().resolve()
    if destination.exists() and not overwrite:
        raise FileExistsError(f"Backup already exists: {destination}. Use --overwrite to replace it.")
    destination.parent.mkdir(parents=True, exist_ok=True)

    dump_fd, dump_tmp_name = tempfile.mkstemp(prefix=".harborlight-pg-", suffix=".dump", dir=destination.parent)
    os.close(dump_fd)
    out_tmp_name = None
    try:
        result = subprocess.run(
            ["pg_dump", "--format=custom", "--no-owner", "--no-privileges", f"--file={dump_tmp_name}", db_url],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"pg_dump failed: {result.stderr.strip() or result.stdout.strip()}")

        dump_bytes = Path(dump_tmp_name).read_bytes()
        if not dump_bytes:
            raise RuntimeError("pg_dump produced an empty backup file.")

        metadata = {
            "format": "harborlight-pg-backup",
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "dump_bytes": len(dump_bytes),
            "dump_sha256": hashlib.sha256(dump_bytes).hexdigest(),
        }
        payload = MAGIC + json.dumps(metadata, separators=(",", ":")).encode("utf-8") + b"\n" + dump_bytes
        encrypted = Fernet(key).encrypt(payload)

        out_fd, out_tmp_name = tempfile.mkstemp(prefix=".harborlight-pg-enc-", suffix=".tmp", dir=destination.parent)
        os.close(out_fd)
        Path(out_tmp_name).write_bytes(encrypted)
        os.replace(out_tmp_name, destination)
        out_tmp_name = None
    finally:
        for tmp in (dump_tmp_name, out_tmp_name):
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an encrypted PostgreSQL backup of Harborlight.")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--output", required=True, help="Output encrypted backup file path")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing backup file")
    args = parser.parse_args()

    if not args.database_url:
        raise ValueError("DATABASE_URL is required (via env or --database-url).")
    create_postgres_backup(args.database_url, Path(args.output), overwrite=args.overwrite)
    print(f"Encrypted PostgreSQL backup written to {Path(args.output).resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
