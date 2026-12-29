"""Offline SQLite snapshot utility. Never export the separate key directory."""
import argparse
import hashlib
import os
from pathlib import Path
import sqlite3
from contextlib import closing


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def copy_db(source, target, restore=False):
    source, target = Path(source).resolve(), Path(target).resolve()
    if not source.is_file() or target.exists() or any(Path(str(target)+s).exists() for s in ("-wal","-shm")):
        raise ValueError("source missing or target already exists")
    if restore and source.with_suffix(".sha256").read_text().strip() != checksum(source):
        raise ValueError("checksum mismatch")
    # Only a closed, checksum-verified snapshot may bypass WAL locking.
    uri = source.as_uri() + ("?mode=ro&immutable=1" if restore else "?mode=ro")
    with closing(sqlite3.connect(uri,uri=True)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] not in (1,2,3):
            raise ValueError("unsupported schema")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='wans' AND type='table'").fetchone():
            raise ValueError("not a MultiWAN database")
        fd = os.open(target,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(target)) as out:
                db.backup(out)
                out.execute("PRAGMA journal_mode=DELETE")
                if out.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or out.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("integrity failure")
            if not restore:
                with target.with_suffix(".sha256").open("x") as stream:
                    stream.write(checksum(target))
        except Exception:
            target.unlink(missing_ok=True)
            raise


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("mode",choices=["snapshot","restore"])
    cli.add_argument("source")
    cli.add_argument("target")
    args=cli.parse_args()
    copy_db(args.source,args.target,args.mode=="restore")
    print("integrity: ok")
