# SQLite-to-PostgreSQL migration and recovery

This is a one-time, operator-run migration. It copies all ten Harborlight application tables from an existing SQLite database into an empty PostgreSQL database. It never deletes or modifies the SQLite source. All PostgreSQL inserts run in one transaction, so a failed import rolls back without leaving partial records.

## Important limitations

- Run only during a maintenance window after stopping every application process that can write to SQLite. SQLite writes made after the migration snapshot are not replicated.
- Use a dedicated, empty PostgreSQL database. The tool refuses to write if any application table already contains rows.
- This is a one-way copy, not ongoing dual-write or synchronization.
- Keep the original SQLite database and its encrypted backup unchanged until the new deployment has been verified and the rollback window has expired.
- The manifest contains table counts and a source-file SHA-256, not beneficiary record contents.
- The migration test in CI uses fictional fixtures and a disposable PostgreSQL 16 service. It is not a production data migration or a live cloud recovery drill.

## Pre-migration checklist

1. Put Harborlight into maintenance mode and stop all application workers.
2. Make a fresh encrypted SQLite backup using the existing scripts/backup_db.py workflow. Keep BACKUP_ENCRYPTION_KEY separate from both database locations and backup storage.
3. Verify that the source file is the expected Harborlight database and that the backup can be restored using scripts/restore_db.py to a separate temporary path.
4. Provision an empty PostgreSQL database and set DATABASE_URL through the deployment secret manager. Never put the URL or password in source control.
5. Keep using fictional data until the separate security, privacy, and production approval gates are complete.

## Dry run

Set the source path and target connection string in the environment:

    export DATABASE_PATH=/secure/path/harborlight.db
    export DATABASE_URL='postgresql://USER:PASSWORD@HOST:5432/harborlight'
    export BACKUP_ENCRYPTION_KEY='YOUR_FERNET_KEY'

    python scripts/migrate_sqlite_to_postgres.py --source "$DATABASE_PATH" --dry-run

The dry run checks SQLite integrity and foreign keys, verifies required tables and matching source/target columns, confirms the target application tables are empty, and reports source row counts. It does not copy data.

## Execute the migration

After the dry run and backup verification, execute:

    python scripts/migrate_sqlite_to_postgres.py --source "$DATABASE_PATH" --backup-file /secure/backups/harborlight-pre-migration.enc --database-url "$DATABASE_URL" --confirm --manifest /secure/backups/harborlight-migration-manifest.json

The command requires explicit --confirm and a non-empty encrypted backup file. It creates the PostgreSQL application schema, refuses non-empty target tables, copies records in foreign-key-safe order, validates row counts and constraints, resets generated-ID sequences, and writes a verification manifest after commit.

The source SQLite database is not changed. If any table insert, constraint, or verification fails, PostgreSQL rolls the entire migration transaction back.

## Post-migration verification

Before pointing the application at the new database:

- Compare every table count in the manifest with the source database.
- Verify sample relationships: inventory movements to inventory items, shifts to people, sessions to users, and audit rows to users.
- Verify sign-in with a migrated administrator account and confirm session/CSRF behavior.
- Verify intake, inventory movements, reports, exports, staff, donor, messaging, and audit screens.
- Verify that new generated IDs are greater than the highest migrated ID.
- Create a PostgreSQL encrypted backup with scripts/pg_backup.py and perform a restore into a separate empty database with scripts/pg_restore.py.
- Keep the original SQLite file offline and read-only until the agreed rollback window closes.

## Rollback

**Before cutover:** The original SQLite source remains intact. If the migration fails, the PostgreSQL transaction is rolled back. Correct the issue, provision a fresh empty PostgreSQL target if needed, and rerun the dry run.

**After cutover but before new writes:** Stop the PostgreSQL-backed application and point the application back to the preserved SQLite source.

**After PostgreSQL has accepted new writes:** Do not simply switch back to SQLite. That would lose every write made after cutover. Stop writes, preserve a PostgreSQL backup, and reconcile or export post-cutover records before restoring service on SQLite. There is no automatic reverse migration or dual-write mechanism in this PR.

## Recovery boundary

The CI pipeline now performs a real PostgreSQL 16 migration test and an encrypted pg_dump / pg_restore round trip using disposable test databases. Actual AWS S3/KMS storage, scheduled backup jobs, production database provisioning, and a live operational recovery drill remain separate release tasks.
