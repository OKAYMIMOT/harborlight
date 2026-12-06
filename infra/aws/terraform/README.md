# Terraform: Harborlight AWS backup foundation

This module provisions the dedicated backup storage foundation and two narrowly scoped GitHub Actions IAM roles:

- Private S3 bucket with all four Block Public Access controls enabled.
- Bucket-owner-enforced object ownership (ACLs disabled).
- Versioning and SSE-KMS default encryption using a dedicated rotating customer-managed key.
- TLS-only bucket policy and explicit rejection of uploads that omit SSE-KMS or specify another key.
- Lifecycle retention for current and noncurrent versions plus incomplete multipart cleanup.
- A GitHub OIDC provider with the `sts.amazonaws.com` audience.
- A backup role that can upload and read back encrypted backup objects.
- A separate restore role that can list backup versions, read a selected version, and decrypt it; it cannot upload or delete objects.
- Exact OIDC subject trust restricted to the configured repository and branch (defaults to `repo:OKAYMIMOT/harborlight:ref:refs/heads/main`).

The backup and restore roles receive only their corresponding IAM policy. The restore role does not receive backup permissions. The OIDC provider uses the root certificate fingerprint discovered from the live TLS certificate chain.

If the AWS account already has a GitHub Actions OIDC provider for `https://token.actions.githubusercontent.com`, import that provider into this Terraform state before applying; AWS allows only one provider for a given URL per account. Do not create a duplicate.

## Apply

Use an authorized AWS administrator session with MFA and short-lived credentials. Never store access keys in this repository or chat.

1. Copy `terraform.tfvars.example` to `terraform.tfvars` and set the chosen AWS region and a globally unique bucket name.
2. Review the retention settings and exact GitHub repository/branch trust values.
3. Run `terraform init`, `terraform fmt -check`, and `terraform validate`.
4. If the AWS account already has the GitHub OIDC provider, import it with `terraform import aws_iam_openid_connect_provider.github arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com`. Do not attempt to create a duplicate provider.
5. Run `terraform plan`; have the AWS account owner review the complete plan, then run `terraform apply`. This creates the bucket, KMS key, OIDC provider (if not imported), and both least-privilege roles.
6. Configure the GitHub repository secrets `AWS_BACKUP_ROLE_ARN` and `AWS_RESTORE_ROLE_ARN` using the `backup_workflow_role_arn` and `restore_workflow_role_arn` Terraform outputs.
7. Configure the repository variables `AWS_REGION`, `S3_BACKUP_BUCKET`, `S3_BACKUP_KMS_KEY_ARN`, and `S3_BACKUP_PREFIX` using Terraform outputs and selected values. Store the separately managed `BACKUP_ENCRYPTION_KEY` and restricted `BACKUP_DATABASE_URL` as GitHub secrets.

Do not commit terraform.tfvars, .terraform/, state files, plan files, credentials, or encryption keys. Terraform state can contain sensitive infrastructure metadata; store remote state in a separate restricted backend with encryption, versioning, and locking before team use.

## Important

This is infrastructure-as-code, not evidence that AWS resources have been created. The scheduled backup and restore-drill GitHub workflows remain disabled until BACKUP_AUTOMATION_ENABLED=true and all required OIDC roles, repository variables, and secrets are configured. Do not apply it until the AWS region, bucket name, retention period, and trust model have been reviewed. The KMS key has a 30-day deletion waiting period and bucket force-destroy is disabled. Deleting these resources can make backups inaccessible or unrecoverable.

The application Fernet key remains separate from AWS KMS and must be backed up securely outside S3. Production data is prohibited until an isolated fictional-data AWS upload/restore drill and independent security/privacy review pass.
