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

output "runtime_iam_policy_arn" {
  description = "Attach this policy to the Harborlight runtime role after its workload identity trust is configured."
  value       = aws_iam_policy.runtime_backup.arn
}

output "backup_prefix" {
  description = "Configured backup object prefix."
  value       = var.backup_prefix
}
