import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from argon2 import PasswordHasher
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.db.store import connect

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def web(monkeypatch, tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True)
    db = connect(state_dir / "simulation.sqlite")
    with db:
        db.execute(
            "INSERT INTO users(name, digest, role) VALUES(?, ?, 'admin')",
            ("admin", PasswordHasher().hash("InitialPass123!")),
        )
    db.close()

    monkeypatch.setenv("MULTIWAN_ADMIN_LAN", "127.0.0.1/24")
    monkeypatch.setenv("MULTIWAN_ADMIN_EXTRA", "")

    def stub(name, **values):
        monkeypatch.setitem(sys.modules, name, NS(**values))

    stub("fcntl", LOCK_EX=1, flock=lambda *_: None)
    stub(
        "native_line",
        base=tmp_path,
        profiles=("mw-first", "mw-02"),
        network_snapshot=lambda: ([], {}),
        status=lambda *a, **kw: {"state": "offline", "addresses": [], "prefixes": []},
        success_file=lambda p: tmp_path / f"last-{p}",
    )
    stub("native_ipv6_manager", display_record=lambda i: {})
    stub("native_settings", load=lambda: [], limit=lambda: 16, span=lambda s, c: (33001, 33001))
    stub("native_pppoe", catalog=lambda: [])
    stub("native_acl", networks=lambda s: [], validate=lambda d: None)
    stub(
        "native_performance",
        load=lambda: {},
        defaults={},
        spec={},
        tasks=lambda: None,
        FD_LIMIT=16384,
        budget=lambda *a: 0,
        save=lambda *a: None,
    )
    stub(
        "native_telegram",
        TelegramAPIError=type("TelegramAPIError", (RuntimeError,), {}),
        public_config=lambda: {"enabled": False, "has_token": False, "chat_ids": []},
        read_runtime_status=lambda: None,
        save_config=lambda payload: payload,
        test_connection=lambda *a: {"ok": True, "bot_username": "testbot", "sent": 1},
    )

    spec = importlib.util.spec_from_file_location(
        f"native_web_test_{id(tmp_path)}", ROOT / "scripts" / "native_web.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _client(app, base_url="http://127.0.0.1"):
    return TestClient(
        app,
        base_url=base_url,
        client=("127.0.0.1", 50000),
        headers={"Origin": base_url, "X-MultiWAN": "native"},
    )


def test_admins_crud_and_sessions(web):
    c1 = _client(web.app)
    c2 = _client(web.app)
    c3 = _client(web.app)

    # Unauthenticated rejected
    assert c1.get("/admins").status_code == 401
    html = c1.get("/").text
    for marker in ("selfAdminForm", "addAdminForm", "adminList"):
        assert marker in html

    # Login two sessions for admin
    assert c1.post("/login", json={"name": "admin", "password": "InitialPass123!"}).status_code == 200
    assert c2.post("/login", json={"name": "admin", "password": "InitialPass123!"}).status_code == 200
    assert c1.get("/admins").json() == {"current": "admin", "admins": ["admin"]}

    # Validation on add
    assert c1.post("/admins/add", json={"name": "a!", "password": "ValidPassword123!"}).status_code == 422
    assert c1.post("/admins/add", json={"name": "admin2", "password": "short"}).status_code == 422
    assert c1.post("/admins/add", json={"name": "ADMIN", "password": "ValidPassword123!"}).status_code == 409

    # Add second admin and log in with c3
    res = c1.post("/admins/add", json={"name": "admin2", "password": "SecondPassword123!"})
    assert res.status_code == 200
    assert res.json() == {"ok": True, "current": "admin", "admins": ["admin", "admin2"]}
    assert c3.post("/login", json={"name": "admin2", "password": "SecondPassword123!"}).status_code == 200
    assert c3.get("/admins").json()["current"] == "admin2"

    # Self-update validation
    assert c1.post("/admins/self", json={"current_password": "WrongPassword!", "new_name": "boss"}).status_code == 401
    assert c1.post("/admins/self", json={"current_password": "InitialPass123!", "new_name": "", "new_password": ""}).status_code == 422
    assert c1.post("/admins/self", json={"current_password": "InitialPass123!", "new_name": "ADMIN2"}).status_code == 409
    assert c1.post("/admins/self", json={"current_password": "InitialPass123!", "new_password": "short"}).status_code == 422

    # Rename + password change keeps c1, revokes c2, updates login credentials
    upd = c1.post(
        "/admins/self",
        json={
            "current_password": "InitialPass123!",
            "new_name": "boss",
            "new_password": "BrandNewPassword123!",
        },
    )
    assert upd.status_code == 200
    assert upd.json() == {"ok": True, "current": "boss", "admins": ["admin2", "boss"]}
    assert c1.get("/admins").json()["current"] == "boss"
    assert c2.get("/admins").status_code == 401

    c_old = _client(web.app)
    assert c_old.post("/login", json={"name": "admin", "password": "InitialPass123!"}).status_code == 401
    assert c_old.post("/login", json={"name": "boss", "password": "BrandNewPassword123!"}).status_code == 200

    # Cannot delete self; deleting admin2 revokes c3 and blocks future login
    assert c1.post("/admins/delete", json={"name": "boss"}).status_code == 422
    assert c1.post("/admins/delete", json={"name": "ghost"}).status_code == 404
    deleted = c1.post("/admins/delete", json={"name": "admin2"})
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "current": "boss", "admins": ["boss"]}
    assert c3.get("/admins").status_code == 401
    assert c_old.post("/login", json={"name": "admin2", "password": "SecondPassword123!"}).status_code == 401


