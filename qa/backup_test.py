"""Encrypted backup/restore integration test."""
import os,sqlite3,tempfile,subprocess,sys,shutil
from pathlib import Path
from cryptography.fernet import Fernet
ROOT=Path(__file__).resolve().parents[1];td=Path(tempfile.mkdtemp(prefix="hl-backup-"))
db=td/"source.db";enc=td/"backup.enc";restored=td/"restored.db";key=Fernet.generate_key().decode()
env=os.environ.copy();env.update({"DATABASE_PATH":str(db),"BACKUP_ENCRYPTION_KEY":key,"APP_ENV":"development","AUTH_DISABLED":"false","ADMIN_EMAIL":"backup@test.local","ADMIN_PASSWORD":"Backup-Test-Password-2026","SEED_DEMO_DATA":"true"})
try:
    subprocess.run([sys.executable,"-c","import main"],cwd=ROOT,env=env,check=True,capture_output=True,text=True)
    with sqlite3.connect(db) as c:before=c.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
    subprocess.run([sys.executable,str(ROOT/"scripts/backup_db.py"),"--output",str(enc)],cwd=ROOT,env=env,check=True)
    subprocess.run([sys.executable,str(ROOT/"scripts/restore_db.py"),"--input",str(enc),"--destination",str(restored)],cwd=ROOT,env=env,check=True)
    with sqlite3.connect(restored) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        assert c.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]==before
    wrong=env.copy();wrong["BACKUP_ENCRYPTION_KEY"]=Fernet.generate_key().decode()
    r=subprocess.run([sys.executable,str(ROOT/"scripts/restore_db.py"),"--input",str(enc),"--destination",str(td/"wrong.db")],cwd=ROOT,env=wrong,capture_output=True,text=True)
    assert r.returncode!=0 and "decryption failed" in (r.stdout+r.stderr).lower()
    print("PASS encrypted backup, restore, SQLite integrity/schema validation, and wrong-key rejection")
finally:shutil.rmtree(td,ignore_errors=True)
