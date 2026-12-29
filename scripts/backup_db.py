"""Create an encrypted, consistent SQLite backup of Harborlight.

Required environment:
  DATABASE_PATH             SQLite database path (default ./harborlight.db)
  BACKUP_ENCRYPTION_KEY     Fernet key; keep it separate from backup files

Generate a key:
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Example:
  python scripts/backup_db.py --output backups/harborlight-2026-12-04.enc
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

load_dotenv()

MAGIC = b"HARBORLIGHT-SQLITE-BACKUP-V1\n"
REQUIRED_TABLES = {
    "organizations", "requests", "inventory", "movements", "people", "shifts",
    "donors", "messages", "users", "sessions", "audit_log",
}


def encryption_key() -> bytes:
    value = os.getenv("BACKUP_ENCRYPTION_KEY", "").strip().encode("ascii", "ignore")
    if not value:
        raise ValueError("BACKUP_ENCRYPTION_KEY is required.")
    try:
        Fernet(value)
    except (ValueError, TypeError):
        raise ValueError("BACKUP_ENCRYPTION_KEY is not a valid Fernet key.") from None
    return value


def validate_database(path: Path) -> None:
    with contextlib.closing(sqlite3.connect(path, timeout=30)) as db:
        result = db.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed: {result[0] if result else 'no result'}")
        tables = {
            row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        missing = REQUIRED_TABLES - tables
        if missing:
            raise RuntimeError("Database schema is incomplete; missing: " + ", ".join(sorted(missing)))


def create_backup(source: Path, destination: Path, overwrite: bool = False) -> None:
    key = encryption_key()
    source = source.expanduser().resolve(strict=True)
    destination = destination.expanduser().resolve()
    if not source.is_file():
        raise ValueError(f"Database path is not a regular file: {source}")
    if source == destination:
        raise ValueError("Backup output must not be the live database path.")
    if destination.exists() and not overwrite:
        raise FileExistsError(f"Backup already exists: {destination}. Use --overwrite to replace it.")
    destination.parent.mkdir(parents=True, exist_ok=True)

    db_fd, db_tmp_name = tempfile.mkstemp(prefix=".harborlight-db-", suffix=".sqlite", dir=destination.parent)
    os.close(db_fd)
    out_tmp_name = None
    try:
        # SQLite's online backup API captures a consistent snapshot, including
        # committed transactions held in the WAL, without copying live DB files.
        # Retry briefly on OperationalError (e.g. Windows WAL/SHM lock release
        # immediately after an abrupt server shutdown or power loss).
        last_err: Exception | None = None
        for attempt in range(4):
            try:
                use_ro = attempt == 0
                conn_arg = source.as_uri() + "?mode=ro" if use_ro else str(source)
                with contextlib.closing(sqlite3.connect(conn_arg, uri=use_ro, timeout=30)) as src:
                    with contextlib.closing(sqlite3.connect(db_tmp_name, timeout=30)) as target:
                        src.backup(target, pages=256, sleep=0.05)
                        target.commit()
                last_err = None
                break
            except sqlite3.OperationalError as exc:
                last_err = exc
                if attempt < 3:
                    import time
                    time.sleep(0.25 * (attempt + 1))
        if last_err is not None:
            raise last_err

        validate_database(Path(db_tmp_name))
        database_bytes = Path(db_tmp_name).read_bytes()
        metadata = {
            "format": "harborlight-sqlite-backup",
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "database_sha256": hashlib.sha256(database_bytes).hexdigest(),
            "database_bytes": len(database_bytes),
        }
        payload = MAGIC + json.dumps(metadata, sort_keys=True).encode("utf-8") + b"\n" + database_bytes
        encrypted = Fernet(key).encrypt(payload)

        out_fd, out_tmp_name = tempfile.mkstemp(prefix=".harborlight-encrypted-", suffix=".tmp", dir=destination.parent)
        with os.fdopen(out_fd, "wb") as output:
            output.write(encrypted)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(out_tmp_name, 0o600)
        if overwrite:
            os.replace(out_tmp_name, destination)
        else:
            if destination.exists():
                raise FileExistsError(f"Backup destination already exists: {destination}")
            # link() publishes the completed temp file atomically and fails if
            # another process has already created the destination (no clobber).
            # On Windows NTFS, hardlinking a 0o600 temp file can raise WinError 5;
            # fall back to os.replace() after verifying the destination does not exist.
            try:
                os.link(out_tmp_name, destination)
                os.unlink(out_tmp_name)
            except PermissionError:
                if os.name != "nt" or destination.exists():
                    raise
                os.replace(out_tmp_name, destination)
        out_tmp_name = None
        # Persist the directory entry where the platform supports directory fsync.
        try:
            dir_fd = os.open(destination.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
        print(f"Encrypted backup created: {destination}")
        print(f"Created (UTC): {metadata['created_at']}")
        print(f"Database size: {metadata['database_bytes']} bytes")
        print(f"Encrypted file size: {destination.stat().st_size} bytes")
    finally:
        Path(db_tmp_name).unlink(missing_ok=True)
        if out_tmp_name:
            Path(out_tmp_name).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="Destination .enc file")
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing backup file")
    args = parser.parse_args()
    source = Path(os.getenv("DATABASE_PATH", "./harborlight.db"))
    try:
        create_backup(source, Path(args.output), overwrite=args.overwrite)
    except (ValueError, FileExistsError, OSError, sqlite3.Error, RuntimeError, InvalidToken) as exc:
        parser.exit(2, f"Backup failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
