# SQLite-to-PostgreSQL migration and recovery

This is a one-time, operator-run migration. It copies the organization table and all ten tenant-owned Harborlight application tables from an existing SQLite database into an empty PostgreSQL database. It never deletes or modifies the SQLite source. All PostgreSQL inserts run in one transaction, so a failed import rolls back without leaving partial records.

## Important limitations

- Run only during a maintenance window after stopping every application process that can write to SQLite. SQLite writes made after the migration snapshot are not replicated.
- Use a dedicated, empty PostgreSQL database. The tool refuses to write if any application table already contains rows.
- This is a one-way copy, not ongoing dual-write or synchronization.
- Keep the original SQLite database and its encrypted backup unchanged until the new deployment has been verified and the rollback window has expired.
- The manifest contains table counts and a source-file SHA-256, not beneficiary record contents.
- The migration test in CI uses fictional fixtures and a disposable PostgreSQL 16 service. It is not a production data migration or a live cloud recovery drill.
- SQLite is single-organization local development. PostgreSQL enables forced row-level security for each tenant-owned table.
- The migration must use a separately controlled PostgreSQL table-owner credential. The tool disables RLS only inside the import transaction and restores/forces policies before commit; a failed transaction restores the original policies.
- The application runtime database role must not be a PostgreSQL superuser or have BYPASSRLS. The current application still performs schema initialization, so production role separation requires a reviewed provisioning approach before release.

## Pre-migration checklist

1. Put Harborlight into maintenance mode and stop all application workers.
2. Start the current application version once against the SQLite source with DATABASE_URL unset. Startup adds the organizations table and org_id columns and backfills existing rows to the default organization. Verify this schema upgrade completed before making the backup.
3. Make a fresh encrypted SQLite backup using the existing scripts/backup_db.py workflow. Keep BACKUP_ENCRYPTION_KEY separate from both database locations and backup storage.
4. Verify that the source file is the expected Harborlight database and that the backup can be restored using scripts/restore_db.py to a separate temporary path.
5. Provision an empty PostgreSQL database and set DATABASE_URL through the deployment secret manager. Never put the URL or password in source control.
6. Keep using fictional data until the separate security, privacy, and production approval gates are complete.

## Organization provisioning

The first organization is created automatically as the default workspace. Additional organizations are provisioned by an operator after the PostgreSQL schema is initialized. The command creates the organization and its first administrator in one transaction; a duplicate slug or globally used administrator email rolls the transaction back.

Set the first administrator password in the environment, not in the command line:

    export ORGANIZATION_ADMIN_PASSWORD='use-a-unique-secret-from-your-secret-manager'
    python scripts/create_organization.py --name "Community Partner" --slug community-partner --admin-email admin@example.org --confirm

The command requires a controlled PostgreSQL table-owner credential and does not print the password. Organization onboarding is not yet available through the browser interface.

## Dry run

Set the source path and target connection string in the environment:

    export DATABASE_PATH=/secure/path/harborlight.db
    export DATABASE_URL='postgresql://USER:PASSWORD@HOST:5432/harborlight'
    export BACKUP_ENCRYPTION_KEY='YOUR_FERNET_KEY'

    python scripts/migrate_sqlite_to_postgres.py --source "$DATABASE_PATH" --dry-run

The dry run checks SQLite integrity and foreign keys, verifies the organizations table and all tenant-owned tables with matching source/target columns, confirms the PostgreSQL target contains no application data other than the empty default organization row created during schema initialization, and reports source row counts. It does not copy data.

## Execute the migration

After the dry run and backup verification, execute:

    python scripts/migrate_sqlite_to_postgres.py --source "$DATABASE_PATH" --backup-file /secure/backups/harborlight-pre-migration.enc --database-url "$DATABASE_URL" --confirm --manifest /secure/backups/harborlight-migration-manifest.json

The command requires explicit --confirm and a verified encrypted backup whose schema, row counts, and row contents match the SQLite source. It creates the PostgreSQL application schema, refuses non-empty target tables, copies the organizations table before tenant-owned records in foreign-key-safe order, fills legacy NULL org_id values with the default organization, validates row counts and constraints, resets generated-ID sequences, restores forced row-level security before commit, and writes a verification manifest after commit.

The source SQLite database is not changed. If any table insert, constraint, or verification fails, PostgreSQL rolls the entire migration transaction back.

## Post-migration verification

Before pointing the application at the new database:

- Compare every table count in the manifest with the source database.
- Verify sample relationships: inventory movements to inventory items, shifts to people, sessions to users, and audit rows to users.
- Verify sign-in with a migrated administrator account and confirm session/CSRF behavior.
- Verify intake, inventory movements, reports, exports, staff, donor, messaging, and audit screens.
- Verify that new generated IDs are greater than the highest migrated ID.
- Configure `BACKUP_DATABASE_URL` with a separate, non-owner backup login that has SELECT on application tables/sequences and PostgreSQL `BYPASSRLS`; keep the application runtime login non-superuser and `NOBYPASSRLS`. `scripts/pg_backup.py` uses `BACKUP_DATABASE_URL` when set, otherwise it falls back to `DATABASE_URL`.
- Create a PostgreSQL encrypted backup with scripts/pg_backup.py and perform a restore into a separate empty database with scripts/pg_restore.py.
- Keep the original SQLite file offline and read-only until the agreed rollback window closes.

## Rollback

**Before cutover:** The original SQLite source remains intact. If the migration fails, the PostgreSQL transaction is rolled back. Correct the issue, provision a fresh empty PostgreSQL target if needed, and rerun the dry run.

**After cutover but before new writes:** Stop the PostgreSQL-backed application and point the application back to the preserved SQLite source.

**After PostgreSQL has accepted new writes:** Do not simply switch back to SQLite. That would lose every write made after cutover. Stop writes, preserve a PostgreSQL backup, and reconcile or export post-cutover records before restoring service on SQLite. There is no automatic reverse migration or dual-write mechanism in this PR.

## Recovery boundary

The CI pipeline now performs a real PostgreSQL 16 migration test and an encrypted pg_dump / pg_restore round trip using disposable test databases. Actual AWS S3/KMS storage, scheduled backup jobs, production database provisioning, and a live operational recovery drill remain separate release tasks.
