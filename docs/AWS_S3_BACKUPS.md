# AWS S3 encrypted PostgreSQL backup operations

## Production backup architecture

The production GitHub Actions backup workflow uses a dedicated read-only PostgreSQL backup connection. It runs `pg_dump --format=custom`, wraps the dump in the Harborlight backup envelope, encrypts the envelope with the application Fernet key (`BACKUP_ENCRYPTION_KEY`), and uploads the ciphertext to a private, versioned S3 bucket using SSE-KMS.

The workflow verifies:
- The encrypted payload is a valid Harborlight PostgreSQL backup.
- The PostgreSQL dump format and embedded SHA-256 are valid.
- S3 bucket versioning is enabled.
- The uploaded object uses the expected customer-managed KMS key.
- The S3 object has the expected SHA-256 metadata.
- A complete read-back of the uploaded object matches the local encrypted file.
- A non-null S3 object version ID is returned.

This is separate from the local SQLite backup scripts, which remain available for development and pre-migration workflows. Production backup automation requires a PostgreSQL connection and must not use the local SQLite database path.

## AWS account-owner setup

Provision the AWS resources using `infra/aws/terraform` and an authorized AWS administrator session.

- Private S3 bucket with all four Block Public Access controls.
- Bucket-owner-enforced object ownership.
- Versioning.
- SSE-KMS default encryption with a dedicated rotating customer-managed key.
- TLS-only bucket policy and denial of uploads that omit or use the wrong KMS key.
- Lifecycle retention reviewed against nonprofit, funder, legal, and privacy requirements.
- CloudTrail S3 data events and KMS audit events, with alerts for failures, unexpected deletes, and unusual access.

Do not enable website hosting or public ACLs. Do not store Terraform state, plans, access keys, database URLs, or encryption keys in this repository.

## GitHub Actions OIDC

Create a dedicated role for the backup workflow. Restrict its trust policy to:

- Audience: `sts.amazonaws.com`
- Subject: `repo:OKAYMIMOT/harborlight:ref:refs/heads/main`

Attach only the generated Harborlight backup IAM policy. Do not use static AWS access keys, a wildcard repository subject, or the application runtime role.

## GitHub repository configuration

Set repository variables:

| Variable | Purpose |
|---|---|
| `BACKUP_AUTOMATION_ENABLED` | Exact string `true` enables scheduled backup and manual restore-drill workflows |
| `AWS_REGION` | Region containing the bucket and KMS key |
| `S3_BACKUP_BUCKET` | Private versioned backup bucket |
| `S3_BACKUP_KMS_KEY_ARN` | Dedicated customer-managed KMS key ARN |
| `S3_BACKUP_PREFIX` | Backup prefix; defaults to `harborlight/database` |

Set repository secrets:

| Secret | Purpose |
|---|---|
| `AWS_BACKUP_ROLE_ARN` | Dedicated GitHub OIDC role ARN |
| `BACKUP_DATABASE_URL` | PostgreSQL connection string for the dedicated backup login |
| `BACKUP_ENCRYPTION_KEY` | Fernet key for application-level encryption |

The backup login must be separately controlled, read-only for application data, and granted the minimum PostgreSQL privileges required by `pg_dump`. PostgreSQL RLS means a backup login must have `BYPASSRLS` to include every organization's rows; this is a highly sensitive exception. Do not grant it superuser, table ownership, write access, or general-purpose use. Restrict its credentials to the scheduled backup workflow and recovery operators. The normal application runtime role must remain `NOBYPASSRLS` and non-superuser.

The Fernet key is separate from AWS KMS and must be escrowed securely outside the S3 bucket. Loss of the Fernet key makes the application-encrypted backup payload unrecoverable.

## Scheduled backup

The workflow is scheduled daily at 03:17 UTC and can also be dispatched manually. It remains disabled unless `BACKUP_AUTOMATION_ENABLED=true`. Keep it disabled until the AWS role, database backup login, variables, and secrets have been verified.

After enabling:
1. Run the workflow manually.
2. Confirm the job reports success.
3. Inspect the exact S3 object key and version ID.
4. Confirm SSE-KMS and the expected KMS key.
5. Confirm the workflow's checksum read-back verification passed.
6. Confirm failure notifications reach named operators.
7. Only then leave the daily schedule enabled.

A successful upload is not proof that a backup can be restored.

## Isolated restore drill

The manual `restore-drill.yml` workflow requires both `BACKUP_AUTOMATION_ENABLED=true` and explicit confirmation. It selects an exact versioned S3 object, downloads and verifies its SHA-256, decrypts and validates the PostgreSQL backup envelope, and restores it into a disposable PostgreSQL 16 service inside the GitHub Actions job.

It then checks organization/request/inventory presence and verifies each organization's audit chain. It does not connect to or modify the production database.

Run a drill after the first successful scheduled backup, after backup/restore-related schema changes, and at the recurring interval approved by the organization.

The standalone `scripts/restore_s3_backup.py` can restore to a PostgreSQL database when `DATABASE_URL` is PostgreSQL. Its `--confirm` option is destructive: use a disposable target for drills, take a fresh backup before any authorized production recovery, and follow the approved incident/change procedure.

## Recovery and operational ownership

Before production use, assign named owners and document:
- Backup failure alert recipient and escalation coverage.
- RPO and RTO targets approved by the organization.
- Fernet and KMS key custody, recovery, rotation, and offsite escrow.
- Retention and deletion periods, including backup expiry after a valid data-erasure request.
- Exact-version restore authorization, isolation, verification, and rollback steps.
- A real AWS staging upload and restore drill using fictional records.

The repository contains the automation and test workflows. It does not prove that AWS resources have been provisioned, the schedule has run, or a live restore drill has passed. Continue using fictional data until independent security/privacy review and organizational approval are complete.
