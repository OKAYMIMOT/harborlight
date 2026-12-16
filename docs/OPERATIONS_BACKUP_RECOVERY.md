# Operations, backup scheduling, and recovery

## Current status

The repository now contains:

- \`GET /api/health\` for process/application liveness.
- \`GET /api/health/ready\` for a database readiness query. It returns HTTP 503 if the application cannot query its database.
- \`GET /api/admin/operations/status\` for administrator-only database, audit-chain, and backup/communications configuration indicators.
- A daily encrypted S3 backup workflow at 03:17 UTC, gated by the repository variable \`BACKUP_AUTOMATION_ENABLED=true\`.
- A manually triggered restore-drill workflow that restores a selected versioned S3 backup into a disposable PostgreSQL 16 service and verifies organization audit chains.
- An S3 upload gate that validates Fernet encryption and the Harborlight SQLite/PostgreSQL backup envelope before upload, then verifies SSE-KMS, object metadata, S3 version ID, and read-back SHA-256.

These are code capabilities, not evidence that AWS has been provisioned or that any scheduled backup has run. Keep the automation disabled until the prerequisites below are complete.

## Required AWS and GitHub setup

### 1. Provision the S3/KMS foundation

Use an authorized AWS administrator session and the Terraform instructions in \`infra/aws/terraform/README.md\`.

- Review the AWS region, unique bucket name, backup prefix, and retention values.
- Apply the private versioned S3 bucket, dedicated rotating KMS key, and separate least-privilege backup and restore policies.
- Do not commit Terraform state, plan files, credentials, or encryption keys.
- The Terraform policy now includes version-list permission scoped to the backup prefix so the restore drill can select a specific object version.

The Terraform module creates the storage foundation and separate IAM policies, not GitHub Actions roles or an application hosting identity.

### 2. Create dedicated GitHub Actions OIDC roles

Create or use the AWS GitHub Actions OIDC provider. Create two dedicated roles: the backup workflow role receives only the backup_workflow_iam_policy_arn output; the restore-drill role receives only the restore_workflow_iam_policy_arn output. The restore policy is read-only and cannot upload or delete backup objects.

Restrict the trust policy to:

- Audience: \`sts.amazonaws.com\`
- Subject: \`repo:OKAYMIMOT/harborlight:ref:refs/heads/main\`

Do not use a wildcard repository, organization-wide trust, static IAM user access keys, or the application runtime role. The roles should only be assumable from the main branch. Configure GitHub branch protection so changes to workflow definitions require reviewed pull requests and passing checks; verify the protection settings in the repository before enabling either role.

### 3. Configure GitHub repository variables

Set these repository variables to values matching Terraform outputs:

| Variable | Purpose |
|---|---|
| \`BACKUP_AUTOMATION_ENABLED\` | Must be the exact string \`true\` to enable scheduled backups and manual restore drills |
| \`AWS_REGION\` | Region containing the backup bucket and KMS key |
| \`S3_BACKUP_BUCKET\` | Versioned private backup bucket |
| \`S3_BACKUP_KMS_KEY_ARN\` | Dedicated KMS key ARN |
| \`S3_BACKUP_PREFIX\` | Must match the Terraform backup prefix; defaults to \`harborlight/database\` |

Keep \`BACKUP_AUTOMATION_ENABLED\` false until every prerequisite and a manual backup test are complete.

### 4. Configure GitHub repository secrets

| Secret | Purpose |
|---|---|
| \`AWS_BACKUP_ROLE_ARN\` | Dedicated OIDC role ARN for backup upload/read-back only |
| \`AWS_RESTORE_ROLE_ARN\` | Separate read-only OIDC role ARN for isolated restore drills |
| \`BACKUP_DATABASE_URL\` | PostgreSQL connection string for a dedicated read-only backup database role |
| \`BACKUP_ENCRYPTION_KEY\` | Fernet key used to encrypt/decrypt the backup payload |

The database backup role must be a separate LOGIN with BYPASSRLS and SELECT-only access to application tables/sequences so pg_dump can include every tenant. It must not be a superuser, database/schema owner, object owner, role member, or have database/schema CREATE or table/sequence write privileges. Provision it with the DBA procedure and run scripts/grant_backup_permissions.py as the schema migration owner to apply and verify grants. Before invoking pg_dump, scripts/pg_backup.py checks the actual connection identity, BYPASSRLS setting, ownership, role memberships, and current-schema read-only grants; it refuses to run if the URL points to the application runtime role or another insufficiently privileged identity. CI verifies acceptance of the backup role and rejection of the runtime role. Do not use the application runtime or schema-migration login as BACKUP_DATABASE_URL. The Fernet key is separate from AWS KMS and must be escrowed securely outside the backup bucket. Loss of this key makes the encrypted backups unrecoverable.

### 5. Test before enabling the schedule

1. Leave \`BACKUP_AUTOMATION_ENABLED=false\`.
2. Verify the AWS role trust and attached IAM policy with an authorized operator.
3. Run the backup workflow manually after setting the repository variable to true.
4. Confirm the workflow summary reports success and the S3 object is versioned, SSE-KMS encrypted with the expected key, and readable for checksum verification.
5. Confirm the GitHub Actions failure notifications reach the responsible operators.
6. Only then leave the automation variable enabled for the daily schedule.

The backup script creates a Fernet-encrypted PostgreSQL dump, uploads it to the configured S3 prefix, verifies server-side KMS encryption, checks the S3 version ID, and downloads the object for SHA-256 read-back verification.

## Restore drill

The restore drill is manual and requires the \`confirm_ephemeral_restore\` input to be true. It is also gated by \`BACKUP_AUTOMATION_ENABLED=true\`.

It:
1. Assumes the dedicated GitHub OIDC role.
2. Selects the latest timestamped backup object and its exact S3 version ID.
3. Downloads only an SSE-KMS object with a SHA-256 metadata value and verifies the downloaded bytes.
4. Decrypts and validates the Harborlight PostgreSQL backup envelope.
5. Restores it into a disposable PostgreSQL 16 service inside the GitHub Actions job.
6. Verifies the organizations, requests, inventory tables, and every organization's audit chain.

The restore workflow assumes AWS_RESTORE_ROLE_ARN, whose IAM policy is read-only and does not grant object upload or deletion. The workflow never connects to the production database. It does not replace a production restore runbook or an operator-led recovery exercise. Run it after the first successful scheduled backup, after schema migrations that change backup/restore behavior, and on a recurring schedule approved by the organization.

## Operations status endpoint

Administrators can view:

- Database connectivity and engine.
- Current organization's audit-chain validity.
- Whether S3 target settings and the application encryption key are configured.
- The application environment's backup-automation indicator.
- Whether outbound email is enabled.

The endpoint intentionally reports configuration indicators only. It does not call AWS, prove that the GitHub repository variable matches the application environment, report the last successful backup, or prove that a restore drill passed. Use GitHub Actions run history and S3 object/version inspection as the source of truth for backup execution.

## Recovery and incident handling

- Preserve the exact S3 object key and version ID used for recovery.
- Preserve the Fernet key and KMS key independently of the backup objects.
- Before any production restore, take a fresh encrypted backup of the current database and verify it.
- Restore first into an isolated environment and validate schema, data, tenant boundaries, and audit chains.
- Obtain explicit organizational authorization before any production cutover.
- Record the incident, selected backup version, checksums, restore results, operator, approvals, and rollback decision.
- Do not treat a successful S3 upload as proof of recoverability; only a successful isolated restore drill demonstrates that the backup can be decrypted and restored.

## Recovery Objectives (RPO / RTO) and Demo Isolation (PR 1.31 / PR D4)

- **Recovery Point Objective (RPO):** 24 hours (daily encrypted full database + uploaded object metadata manifest backup at 03:17 UTC, plus on-demand pre-change backups before migrations or cutovers).
- **Recovery Time Objective (RTO):** 60 minutes (assumes escrowed Fernet `BACKUP_ENCRYPTION_KEY`, AWS KMS access, and clean target host/database availability; covers download, checksum/envelope verification, isolated restore, smoke tests, and cutover).
- **Rollback Procedure:** `scripts/restore_db.py` never overwrites an existing database without `--confirm` and retains the previous database at `<destination>.pre-restore` (refusing to clobber an existing rollback file). To roll back, stop the application, move `<destination>.pre-restore` back to `<destination>`, restart, and verify `/api/health/ready` and audit chains.
- **Demo Environment Isolation:** Production backups and real beneficiary or donor records must **never** be copied or restored into demo/sandbox environments. Enforced via `/api/admin/backup-recovery/demo-isolation-check` and `backup_recovery.validate_demo_isolation()`.
- **Isolated Restore Drill & Audit API:** Administrators can audit IAM least-privilege, TLS/KMS bucket policies, retention lifecycle rules, RPO/RTO assumptions, and run an isolated SQLite + object metadata restore drill via `/api/admin/backup-recovery/{audit,objectives,drill,demo-isolation-check}` and `/backup-recovery`.

## Remaining production blockers

- AWS resources and the GitHub OIDC role have not been provisioned or verified by this repository change.
- The scheduled workflow has not been enabled or proven against the actual hosted PostgreSQL database.
- A real S3 restore drill has not yet run.
- Alert ownership, escalation coverage, independent audit-log replication, offsite key escrow, and production recovery objectives (RPO/RTO) still require organizational decisions.
- Independent security/privacy review and the other unchecked deployment gates remain mandatory. Do not use real beneficiary or donor information until those gates are satisfied.
