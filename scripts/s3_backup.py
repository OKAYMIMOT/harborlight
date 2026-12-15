from __future__ import annotations
import argparse, base64, hashlib, hmac, json, logging, os, sqlite3, tempfile, uuid
from datetime import datetime, timezone
from pathlib import Path
import boto3
from botocore.config import Config
from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv
try:
    from scripts.backup_db import create_backup
    from scripts.pg_backup import create_pg_backup
except ModuleNotFoundError:
    from backup_db import create_backup
    from pg_backup import create_pg_backup
load_dotenv()
LOG=logging.getLogger("harborlight.backup")
def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
def validate_encrypted_backup(path: Path):
    key=os.getenv("BACKUP_ENCRYPTION_KEY","").strip().encode("ascii","ignore")
    if not key:
        raise ValueError("BACKUP_ENCRYPTION_KEY is required to verify an upload.")
    try:
        decrypted=Fernet(key).decrypt(path.read_bytes())
    except (InvalidToken,ValueError,TypeError):
        raise ValueError("Refusing S3 upload: file is not a valid Fernet-encrypted Harborlight backup.") from None
    sqlite_magic=b"HARBORLIGHT-SQLITE-BACKUP-V1\n"
    if decrypted.startswith(sqlite_magic):
        try:
            metadata_bytes,database_bytes=decrypted[len(sqlite_magic):].split(b"\n",1)
            metadata=json.loads(metadata_bytes.decode("utf-8"))
        except (ValueError,UnicodeDecodeError,json.JSONDecodeError):
            raise ValueError("Refusing S3 upload: SQLite backup metadata is malformed.") from None
        if metadata.get("format")!="harborlight-sqlite-backup" or metadata.get("version")!=1:
            raise ValueError("Refusing S3 upload: unsupported SQLite backup format.")
        if metadata.get("database_bytes")!=len(database_bytes):
            raise ValueError("Refusing S3 upload: SQLite backup size check failed.")
        digest=hashlib.sha256(database_bytes).hexdigest()
        if not hmac.compare_digest(digest,str(metadata.get("database_sha256",""))):
            raise ValueError("Refusing S3 upload: SQLite backup checksum failed.")
        raw=database_bytes
        backup_format="sqlite"
    elif decrypted.startswith(b"SQLite format 3\x00"):
        raw=decrypted
        backup_format="sqlite-legacy"
    else:
        try:
            envelope=json.loads(decrypted.decode("utf-8"))
            raw=base64.b64decode(envelope["payload_b64"],validate=True)
        except (ValueError,KeyError,UnicodeDecodeError,json.JSONDecodeError):
            raise ValueError("Refusing S3 upload: encrypted payload is not a supported Harborlight backup.") from None
        if envelope.get("format")!="harborlight-pg-backup" or envelope.get("version")!=1 or not raw.startswith(b"PGDMP"):
            raise ValueError("Refusing S3 upload: unsupported PostgreSQL backup format.")
        digest=hashlib.sha256(raw).hexdigest()
        if not hmac.compare_digest(digest,str(envelope.get("sha256",""))):
            raise ValueError("Refusing S3 upload: PostgreSQL backup checksum failed.")
        backup_format="postgresql"
    if backup_format.startswith("sqlite"):
        with tempfile.TemporaryDirectory(prefix="harborlight-s3-verify-") as tmp:
            sqlite_path=Path(tmp)/"backup.sqlite"
            sqlite_path.write_bytes(raw)
            db=sqlite3.connect(sqlite_path)
            try:
                check=db.execute("PRAGMA integrity_check").fetchone()
                if not check or check[0]!="ok":
                    raise ValueError("Refusing S3 upload: SQLite integrity check failed.")
                tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                required={"organizations","requests","inventory","movements","people","shifts","donors","messages","users","sessions","audit_log"}
                missing=required-tables
                if missing:
                    raise ValueError("Refusing S3 upload: SQLite schema is incomplete; missing "+", ".join(sorted(missing)))
            finally:
                db.close()
    return {"format":backup_format,"decrypted_bytes":len(raw)}

