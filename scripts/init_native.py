"""Initialize fresh Native state only; never replace existing accounts or keys."""
import os
import getpass
import re
import sys
from pathlib import Path
from argon2 import PasswordHasher
from cryptography.fernet import Fernet

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.db.store import connect

def main():
    if not sys.stdin.isatty() or os.getuid()==0:
        raise SystemExit("Run as the service user on a terminal")
    os.umask(0o077)
    root=Path.home()/".local/share/multiwan-lab"
    key=Path.home()/".config/multiwan-lab/vault.key"
    dbfile=root/"state/simulation.sqlite"
    if key.exists() or dbfile.exists() or any(root.glob("*.enc")):
        raise SystemExit("Existing state detected; refusing to overwrite")
    name=input("Dashboard admin: ").strip()
    pw=getpass.getpass("New password (12-128): ")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}",name) or not 12<=len(pw)<=128 or pw!=getpass.getpass("Repeat: "):
        raise SystemExit("Invalid name or password")
    key.parent.mkdir(parents=True,exist_ok=True)
    dbfile.parent.mkdir(parents=True,exist_ok=True)
    with key.open("xb") as out:
        out.write(Fernet.generate_key())
    db=connect(dbfile)
    with db:
        db.execute("INSERT INTO users(name,digest,role) VALUES(?,?,?)",(name,PasswordHasher().hash(pw),"admin"))
    db.close()
    print("Admin created. Configure a new PPPoE profile before enabling restore.")

if __name__=="__main__":
    main()
