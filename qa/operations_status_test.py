"""Readiness and administrator operations status checks."""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-ops-status-"))
env=os.environ.copy()
env.update({
 "DATABASE_PATH":str(td/"ops.db"),
 "APP_ENV":"development",
 "AUTH_DISABLED":"false",
 "COOKIE_SECURE":"false",
 "ADMIN_EMAIL":"ops-admin@test.local",
 "ADMIN_PASSWORD":"Operations-Test-Password-2026",
 "SEED_DEMO_DATA":"false",
 "AWS_REGION":"",
 "S3_BACKUP_BUCKET":"",
 "S3_BACKUP_KMS_KEY_ARN":"",
 "BACKUP_ENCRYPTION_KEY":"",
 "BACKUP_AUTOMATION_ENABLED":"false",
 "OUTBOUND_EMAIL_ENABLED":"false",
})
code=r'''
from fastapi.testclient import TestClient
import main
client=TestClient(main.app)
ready=client.get("/api/health/ready")
assert ready.status_code==200 and ready.json()["status"]=="ready",ready.text
assert client.get("/api/admin/operations/status").status_code==401
login=client.post("/api/auth/login",json={"email":"ops-admin@test.local","password":"Operations-Test-Password-2026"})
assert login.status_code==200,login.text
headers={"X-CSRF-Token":login.json()["csrf_token"]}
status=client.get("/api/admin/operations/status",headers=headers)
assert status.status_code==200,status.text
data=status.json()
assert data["database"]["connected"] is True,data
assert data["audit_chain"]["valid"] is True,data
assert data["backup"]["s3_target_configured"] is False,data
assert data["backup"]["application_encryption_key_configured"] is False,data
assert data["backup"]["automation_enabled"] is False,data
assert data["outbound_email_enabled"] is False,data
print("PASS public database readiness, admin-only operations status, audit-chain integrity, and non-secret backup/communications configuration indicators")
'''
try:
 result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=env,text=True,capture_output=True)
 print(result.stdout,end="")
 if result.returncode:
  print(result.stderr);raise SystemExit(result.returncode)
finally:
 shutil.rmtree(td,ignore_errors=True)
