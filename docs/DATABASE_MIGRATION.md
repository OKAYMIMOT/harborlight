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
- The application runtime role must not be a PostgreSQL superuser, table owner, or have BYPASSRLS, CREATEROLE, CREATEDB, inherited role memberships, or permission to alter/disable RLS. Production startup is read-only and verifies these conditions.
- Schema initialization/migration runs separately through `SCHEMA_MIGRATION_DATABASE_URL` and `scripts/initialize_schema.py`. After the migration operator creates a restricted runtime LOGIN role, run `scripts/grant_runtime_permissions.py` to apply the application's least-privilege table and sequence grants. The hosted application receives only the runtime `DATABASE_URL`, never the schema-migration credential.

## Pre-migration checklist

1. Put Harborlight into maintenance mode and stop all application workers.
2. Start the current application version once against the SQLite source with DATABASE_URL unset. Startup adds the organizations table and org_id columns and backfills existing rows to the default organization. Verify this schema upgrade completed before making the backup.
3. Make a fresh encrypted SQLite backup using the existing scripts/backup_db.py workflow. Keep BACKUP_ENCRYPTION_KEY separate from both database locations and backup storage.
4. Verify that the source file is the expected Harborlight database and that the backup can be restored using scripts/restore_db.py to a separate temporary path.
5. Provision an empty PostgreSQL database and set DATABASE_URL through the deployment secret manager. Never put the URL or password in source control.
6. Keep using fictional data until the separate security, privacy, and production approval gates are complete.

## Production database role separation

Use two separate PostgreSQL identities:

1. **Schema migration owner:** a controlled non-superuser, NOBYPASSRLS login that owns the application schema. Set it only as `SCHEMA_MIGRATION_DATABASE_URL` in a one-shot deployment/migration job and run `python scripts/initialize_schema.py`. Set `ADMIN_EMAIL` and a unique `ADMIN_PASSWORD` (16+ characters) for first-time bootstrap. The script does not print the password.
2. **Application runtime:** a dedicated LOGIN role with `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION`, no role memberships, and no ownership of application tables. The DBA creates the login/password; the migration operator sets `HARBORLIGHT_RUNTIME_DB_ROLE` and runs `python scripts/grant_runtime_permissions.py`. Configure the hosted service's `DATABASE_URL` with this runtime login only.

Production application startup performs read-only checks and refuses to start if the runtime role owns tenant tables, has superuser/BYPASSRLS, lacks required grants, or if forced RLS policies/audit guards are missing. After every schema migration, rerun the grant script and redeploy. Never expose the migration credential to the web process.

## Dedicated PostgreSQL backup identity

The backup job must not use the application runtime or schema-migration login. It uses a separate read-only PostgreSQL LOGIN role with BYPASSRLS so a full logical dump includes every organization. This role is highly sensitive: it can read all tenants, but it must not write, own objects, create roles/databases, or alter the schema.

A DBA creates the login role with a unique password using an authorized PostgreSQL administration session:

    CREATE ROLE harborlight_backup LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION BYPASSRLS;

Set its password interactively with psql's \\password harborlight_backup command. Do not put the password in SQL files, shell history, chat, or source control. Grant no role memberships to this login.

After the application schema exists, run the grant/verification script as the schema migration/table-owner role:

    export SCHEMA_MIGRATION_DATABASE_URL='postgresql://MIGRATOR:PASSWORD@HOST:5432/harborlight'
    export HARBORLIGHT_BACKUP_DB_ROLE=harborlight_backup
    python scripts/grant_backup_permissions.py

The script verifies that the backup login has BYPASSRLS but no other elevated role attributes, has no inherited memberships or object ownership, and lacks database/schema CREATE privileges. It revokes existing table/sequence grants, applies SELECT-only grants, and configures default SELECT privileges for future objects created by the migration role. It then verifies that table writes and sequence advancement are not permitted.

Set BACKUP_DATABASE_URL only in the scheduled backup workflow secret manager. Never give this credential to the web application. Rotate it through the DBA procedure and rerun the grant verification after schema-owner or privilege changes.

## Organization provisioning

The first organization is created automatically as the default workspace. Additional organizations are provisioned by an operator after the PostgreSQL schema is initialized. The command creates the organization and its first administrator in one transaction; a duplicate slug or globally used administrator email rolls the transaction back.

Set the schema-migration connection and first administrator password in the environment, not in the command line:

    export SCHEMA_MIGRATION_DATABASE_URL='postgresql://MIGRATOR:PASSWORD@HOST:5432/harborlight'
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
