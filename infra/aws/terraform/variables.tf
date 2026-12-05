variable "aws_region" {
  description = "AWS region for the Harborlight backup bucket and KMS key."
  type        = string
}

variable "bucket_name" {
  description = "Globally unique, DNS-compatible S3 bucket name dedicated to Harborlight backups."
  type        = string
}

variable "kms_alias_name" {
  description = "Dedicated KMS alias for Harborlight backup encryption."
  type        = string
  default     = "alias/harborlight-backups"
  validation {
    condition     = can(regex("^alias/[A-Za-z0-9/_-]+$", var.kms_alias_name))
    error_message = "kms_alias_name must be a valid alias beginning with alias/."
  }
}

variable "backup_prefix" {
  description = "S3 key prefix used by the backup uploader."
  type        = string
  default     = "harborlight/database"
  validation {
    condition     = length(var.backup_prefix) > 0 && !startswith(var.backup_prefix, "/") && !endswith(var.backup_prefix, "/")
    error_message = "backup_prefix must be a non-empty relative prefix without leading or trailing slashes."
  }
}

variable "current_version_retention_days" {
  description = "Days to retain current backup objects."
  type        = number
  default     = 365
}

variable "noncurrent_version_retention_days" {
  description = "Days to retain superseded object versions."
  type        = number
  default     = 90
}

variable "tags" {
  description = "Tags applied to provisioned resources."
  type        = map(string)
  default = {
    Application = "Harborlight"
    Purpose     = "EncryptedDatabaseBackups"
    ManagedBy   = "Terraform"
  }
}
