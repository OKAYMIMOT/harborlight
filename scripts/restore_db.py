"""Restore an encrypted Harborlight SQLite backup after integrity/schema validation."""
import argparse, os, sqlite3, tempfile
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv
load_dotenv()
REQUIRED={"requests","inventory","movements","people","shifts","donors","messages","users","sessions","audit_log"}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True);p.add_argument("--destination",default=os.getenv("DATABASE_PATH","./harborlight.db"))
    p.add_argument("--confirm",action="store_true",help="Required before replacing an existing database")
    a=p.parse_args();key=os.getenv("BACKUP_ENCRYPTION_KEY","").strip().encode()
    if not key:raise SystemExit("BACKUP_ENCRYPTION_KEY is required.")
    src=Path(a.input);dest=Path(a.destination)
    if dest.exists() and not a.confirm:raise SystemExit("Destination exists; use --confirm after taking a current backup.")
    try:raw=Fernet(key).decrypt(src.read_bytes())
    except (InvalidToken,ValueError):raise SystemExit("Backup decryption failed: incorrect key or damaged file.")
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix="harborlight-restore-",suffix=".sqlite",dir=dest.parent);os.close(fd)
    try:
        Path(tmp).write_bytes(raw)
        with sqlite3.connect(tmp) as c:
            if c.execute("PRAGMA integrity_check").fetchone()[0]!="ok":raise SystemExit("SQLite integrity check failed.")
            tables={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not REQUIRED.issubset(tables):raise SystemExit("Backup schema validation failed.")
        if dest.exists():
            rollback=dest.with_suffix(dest.suffix+".pre-restore")
            if rollback.exists():raise SystemExit(f"Rollback file already exists: {rollback}")
            os.replace(dest,rollback)
        os.replace(tmp,dest);os.chmod(dest,0o600)
        print(f"Validated backup restored to {dest}")
    finally:
        try:os.unlink(tmp)
        except OSError:pass
if __name__=="__main__":main()
