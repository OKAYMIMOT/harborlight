# AWS S3 encrypted backup operations

## Architecture
The existing SQLite online-backup routine creates a consistent snapshot and encrypts it with BACKUP_ENCRYPTION_KEY (Fernet). The encrypted artifact is uploaded to a private S3 prefix using SSE-KMS with a dedicated customer-managed KMS key. Fernet and KMS keys remain separate from S3 and from each other. Bucket versioning retains object history. Upload is not reported successful until KMS metadata, version ID, and a full SHA-256 read-back check pass. Restore downloads a selected version, checks SHA-256, then uses the existing Fernet authentication, SQLite integrity/schema validation, and rollback-safe restore code.

## AWS account-owner setup
Create a dedicated private bucket. Enable all four S3 Block Public Access settings, Bucket owner enforced object ownership (ACLs disabled), versioning, and default SSE-KMS encryption. Deny non-TLS requests and uploads that do not use the dedicated KMS key. Do not enable website hosting or public ACLs. Enable CloudTrail S3 data events and KMS audit events, with alerts for backup failures, unexpected deletes, and unusual access.

Create a dedicated customer-managed KMS key. Restrict key administration to security administrators and key use to the Harborlight runtime and recovery roles. Keep a documented key recovery/continuity process. The Fernet key must be stored in the hosting platform secret manager or separate offline escrow; losing it makes the backup data unrecoverable.

Attach infra/aws/harborlight-backup-iam-policy.json to a dedicated runtime IAM role after replacing bucket and KMS ARN placeholders. Prefer short-lived workload identity/instance roles; do not use long-lived access keys. The policy limits object access to harborlight/database/. Use a separately controlled recovery role if possible. Apply infra/aws/s3-lifecycle.json. Proposed retention is 365 days for current objects and 90 days for noncurrent versions, with incomplete multipart uploads aborted after 7 days. Confirm these periods against legal, funder, and nonprofit retention rules before production. Versioning is not immutable/WORM storage or an independent backup.

## Runtime configuration
Set encrypted environment values in the hosting platform: AWS_REGION, S3_BACKUP_BUCKET, optional S3_BACKUP_PREFIX (default harborlight/database), S3_BACKUP_KMS_KEY_ARN, BACKUP_ENCRYPTION_KEY, and DATABASE_PATH. Use the platform's IAM role credentials. Do not commit secrets or paste credentials into chat.

## Operations
Run: python scripts/s3_backup.py
Restore an exact version to a separate test destination:
python scripts/restore_s3_backup.py --key harborlight/database/backup.enc --version-id VERSION_ID --destination ./restore-test.db
The restore command uses BACKUP_ENCRYPTION_KEY and existing database checks. Before replacing a live database, stop writes, take a fresh backup, follow the approved maintenance plan, and use --confirm. Never restore over the only copy.

Schedule scripts/s3_backup.py from the hosting platform's scheduler/cron. Alert on nonzero exit or BACKUP_FAILURE. Track last successful backup age, duration, bytes, and last restore drill. Logs must not contain beneficiary/donor data or secrets.

## Required staging drill and release gate
CI uses mocked S3 clients and tests successful upload, versioning disabled, wrong KMS key, failed read-back checksum, corrupt download, and missing encryption/checksum metadata. These are not live AWS tests. Before production, use fictional data to test denied/ interrupted uploads and multipart cleanup, wrong Fernet key, corrupted encrypted backup, exact-version restore, application startup, bucket public-access controls, TLS/KMS policy, lifecycle behavior, and CloudTrail alerts.

The repository changes do not provision an AWS bucket, KMS key, IAM role, scheduler, monitoring, or alerts. Those require authorized AWS account setup and staging verification. Continue using fictional data until independent security/privacy review and organizational approval are complete.
