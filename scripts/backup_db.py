"""Create a transactionally consistent encrypted SQLite backup.
Set DATABASE_PATH and BACKUP_ENCRYPTION_KEY in the environment.
Generate a key with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""
import argparse, os, sqlite3, tempfile
from pathlib import Path
from cryptography.fernet import Fernet
from dotenv import load_dotenv
load_dotenv()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    source=Path(os.getenv("DATABASE_PATH","./harborlight.db"))
    key=os.getenv("BACKUP_ENCRYPTION_KEY","").strip().encode()
    if not key:raise SystemExit("BACKUP_ENCRYPTION_KEY is required.")
    if not source.exists():raise SystemExit(f"Database not found: {source}")
    cipher=Fernet(key);dest=Path(a.output);dest.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix="harborlight-backup-",suffix=".sqlite");os.close(fd)
    try:
        with sqlite3.connect(source) as src,sqlite3.connect(tmp) as dst:src.backup(dst)
        encrypted=cipher.encrypt(Path(tmp).read_bytes())
        fd,out=tempfile.mkstemp(prefix="harborlight-",suffix=".enc",dir=dest.parent);os.close(fd)
        try:
            Path(out).write_bytes(encrypted);os.chmod(out,0o600);os.replace(out,dest)
        finally:
            try:os.unlink(out)
            except OSError:pass
        print(f"Encrypted backup written: {dest}")
    finally:
        try:os.unlink(tmp)
        except OSError:pass
if __name__=="__main__":main()
