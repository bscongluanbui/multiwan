from pathlib import Path
import subprocess
import sys


def test_database_is_temporary(db, tmp_path):
    path = db.execute("PRAGMA database_list").fetchone()[2]
    assert Path(path).parent == tmp_path
    assert db.execute("PRAGMA foreign_keys").fetchone() == (1,)


def test_import_no_network_or_process():
    code = """
import sys
def guard(event, args):
    if event in {"socket.bind", "socket.connect", "subprocess.Popen", "os.system"}:
        raise AssertionError(event)
sys.addaudithook(guard)
from app.main import create_app
create_app()
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=20)