def test_pppoe_delete(monkeypatch, tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True)
    key_file = tmp_path / "vault.key"
    key_bytes = Fernet.generate_key()
    key_file.write_bytes(key_bytes)
    cipher = Fernet(key_bytes)
    db = connect(state_dir / "simulation.sqlite")
    with db:
        db.execute(
            "INSERT INTO users(name, digest, role) VALUES(?, ?, 'admin')",
            ("admin", PasswordHasher().hash("InitialPass123!")),
        )
        db.execute("INSERT INTO vault(ref, ciphertext) VALUES(?, ?)", ("user:ppp.home", cipher.encrypt(b"legacyuser")))
        db.execute("INSERT INTO vault(ref, ciphertext) VALUES(?, ?)", ("ppp.home", cipher.encrypt(b"legacypass")))
    db.close()

    monkeypatch.setenv("MULTIWAN_ADMIN_LAN", "127.0.0.1/24")
    monkeypatch.setenv("MULTIWAN_ADMIN_EXTRA", "")

    def stub(name, **values):
        monkeypatch.setitem(sys.modules, name, NS(**values))

    stub("fcntl", LOCK_EX=1, flock=lambda *_: None)
    stub(
        "native_line",
        base=tmp_path,
        profiles=("mw-first", "mw-02", "mw-03", "mw-04"),
        network_snapshot=lambda: ([], {}),
        status=lambda *a, **kw: {"state": "offline", "addresses": [], "prefixes": []},
        success_file=lambda p: tmp_path / f"last-{p}",
    )
    stub("native_ipv6_manager", display_record=lambda i: {})

    pppoe_spec = importlib.util.spec_from_file_location(
        f"native_pppoe_test_{id(tmp_path)}", ROOT / "scripts" / "native_pppoe.py"
    )
    pppoe_mod = importlib.util.module_from_spec(pppoe_spec)
    pppoe_spec.loader.exec_module(pppoe_mod)
    pppoe_mod.root = tmp_path
    pppoe_mod.keyfile = key_file
    monkeypatch.setitem(sys.modules, "native_pppoe", pppoe_mod)

    settings_spec = importlib.util.spec_from_file_location(
        f"native_settings_test_{id(tmp_path)}", ROOT / "scripts" / "native_settings.py"
    )
    settings_mod = importlib.util.module_from_spec(settings_spec)
    settings_spec.loader.exec_module(settings_mod)
    monkeypatch.setitem(sys.modules, "native_settings", settings_mod)

    stub("native_acl", networks=lambda s: [], validate=lambda d: None)
    stub(
        "native_performance",
        load=lambda: {},
        defaults={},
        spec={},
        tasks=lambda: None,
        FD_LIMIT=16384,
        budget=lambda *a: 0,
        save=lambda *a: None,
    )
    stub(
        "native_telegram",
        TelegramAPIError=type("TelegramAPIError", (RuntimeError,), {}),
        public_config=lambda: {"enabled": False, "has_token": False, "chat_ids": []},
        read_runtime_status=lambda: None,
        save_config=lambda payload: payload,
        test_connection=lambda *a: {"ok": True, "bot_username": "testbot", "sent": 1},
    )

    web_spec = importlib.util.spec_from_file_location(
        f"native_web_pppoe_test_{id(tmp_path)}", ROOT / "scripts" / "native_web.py"
    )
    web_mod = importlib.util.module_from_spec(web_spec)
    web_spec.loader.exec_module(web_mod)

    c = _client(web_mod.app)
    assert c.post("/pppoe/delete", json={"ref": "isp-0123456789abcdef"}).status_code == 401
    assert c.post("/login", json={"name": "admin", "password": "InitialPass123!"}).status_code == 200
    assert "/pppoe/delete" in c.get("/").text

    # Invalid or nonexistent refs rejected
    assert c.post("/pppoe/delete", json={"ref": "bad-ref"}).status_code == 422
    assert c.post("/pppoe/delete", json={"ref": "isp-0123456789abcdef"}).status_code == 404

    # Deleting ppp.home succeeds, cleans vault, creates tombstone, unassigns WAN 01 (both implicit and explicit), and 2nd delete -> 404
    settings_file = tmp_path / "wan-settings.json"
    settings_file.write_text(json.dumps([
        {"name": "WAN 01", "boot": False, "count": 0, "ipv4": "31001", "ipv6": "33001"},
        {"name": "WAN 02", "ref": "ppp.home", "boot": False, "count": 0, "ipv4": "31002", "ipv6": "33301"},
        None,
        None,
    ]))
    del_def = c.post("/pppoe/delete", json={"ref": "ppp.home"})
    assert del_def.status_code == 200
    assert del_def.json() == {"deleted": "ppp.home"}
    assert (tmp_path / "ppp.home.deleted").exists()
    assert not any(a["ref"] == "ppp.home" for a in pppoe_mod.catalog())
    assert json.loads(settings_file.read_text())[0]["ref"] == ""
    assert json.loads(settings_file.read_text())[1]["ref"] == ""
    import sqlite3
    with sqlite3.connect(state_dir / "simulation.sqlite") as check_db:
        assert check_db.execute("SELECT COUNT(*) FROM vault").fetchone()[0] == 0
    assert c.post("/pppoe/delete", json={"ref": "ppp.home"}).status_code == 404

    # Create custom profile, assign to WAN 01, delete directly -> succeeds, removes .enc, unassigns WAN 01
    created = c.post(
        "/pppoe",
        json={"ref": "", "name": "Viettel Test", "user": "user01", "password": "pass01", "service": "", "mtu": 0},
    )
    assert created.status_code == 200
    ref = created.json()["ref"]
    assert (tmp_path / f"{ref}.enc").exists()

    rows = [
        {"name": "WAN 01", "ref": ref, "boot": False, "count": 0, "ipv4": "31001", "ipv6": "33001"},
        {"name": "WAN 02", "ref": "", "boot": False, "count": 0, "ipv4": "31002", "ipv6": "33301"},
        None,
        None,
    ]
    settings_mod.validate(rows)
    settings_file.write_text(json.dumps(rows))

    res_del = c.post("/pppoe/delete", json={"ref": ref})
    assert res_del.status_code == 200
    assert res_del.json() == {"deleted": ref}
    assert not (tmp_path / f"{ref}.enc").exists()
    updated_rows = json.loads(settings_file.read_text())
    assert updated_rows[0]["ref"] == ""
    settings_mod.validate(updated_rows)

    with pytest.raises(ValueError, match="Hồ sơ PPPoE không tồn tại"):
        settings_mod.validate([
            {"name": "WAN 01", "ref": "ppp.home", "boot": False, "count": 0, "ipv4": "31001", "ipv6": "33001"},
            None, None, None,
        ])
    with pytest.raises(ValueError, match="Hồ sơ PPPoE không tồn tại"):
        settings_mod.validate([
            {"name": "WAN 01", "ref": ref, "boot": False, "count": 0, "ipv4": "31001", "ipv6": "33001"},
            None, None, None,
        ])


