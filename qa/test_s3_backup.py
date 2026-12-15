import base64, hashlib, io, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
from cryptography.fernet import Fernet
from scripts.s3_backup import upload_verified, main as run_s3_backup
from scripts.restore_s3_backup import download_verified

class S3Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
  self.old_key=os.environ.get("BACKUP_ENCRYPTION_KEY")
  self.key=Fernet.generate_key()
  os.environ["BACKUP_ENCRYPTION_KEY"]=self.key.decode()
  self.addCleanup(self.restore_key)
  raw=b"PGDMP"+b"fictional custom-format backup payload"
  envelope={"format":"harborlight-pg-backup","version":1,"sha256":hashlib.sha256(raw).hexdigest(),"payload_b64":base64.b64encode(raw).decode("ascii")}
  self.file=Path(self.tmp.name)/"b.enc"
  self.file.write_bytes(Fernet(self.key).encrypt(json.dumps(envelope).encode()))
  self.digest=hashlib.sha256(self.file.read_bytes()).hexdigest()
 def restore_key(self):
  if self.old_key is None:os.environ.pop("BACKUP_ENCRYPTION_KEY",None)
  else:os.environ["BACKUP_ENCRYPTION_KEY"]=self.old_key
 def client(self):
  c=Mock(); c.get_bucket_versioning.return_value={"Status":"Enabled"}
  c.head_object.return_value={"ServerSideEncryption":"aws:kms","SSEKMSKeyId":"kms-arn","Metadata":{"sha256":self.digest},"VersionId":"v1"}
  c.download_fileobj.side_effect=lambda b,k,f,ExtraArgs=None:f.write(self.file.read_bytes())
  return c
 def test_upload_verified(self):
  c=self.client(); result=upload_verified(self.file,c,"private","harborlight/database","kms-arn")
  self.assertEqual(result["version_id"],"v1")
  self.assertEqual(c.upload_file.call_args.kwargs["ExtraArgs"]["ServerSideEncryption"],"aws:kms")
 def test_valid_encrypted_sqlite_backup_is_accepted(self):
  import sqlite3
  database=Path(self.tmp.name)/"fixture.sqlite"
  required=("organizations","requests","inventory","movements","people","shifts","donors","messages","users","sessions","audit_log")
  db=sqlite3.connect(database)
  try:
   for table in required:db.execute(f"CREATE TABLE {table}(id INTEGER PRIMARY KEY)")
   db.commit()
  finally:
   db.close()
  raw=database.read_bytes()
  metadata={"format":"harborlight-sqlite-backup","version":1,"database_sha256":hashlib.sha256(raw).hexdigest(),"database_bytes":len(raw)}
  payload=b"HARBORLIGHT-SQLITE-BACKUP-V1\n"+json.dumps(metadata,sort_keys=True).encode()+b"\n"+raw
  self.file.write_bytes(Fernet(self.key).encrypt(payload))
  self.digest=hashlib.sha256(self.file.read_bytes()).hexdigest()
  result=upload_verified(self.file,self.client(),"private","harborlight/database","kms-arn")
  self.assertEqual(result["version_id"],"v1")
 def test_plaintext_or_invalid_payload_is_rejected_before_upload(self):
  self.file.write_bytes(b"plaintext beneficiary database")
  c=self.client()
  with self.assertRaisesRegex(ValueError,"Fernet-encrypted"):
   upload_verified(self.file,c,"private","harborlight/database","kms-arn")
  c.upload_file.assert_not_called()
 def test_wrong_fernet_key_is_rejected(self):
  os.environ["BACKUP_ENCRYPTION_KEY"]=Fernet.generate_key().decode()
  with self.assertRaisesRegex(ValueError,"Fernet-encrypted"):
   upload_verified(self.file,self.client(),"private","harborlight/database","kms-arn")
 def test_failed_or_interrupted_upload_propagates(self):
  c=self.client(); c.upload_file.side_effect=TimeoutError("simulated interrupted multipart transfer")
  with self.assertRaises(TimeoutError): upload_verified(self.file,c,"private","harborlight/database","kms-arn")
 def test_versioning_required(self):
  c=self.client(); c.get_bucket_versioning.return_value={}
  with self.assertRaises(RuntimeError): upload_verified(self.file,c,"private","prefix","kms-arn")
  c.upload_file.assert_not_called()
 def test_corrupt_readback_rejected(self):
  c=self.client(); c.download_fileobj.side_effect=lambda b,k,f,ExtraArgs=None:f.write(b"bad")
  with self.assertRaisesRegex(RuntimeError,"read-back"): upload_verified(self.file,c,"private","prefix","kms-arn")
 def test_wrong_kms_rejected(self):
  c=self.client(); c.head_object.return_value["SSEKMSKeyId"]="other"
  with self.assertRaisesRegex(RuntimeError,"KMS"): upload_verified(self.file,c,"private","prefix","kms-arn")
 def test_restore_version_checksum(self):
  c=Mock(); body=io.BytesIO(self.file.read_bytes())
  c.get_object.return_value={"ServerSideEncryption":"aws:kms","Metadata":{"sha256":self.digest},"Body":body}
  dest=Path(self.tmp.name)/"restore.enc"; download_verified(c,"private","key",dest,"v1")
  self.assertEqual(dest.read_bytes(),self.file.read_bytes()); self.assertTrue(body.closed)
  c.get_object.assert_called_once_with(Bucket="private",Key="key",VersionId="v1")
 def test_corrupt_restore_deleted(self):
  c=Mock(); c.get_object.return_value={"ServerSideEncryption":"aws:kms","Metadata":{"sha256":self.digest},"Body":io.BytesIO(b"bad")}
  dest=Path(self.tmp.name)/"bad.enc"
  with self.assertRaisesRegex(RuntimeError,"SHA-256"): download_verified(c,"private","key",dest)
  self.assertFalse(dest.exists())
 def test_interrupted_restore_removes_partial_file(self):
  class BrokenBody:
   def read(self,size): raise OSError("simulated interrupted download")
   def close(self): self.closed=True
  body=BrokenBody(); c=Mock()
  c.get_object.return_value={"ServerSideEncryption":"aws:kms","Metadata":{"sha256":self.digest},"Body":body}
  dest=Path(self.tmp.name)/"partial.enc"
  with self.assertRaisesRegex(OSError,"interrupted"): download_verified(c,"private","key",dest)
  self.assertFalse(dest.exists()); self.assertTrue(body.closed)
 def test_restore_requires_kms_and_checksum(self):
  c=Mock(); c.get_object.return_value={"ServerSideEncryption":"AES256","Metadata":{},"Body":io.BytesIO(b"x")}
  with self.assertRaises(RuntimeError): download_verified(c,"private","key",Path(self.tmp.name)/"x")


 def test_s3_backup_prefers_dedicated_backup_database_url(self):
  env={
   "BACKUP_DATABASE_URL":"postgresql://backup-role:secret@db.example.test/harborlight",
   "DATABASE_URL":"postgresql://runtime-role:other@db.example.test/harborlight",
   "AWS_REGION":"us-west-2",
   "S3_BACKUP_BUCKET":"private-harborlight-backups",
   "S3_BACKUP_KMS_KEY_ARN":"arn:aws:kms:us-west-2:123456789012:key/test",
  }
  with patch.dict(os.environ,env,clear=True), patch("sys.argv",["s3_backup.py"]), \
       patch("scripts.s3_backup.boto3.client"), \
       patch("scripts.s3_backup.create_pg_backup") as pg_backup, \
       patch("scripts.s3_backup.create_backup") as sqlite_backup, \
       patch("scripts.s3_backup.upload_verified"):
   self.assertEqual(run_s3_backup(),0)
  pg_backup.assert_called_once()
  self.assertEqual(pg_backup.call_args.args[0],env["BACKUP_DATABASE_URL"])
  sqlite_backup.assert_not_called()

 def test_s3_backup_falls_back_to_application_postgres_url(self):
  env={
   "DATABASE_URL":"postgresql://runtime-role:secret@db.example.test/harborlight",
   "AWS_REGION":"us-west-2",
   "S3_BACKUP_BUCKET":"private-harborlight-backups",
   "S3_BACKUP_KMS_KEY_ARN":"arn:aws:kms:us-west-2:123456789012:key/test",
  }
  with patch.dict(os.environ,env,clear=True), patch("sys.argv",["s3_backup.py"]), \
       patch("scripts.s3_backup.boto3.client"), \
       patch("scripts.s3_backup.create_pg_backup") as pg_backup, \
       patch("scripts.s3_backup.create_backup") as sqlite_backup, \
       patch("scripts.s3_backup.upload_verified"):
   self.assertEqual(run_s3_backup(),0)
  self.assertEqual(pg_backup.call_args.args[0],env["DATABASE_URL"])
  sqlite_backup.assert_not_called()

 def test_invalid_dedicated_backup_url_fails_closed(self):
  env={
   "BACKUP_DATABASE_URL":"sqlite:///unexpected.db",
   "DATABASE_PATH":str(Path(self.tmp.name)/"should-not-be-used.db"),
   "AWS_REGION":"us-west-2",
   "S3_BACKUP_BUCKET":"private-harborlight-backups",
   "S3_BACKUP_KMS_KEY_ARN":"arn:aws:kms:us-west-2:123456789012:key/test",
  }
  with patch.dict(os.environ,env,clear=True), patch("sys.argv",["s3_backup.py"]), \
       patch("scripts.s3_backup.boto3.client"), \
       patch("scripts.s3_backup.create_pg_backup") as pg_backup, \
       patch("scripts.s3_backup.create_backup") as sqlite_backup, \
       patch("scripts.s3_backup.upload_verified"):
   self.assertEqual(run_s3_backup(),2)
  pg_backup.assert_not_called()
  sqlite_backup.assert_not_called()


 def test_unsupported_application_database_url_fails_closed(self):
  env={
   "DATABASE_URL":"mysql://unexpected/harborlight",
   "DATABASE_PATH":str(Path(self.tmp.name)/"should-not-be-used.db"),
   "AWS_REGION":"us-west-2",
   "S3_BACKUP_BUCKET":"private-harborlight-backups",
   "S3_BACKUP_KMS_KEY_ARN":"arn:aws:kms:us-west-2:123456789012:key/test",
  }
  with patch.dict(os.environ,env,clear=True), patch("sys.argv",["s3_backup.py"]), \
       patch("scripts.s3_backup.boto3.client"), \
       patch("scripts.s3_backup.create_pg_backup") as pg_backup, \
       patch("scripts.s3_backup.create_backup") as sqlite_backup, \
       patch("scripts.s3_backup.upload_verified"):
   self.assertEqual(run_s3_backup(),2)
  pg_backup.assert_not_called()
  sqlite_backup.assert_not_called()

if __name__=="__main__": unittest.main()