def upload_verified(path: Path, client, bucket: str, prefix: str, kms_key_arn: str):
    path=path.expanduser().resolve(strict=True)
    if not path.is_file(): raise ValueError("Backup path must be a regular file")
    if client.get_bucket_versioning(Bucket=bucket).get("Status")!="Enabled":
        raise RuntimeError("S3 bucket versioning must be Enabled")
    validation=validate_encrypted_backup(path)
    LOG.info("Validated encrypted backup format=%s bytes=%d",validation["format"],validation["decrypted_bytes"])
    digest=file_sha256(path)
    key=f"{prefix.strip('/')}/{path.name}".lstrip("/")
    extra={"ServerSideEncryption":"aws:kms","SSEKMSKeyId":kms_key_arn,
           "Metadata":{"sha256":digest,"backup-format":"harborlight-fernet-v1"}}
    LOG.info("Starting encrypted backup upload bucket=%s key=%s bytes=%d",bucket,key,path.stat().st_size)
    client.upload_file(str(path),bucket,key,ExtraArgs=extra)
    head=client.head_object(Bucket=bucket,Key=key)
    if head.get("ServerSideEncryption")!="aws:kms": raise RuntimeError("S3 object is not SSE-KMS encrypted")
    if head.get("SSEKMSKeyId")!=kms_key_arn: raise RuntimeError("S3 object uses unexpected KMS key")
    if head.get("Metadata",{}).get("sha256")!=digest: raise RuntimeError("S3 metadata checksum mismatch")
    with tempfile.TemporaryFile(mode="w+b") as remote:
        client.download_fileobj(bucket,key,remote,ExtraArgs={})
        remote.seek(0)
        remote_digest=hashlib.file_digest(remote,"sha256").hexdigest()
    if remote_digest!=digest: raise RuntimeError("S3 read-back integrity verification failed")
    version=head.get("VersionId")
    if not version or version=="null": raise RuntimeError("S3 version ID missing; versioning is not active")
    LOG.info("BACKUP_SUCCESS bucket=%s key=%s version=%s sha256=%s",bucket,key,version,digest)
    return {"bucket":bucket,"key":key,"version_id":version,"sha256":digest,"bytes":path.stat().st_size}
def main():
    p=argparse.ArgumentParser(); p.add_argument("--output"); a=p.parse_args()
    logging.basicConfig(level=os.getenv("BACKUP_LOG_LEVEL","INFO"))
    try:
        bucket=os.environ["S3_BACKUP_BUCKET"]; region=os.environ["AWS_REGION"]
        kms=os.environ["S3_BACKUP_KMS_KEY_ARN"]; prefix=os.getenv("S3_BACKUP_PREFIX","harborlight/database")
        client=boto3.client("s3",region_name=region,config=Config(retries={"max_attempts":8,"mode":"standard"}))
        backup_db_url=os.getenv("BACKUP_DATABASE_URL","").strip()
        app_db_url=os.getenv("DATABASE_URL","").strip()
        db_url=backup_db_url or app_db_url
        if db_url and not db_url.startswith(("postgresql://","postgres://")):
            variable = "BACKUP_DATABASE_URL" if backup_db_url else "DATABASE_URL"
            raise ValueError(f"{variable} must be a PostgreSQL connection string; use DATABASE_PATH for SQLite backups.")
        def _run_backup(target: Path):
            if db_url:
                create_pg_backup(db_url,target)
            else:
                create_backup(Path(os.environ["DATABASE_PATH"]),target)
        if a.output:
            path=Path(a.output)
            if not path.exists(): _run_backup(path)
            upload_verified(path,client,bucket,prefix,kms)
        else:
            with tempfile.TemporaryDirectory(prefix="harborlight-backup-") as tmp:
                stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                path=Path(tmp)/f"harborlight-{stamp}-{uuid.uuid4().hex[:8]}.enc"
                _run_backup(path)
                upload_verified(path,client,bucket,prefix,kms)
    except Exception:
        LOG.exception("BACKUP_FAILURE"); return 2
    return 0
if __name__=="__main__": raise SystemExit(main())