def test_wan_auto_assign_pppoe(monkeypatch, tmp_path):
    key_file = tmp_path / "vault.key"
    key_file.write_bytes(Fernet.generate_key())

    def stub(name, **values):
        monkeypatch.setitem(sys.modules, name, NS(**values))

    stub("fcntl", LOCK_EX=1, flock=lambda *_: None)
    stub(
        "native_line",
        base=tmp_path,
        profiles=("mw-first", "mw-02", "mw-03", "mw-04"),
        status=lambda *a, **kw: {"state": "offline"},
    )
    stub("native_performance", load=dict, tail_host=lambda: None, budget=lambda *_: None)

    pppoe_spec = importlib.util.spec_from_file_location(
        f"native_pppoe_auto_{id(tmp_path)}", ROOT / "scripts" / "native_pppoe.py"
    )
    pppoe_mod = importlib.util.module_from_spec(pppoe_spec)
    pppoe_spec.loader.exec_module(pppoe_mod)
    pppoe_mod.root = tmp_path
    pppoe_mod.keyfile = key_file
    monkeypatch.setitem(sys.modules, "native_pppoe", pppoe_mod)

    settings_spec = importlib.util.spec_from_file_location(
        f"native_settings_auto_{id(tmp_path)}", ROOT / "scripts" / "native_settings.py"
    )
    settings_mod = importlib.util.module_from_spec(settings_spec)
    settings_spec.loader.exec_module(settings_mod)
    monkeypatch.setitem(sys.modules, "native_settings", settings_mod)

    monkeypatch.setattr(settings_mod.subprocess, "check_output", lambda *a, **kw: "")
    monkeypatch.setitem(
        settings_mod.save.__globals__,
        "commit",
        lambda rows: settings_mod.path.write_text(json.dumps(rows)),
    )

    # 1. Delete ppp.home -> 0 profiles left -> default_ref() == "" and creating a WAN leaves ref unset
    pppoe_mod.remove("ppp.home")
    assert pppoe_mod.default_ref() == ""
    settings_mod.path.write_text(json.dumps([None, None, None, None]))
    created_empty = settings_mod.save(None, add_name="")
    assert "ref" not in created_empty

    # 2. Create first profile "home" -> auto-assigns unassigned WAN 01 and becomes default for new WAN 02
    ref1 = pppoe_mod.store("", "home", "u1", "p1", "", 0)
    assert pppoe_mod.default_ref() == ref1
    rows_after_first = json.loads(settings_mod.path.read_text())
    assert rows_after_first[0]["ref"] == ref1

    created_wan2 = settings_mod.save(None, add_name="")
    assert created_wan2["ref"] == ref1

    # 3. Adding a 2nd profile does NOT overwrite WANs already assigned to ref1
    ref2 = pppoe_mod.store("", "second", "u2", "p2", "", 0)
    assert ref2 != ref1
    rows_after_second = json.loads(settings_mod.path.read_text())
    assert rows_after_second[0]["ref"] == ref1
    assert rows_after_second[1]["ref"] == ref1
