# Production iPhone 17 Pro release verification

The release process uses existing AWS OIDC ECR/ECS access. It does not authorize a database owner automatically. Use a protected GitHub environment named production. Configure required secrets through its settings, not in chat, committed files, or logs.

## Required production inputs
- SCHEMA_MIGRATION_DATABASE_URL: dedicated non-superuser schema-owner PostgreSQL URL.
- ADMIN_EMAIL and ADMIN_PASSWORD: existing initial admin/bootstrap configuration used by the controlled migration script.
- BACKUP_DATABASE_URL: distinct read-only backup connection to the same database, with authorized cross-tenant backup access.
- BACKUP_ENCRYPTION_KEY: approved Fernet backup key, stored securely.
- AWS_BACKUP_ROLE_ARN: existing dedicated OIDC backup role.
- Variables S3_BACKUP_BUCKET, S3_BACKUP_KMS_KEY_ARN, AWS_REGION; optionally S3_BACKUP_PREFIX and HARBORLIGHT_RUNTIME_DB_ROLE.

Run **Production operational schema migration (manual)** on main with the confirmation phrase MIGRATE-HARBORLIGHT. It verifies configuration, uploads an encrypted backup and verifies its read-back before running the owner migration. No secret values should be printed. If the GitHub runner cannot reach the database's private network, execute the same approved backup and migration commands from a permitted AWS execution environment instead; do not expose the database publicly.

The production public login/registration audit does not establish authenticated pantry functionality. The old demo login intentionally stays disabled. Provision a dedicated synthetic QA organization and an isolated MFA-enabled QA account through an authorized operator. Do not test real pantry records or use the first real administrator account.

Post-migration gate: verify live asset hashes, /api/health and /api/health/ready; test the exact iPhone 17 Pro simulator and portrait/landscape WebKit against the isolated QA workspace. Check every previously failing operational endpoint and every UI route, with server-error evidence and screenshots containing only fictional records. Verify log out. Explicitly record incomplete steps and remaining accessibility findings. No paid or recurring device testing is required.
