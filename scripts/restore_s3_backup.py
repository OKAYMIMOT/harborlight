from __future__ import annotations
import argparse, hashlib, logging, os, re, tempfile
from pathlib import Path
import boto3
from botocore.config import Config
from dotenv import load_dotenv
try:
    from scripts.restore_db import restore_backup
    from scripts.pg_restore import restore_pg_backup
except ModuleNotFoundError:
    from restore_db import restore_backup
    from pg_restore import restore_pg_backup
load_dotenv()
LOG=logging.getLogger("harborlight.restore")


def select_latest_backup(client, bucket: str, prefix: str) -> tuple[str, str]:
    """Select the newest valid, versioned Harborlight backup without trusting arbitrary S3 keys."""
    normalized_prefix = prefix.strip("/") + "/"
    expected_key = re.compile(
        re.escape(normalized_prefix) + r"harborlight-\d{8}T\d{12}Z-[0-9a-f]{8}\.enc"
    )
    candidates = []
    paginator = client.get_paginator("list_object_versions")
    for page in paginator.paginate(Bucket=bucket, Prefix=normalized_prefix):
        for item in page.get("Versions", []):
            key = item.get("Key")
            version_id = item.get("VersionId")
            if item.get("IsLatest") is not True:
                continue
            if not isinstance(key, str) or not expected_key.fullmatch(key):
                continue
            if not isinstance(version_id, str) or not version_id or version_id == "null":
                continue
            modified = item.get("LastModified")
            if modified is None:
                continue
            candidates.append((modified, key, version_id))
    if not candidates:
        raise RuntimeError("No valid versioned Harborlight backup found under the configured prefix.")
    _, key, version_id = max(candidates, key=lambda item: item[0])
    return key, version_id
def download_verified(client,bucket,key,destination,version_id=None):
    args={"Bucket":bucket,"Key":key}
    if version_id: args["VersionId"]=version_id
    response=client.get_object(**args)
    if response.get("ServerSideEncryption")!="aws:kms": raise RuntimeError("Refusing restore: object is not SSE-KMS encrypted")
    expected=response.get("Metadata",{}).get("sha256")
    if not expected: raise RuntimeError("Refusing restore: SHA-256 metadata missing")
    digest=hashlib.sha256(); destination.parent.mkdir(parents=True,exist_ok=True)
    body=response["Body"]
    try:
        with destination.open("wb") as out:
            while True:
                chunk=body.read(1024*1024)
                if not chunk: break
                digest.update(chunk); out.write(chunk)
            out.flush(); os.fsync(out.fileno())
        if digest.hexdigest()!=expected:
            raise RuntimeError("Downloaded S3 backup failed SHA-256 integrity verification")
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        body.close()
def main():
    p=argparse.ArgumentParser()
    source=p.add_mutually_exclusive_group(required=True)
    source.add_argument("--key")
    source.add_argument("--latest",action="store_true",help="select the newest valid versioned Harborlight backup")
    p.add_argument("--version-id")
    p.add_argument("--destination",default=os.getenv("DATABASE_PATH","./harborlight.db"))
    p.add_argument("--confirm",action="store_true"); a=p.parse_args()
    logging.basicConfig(level=os.getenv("BACKUP_LOG_LEVEL","INFO"))
    try:
        client=boto3.client("s3",region_name=os.getenv("AWS_REGION"),config=Config(retries={"max_attempts":8,"mode":"standard"}))
        key, version_id = a.key, a.version_id
        if a.latest:
            if version_id:
                raise ValueError("--version-id cannot be combined with --latest.")
            key, version_id = select_latest_backup(
                client,
                os.environ["S3_BACKUP_BUCKET"],
                os.getenv("S3_BACKUP_PREFIX","harborlight/database"),
            )
        with tempfile.TemporaryDirectory(prefix="harborlight-restore-") as tmp:
            encrypted=Path(tmp)/"backup.enc"
            download_verified(client,os.environ["S3_BACKUP_BUCKET"],key,encrypted,version_id)
            db_url=os.getenv("DATABASE_URL","").strip()
            if db_url.startswith(("postgresql://","postgres://")):
                restore_pg_backup(encrypted,db_url,confirm=a.confirm)
            else:
                restore_backup(encrypted,Path(a.destination),confirm=a.confirm)
        LOG.info("RESTORE_SUCCESS key=%s version=%s",key,version_id or "current")
    except Exception:
        LOG.exception("RESTORE_FAILURE"); return 2
    return 0
if __name__=="__main__": raise SystemExit(main())
