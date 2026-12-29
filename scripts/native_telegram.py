"""Telegram Bot control and WAN event monitor for MultiWAN Native."""
from __future__ import annotations

import fcntl
import html
import json
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from cryptography.fernet import Fernet, InvalidToken

base = Path.home() / ".local/share/multiwan-lab"
keyfile = Path.home() / ".config/multiwan-lab/vault.key"
config_path = base / "telegram.json"
state_path = base / "telegram-state.json"
lock_path = base / "telegram.lock"

VN_TZ = timezone(timedelta(hours=7))
TOKEN_RE = re.compile(r"^\d{6,15}:[A-Za-z0-9_-]{20,80}$")
CHAT_ID_RE = re.compile(r"^-?\d{5,20}$")
FAILURE_CODES = (
    "ACTIVATION_FAILED",
    "HOME_OFFLINE",
    "NO_PPPOE_PROFILE",
    "PROFILE_MISMATCH",
    "NM_PROFILE_ERROR",
    "PROVISION_FAILED",
    "DOWN_FAILED",
)
CONTROL_OP_LABELS = {
    "up": "kết nối",
    "stop": "ngắt kết nối",
    "reconnect": "quay lại",
    "retry": "hẹn thử lại",
    "cancel": "hủy lịch thử lại",
    "v6recover": "xin lại prefix IPv6",
    "delete": "xóa",
}

DEFAULTS = {
    "enabled": False,
    "token_enc": "",
    "token_hint": "",
    "chat_ids": [],
    "notify_down": True,
    "notify_up": True,
    "notify_added": True,
    "notify_deleted": True,
    "notify_ip_change": True,
    "notify_fail": False,
    "allow_control": True,
    "poll_interval": 15,
}

BOOL_KEYS = (
    "enabled",
    "notify_down",
    "notify_up",
    "notify_added",
    "notify_deleted",
    "notify_ip_change",
    "notify_fail",
    "allow_control",
)

BOT_COMMANDS = [
    {"command": "menu", "description": "Mở bảng điều khiển chính"},
    {"command": "status", "description": "Tổng quan trạng thái các WAN"},
    {"command": "wans", "description": "Danh sách WAN (all/on/off/wait)"},
    {"command": "wan", "description": "Chi tiết & nút điều khiển 1 WAN"},
    {"command": "up", "description": "Kết nối WAN theo số thứ tự"},
    {"command": "stop", "description": "Ngắt kết nối WAN theo số"},
    {"command": "retry", "description": "Quay lại WAN ngay"},
    {"command": "cancel", "description": "Hủy lịch tự thử lại của WAN"},
    {"command": "addwan", "description": "Thêm WAN mới"},
    {"command": "delwan", "description": "Xóa WAN (có xác nhận)"},
    {"command": "proxy", "description": "Danh sách cổng proxy đang mở"},
    {"command": "perf", "description": "Tốc độ worker & tài nguyên box"},
    {"command": "help", "description": "Hướng dẫn các lệnh"},
]


