from __future__ import annotations
import argparse, hashlib, logging, os, tempfile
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
    p=argparse.ArgumentParser(); p.add_argument("--key",required=True); p.add_argument("--version-id")
    p.add_argument("--destination",default=os.getenv("DATABASE_PATH","./harborlight.db"))
    p.add_argument("--confirm",action="store_true"); a=p.parse_args()
    logging.basicConfig(level=os.getenv("BACKUP_LOG_LEVEL","INFO"))
    try:
        client=boto3.client("s3",region_name=os.getenv("AWS_REGION"),config=Config(retries={"max_attempts":8,"mode":"standard"}))
        with tempfile.TemporaryDirectory(prefix="harborlight-restore-") as tmp:
            encrypted=Path(tmp)/"backup.enc"
            download_verified(client,os.environ["S3_BACKUP_BUCKET"],a.key,encrypted,a.version_id)
            db_url=os.getenv("DATABASE_URL","").strip()
            if db_url.startswith(("postgresql://","postgres://")):
                restore_pg_backup(encrypted,db_url,confirm=a.confirm)
            else:
                restore_backup(encrypted,Path(a.destination),confirm=a.confirm)
        LOG.info("RESTORE_SUCCESS key=%s version=%s",a.key,a.version_id or "current")
    except Exception:
        LOG.exception("RESTORE_FAILURE"); return 2
    return 0
if __name__=="__main__": raise SystemExit(main())
