"""Run the production operational schema migration as the restricted owner.

No demo seed, wipe, tenant data deletion, or runtime DDL. Requires a configured
owner connection, existing runtime role, and separately verified backup.
"""
import os
import subprocess
import sys
from pathlib import Path

root=Path(__file__).resolve().parents[1]
url=os.environ.get("SCHEMA_MIGRATION_DATABASE_URL","")
if not url.startswith(("postgresql://","postgres://")):
    raise SystemExit("Schema owner connection is not configured.")
if os.environ.get("HARBORLIGHT_MIGRATION_BACKUP_VERIFIED")!="true":
    raise SystemExit("A verified backup is required before this production migration.")
env=dict(os.environ,HARBORLIGHT_SCHEMA_MIGRATION="1",APP_ENV="development",AUTH_DISABLED="false",SEED_DEMO_DATA="false",DATABASE_URL=url)
subprocess.run([sys.executable,"scripts/initialize_schema.py"],cwd=root,env=env,check=True)
subprocess.run([sys.executable,"scripts/grant_runtime_permissions.py"],cwd=root,env=env,check=True)
print("Owner migration and runtime grants finished successfully.")
