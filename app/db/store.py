import sqlite3
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def write(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield


def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        with write(db):
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 3:
                raise ValueError("unsupported database version")
            for number in range(version+1, 4):
                script = Path(__file__).resolve().parents[2] / f"migrations/{number:03}.sql"
                # Execute statements individually: executescript commits an existing transaction.
                sql = ""
                for line in script.read_text(encoding="utf8").splitlines(True):
                    sql += line
                    if sqlite3.complete_statement(sql):
                        db.execute(sql)
                        sql = ""
                if sql.strip():
                    raise ValueError("incomplete migration")

        return db
    except Exception:
        db.close()
        raise

