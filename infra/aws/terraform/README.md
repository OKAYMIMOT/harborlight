# Terraform: Harborlight AWS backup foundation

This module provisions the dedicated backup storage foundation only:
- Private S3 bucket with all four Block Public Access controls enabled.
- Bucket-owner-enforced object ownership (ACLs disabled).
- Versioning and SSE-KMS default encryption using a dedicated rotating customer-managed key.
- TLS-only bucket policy and explicit rejection of uploads that omit SSE-KMS or specify another key.
- Lifecycle retention for current and noncurrent versions plus incomplete multipart cleanup.
- A least-privilege IAM policy for the application runtime's backup/restore operations.

It does **not** create a runtime IAM role because the correct trust relationship depends on the actual hosting platform/workload identity provider. The output IAM policy must be attached to a dedicated role whose trust policy is restricted to the exact service, account, and deployment identity. Do not attach it to an IAM user or a broad account principal.

The policy also grants `s3:ListBucketVersions` only under the configured backup prefix so the isolated restore-drill workflow can select a precise S3 object version. For GitHub Actions scheduling, create a separate role with GitHub OIDC trust restricted to `repo:OKAYMIMOT/harborlight-nonprofit-ops:ref:refs/heads/main` and audience `sts.amazonaws.com`, then attach the generated policy. Do not reuse a production application role or static AWS access keys.

## Apply

Use an authorized AWS administrator session with MFA and short-lived credentials. Never store access keys in this repository or chat.

1. Copy terraform.tfvars.example to terraform.tfvars and set the chosen AWS region and a globally unique bucket name.
2. Review the plan and retention settings.
3. Run `terraform init`, `terraform fmt -check`, `terraform validate`, and `terraform plan`.
4. Have the AWS account owner review the plan, then run `terraform apply`.
5. Attach the generated IAM policy to a dedicated workload role only after its trust policy is configured for the actual host.
6. Configure the app environment with AWS_REGION, S3_BACKUP_BUCKET, S3_BACKUP_KMS_KEY_ARN, S3_BACKUP_PREFIX and the separately managed BACKUP_ENCRYPTION_KEY.

Do not commit terraform.tfvars, .terraform/, state files, plan files, credentials, or encryption keys. Terraform state can contain sensitive infrastructure metadata; store remote state in a separate restricted backend with encryption, versioning and locking before team use.

## Important

This is infrastructure-as-code, not evidence that AWS resources have been created. The scheduled backup and restore-drill GitHub workflows remain disabled until the repository variable `BACKUP_AUTOMATION_ENABLED` is set to `true` and the required OIDC role, repository variables, and secrets are configured. Do not apply it until the AWS region, bucket name, retention period and runtime trust model have been reviewed. The KMS key has a 30-day deletion waiting period and bucket force-destroy is disabled. Deleting these resources can make backups inaccessible or unrecoverable.

The application Fernet key remains separate from AWS KMS and must be backed up securely outside S3. Production data is prohibited until an isolated fictional-data AWS upload/restore drill and independent security/privacy review pass.