class TelegramAPIError(RuntimeError):
    """Sanitized Telegram API or transport error."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


def runtime_status_path() -> Path:
    uid = os.getuid() if hasattr(os, "getuid") else 0
    return Path("/run/user") / str(uid) / "mw-telegram.json"


def _now_iso() -> str:
    return datetime.now(VN_TZ).isoformat(timespec="seconds")


def _now_str() -> str:
    return datetime.now(VN_TZ).strftime("%d/%m/%Y %H:%M:%S")


def _atomic_write_json(target: Path, data: dict, mode: int = 0o600) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent, delete=False
    ) as tmp:
        json.dump(data, tmp, indent=2, ensure_ascii=False)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_name = tmp.name
    os.chmod(tmp_name, mode)
    os.replace(tmp_name, target)
    if hasattr(os, "O_DIRECTORY"):
        fd = os.open(target.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def mask_token(token: str) -> str:
    t = (token or "").strip()
    if not t:
        return ""
    if ":" not in t:
        return "•••"
    bot_id, secret = t.split(":", 1)
    tail = secret[-4:] if len(secret) >= 4 else secret
    return f"{bot_id}:••••{tail}"


def sanitize_error(msg: object, token: str = "") -> str:
    text = str(msg or "").strip()
    if token:
        text = text.replace(token, "[REDACTED]")
    text = re.sub(r"bot\d{6,15}:[A-Za-z0-9_-]{10,}", "bot[REDACTED]", text)
    text = re.sub(r"\b\d{6,15}:[A-Za-z0-9_-]{20,80}\b", "[REDACTED]", text)
    return text[:240]


def parse_chat_ids(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        parts = [str(x).strip() for x in raw if str(x).strip()]
    elif isinstance(raw, str):
        parts = [p for p in re.split(r"[,;\s]+", raw.strip()) if p]
    else:
        raise ValueError("Danh sách Chat ID không hợp lệ.")
    seen: list[str] = []
    for item in parts:
        if not CHAT_ID_RE.fullmatch(item):
            raise ValueError(f"Chat ID không hợp lệ: {item}")
        if item not in seen:
            seen.append(item)
    if len(seen) > 16:
        raise ValueError("Tối đa 16 Chat ID được phép.")
    return seen


def encrypt_token(token: str) -> str:
    if not keyfile.exists():
        raise ValueError("Thiếu khóa mã hóa vault.key trên box.")
    return Fernet(keyfile.read_bytes()).encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_token(token_enc: str) -> str:
    if not token_enc:
        return ""
    if not keyfile.exists():
        raise ValueError("Thiếu khóa mã hóa vault.key trên box.")
    try:
        return Fernet(keyfile.read_bytes()).decrypt(token_enc.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Không giải mã được Bot Token. Hãy nhập lại token.") from exc


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    cfg["chat_ids"] = []
    if config_path.exists():
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for k in BOOL_KEYS:
                if k in raw:
                    cfg[k] = bool(raw[k])
            if isinstance(raw.get("token_enc"), str):
                cfg["token_enc"] = raw["token_enc"]
            if isinstance(raw.get("token_hint"), str):
                cfg["token_hint"] = raw["token_hint"]
            if "chat_ids" in raw:
                try:
                    cfg["chat_ids"] = parse_chat_ids(raw["chat_ids"])
                except ValueError:
                    cfg["chat_ids"] = []
            if isinstance(raw.get("poll_interval"), int) and not isinstance(
                raw.get("poll_interval"), bool
            ):
                cfg["poll_interval"] = max(5, min(300, raw["poll_interval"]))
    return cfg


def public_config(cfg: dict | None = None) -> dict:
    c = load_config() if cfg is None else cfg
    return {
        "enabled": bool(c["enabled"]),
        "has_token": bool(c["token_enc"]),
        "token_hint": c["token_hint"],
        "chat_ids": list(c["chat_ids"]),
        "notify_down": bool(c["notify_down"]),
        "notify_up": bool(c["notify_up"]),
        "notify_added": bool(c["notify_added"]),
        "notify_deleted": bool(c["notify_deleted"]),
        "notify_ip_change": bool(c["notify_ip_change"]),
        "notify_fail": bool(c["notify_fail"]),
        "allow_control": bool(c["allow_control"]),
        "poll_interval": int(c["poll_interval"]),
    }


def save_config(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu cấu hình Telegram không hợp lệ.")
    base.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cfg = load_config()
        clear_token = bool(payload.get("clear_token", False))
        new_token = str(payload.get("token") or "").strip()
        if clear_token:
            cfg["token_enc"] = ""
            cfg["token_hint"] = ""
        elif new_token:
            if not TOKEN_RE.fullmatch(new_token):
                raise ValueError("Định dạng Bot Token không hợp lệ (ví dụ: 123456789:AAH...).")
            cfg["token_enc"] = encrypt_token(new_token)
            cfg["token_hint"] = mask_token(new_token)
        if "chat_ids" in payload:
            cfg["chat_ids"] = parse_chat_ids(payload["chat_ids"])
        for k in BOOL_KEYS:
            if k in payload:
                if type(payload[k]) is not bool:
                    raise ValueError(f"Giá trị {k} phải là true/false.")
                cfg[k] = payload[k]
        if "poll_interval" in payload:
            interval = payload["poll_interval"]
            if type(interval) is not int or not 5 <= interval <= 300:
                raise ValueError("Chu kỳ kiểm tra phải là số nguyên từ 5 đến 300 giây.")
            cfg["poll_interval"] = interval
        if cfg["enabled"]:
            if not cfg["token_enc"]:
                raise ValueError("Hãy nhập Bot Token trước khi bật Telegram Bot.")
            if not cfg["chat_ids"]:
                raise ValueError("Hãy nhập ít nhất một Chat ID được phép trước khi bật Bot.")
        _atomic_write_json(config_path, cfg, 0o600)
        return public_config(cfg)


def read_runtime_status() -> dict | None:
    path = runtime_status_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def write_runtime_status(data: dict) -> None:
    try:
        _atomic_write_json(runtime_status_path(), data, 0o600)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Telegram Bot HTTP client (stdlib urllib only)
# ---------------------------------------------------------------------------

def tg_call(token: str, method: str, params: dict | None = None, *, timeout: int = 12) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = json.dumps(params or {}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except OSError:
            pass
        desc = ""
        try:
            parsed = json.loads(raw)
            desc = str(parsed.get("description") or "")
        except ValueError:
            desc = raw
        clean = sanitize_error(desc, token)
        if exc.code == 401:
            raise TelegramAPIError("Bot Token không hợp lệ hoặc đã bị thu hồi.", 401) from None
        if exc.code == 409:
            raise TelegramAPIError("Token đang được sử dụng bởi phiên polling/webhook khác.", 409) from None
        if exc.code == 429:
            raise TelegramAPIError("Telegram đang giới hạn tốc độ gửi tin. Hãy thử lại sau.", 429) from None
        if exc.code == 400:
            raise TelegramAPIError(clean or "Yêu cầu Telegram không hợp lệ (kiểm tra Chat ID).", 400) from None
        raise TelegramAPIError(f"Telegram lỗi HTTP {exc.code}: {clean}".strip(), exc.code) from None
    except urllib.error.URLError as exc:
        raise TelegramAPIError(
            f"Không kết nối được api.telegram.org: {sanitize_error(exc.reason, token)}"
        ) from None
    except (OSError, TimeoutError) as exc:
        raise TelegramAPIError(f"Lỗi mạng khi gọi Telegram: {sanitize_error(exc, token)}") from None
    try:
        parsed = json.loads(raw)
    except ValueError:
        raise TelegramAPIError("Phản hồi từ Telegram không phải JSON hợp lệ.") from None
    if not parsed.get("ok"):
        code = parsed.get("error_code")
        desc = sanitize_error(parsed.get("description") or "Lỗi không xác định", token)
        raise TelegramAPIError(desc, code if isinstance(code, int) else None)
    result = parsed.get("result")
    return result if isinstance(result, dict) else {"value": result}


def _split_chunks(text: str, limit: int = 3900) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in text.splitlines(keepends=True):
        if len(line) > limit:
            if cur:
                chunks.append("".join(cur).rstrip())
                cur = []
                cur_len = 0
            for idx in range(0, len(line), limit):
                chunks.append(line[idx : idx + limit])
            continue
        if cur_len + len(line) > limit and cur:
            chunks.append("".join(cur).rstrip())
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += len(line)
    if cur:
        chunks.append("".join(cur).rstrip())
    return chunks or [text[:limit]]


def send_message(token: str, chat_id: str | int, text: str, reply_markup: dict | None = None) -> None:
    chunks = _split_chunks(text)
    for idx, chunk in enumerate(chunks):
        params: dict = {
            "chat_id": str(chat_id),
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None and idx == len(chunks) - 1:
            params["reply_markup"] = reply_markup
        tg_call(token, "sendMessage", params)


def edit_message(
    token: str,
    chat_id: str | int,
    message_id: int,
    text: str,
    reply_markup: dict | None = None,
) -> None:
    params: dict = {
        "chat_id": str(chat_id),
        "message_id": int(message_id),
        "text": text[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup is not None:
        params["reply_markup"] = reply_markup
    try:
        tg_call(token, "editMessageText", params)
    except TelegramAPIError as exc:
        if exc.code == 400 and "not modified" in str(exc).lower():
            return
        raise


def answer_callback(token: str, callback_id: str, text: str = "") -> None:
    params: dict = {"callback_query_id": callback_id}
    if text:
        params["text"] = text[:190]
    try:
        tg_call(token, "answerCallbackQuery", params, timeout=6)
    except TelegramAPIError:
        pass


def test_connection(token_input: str = "", chat_ids_input=None) -> dict:
    cfg = load_config()
    raw_token = (token_input or "").strip()
    if raw_token:
        if not TOKEN_RE.fullmatch(raw_token):
            raise ValueError("Định dạng Bot Token không hợp lệ (ví dụ: 123456789:AAH...).")
        token = raw_token
    else:
        token = decrypt_token(cfg["token_enc"])
        if not token:
            raise ValueError("Chưa có Bot Token. Hãy nhập Bot Token trước.")

    if chat_ids_input is None or (isinstance(chat_ids_input, str) and not chat_ids_input.strip()):
        targets = list(cfg["chat_ids"])
    elif isinstance(chat_ids_input, (list, tuple)) and not [x for x in chat_ids_input if str(x).strip()]:
        targets = list(cfg["chat_ids"])
    else:
        targets = parse_chat_ids(chat_ids_input)

    if not targets:
        raise ValueError("Chưa có Chat ID. Hãy nhập ít nhất một Chat ID.")

    me = tg_call(token, "getMe", timeout=10)
    username = str(me.get("username") or "")
    summary_line = ""
    try:
        snap = collect_wan_state()
        wans = snap["wans"]
        online = sum(1 for w in wans.values() if w["state"] == "activated")
        summary_line = f"\nTrạng thái hiện tại: <b>{online}/{len(wans)} WAN</b> đang online."
    except Exception:
        pass

    msg = (
        "<b>MultiWAN Native · Kết nối Telegram thành công</b>\n"
        f"Bot: @{html.escape(username or 'unknown')}\n"
        f"Thời gian: <code>{_now_str()}</code>"
        f"{summary_line}\n\n"
        "Gửi /menu để mở bảng điều khiển nhanh."
    )
    sent = 0
    for cid in targets:
        send_message(token, cid, msg)
        sent += 1
    return {"ok": True, "bot_username": username, "sent": sent}


# ---------------------------------------------------------------------------
# WAN Snapshot & Event Diff Engine
# ---------------------------------------------------------------------------

def _ctl(*args: str, timeout: int = 8) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, timeout=timeout)


def _last_result_for(idx: int, profile: str) -> str:
    p = base / ("last-result" if idx == 0 else f"last-result-{profile}")
    try:
        return p.read_text(encoding="utf-8", errors="replace").strip()[:160]
    except OSError:
        return ""


def _last_success_for(profile: str) -> str:
    p = base / f"last-success-{profile}"
    try:
        return p.read_text(encoding="utf-8", errors="replace").strip()[:64]
    except OSError:
        return ""


def collect_wan_state() -> dict:
    import native_ipv6_manager as v6
    import native_line
    import native_pppoe as isp
    import native_settings as prefs

    snapshot = native_line.network_snapshot()
    rows = prefs.load()
    unit_res = _ctl("list-units", "--all", "--plain", "--no-legend", "--no-pager", "mw-*.timer", "mw-*.service")
    states = {}
    if unit_res.returncode == 0:
        states = {
            fields[0]: fields[2]
            for line in unit_res.stdout.decode("utf-8", errors="replace").splitlines()
            if len(fields := line.split()) >= 3
        }
    accounts = {a["ref"]: a["name"] for a in isp.catalog()}
    has_default = isp.default in accounts
    wans: dict[str, dict] = {}
    for idx, row in enumerate(rows):
        if not row:
            continue
        slot = idx + 1
        profile = native_line.profiles[idx]
        st = native_line.status(profile, snapshot)
        ipv4 = next((a for a in st.get("addresses", ()) if ":" not in a), "")
        v6_bound = 0
        try:
            rec = v6.display_record(idx)
            v6_bound = len(
                [
                    a
                    for j, a in enumerate(rec.get("addresses", ()))
                    if j < row["count"] and a in st.get("addresses", ())
                ]
            )
        except (OSError, ValueError):
            pass
        suffix = f"@{profile}" if idx else ""
        ref = row.get("ref", isp.default if has_default else "")
        wans[str(slot)] = {
            "slot": slot,
            "name": row.get("name") or f"WAN {slot:02d}",
            "profile": profile,
            "state": st.get("state", "offline"),
            "device": st.get("device") or "",
            "parent": st.get("parent") or "",
            "mac": st.get("mac") or "",
            "ipv4": ipv4,
            "ipv4_port": row.get("ipv4", ""),
            "ipv6_port": row.get("ipv6", ""),
            "ipv6_count": int(row.get("count", 0)),
            "ipv6_bound": v6_bound,
            "prefixes": list(st.get("prefixes", ())),
            "boot": bool(row.get("boot", False)),
            "account": accounts.get(ref, "Chưa gán PPPoE" if not ref else ref),
            "retry": states.get(f"mw-retry{suffix}.timer") == "active",
            "pending": states.get(f"mw-up{suffix}.service") == "activating",
            "last_result": _last_result_for(idx, profile),
            "last_success": _last_success_for(profile),
        }

    mux_report = None
    try:
        perf_path = Path("/run/user") / str(os.getuid()) / "mw-performance.json"
        rep = json.loads(perf_path.read_text(encoding="utf-8"))
        if time.time() - rep.get("time", 0) <= 15:
            mux_report = rep
    except (OSError, ValueError, KeyError, TypeError):
        pass

    return {
        "time": _now_iso(),
        "wans": wans,
        "limit": prefs.limit(),
        "mux_active": states.get("mw-mux.service") == "active",
        "ipv6_timer": states.get("mw-ipv6.timer") == "active",
        "ipv6_failed": states.get("mw-ipv6.service") == "failed",
        "mux_report": mux_report,
    }


def _failure_code(text: str) -> str:
    upper = (text or "").upper()
    for code in FAILURE_CODES:
        if code in upper:
            return code
    return ""


def diff_wan_states(prev_wans: dict, cur_wans: dict, cfg: dict) -> list[dict]:
    events: list[dict] = []
    prev_keys = set(prev_wans.keys())
    cur_keys = set(cur_wans.keys())

    for key in sorted(cur_keys - prev_keys, key=lambda x: int(x)):
        cur = cur_wans[key]
        if cfg.get("notify_added", True):
            events.append({"type": "added", "wan": cur})
        if cur.get("state") == "activated" and cfg.get("notify_up", True):
            events.append({"type": "up", "wan": cur})

    for key in sorted(prev_keys - cur_keys, key=lambda x: int(x)):
        if cfg.get("notify_deleted", True):
            events.append({"type": "deleted", "wan": prev_wans[key]})

    for key in sorted(prev_keys & cur_keys, key=lambda x: int(x)):
        old = prev_wans[key]
        cur = cur_wans[key]
        old_on = old.get("state") == "activated"
        cur_on = cur.get("state") == "activated"
        if old_on and not cur_on:
            if cfg.get("notify_down", True):
                events.append({"type": "down", "wan": cur, "old_ip": old.get("ipv4", "")})
        elif not old_on and cur_on:
            if cfg.get("notify_up", True):
                events.append({"type": "up", "wan": cur})
        elif old_on and cur_on:
            old_ip = old.get("ipv4", "")
            cur_ip = cur.get("ipv4", "")
            if old_ip and cur_ip and old_ip != cur_ip and cfg.get("notify_ip_change", True):
                events.append({"type": "ip_change", "wan": cur, "old_ip": old_ip})
        if not cur_on and cfg.get("notify_fail", False):
            old_res = old.get("last_result", "")
            cur_res = cur.get("last_result", "")
            code = _failure_code(cur_res)
            if cur_res and cur_res != old_res and code:
                events.append({"type": "fail", "wan": cur, "code": code})

    return events


def format_event_batch(events: list[dict], cur_wans: dict) -> str:
    online = sum(1 for w in cur_wans.values() if w.get("state") == "activated")
    total = len(cur_wans)
    footer = f"\nTổng quan: <b>{online}/{total} WAN</b> online · <code>{_now_str()}</code>"

    def _one_line(ev: dict) -> str:
        w = ev["wan"]
        name = html.escape(str(w.get("name", f"WAN {w.get('slot', '?')}")))
        kind = ev["type"]
        if kind == "down":
            old_ip = html.escape(ev.get("old_ip") or w.get("ipv4") or "—")
            return f"🔴 <b>{name}</b> mất kết nối (IP cũ: <code>{old_ip}</code>)"
        if kind == "up":
            ip = html.escape(w.get("ipv4") or "—")
            v6 = f" · IPv6 {w.get('ipv6_bound', 0)}/{w.get('ipv6_count', 0)}" if w.get("ipv6_count") else ""
            return f"🟢 <b>{name}</b> đã online · <code>{ip}</code> · cổng <code>{html.escape(str(w.get('ipv4_port', '')))}</code>{v6}"
        if kind == "added":
            mac = html.escape(w.get("mac") or "—")
            return f"➕ Đã thêm <b>{name}</b> · MAC <code>{mac}</code> · cổng <code>{html.escape(str(w.get('ipv4_port', '')))}</code>"
        if kind == "deleted":
            return f"🗑️ Đã xóa <b>{name}</b>"
        if kind == "ip_change":
            old_ip = html.escape(ev.get("old_ip") or "—")
            new_ip = html.escape(w.get("ipv4") or "—")
            return f"🔄 <b>{name}</b> đổi IPv4: <code>{old_ip}</code> → <code>{new_ip}</code>"
        if kind == "fail":
            code = html.escape(ev.get("code") or "FAILED")
            return f"⚠️ <b>{name}</b> quay thất bại (<code>{code}</code>)"
        return f"ℹ️ <b>{name}</b>: {html.escape(kind)}"

    if len(events) == 1:
        ev = events[0]
        w = ev["wan"]
        titles = {
            "down": "CẢNH BÁO MẤT WAN",
            "up": "WAN ĐÃ KẾT NỐI",
            "added": "THÊM WAN MỚI",
            "deleted": "XÓA WAN",
            "ip_change": "WAN ĐỔI IPv4",
            "fail": "QUAY PPPoE THẤT BẠI",
        }
        title = titles.get(ev["type"], "THÔNG BÁO WAN")
        lines = [f"<b>{title}</b>", _one_line(ev)]
        if ev["type"] == "up" and w.get("account"):
            lines.append(f"Hồ sơ: {html.escape(str(w['account']))}")
        if ev["type"] == "down" and w.get("retry"):
            lines.append("Hệ thống đang bật lịch tự thử lại mỗi 10 phút.")
        return "\n".join(lines) + footer

    if len(events) <= 3:
        return "<b>CẬP NHẬT MULTIWAN</b>\n" + "\n".join(_one_line(e) for e in events) + footer

    counts: dict[str, int] = {}
    for ev in events:
        counts[ev["type"]] = counts.get(ev["type"], 0) + 1
    labels = {
        "down": "mất kết nối",
        "up": "kết nối thành công",
        "added": "thêm mới",
        "deleted": "đã xóa",
        "ip_change": "đổi IP",
        "fail": "thất bại",
    }
    summary = ", ".join(f"{n} {labels.get(k, k)}" for k, n in counts.items())
    preview = [_one_line(ev) for ev in events[:12]]
    if len(events) > 12:
        preview.append(f"… và {len(events) - 12} sự kiện khác.")
    return f"<b>CẬP NHẬT HÀNG LOẠT ({len(events)} sự kiện: {html.escape(summary)})</b>\n" + "\n".join(preview) + footer


# ---------------------------------------------------------------------------
# Authorization & Systemd Control Helpers
# ---------------------------------------------------------------------------

def is_authorized(chat_id: str | int, cfg: dict) -> bool:
    allowed = {str(x) for x in cfg.get("chat_ids", ())}
    return str(chat_id) in allowed


def _slot_profile(slot: int) -> tuple[str, dict]:
    import native_line
    import native_settings as prefs

    rows = prefs.load()
    if not 1 <= slot <= len(rows) or not rows[slot - 1]:
        raise ValueError(f"WAN {slot} không tồn tại.")
    return native_line.profiles[slot - 1], rows[slot - 1]


def _request_mac(profile: str) -> str:
    from native_line import read_mac

    subprocess.run(
        ["systemctl", "--user", "start", f"mw-mac@{profile}.service"],
        capture_output=True,
        check=True,
        timeout=45,
    )
    return read_mac(profile)


def wan_add(name: str = "") -> dict:
    import native_settings as prefs

    return prefs.save(None, add_name=name.strip(), prepare=_request_mac)


def wan_up(slot: int) -> str:
    profile, _ = _slot_profile(slot)
    suffix = f"@{profile}" if slot > 1 else ""
    res = _ctl("start", "--no-block", f"mw-retry{suffix}.timer", f"mw-up{suffix}.service")
    if res.returncode:
        raise RuntimeError("Không gửi được lệnh kết nối WAN.")
    return f"Đã gửi yêu cầu kết nối WAN {slot:02d} (kèm tự thử lại mỗi 10 phút)."


def wan_retry_timer(slot: int) -> str:
    profile, _ = _slot_profile(slot)
    suffix = f"@{profile}" if slot > 1 else ""
    res = _ctl("start", "--no-block", f"mw-retry{suffix}.timer")
    if res.returncode:
        raise RuntimeError("Không bật được lịch thử lại.")
    return f"Đã bật lịch tự thử lại mỗi 10 phút cho WAN {slot:02d}."


def wan_cancel(slot: int) -> str:
    profile, _ = _slot_profile(slot)
    suffix = f"@{profile}" if slot > 1 else ""
    res = _ctl("stop", f"mw-retry{suffix}.timer")
    if res.returncode:
        raise RuntimeError("Không dừng được lịch thử lại.")
    return f"Đã hủy lịch tự thử lại của WAN {slot:02d}."


def wan_manage(slot: int, cmd: str) -> str:
    if cmd not in ("stop", "reconnect", "delete"):
        raise ValueError("Thao tác không hợp lệ.")
    profile, _ = _slot_profile(slot)
    suffix = f"@{profile}" if slot > 1 else ""
    timer = f"mw-retry{suffix}.timer"
    up_unit = f"mw-up{suffix}.service"
    _ctl("stop", timer)
    state = _ctl("show", up_unit, "-p", "ActiveState", "--value").stdout.strip()
    if state in (b"activating", b"active"):
        raise RuntimeError(f"WAN {slot:02d} đang quay PPPoE, hãy chờ xong rồi thử lại.")
    res = subprocess.run(
        ["systemctl", "--user", "start", f"mw-manage@{cmd}:{profile}.service"],
        capture_output=True,
        timeout=605,
    )
    if res.returncode:
        raise RuntimeError(f"Thao tác {CONTROL_OP_LABELS.get(cmd, cmd)} WAN {slot:02d} chưa hoàn tất.")
    if cmd == "reconnect":
        _ctl("start", "--no-block", "mw-ipv6.service")
    done_text = {
        "stop": f"Đã ngắt kết nối WAN {slot:02d}.",
        "reconnect": f"Đã quay lại WAN {slot:02d}.",
        "delete": f"Đã xóa WAN {slot:02d}.",
    }[cmd]
    return done_text


def wan_ipv6_recover(slot: int) -> str:
    _, row = _slot_profile(slot)
    count = int(row.get("count", 0))
    res_file = base / f"ipv6-result-{slot}.json"
    res_file.unlink(missing_ok=True)
    subprocess.run(
        ["systemctl", "--user", "start", f"mw-ipv6-action@recover:{slot}:{count}.service"],
        capture_output=True,
        timeout=250,
        check=True,
    )
    code = json.loads(res_file.read_text(encoding="utf-8")).get("result", "")
    if code in ("PREFIX_READY", "RENEWED"):
        return f"WAN {slot:02d}: đã có prefix IPv6 /64 và tuyến hợp lệ."
    raise RuntimeError(f"WAN {slot:02d}: xin lại prefix IPv6 thất bại ({code}).")


# ---------------------------------------------------------------------------
# Formatters & Keyboards
# ---------------------------------------------------------------------------

def _main_keyboard(allow_control: bool) -> dict:
    rows = [
        [
            {"text": "📊 Tổng quan", "callback_data": "m:status"},
            {"text": "📋 Danh sách WAN", "callback_data": "l:all:0"},
        ],
        [
            {"text": "🔌 Proxy", "callback_data": "m:proxy"},
            {"text": "⚡ Hiệu năng", "callback_data": "m:perf"},
        ],
    ]
    if allow_control:
        rows.append([{"text": "➕ Thêm WAN mới", "callback_data": "c:add"}])
    return {"inline_keyboard": rows}


def _wan_icon(w: dict) -> str:
    if w.get("state") == "activated":
        return "🟢"
    if w.get("retry") or w.get("pending") or w.get("state") != "offline":
        return "🟡"
    return "⚪"


def format_status_text(snap: dict) -> str:
    wans = list(snap["wans"].values())
    online = [w for w in wans if w["state"] == "activated"]
    waiting = [w for w in wans if w["state"] != "activated" and (w["retry"] or w["pending"])]
    offline = len(wans) - len(online) - len(waiting)
    v6_bound = sum(w["ipv6_bound"] for w in wans)
    v6_target = sum(w["ipv6_count"] for w in wans)
    mux_lbl = "Hoạt động" if snap.get("mux_active") else "Ngừng"
    rep = snap.get("mux_report") or {}
    speed_line = ""
    if rep and isinstance(rep.get("speed"), list) and len(rep["speed"]) == 2:
        speed_line = (
            f"\nTốc độ: ↓ <b>{rep['speed'][0]}</b> · ↑ <b>{rep['speed'][1]}</b> Mbps"
            f" ({rep.get('active', 0)} phiên · {rep.get('listeners', 0)} socket)"
        )
    v6_sync = "Bật" if snap.get("ipv6_timer") else "Tắt"
    if snap.get("ipv6_failed"):
        v6_sync += " (lỗi)"
    return (
        "<b>MULTIWAN NATIVE · TỔNG QUAN</b>\n"
        f"WAN: <b>{len(online)}/{len(wans)}</b> online (giới hạn {snap.get('limit', 16)})\n"
        f"Chờ thử lại: <b>{len(waiting)}</b> · Ngoại tuyến: <b>{offline}</b>\n"
        f"IPv6 bổ sung: <b>{v6_bound}/{v6_target}</b> · Đồng bộ IPv6: {v6_sync}\n"
        f"Worker mw-mux: <b>{mux_lbl}</b>"
        f"{speed_line}\n"
        f"Cập nhật: <code>{_now_str()}</code>"
    )


def format_wan_list(snap: dict, filt: str = "all", page: int = 0) -> tuple[str, dict]:
    items = sorted(snap["wans"].values(), key=lambda w: w["slot"])
    if filt == "on":
        filtered = [w for w in items if w["state"] == "activated"]
    elif filt == "wait":
        filtered = [w for w in items if w["state"] != "activated" and (w["retry"] or w["pending"])]
    elif filt == "off":
        filtered = [w for w in items if w["state"] != "activated" and not w["retry"] and not w["pending"]]
    else:
        filt = "all"
        filtered = items

    per_page = 10
    total_pages = max(1, (len(filtered) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    chunk = filtered[page * per_page : (page + 1) * per_page]

    filt_labels = {"all": "Tất cả", "on": "Online", "wait": "Chờ retry", "off": "Offline"}
    lines = [f"<b>DANH SÁCH WAN · {filt_labels[filt]} ({len(filtered)})</b>"]
    if not chunk:
        lines.append("Không có WAN nào trong mục này.")
    for w in chunk:
        ip = w["ipv4"] or "—"
        st = "Online" if w["state"] == "activated" else ("Chờ retry" if w["retry"] else "Offline")
        lines.append(
            f"{_wan_icon(w)} <b>{html.escape(w['name'])}</b> · {st} · <code>{html.escape(ip)}</code> · :{html.escape(str(w['ipv4_port']))}"
        )
    if total_pages > 1:
        lines.append(f"\nTrang {page + 1}/{total_pages}")

    kb_rows: list[list[dict]] = []
    kb_rows.append(
        [
            {"text": ("• " if filt == k else "") + v, "callback_data": f"l:{k}:0"}
            for k, v in (("all", "Tất cả"), ("on", "On"), ("wait", "Chờ"), ("off", "Off"))
        ]
    )
    pair: list[dict] = []
    for w in chunk:
        pair.append(
            {
                "text": f"{_wan_icon(w)} {w['name']}",
                "callback_data": f"w:{w['slot']}",
            }
        )
        if len(pair) == 2:
            kb_rows.append(pair)
            pair = []
    if pair:
        kb_rows.append(pair)

    nav: list[dict] = []
    if page > 0:
        nav.append({"text": "◀ Trước", "callback_data": f"l:{filt}:{page - 1}"})
    nav.append({"text": "🔄 Làm mới", "callback_data": f"l:{filt}:{page}"})
    if page + 1 < total_pages:
        nav.append({"text": "Sau ▶", "callback_data": f"l:{filt}:{page + 1}"})
    kb_rows.append(nav)
    kb_rows.append([{"text": "🏠 Menu chính", "callback_data": "m:home"}])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


def format_wan_detail(snap: dict, slot: int, allow_control: bool = True) -> tuple[str, dict]:
    w = snap["wans"].get(str(slot))
    if not w:
        return f"Không tìm thấy WAN {slot}.", {"inline_keyboard": [[{"text": "📋 Danh sách WAN", "callback_data": "l:all:0"}]]}
    on = w["state"] == "activated"
    state_txt = "🟢 Đã kết nối" if on else ("🟡 Đang xử lý" if w["pending"] else ("🟡 Chờ thử lại" if w["retry"] else "⚪ Ngoại tuyến"))
    lines = [
        f"<b>{html.escape(w['name'])}</b> (Slot {slot})",
        f"Trạng thái: {state_txt}",
        f"Interface: <code>{html.escape(w['device'] or '—')}</code> trên <code>{html.escape(w['parent'] or '—')}</code>",
        f"MAC: <code>{html.escape(w['mac'] or '—')}</code>",
        f"Hồ sơ PPPoE: {html.escape(w['account'])}",
        f"IPv4: <code>{html.escape(w['ipv4'] or '—')}</code> · Cổng: <code>{html.escape(str(w['ipv4_port']))}</code> (HTTP/SOCKS5)",
        f"IPv6: <b>{w['ipv6_bound']}/{w['ipv6_count']}</b> · Cổng đầu: <code>{html.escape(str(w['ipv6_port']))}</code>",
    ]
    if w["prefixes"]:
        lines.append(f"Prefix: <code>{html.escape(', '.join(w['prefixes']))}</code>")
    lines.append(f"Tự quay khi bật máy: {'Có' if w['boot'] else 'Không'}")
    if w["last_success"]:
        lines.append(f"Lần online gần nhất: <code>{html.escape(w['last_success'])}</code>")
    if w["last_result"]:
        lines.append(f"Kết quả gần nhất: <code>{html.escape(w['last_result'])}</code>")

    kb: list[list[dict]] = []
    if allow_control:
        row1: list[dict] = []
        if not on:
            row1.append({"text": "▶️ Kết nối", "callback_data": f"a:up:{slot}"})
        if on or w["retry"]:
            row1.append({"text": "⏹ Ngắt", "callback_data": f"a:stop:{slot}"})
        row1.append({"text": "🔄 Quay lại", "callback_data": f"a:reconnect:{slot}"})
        kb.append(row1)
        row2: list[dict] = []
        if not on and not w["retry"]:
            row2.append({"text": "⏰ Hẹn retry", "callback_data": f"a:retry:{slot}"})
        if w["retry"]:
            row2.append({"text": "✖ Hủy retry", "callback_data": f"a:cancel:{slot}"})
        if on:
            row2.append({"text": "🌐 Xin IPv6", "callback_data": f"a:v6recover:{slot}"})
        if row2:
            kb.append(row2)
    kb.append(
        [
            {"text": "🔌 Xem proxy", "callback_data": f"a:proxy:{slot}"},
            {"text": "🗑 Xóa WAN", "callback_data": f"c:del:{slot}"} if allow_control else {"text": "🔄 Làm mới", "callback_data": f"w:{slot}"},
        ]
    )
    row_nav = [{"text": "📋 Danh sách WAN", "callback_data": "l:all:0"}]
    if allow_control:
        row_nav.insert(0, {"text": "🔄 Làm mới", "callback_data": f"w:{slot}"})
    kb.append(row_nav)
    return "\n".join(lines), {"inline_keyboard": kb}


def format_proxy_text(slot: int | None = None) -> str:
    import native_mux
    import native_settings as prefs

    rows = prefs.load()
    allowed_ports: set[int] | None = None
    title = "<b>PROXY ĐANG MỞ (Tất cả WAN)</b>"
    if slot is not None:
        if not 1 <= slot <= len(rows) or not rows[slot - 1]:
            return f"WAN {slot} không tồn tại."
        row = rows[slot - 1]
        v4 = prefs.span(row["ipv4"], 1)[0]
        v6_start = prefs.span(row["ipv6"], row["count"])[0]
        allowed_ports = {v4, *range(v6_start, v6_start + row["count"])}
        title = f"<b>PROXY ĐANG MỞ · {html.escape(row.get('name') or f'WAN {slot:02d}')}</b>"

    bindings = native_mux.snapshot()
    lan_host = native_mux.hosts[0] if native_mux.hosts else ""
    tail_host = native_mux.tail or ""
    v4_ports = sorted({port for (h, port), (_, src) in bindings.items() if ":" not in src and (allowed_ports is None or port in allowed_ports)})
    v6_ports = sorted({port for (h, port), (_, src) in bindings.items() if ":" in src and (allowed_ports is None or port in allowed_ports)})

    auth_on = False
    try:
        policy = json.loads((base / "access.json").read_text(encoding="utf-8"))
        auth_on = bool(policy.get("auth"))
    except (OSError, ValueError):
        pass

    lines = [title]
    if lan_host:
        lines.append(f"Host LAN: <code>{html.escape(lan_host)}</code>")
    if tail_host:
        lines.append(f"Host Tailscale: <code>{html.escape(tail_host)}</code>")
    lines.append(f"Xác thực: {'Có (ẩn mật khẩu)' if auth_on else 'Không (theo IP LAN/Tailscale)'}")
    lines.append("HTTP & SOCKS5 dùng chung cổng.")
    if v4_ports:
        lines.append(f"\nIPv4 ({len(v4_ports)}): " + ", ".join(f"<code>{p}</code>" for p in v4_ports[:40]))
    else:
        lines.append("\nIPv4: chưa có cổng nào đang mở.")
    if v6_ports:
        if len(v6_ports) <= 20:
            lines.append(f"IPv6 ({len(v6_ports)}): " + ", ".join(f"<code>{p}</code>" for p in v6_ports))
        else:
            lines.append(f"IPv6 ({len(v6_ports)}): <code>{v6_ports[0]}</code> – <code>{v6_ports[-1]}</code>")
    else:
        lines.append("IPv6: chưa có cổng nào đang mở.")
    return "\n".join(lines)


def format_perf_text(snap: dict) -> str:
    rep = snap.get("mux_report") or {}
    lines = ["<b>HIỆU NĂNG & TÀI NGUYÊN BOX</b>"]
    if rep:
        sp = rep.get("speed", [0, 0])
        lines.append(f"Worker mw-mux: <b>Hoạt động</b>")
        lines.append(f"Tốc độ: ↓ <b>{sp[0]}</b> · ↑ <b>{sp[1]}</b> Mbps")
        lines.append(
            f"Phiên đang chạy: <b>{rep.get('active', 0)}</b> · Socket nghe: <b>{rep.get('listeners', 0)}</b> · Vượt trần: <b>{rep.get('rejected', 0)}</b>"
        )
    else:
        lines.append(f"Worker mw-mux: {'Hoạt động (chưa có số liệu)' if snap.get('mux_active') else 'Không hoạt động'}")

    try:
        import psutil

        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        lines.append(f"CPU: <b>{cpu:.1f}%</b> · RAM: <b>{mem.used // (1024 * 1024)}/{mem.total // (1024 * 1024)} MB</b> ({mem.percent:.0f}%)")
    except Exception:
        pass
    try:
        secs = int(float(Path("/proc/uptime").read_text().split()[0]))
        days, rem = divmod(secs, 86400)
        hours, rem = divmod(rem, 3600)
        mins = rem // 60
        lines.append(f"Uptime: <code>{days}d {hours}h {mins}m</code>")
    except OSError:
        pass
    return "\n".join(lines)


def _help_text() -> str:
    return (
        "<b>HƯỚNG DẪN LỆNH MULTIWAN BOT</b>\n"
        "/menu — Mở bảng điều khiển nút bấm\n"
        "/status — Tổng quan số WAN online & tốc độ\n"
        "/wans [all|on|off|wait] — Danh sách WAN\n"
        "/wan &lt;số&gt; — Chi tiết & điều khiển WAN\n"
        "/up &lt;số&gt; — Kết nối WAN\n"
        "/stop &lt;số&gt; — Ngắt kết nối WAN\n"
        "/retry &lt;số&gt; — Quay lại WAN ngay\n"
        "/cancel &lt;số&gt; — Hủy lịch tự thử lại\n"
        "/addwan [tên] — Thêm WAN mới\n"
        "/delwan &lt;số&gt; — Xóa WAN (có xác nhận)\n"
        "/proxy [số] — Xem cổng proxy đang mở\n"
        "/perf — Tốc độ worker & CPU/RAM box"
    )


# ---------------------------------------------------------------------------
# Command & Callback Routers (pure, injectable for unit tests)
# ---------------------------------------------------------------------------

def _parse_slot(arg: str) -> int | None:
    if not arg or not re.fullmatch(r"\d{1,2}", arg.strip()):
        return None
    n = int(arg.strip())
    return n if 1 <= n <= 64 else None


def handle_command(
    text: str,
    chat_id: str | int,
    cfg: dict,
    *,
    reply_fn: Callable,
    async_fn: Callable[[Callable[[], None]], None] | None = None,
    state_fn: Callable[[], dict] = collect_wan_state,
) -> bool:
    if not is_authorized(chat_id, cfg):
        return False
    raw = (text or "").strip()
    if not raw.startswith("/"):
        return True
    parts = raw.split(maxsplit=1)
    cmd = parts[0].split("@", 1)[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    allow_ctrl = bool(cfg.get("allow_control", True))

    def _run_bg(job: Callable[[], None]) -> None:
        if async_fn is not None:
            async_fn(job)
        else:
            job()

    if cmd in ("/start", "/menu"):
        reply_fn(
            "<b>MULTIWAN NATIVE BOT</b>\nChọn thao tác nhanh bên dưới hoặc gửi /help để xem danh sách lệnh.",
            _main_keyboard(allow_ctrl),
        )
        return True
    if cmd == "/help":
        reply_fn(_help_text(), _main_keyboard(allow_ctrl))
        return True
    if cmd == "/status":
        reply_fn(format_status_text(state_fn()), _main_keyboard(allow_ctrl))
        return True
    if cmd == "/wans":
        filt = arg.lower() if arg.lower() in ("all", "on", "off", "wait") else "all"
        msg, kb = format_wan_list(state_fn(), filt, 0)
        reply_fn(msg, kb)
        return True
    if cmd == "/wan":
        slot = _parse_slot(arg)
        if slot is None:
            reply_fn("Cách dùng: <code>/wan &lt;số&gt;</code> (ví dụ: <code>/wan 1</code>)")
            return True
        msg, kb = format_wan_detail(state_fn(), slot, allow_ctrl)
        reply_fn(msg, kb)
        return True
    if cmd == "/proxy":
        slot = _parse_slot(arg) if arg else None
        if arg and slot is None:
            reply_fn("Cách dùng: <code>/proxy</code> hoặc <code>/proxy &lt;số&gt;</code>")
            return True
        reply_fn(format_proxy_text(slot), _main_keyboard(allow_ctrl))
        return True
    if cmd == "/perf":
        reply_fn(format_perf_text(state_fn()), _main_keyboard(allow_ctrl))
        return True

    if cmd in ("/up", "/stop", "/retry", "/cancel", "/addwan", "/delwan"):
        if not allow_ctrl:
            reply_fn("Quyền điều khiển qua Telegram đang bị tắt trong Dashboard.")
            return True

    if cmd == "/addwan":
        name = arg[:48].strip()
        reply_fn(f"⏳ Đang thêm WAN mới{f' ({html.escape(name)})' if name else ''} và cấp MAC…")

        def _do_add() -> None:
            try:
                row = wan_add(name)
                reply_fn(
                    f"➕ Đã tạo <b>{html.escape(row['name'])}</b>\n"
                    f"MAC: <code>{html.escape(row.get('mac', '—'))}</code>\n"
                    f"IPv4: cổng <code>{html.escape(row['ipv4'])}</code> · IPv6: cổng <code>{html.escape(row['ipv6'])}</code>\n"
                    "Bấm Kết nối khi sẵn sàng quay PPPoE.",
                    _main_keyboard(allow_ctrl),
                )
            except Exception as exc:
                reply_fn(f"❌ Không thêm được WAN: {html.escape(sanitize_error(exc))}")

        _run_bg(_do_add)
        return True

    if cmd == "/delwan":
        slot = _parse_slot(arg)
        if slot is None:
            reply_fn("Cách dùng: <code>/delwan &lt;số&gt;</code>")
            return True
        kb = {
            "inline_keyboard": [
                [
                    {"text": f"🗑 Xác nhận xóa WAN {slot:02d}", "callback_data": f"x:del:{slot}"},
                    {"text": "Hủy", "callback_data": f"w:{slot}"},
                ]
            ]
        }
        reply_fn(f"Bạn chắc chắn muốn xóa <b>WAN {slot:02d}</b>?", kb)
        return True

    if cmd in ("/up", "/stop", "/retry", "/cancel"):
        slot = _parse_slot(arg)
        if slot is None:
            reply_fn(f"Cách dùng: <code>{cmd} &lt;số&gt;</code>")
            return True
        if cmd == "/up":
            try:
                reply_fn(f"▶️ {html.escape(wan_up(slot))}")
            except Exception as exc:
                reply_fn(f"❌ {html.escape(sanitize_error(exc))}")
            return True
        if cmd == "/cancel":
            try:
                reply_fn(f"✖ {html.escape(wan_cancel(slot))}")
            except Exception as exc:
                reply_fn(f"❌ {html.escape(sanitize_error(exc))}")
            return True
        op = "reconnect" if cmd == "/retry" else "stop"
        reply_fn(f"⏳ Đang {CONTROL_OP_LABELS[op]} WAN {slot:02d}…")

        def _do_manage() -> None:
            try:
                reply_fn(f"✅ {html.escape(wan_manage(slot, op))}")
            except Exception as exc:
                reply_fn(f"❌ {html.escape(sanitize_error(exc))}")

        _run_bg(_do_manage)
        return True

    reply_fn("Không hiểu lệnh này. Gửi /help hoặc /menu.")
    return True


def handle_callback(
    data: str,
    chat_id: str | int,
    message_id: int,
    callback_id: str,
    cfg: dict,
    *,
    edit_fn: Callable,
    send_fn: Callable,
    answer_fn: Callable,
    async_fn: Callable[[Callable[[], None]], None] | None = None,
    state_fn: Callable[[], dict] = collect_wan_state,
) -> bool:
    if not is_authorized(chat_id, cfg):
        return False
    allow_ctrl = bool(cfg.get("allow_control", True))

    def _run_bg(job: Callable[[], None]) -> None:
        if async_fn is not None:
            async_fn(job)
        else:
            job()

    parts = (data or "").split(":")
    if not parts:
        answer_fn(callback_id, "Dữ liệu không hợp lệ")
        return True

    if parts[0] == "m":
        section = parts[1] if len(parts) > 1 else "home"
        if section == "home":
            answer_fn(callback_id)
            edit_fn(message_id, "<b>MULTIWAN NATIVE BOT</b>\nChọn thao tác nhanh:", _main_keyboard(allow_ctrl))
        elif section == "status":
            answer_fn(callback_id, "Đã cập nhật")
            edit_fn(message_id, format_status_text(state_fn()), _main_keyboard(allow_ctrl))
        elif section == "perf":
            answer_fn(callback_id, "Đã cập nhật")
            edit_fn(message_id, format_perf_text(state_fn()), _main_keyboard(allow_ctrl))
        elif section == "proxy":
            answer_fn(callback_id)
            edit_fn(message_id, format_proxy_text(None), _main_keyboard(allow_ctrl))
        return True

    if parts[0] == "l" and len(parts) >= 3:
        filt = parts[1] if parts[1] in ("all", "on", "off", "wait") else "all"
        try:
            page = int(parts[2])
        except ValueError:
            page = 0
        answer_fn(callback_id)
        msg, kb = format_wan_list(state_fn(), filt, page)
        edit_fn(message_id, msg, kb)
        return True

    if parts[0] == "w" and len(parts) >= 2:
        slot = _parse_slot(parts[1])
        if slot is None:
            answer_fn(callback_id, "WAN không hợp lệ")
            return True
        answer_fn(callback_id)
        msg, kb = format_wan_detail(state_fn(), slot, allow_ctrl)
        edit_fn(message_id, msg, kb)
        return True

    if parts[0] == "a" and len(parts) >= 3:
        op = parts[1]
        slot = _parse_slot(parts[2])
        if slot is None:
            answer_fn(callback_id, "WAN không hợp lệ")
            return True
        if op == "proxy":
            answer_fn(callback_id)
            send_fn(format_proxy_text(slot), {"inline_keyboard": [[{"text": f"Quay lại WAN {slot:02d}", "callback_data": f"w:{slot}"}]]})
            return True
        if not allow_ctrl:
            answer_fn(callback_id, "Đã tắt quyền điều khiển từ Telegram")
            return True
        if op in ("up", "retry", "cancel"):
            try:
                fn = {"up": wan_up, "retry": wan_retry_timer, "cancel": wan_cancel}[op]
                msg = fn(slot)
                answer_fn(callback_id, "Đã gửi yêu cầu")
                send_fn(f"✅ {html.escape(msg)}")
            except Exception as exc:
                answer_fn(callback_id, "Lỗi")
                send_fn(f"❌ {html.escape(sanitize_error(exc))}")
            return True
        if op in ("stop", "reconnect"):
            answer_fn(callback_id, f"Đang {CONTROL_OP_LABELS[op]}…")
            send_fn(f"⏳ Đang {CONTROL_OP_LABELS[op]} WAN {slot:02d}…")

            def _do_op() -> None:
                try:
                    send_fn(f"✅ {html.escape(wan_manage(slot, op))}")
                except Exception as exc:
                    send_fn(f"❌ {html.escape(sanitize_error(exc))}")

            _run_bg(_do_op)
            return True
        if op == "v6recover":
            answer_fn(callback_id, "Đang xin lại prefix IPv6…")
            send_fn(f"⏳ Đang xin lại prefix IPv6 cho WAN {slot:02d}…")

            def _do_v6() -> None:
                try:
                    send_fn(f"✅ {html.escape(wan_ipv6_recover(slot))}")
                except Exception as exc:
                    send_fn(f"❌ {html.escape(sanitize_error(exc))}")

            _run_bg(_do_v6)
            return True

    if parts[0] == "c":
        if not allow_ctrl:
            answer_fn(callback_id, "Đã tắt quyền điều khiển từ Telegram")
            return True
        if len(parts) >= 2 and parts[1] == "add":
            answer_fn(callback_id)
            kb = {
                "inline_keyboard": [
                    [
                        {"text": "✅ Xác nhận thêm WAN", "callback_data": "x:add"},
                        {"text": "Hủy", "callback_data": "m:home"},
                    ]
                ]
            }
            edit_fn(message_id, "Tạo thêm một WAN mới (tự cấp MAC, không tự quay PPPoE)?", kb)
            return True
        if len(parts) >= 3 and parts[1] == "del":
            slot = _parse_slot(parts[2])
            if slot is None:
                answer_fn(callback_id, "WAN không hợp lệ")
                return True
            answer_fn(callback_id)
            kb = {
                "inline_keyboard": [
                    [
                        {"text": f"🗑 Xác nhận xóa WAN {slot:02d}", "callback_data": f"x:del:{slot}"},
                        {"text": "Hủy", "callback_data": f"w:{slot}"},
                    ]
                ]
            }
            edit_fn(message_id, f"Xác nhận xóa vĩnh viễn <b>WAN {slot:02d}</b> và ngắt phiên nếu đang chạy?", kb)
            return True

    if parts[0] == "x":
        if not allow_ctrl:
            answer_fn(callback_id, "Đã tắt quyền điều khiển từ Telegram")
            return True
        if len(parts) >= 2 and parts[1] == "add":
            answer_fn(callback_id, "Đang thêm WAN…")
            send_fn("⏳ Đang thêm WAN mới và cấp MAC…")

            def _do_add_cb() -> None:
                try:
                    row = wan_add("")
                    send_fn(
                        f"➕ Đã tạo <b>{html.escape(row['name'])}</b>\n"
                        f"MAC: <code>{html.escape(row.get('mac', '—'))}</code>\n"
                        f"IPv4: cổng <code>{html.escape(row['ipv4'])}</code> · IPv6: cổng <code>{html.escape(row['ipv6'])}</code>"
                    )
                except Exception as exc:
                    send_fn(f"❌ Không thêm được WAN: {html.escape(sanitize_error(exc))}")

            _run_bg(_do_add_cb)
            return True
        if len(parts) >= 3 and parts[1] == "del":
            slot = _parse_slot(parts[2])
            if slot is None:
                answer_fn(callback_id, "WAN không hợp lệ")
                return True
            answer_fn(callback_id, "Đang xóa WAN…")
            send_fn(f"⏳ Đang xóa WAN {slot:02d}…")

            def _do_del_cb() -> None:
                try:
                    send_fn(f"✅ {html.escape(wan_manage(slot, 'delete'))}")
                except Exception as exc:
                    send_fn(f"❌ {html.escape(sanitize_error(exc))}")

            _run_bg(_do_del_cb)
            return True

    answer_fn(callback_id)
    return True


# ---------------------------------------------------------------------------
# Daemon Runner
# ---------------------------------------------------------------------------

def _load_saved_state() -> dict | None:
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("wans"), dict):
            return data["wans"]
    except (OSError, ValueError):
        pass
    return None


def _save_state(wans: dict) -> None:
    try:
        _atomic_write_json(state_path, {"time": _now_iso(), "wans": wans}, 0o600)
    except OSError:
        pass


def run_daemon() -> int:
    cfg = load_config()
    if not cfg["enabled"] or not cfg["token_enc"] or not cfg["chat_ids"]:
        write_runtime_status(
            {
                "running": False,
                "bot_username": "",
                "last_poll": None,
                "last_check": None,
                "last_error": "",
                "events_sent": 0,
                "updated_at": _now_iso(),
            }
        )
        return 0

    try:
        token = decrypt_token(cfg["token_enc"])
    except ValueError as exc:
        write_runtime_status(
            {
                "running": False,
                "bot_username": "",
                "last_poll": None,
                "last_check": None,
                "last_error": str(exc),
                "events_sent": 0,
                "updated_at": _now_iso(),
            }
        )
        return 1

    stop_event = threading.Event()
    status_lock = threading.Lock()
    runtime = {
        "running": True,
        "bot_username": "",
        "last_poll": None,
        "last_check": None,
        "last_error": "",
        "events_sent": 0,
        "updated_at": _now_iso(),
    }

    def update_status(**kwargs) -> None:
        with status_lock:
            runtime.update(kwargs)
            runtime["updated_at"] = _now_iso()
            write_runtime_status(dict(runtime))

    def _on_signal(*_args) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    try:
        me = tg_call(token, "getMe", timeout=10)
        bot_username = str(me.get("username") or "")
        update_status(bot_username=bot_username, last_error="")
        try:
            tg_call(token, "setMyCommands", {"commands": BOT_COMMANDS}, timeout=10)
        except TelegramAPIError:
            pass
    except TelegramAPIError as exc:
        update_status(running=False, last_error=sanitize_error(exc, token))
        return 1

    def spawn_bg(job: Callable[[], None]) -> None:
        threading.Thread(target=job, daemon=True).start()

    def monitor_loop() -> None:
        prev = _load_saved_state()
        if prev is None:
            try:
                snap = collect_wan_state()
                prev = snap["wans"]
                _save_state(prev)
                update_status(last_check=_now_iso())
            except Exception as exc:
                update_status(last_error=f"Lỗi đọc trạng thái WAN: {sanitize_error(exc, token)}")

        while not stop_event.is_set():
            live_cfg = load_config()
            if not live_cfg["enabled"]:
                stop_event.set()
                break
            interval = max(5, min(300, int(live_cfg.get("poll_interval", 15))))
            if stop_event.wait(interval):
                break
            try:
                snap = collect_wan_state()
                cur = snap["wans"]
                if prev is not None:
                    events = diff_wan_states(prev, cur, live_cfg)
                    if events:
                        msg = format_event_batch(events, cur)
                        delivered = 0
                        for cid in live_cfg["chat_ids"]:
                            try:
                                send_message(token, cid, msg)
                                delivered += 1
                            except TelegramAPIError as exc:
                                update_status(last_error=sanitize_error(exc, token))
                        if delivered:
                            with status_lock:
                                sent_total = int(runtime.get("events_sent", 0)) + len(events)
                            update_status(events_sent=sent_total, last_error="")
                prev = cur
                _save_state(cur)
                update_status(last_check=_now_iso())
            except Exception as exc:
                update_status(last_error=f"Lỗi theo dõi WAN: {sanitize_error(exc, token)}")

    monitor_thread = threading.Thread(target=monitor_loop, daemon=True, name="tg-monitor")
    monitor_thread.start()

    offset = 0
    backoff = 5
    while not stop_event.is_set():
        live_cfg = load_config()
        if not live_cfg["enabled"]:
            stop_event.set()
            break
        try:
            res = tg_call(
                token,
                "getUpdates",
                {
                    "offset": offset,
                    "timeout": 25,
                    "allowed_updates": ["message", "callback_query"],
                },
                timeout=35,
            )
            backoff = 5
            update_status(last_poll=_now_iso(), last_error="")
            updates = res.get("value") if "value" in res else []
            if not isinstance(updates, list):
                continue
            for upd in updates:
                if not isinstance(upd, dict):
                    continue
                upd_id = upd.get("update_id")
                if isinstance(upd_id, int):
                    offset = max(offset, upd_id + 1)
                if "message" in upd and isinstance(upd["message"], dict):
                    m = upd["message"]
                    chat = m.get("chat") or {}
                    cid = chat.get("id")
                    text = m.get("text")
                    if cid is not None and isinstance(text, str):
                        try:
                            handle_command(
                                text,
                                cid,
                                live_cfg,
                                reply_fn=lambda body, kb=None, _c=cid: send_message(token, _c, body, kb),
                                async_fn=spawn_bg,
                            )
                        except Exception as exc:
                            update_status(last_error=sanitize_error(exc, token))
                elif "callback_query" in upd and isinstance(upd["callback_query"], dict):
                    cb = upd["callback_query"]
                    cb_id = str(cb.get("id") or "")
                    cb_data = str(cb.get("data") or "")
                    msg_obj = cb.get("message") or {}
                    chat = msg_obj.get("chat") or {}
                    cid = chat.get("id")
                    mid = msg_obj.get("message_id")
                    if cid is not None and isinstance(mid, int) and cb_id:
                        try:
                            handle_callback(
                                cb_data,
                                cid,
                                mid,
                                cb_id,
                                live_cfg,
                                edit_fn=lambda _m, body, kb=None, _c=cid: edit_message(token, _c, _m, body, kb),
                                send_fn=lambda body, kb=None, _c=cid: send_message(token, _c, body, kb),
                                answer_fn=lambda _id, txt="": answer_callback(token, _id, txt),
                                async_fn=spawn_bg,
                            )
                        except Exception as exc:
                            update_status(last_error=sanitize_error(exc, token))
        except TelegramAPIError as exc:
            update_status(last_error=sanitize_error(exc, token))
            if exc.code == 401:
                stop_event.wait(30)
            else:
                stop_event.wait(backoff)
                backoff = min(30, backoff * 2)
        except Exception as exc:
            update_status(last_error=sanitize_error(exc, token))
            stop_event.wait(backoff)
            backoff = min(30, backoff * 2)

    update_status(running=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_daemon())
