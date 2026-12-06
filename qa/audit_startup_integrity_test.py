"""Startup must not rewrite a partially or fully chained audit log."""
import os,subprocess,sys,tempfile,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
td=Path(tempfile.mkdtemp(prefix="hl-audit-startup-"))
db=td/"audit.db"
env=os.environ.copy()
env.update({"DATABASE_PATH":str(db),"APP_ENV":"development","AUTH_DISABLED":"true","COOKIE_SECURE":"false","SEED_DEMO_DATA":"false"})
try:
    seed=r'''
import main
org=main.one("SELECT id FROM organizations ORDER BY id LIMIT 1")
token=main._current_org_id.set(org["id"])
try:
    with main.connect() as c:
        main.append_audit_event(c,None,"TEST","fictional audit event","2026-01-01T00:00:00Z",org["id"])
    with main.connect() as c:
        c.execute("DROP TRIGGER IF EXISTS audit_log_no_update")
        c.execute("UPDATE audit_log SET previous_hash='tampered-link' WHERE id=(SELECT MIN(id) FROM audit_log)")
finally:
    main._current_org_id.reset(token)
'''
    first=subprocess.run([sys.executable,"-c",seed],cwd=ROOT,env=env,text=True,capture_output=True)
    if first.returncode:
        print(first.stdout);print(first.stderr);raise SystemExit(first.returncode)
    check=r'''
try:
    import main
except RuntimeError as exc:
    assert "Audit chain integrity validation failed" in str(exc),str(exc)
    print("PASS startup rejected a tampered audit chain without repairing it")
else:
    raise AssertionError("Application startup accepted a tampered audit chain.")
'''
    second=subprocess.run([sys.executable,"-c",check],cwd=ROOT,env=env,text=True,capture_output=True)
    print(second.stdout,end="")
    if second.returncode:
        print(second.stderr);raise SystemExit(second.returncode)
finally:
    shutil.rmtree(td,ignore_errors=True)
