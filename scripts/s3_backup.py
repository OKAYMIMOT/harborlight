from __future__ import annotations
import argparse, hashlib, io, logging, os, tempfile
from pathlib import Path
import boto3
from botocore.config import Config
from dotenv import load_dotenv
try:
    from scripts.backup_db import create_backup
except ModuleNotFoundError:
    from backup_db import create_backup
load_dotenv()
LOG=logging.getLogger("harborlight.backup")
def upload_verified(path: Path, client, bucket: str, prefix: str, kms_key_arn: str):
    path=path.expanduser().resolve(strict=True)
    if not path.is_file(): raise ValueError("Backup path must be a regular file")
    if client.get_bucket_versioning(Bucket=bucket).get("Status")!="Enabled":
        raise RuntimeError("S3 bucket versioning must be Enabled")
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    key=f"{prefix.strip('/')}/{path.name}".lstrip("/")
    extra={"ServerSideEncryption":"aws:kms","SSEKMSKeyId":kms_key_arn,
           "Metadata":{"sha256":digest,"backup-format":"harborlight-fernet-v1"}}
    LOG.info("Starting encrypted backup upload bucket=%s key=%s bytes=%d",bucket,key,path.stat().st_size)
    client.upload_file(str(path),bucket,key,ExtraArgs=extra)
    head=client.head_object(Bucket=bucket,Key=key)
    if head.get("ServerSideEncryption")!="aws:kms": raise RuntimeError("S3 object is not SSE-KMS encrypted")
    if head.get("SSEKMSKeyId")!=kms_key_arn: raise RuntimeError("S3 object uses unexpected KMS key")
    if head.get("Metadata",{}).get("sha256")!=digest: raise RuntimeError("S3 metadata checksum mismatch")
    remote=io.BytesIO()
    client.download_fileobj(bucket,key,remote,ExtraArgs={})
    if hashlib.sha256(remote.getvalue()).hexdigest()!=digest: raise RuntimeError("S3 read-back integrity verification failed")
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
        if a.output:
            path=Path(a.output)
            if not path.exists(): create_backup(Path(os.environ["DATABASE_PATH"]),path)
            upload_verified(path,client,bucket,prefix,kms)
        else:
            with tempfile.TemporaryDirectory(prefix="harborlight-backup-") as tmp:
                path=Path(tmp)/"harborlight.enc"
                create_backup(Path(os.environ["DATABASE_PATH"]),path)
                upload_verified(path,client,bucket,prefix,kms)
    except Exception:
        LOG.exception("BACKUP_FAILURE"); return 2
    return 0
if __name__=="__main__": raise SystemExit(main())
