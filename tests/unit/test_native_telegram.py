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
VALID_TOKEN = "123456789:AAH_testToken_AbCdEfGhIjKlMnOpQrStUv"


@pytest.fixture
def tg_mod(monkeypatch, tmp_path):
    key_file = tmp_path / "vault.key"
    key_file.write_bytes(Fernet.generate_key())
    monkeypatch.setitem(sys.modules, "fcntl", NS(LOCK_EX=1, flock=lambda *_: None))

    spec = importlib.util.spec_from_file_location(
        f"native_telegram_test_{id(tmp_path)}", ROOT / "scripts" / "native_telegram.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.base = tmp_path
    mod.keyfile = key_file
    mod.config_path = tmp_path / "telegram.json"
    mod.state_path = tmp_path / "telegram-state.json"
    mod.lock_path = tmp_path / "telegram.lock"
    return mod


def test_config_encryption_validation_and_redaction(tg_mod):
    assert tg_mod.mask_token(VALID_TOKEN) == "123456789:••••StUv"
    redacted = tg_mod.sanitize_error(f"failed url https://api.telegram.org/bot{VALID_TOKEN}/getMe", VALID_TOKEN)
    assert VALID_TOKEN not in redacted
    assert "REDACTED" in redacted

    assert tg_mod.parse_chat_ids("123456789, -100987654321\n123456789") == ["123456789", "-100987654321"]
    with pytest.raises(ValueError, match="Chat ID"):
        tg_mod.parse_chat_ids("abc123")
    with pytest.raises(ValueError, match="Tối đa 16"):
        tg_mod.parse_chat_ids([str(10000 + i) for i in range(17)])

    # Cannot enable without token & chat_ids
    with pytest.raises(ValueError, match="Bot Token"):
        tg_mod.save_config({"enabled": True, "chat_ids": "123456789"})
    with pytest.raises(ValueError, match="Chat ID"):
        tg_mod.save_config({"enabled": True, "token": VALID_TOKEN, "chat_ids": ""})
    with pytest.raises(ValueError, match="Định dạng Bot Token"):
        tg_mod.save_config({"enabled": False, "token": "bad-token"})
    with pytest.raises(ValueError, match="Chu kỳ"):
        tg_mod.save_config({"enabled": False, "poll_interval": 2})

    saved = tg_mod.save_config({
        "enabled": True,
        "token": VALID_TOKEN,
        "chat_ids": "111111, 222222",
        "poll_interval": 20,
        "notify_fail": True,
    })
    assert saved["enabled"] is True
    assert saved["has_token"] is True
    assert saved["token_hint"] == "123456789:••••StUv"
    assert "token_enc" not in saved
    assert VALID_TOKEN not in json.dumps(saved)

    raw_on_disk = tg_mod.config_path.read_text(encoding="utf-8")
    assert VALID_TOKEN not in raw_on_disk
    loaded = tg_mod.load_config()
    assert tg_mod.decrypt_token(loaded["token_enc"]) == VALID_TOKEN

    # Updating other fields with blank token keeps existing token
    saved2 = tg_mod.save_config({"enabled": True, "token": "", "chat_ids": "111111"})
    assert saved2["has_token"] is True
    assert tg_mod.decrypt_token(tg_mod.load_config()["token_enc"]) == VALID_TOKEN

    # clear_token clears secret and prevents enabled=True
    with pytest.raises(ValueError, match="Bot Token"):
        tg_mod.save_config({"enabled": True, "clear_token": True})
    cleared = tg_mod.save_config({"enabled": False, "clear_token": True})
    assert cleared["has_token"] is False
    assert cleared["token_hint"] == ""


def test_diff_wan_states_and_batch_formatting(tg_mod):
    def wan(slot, name, state, ipv4="", port=31000, last_result="", mac="02:00:00:00:00:01"):
        return {
            "slot": slot,
            "name": name,
            "state": state,
            "ipv4": ipv4,
            "ipv4_port": str(port + slot),
            "ipv6_count": 15,
            "ipv6_bound": 15 if state == "activated" else 0,
            "mac": mac,
            "retry": False,
            "pending": False,
            "last_result": last_result,
            "account": "ISP-Demo",
        }

    cfg = {
        "notify_down": True,
        "notify_up": True,
        "notify_added": True,
        "notify_deleted": True,
        "notify_ip_change": True,
        "notify_fail": True,
    }
    prev = {
        "1": wan(1, "WAN 01", "activated", "198.51.100.1"),
        "2": wan(2, "WAN 02", "offline", ""),
        "3": wan(3, "WAN 03", "activated", "198.51.100.3"),
        "4": wan(4, "WAN 04", "offline", ""),
        "5": wan(5, "WAN 05", "offline", "", last_result="old"),
    }
    cur = {
        "1": wan(1, "WAN 01", "offline", ""),
        "2": wan(2, "WAN 02", "activated", "198.51.100.2"),
        "3": wan(3, "WAN 03", "activated", "198.51.100.9"),
        "5": wan(5, "WAN 05", "offline", "", last_result="2026-12-27 ACTIVATION_FAILED"),
        "6": wan(6, "WAN 06", "activated", "198.51.100.6"),
    }
    events = tg_mod.diff_wan_states(prev, cur, cfg)
    kinds = [(e["type"], e["wan"]["slot"]) for e in events]
    assert ("added", 6) in kinds
    assert ("up", 6) in kinds
    assert ("deleted", 4) in kinds
    assert ("down", 1) in kinds
    assert ("up", 2) in kinds
    assert ("ip_change", 3) in kinds
    assert ("fail", 5) in kinds

    batch = tg_mod.format_event_batch(events, cur)
    assert "HÀNG LOẠT" in batch
    assert "WAN 01" in batch
    assert "198.51.100.3" in batch and "198.51.100.9" in batch
    assert "3/5 WAN" in batch

    # Toggle gating disables events cleanly
    muted = {k: False for k in cfg}
    assert tg_mod.diff_wan_states(prev, cur, muted) == []


def test_commands_callbacks_and_authorization(tg_mod, monkeypatch):
    cfg = {"chat_ids": ["111111"], "allow_control": True}
    snap = {
        "wans": {
            "1": {
                "slot": 1,
                "name": "WAN 01",
                "profile": "mw-first",
                "state": "activated",
                "device": "ppp0",
                "parent": "eth0",
                "mac": "02:00:00:04:25:01",
                "ipv4": "198.51.100.82",
                "ipv4_port": "31001",
                "ipv6_port": "33101",
                "ipv6_count": 15,
                "ipv6_bound": 15,
                "prefixes": ["2001:db8::/64"],
                "boot": True,
                "account": "ISP-Demo",
                "retry": False,
                "pending": False,
                "last_result": "ACTIVATED",
                "last_success": "2026-12-27T11:28:00+07:00",
            },
            "2": {
                "slot": 2,
                "name": "WAN 02",
                "profile": "mw-02",
                "state": "offline",
                "device": "",
                "parent": "mwlan02",
                "mac": "02:00:00:00:00:02",
                "ipv4": "",
                "ipv4_port": "31002",
                "ipv6_port": "33201",
                "ipv6_count": 15,
                "ipv6_bound": 0,
                "prefixes": [],
                "boot": True,
                "account": "ISP-Demo",
                "retry": True,
                "pending": False,
                "last_result": "ACTIVATION_FAILED",
                "last_success": "",
            },
        },
        "limit": 20,
        "mux_active": True,
        "ipv6_timer": True,
        "ipv6_failed": False,
        "mux_report": {"speed": [12.5, 4.2], "active": 3, "listeners": 32, "rejected": 0},
    }

    replies = []
    # Unauthorized user is completely ignored
    assert tg_mod.handle_command(
        "/status", "999999", cfg, reply_fn=lambda t, kb=None: replies.append((t, kb)), state_fn=lambda: snap
    ) is False
    assert not replies

    # Read commands work
    assert tg_mod.handle_command(
        "/status@my_bot", "111111", cfg, reply_fn=lambda t, kb=None: replies.append((t, kb)), state_fn=lambda: snap
    ) is True
    assert "1/2" in replies[-1][0] and "12.5" in replies[-1][0]

    tg_mod.handle_command("/wans on", "111111", cfg, reply_fn=lambda t, kb=None: replies.append((t, kb)), state_fn=lambda: snap)
    assert "WAN 01" in replies[-1][0] and "WAN 02" not in replies[-1][0]

    tg_mod.handle_command("/wan 1", "111111", cfg, reply_fn=lambda t, kb=None: replies.append((t, kb)), state_fn=lambda: snap)
    assert "198.51.100.82" in replies[-1][0] and "31001" in replies[-1][0]

    # allow_control=False blocks mutations
    ro_cfg = {"chat_ids": ["111111"], "allow_control": False}
    called = []
    monkeypatch.setattr(tg_mod, "wan_up", lambda slot: called.append(("up", slot)) or "ok")
    tg_mod.handle_command("/up 2", "111111", ro_cfg, reply_fn=lambda t, kb=None: replies.append((t, kb)), state_fn=lambda: snap)
    assert not called and "đang bị tắt" in replies[-1][0]

    # Mutations work when allow_control=True
    tg_mod.handle_command("/up 2", "111111", cfg, reply_fn=lambda t, kb=None: replies.append((t, kb)), state_fn=lambda: snap)
    assert called == [("up", 2)]

    monkeypatch.setattr(
        tg_mod,
        "wan_add",
        lambda name: {"name": name or "WAN 03", "mac": "02:aa:bb:cc:dd:ee", "ipv4": "31003", "ipv6": "33301"},
    )
    tg_mod.handle_command(
        "/addwan WAN Test",
        "111111",
        cfg,
        reply_fn=lambda t, kb=None: replies.append((t, kb)),
        async_fn=lambda job: job(),
        state_fn=lambda: snap,
    )
    assert "WAN Test" in replies[-1][0] and "31003" in replies[-1][0]

    # /delwan asks confirmation first, callback x:del:2 executes delete
    deleted = []
    monkeypatch.setattr(tg_mod, "wan_manage", lambda slot, cmd: deleted.append((cmd, slot)) or "Đã xóa WAN 02.")
    tg_mod.handle_command("/delwan 2", "111111", cfg, reply_fn=lambda t, kb=None: replies.append((t, kb)), state_fn=lambda: snap)
    assert not deleted
    assert replies[-1][1]["inline_keyboard"][0][0]["callback_data"] == "x:del:2"

    sent, edited, answered = [], [], []
    assert tg_mod.handle_callback(
        "x:del:2",
        "999999",
        10,
        "cb1",
        cfg,
        edit_fn=lambda *a: edited.append(a),
        send_fn=lambda *a: sent.append(a),
        answer_fn=lambda *a: answered.append(a),
        async_fn=lambda job: job(),
        state_fn=lambda: snap,
    ) is False
    assert not deleted

    tg_mod.handle_callback(
        "x:del:2",
        "111111",
        10,
        "cb2",
        cfg,
        edit_fn=lambda *a: edited.append(a),
        send_fn=lambda *a: sent.append(a),
        answer_fn=lambda *a: answered.append(a),
        async_fn=lambda job: job(),
        state_fn=lambda: snap,
    )
    assert deleted == [("delete", 2)]
    assert any("Đã xóa WAN 02" in msg[0] for msg in sent)

    # /proxy uses native_mux dynamically
    monkeypatch.setitem(
        sys.modules,
        "native_settings",
        NS(load=lambda: [{"name": "WAN 01", "ipv4": "31001", "ipv6": "33101", "count": 1}], span=lambda s, c: (int(s), int(s) + max(1, c) - 1)),
    )
    monkeypatch.setitem(
        sys.modules,
        "native_mux",
        NS(
            hosts=("192.0.2.10",),
            tail="100.64.0.10",
            snapshot=lambda: {("192.0.2.10", 31001): ("ppp0", "198.51.100.82"), ("192.0.2.10", 33101): ("ppp0", "2001:db8::1")},
        ),
    )
    tg_mod.handle_command("/proxy 1", "111111", cfg, reply_fn=lambda t, kb=None: replies.append((t, kb)), state_fn=lambda: snap)
    assert "192.0.2.10" in replies[-1][0] and "31001" in replies[-1][0] and "33101" in replies[-1][0]


def test_web_telegram_endpoints(monkeypatch, tmp_path, tg_mod):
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
        profiles=("mw-first",),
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
    monkeypatch.setitem(sys.modules, "native_telegram", tg_mod)

    spec = importlib.util.spec_from_file_location(
        f"native_web_tg_test_{id(tmp_path)}", ROOT / "scripts" / "native_web.py"
    )
    web_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(web_mod)
    monkeypatch.setattr(web_mod, "ctl", lambda *a: NS(returncode=1, stdout=b""))

    c = TestClient(
        web_mod.app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        headers={"Origin": "http://127.0.0.1", "X-MultiWAN": "native"},
    )
    assert c.get("/telegram").status_code == 401
    html_page = c.get("/").text
    assert 'id="telegram"' in html_page and 'id="tgForm"' in html_page and 'data-page="telegram"' in html_page

    assert c.post("/login", json={"name": "admin", "password": "InitialPass123!"}).status_code == 200

    init_res = c.get("/telegram")
    assert init_res.status_code == 200
    assert init_res.json()["config"]["has_token"] is False

    save_res = c.post(
        "/telegram",
        json={
            "enabled": True,
            "token": VALID_TOKEN,
            "chat_ids": "123456789",
            "notify_down": True,
            "notify_up": True,
            "notify_added": True,
            "notify_deleted": False,
            "notify_ip_change": True,
            "notify_fail": False,
            "allow_control": True,
            "poll_interval": 15,
        },
    )
    assert save_res.status_code == 200
    body = save_res.json()
    assert body["config"]["enabled"] is True
    assert body["config"]["has_token"] is True
    assert body["config"]["notify_deleted"] is False
    assert VALID_TOKEN not in json.dumps(body)

    # /telegram/test forwards errors as 502 and success as 200
    monkeypatch.setattr(tg_mod, "tg_call", lambda token, method, params=None, timeout=12: {"username": "mw_test_bot"} if method == "getMe" else {"message_id": 1})
    ok_test = c.post("/telegram/test", json={"token": "", "chat_ids": ""})
    assert ok_test.status_code == 200
    assert ok_test.json() == {"ok": True, "bot_username": "mw_test_bot", "sent": 1}

    def fail_tg(*a, **kw):
        raise tg_mod.TelegramAPIError("Bot Token không hợp lệ.", 401)

    monkeypatch.setattr(tg_mod, "tg_call", fail_tg)
    bad_test = c.post("/telegram/test", json={"token": VALID_TOKEN, "chat_ids": "123456789"})
    assert bad_test.status_code == 502
