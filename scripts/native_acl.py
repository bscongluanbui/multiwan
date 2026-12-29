"""LAN-only Squid rules. Installed root-owned; only accepts validated JSON on stdin."""
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

LAN = tuple(map(ipaddress.ip_network, ("192.168.1.0/24","192.168.31.0/24","100.64.0.0/10")))

def networks(value):
    nets=[]
    for raw in re.split(r"[,;\s]+",value.strip()):
        if not raw: continue
        try:
            net=ipaddress.IPv4Network(raw,strict=True)
        except ValueError:
            raise ValueError("IP hoặc CIDR không hợp lệ.") from None
        if not any(net.subnet_of(parent) for parent in LAN):
            raise ValueError("Chỉ cho phép IP trong LAN hoặc Tailscale.")
        nets.append(net)
    if len(nets)>128: raise ValueError("Tối đa 128 mục IP.")
    return [str(n) for n in ipaddress.collapse_addresses(nets)]

def validate(d):
    if type(d["auth"]) is not bool or type(d["restrict"]) is not bool:
        raise ValueError("Tùy chọn không hợp lệ.")
    ips=networks(" ".join(d["ips"]))
    if d["restrict"] and not ips: raise ValueError("Hãy nhập IP được phép.")
    users=d["users"]
    if d["auth"] and not users: raise ValueError("Hãy nhập tài khoản proxy.")
    if type(users)!=dict or len(users)>32: raise ValueError("Tối đa 32 tài khoản.")
    for name,digest in users.items():
        if not re.fullmatch(r"[a-zA-Z0-9_.@-]{1,64}",name):
            raise ValueError("Tên chỉ dùng chữ Latin, số và . _ @ -")
        if not re.fullmatch(r"\$6\$[./0-9A-Za-z]{1,16}\$[./0-9A-Za-z]{86}",digest):
            raise ValueError("Sai định dạng mật khẩu đã băm.")
    return ips

def render(d,template):
    ips=validate(d)
    rules=[]
    if d["restrict"]:
        rules.extend(["acl selected_clients src "+" ".join(ips),"http_access deny !selected_clients"])
    if d["auth"]:
        rules.extend(["auth_param basic program /usr/lib/squid/basic_ncsa_auth /etc/squid/mw-lan.users",
                      "auth_param basic realm MultiWAN","auth_param basic casesensitive on",
                      "auth_param basic credentialsttl 1 minute","acl signed_in proxy_auth REQUIRED",
                      "http_access deny !signed_in"])
    marker="http_access allow managed_clients"
    if template.count(marker)!=1: raise ValueError("Missing marker")
    return template.replace(marker,"\n".join(rules+[marker]))

def put(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
        os.fchown(f.fileno(),0,13)
        os.fchmod(f.fileno(),0o640)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,path)

def apply(d):
    root=Path("/etc/squid")
    conf=root/"mw-lan.conf"
    users=root/"mw-lan.users"
    new=render(d,(root/"mw-lan.base").read_text()).encode()
    old=conf.read_bytes()
    old_users=users.read_bytes() if users.exists() else b""
    def run(*args):
        subprocess.run(args,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=18)
    try:
        put(users,"".join(k+":"+v+"\n" for k,v in d["users"].items()).encode())
        put(conf,new)
        run("/usr/sbin/squid","-k","parse","-f",str(conf))
        run("/usr/bin/systemctl","restart","mw-lan.service")
        import time,socket
        for _ in range(25):
            try:
                with socket.create_connection(("192.168.31.93",31001),timeout=.4): return
            except OSError: time.sleep(.2)
        raise RuntimeError("No listener")
    except Exception:
        put(users,old_users)
        put(conf,old)
        run("/usr/bin/systemctl","restart","mw-lan.service")
        raise

if __name__=="__main__":
    apply(json.loads(sys.stdin.buffer.read(32768)))
