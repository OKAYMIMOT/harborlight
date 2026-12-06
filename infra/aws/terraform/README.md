# Terraform: Harborlight AWS backup foundation

This module provisions the dedicated backup storage foundation and two separate GitHub Actions IAM policies:

- Private S3 bucket with all four Block Public Access controls enabled.
- Bucket-owner-enforced object ownership (ACLs disabled).
- Versioning and SSE-KMS default encryption using a dedicated rotating customer-managed key.
- TLS-only bucket policy and explicit rejection of uploads that omit SSE-KMS or specify another key.
- Lifecycle retention for current and noncurrent versions plus incomplete multipart cleanup.
- A backup-workflow policy that can upload and read back encrypted backup objects.
- A separate restore-workflow policy that can list backup versions, read a selected version, and decrypt it; it cannot upload or delete objects.

It does **not** create IAM roles because the correct trust relationship depends on the GitHub repository and workflow deployment configuration. Create two dedicated roles with the same narrowly scoped GitHub OIDC trust subject, then attach only the corresponding policy output:
- backup_workflow_iam_policy_arn → role used by the scheduled backup workflow.
- restore_workflow_iam_policy_arn → read-only role used by the isolated restore-drill workflow.

For both roles, restrict the OIDC trust policy to:
- Audience: sts.amazonaws.com
- Subject: repo:OKAYMIMOT/harborlight:ref:refs/heads/main

Do not use a wildcard repository, organization-wide trust, static AWS access keys, or the application runtime role. The restore role must not receive the backup policy. The backup role must not receive the restore policy unless a separately reviewed operational need requires it.

## Apply

Use an authorized AWS administrator session with MFA and short-lived credentials. Never store access keys in this repository or chat.

1. Copy terraform.tfvars.example to terraform.tfvars and set the chosen AWS region and a globally unique bucket name.
2. Review the plan and retention settings.
3. Run terraform init, terraform fmt -check, terraform validate, and terraform plan.
4. Have the AWS account owner review the plan, then run terraform apply.
5. Create the two GitHub OIDC roles with the exact trust restrictions above; attach the matching policy output to each role.
6. Configure the GitHub repository secrets AWS_BACKUP_ROLE_ARN and AWS_RESTORE_ROLE_ARN with the respective role ARNs.
7. Configure the app environment with AWS_REGION, S3_BACKUP_BUCKET, S3_BACKUP_KMS_KEY_ARN, S3_BACKUP_PREFIX, and the separately managed BACKUP_ENCRYPTION_KEY.

Do not commit terraform.tfvars, .terraform/, state files, plan files, credentials, or encryption keys. Terraform state can contain sensitive infrastructure metadata; store remote state in a separate restricted backend with encryption, versioning, and locking before team use.

## Important

This is infrastructure-as-code, not evidence that AWS resources have been created. The scheduled backup and restore-drill GitHub workflows remain disabled until BACKUP_AUTOMATION_ENABLED=true and all required OIDC roles, repository variables, and secrets are configured. Do not apply it until the AWS region, bucket name, retention period, and trust model have been reviewed. The KMS key has a 30-day deletion waiting period and bucket force-destroy is disabled. Deleting these resources can make backups inaccessible or unrecoverable.

The application Fernet key remains separate from AWS KMS and must be backed up securely outside S3. Production data is prohibited until an isolated fictional-data AWS upload/restore drill and independent security/privacy review pass.
