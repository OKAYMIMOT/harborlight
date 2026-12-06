output "backup_bucket_name" {
  description = "Private S3 bucket name."
  value       = aws_s3_bucket.backup.id
}

output "backup_bucket_arn" {
  description = "S3 bucket ARN."
  value       = aws_s3_bucket.backup.arn
}

output "backup_kms_key_arn" {
  description = "Dedicated customer-managed KMS key ARN. Store this as S3_BACKUP_KMS_KEY_ARN."
  value       = aws_kms_key.backup.arn
}

output "backup_workflow_iam_policy_arn" {
  description = "Attach to the dedicated GitHub OIDC backup workflow role."
  value       = aws_iam_policy.github_backup.arn
}

output "restore_workflow_iam_policy_arn" {
  description = "Attach to a separate read-only GitHub OIDC restore-drill role."
  value       = aws_iam_policy.github_restore.arn
}

output "backup_prefix" {
  description = "Configured backup object prefix."
  value       = var.backup_prefix
}

output "github_oidc_provider_arn" {
  description = "GitHub Actions OIDC identity provider ARN."
  value       = aws_iam_openid_connect_provider.github.arn
}

output "backup_workflow_role_arn" {
  description = "Role ARN for the scheduled backup workflow; store as AWS_BACKUP_ROLE_ARN."
  value       = aws_iam_role.github_backup.arn
}

output "restore_workflow_role_arn" {
  description = "Read-only role ARN for the isolated restore-drill workflow; store as AWS_RESTORE_ROLE_ARN."
  value       = aws_iam_role.github_restore.arn
}
