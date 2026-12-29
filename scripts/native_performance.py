"""Shared, durable tuning for the Native asyncio proxy."""
import fcntl, json, os, subprocess, tempfile
from pathlib import Path
from native_line import base

path=base/"performance.json"
FD_LIMIT=16384
TAIL_BIND=base/"tailscale-bind"
def tail_host():
    import ipaddress
    if not TAIL_BIND.exists(): return None
    addr=ipaddress.IPv4Address(TAIL_BIND.read_text().strip())
    if addr not in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("Invalid Tailscale IPv4")
    return str(addr)

spec={
    "download":(500,1,10000),"upload":(500,1,10000),"reserve":(10,0,90),
    "max_connections":(256,1,6144),"total":(1024,1,6144),
    "wan":(256,1,6144),"client":(256,1,6144),
    "timeout_connect":(10,1,120),"timeout_dns":(15,1,30),"timeout_idle":(300,1,86400),
    "thread_limit":(2100,256,16384)}
defaults={k:v[0] for k,v in spec.items()}

def load():
    return json.loads(path.read_text()) if path.exists() else defaults.copy()

def budget(rows,cfg):
    tail=bool(tail_host())
    listeners=(2+int(tail))*sum(1+r["count"] for r in rows if r)
    need=listeners+2*cfg["total"]+128
    if need>FD_LIMIT:
        raise ValueError(f"Cần {need} / {FD_LIMIT} FD. Giảm số IPv6 hoặc tổng kết nối.")
    return need

def validate(cfg):
    if set(cfg)!=set(spec): raise ValueError("Thiếu hoặc thừa tham số.")
    for k,(_,lo,hi) in spec.items():
        if type(cfg[k])!=int or not lo<=cfg[k]<=hi:
            raise ValueError(f"{k}: cần số nguyên từ {lo} đến {hi}.")

def atomic(dest,text):
    with tempfile.NamedTemporaryFile(mode="w",dir=dest.parent,delete=False) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name,dest)

def ctl(*args):
    return subprocess.check_output(["systemctl","--user",*args],text=True,timeout=8).strip()

def tasks():
    group=ctl("show","mw-mux.service","-p","ControlGroup","--value")
    if not group.endswith("/mw-mux.service"): raise ValueError("Worker chưa chạy.")
    folder=Path("/sys/fs/cgroup")/group.lstrip("/")
    caps=[int(v) for d in (folder,*folder.parents) if d.is_relative_to("/sys/fs/cgroup")
          and (d/"pids.max").exists() and (v:=(d/"pids.max").read_text().strip()).isdigit()]
    return {"limit":int((folder/"pids.max").read_text()),"effective":min(caps),
            "current":int((folder/"pids.current").read_text())}

def change_tasks(n):
    ctl("set-property","--runtime","mw-mux.service",f"TasksMax={n}")
    actual=tasks()
    if actual["limit"]!=n or actual["effective"]<n:
        raise ValueError("Trần tác vụ vượt giới hạn của hệ thống.")

def save(cfg):
    import native_settings
    validate(cfg)
    with (base/"settings.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        budget(native_settings.load(),cfg)
        old=tasks()
        n=cfg["thread_limit"]
        changed=n!=old["limit"]
        drop=Path.home()/".config/systemd/user/mw-mux.service.d/60-tasks.conf"
        previous=drop.read_text() if drop.exists() else None
        try:
            if changed:
                change_tasks(n)
                drop.parent.mkdir(parents=True,exist_ok=True)
                atomic(drop,f"[Service]\nTasksMax={n}\n")
                ctl("daemon-reload")
                if tasks()["limit"]!=n: raise ValueError("Chưa áp dụng được trần tác vụ.")
            atomic(path,json.dumps(cfg,sort_keys=True))
        except Exception:
            if changed:
                if previous is None: drop.unlink(missing_ok=True)
                else: atomic(drop,previous)
                ctl("set-property","--runtime","mw-mux.service",f"TasksMax={old['limit']}")
                ctl("daemon-reload")
            raise
