"""Run directly on the Linux host. Never export IPs, SSID or hardware addresses."""
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import time


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def routes(*args):
    try:
        return json.loads(subprocess.check_output(["ip","-j",*args],timeout=5,stderr=subprocess.DEVNULL))
    except (OSError,subprocess.SubprocessError,ValueError):
        return []


def collect(root=Path("/sys/class/net")):
    nics={}
    for p in sorted(root.iterdir()):
        if p.name=="lo":
            continue
        dev=p/"device"
        wifi=(p/"wireless").exists() or (p/"phy80211").exists()
        if not dev.exists():
            kind="virtual"
        elif wifi:
            kind="wifi"
        elif read(p/"type")=="1":
            kind="ethernet"
        else:
            kind="other"
        driver=dev/"driver"
        speed=read(p/"speed")
        nics[p.name]=dict(kind=kind,up=read(p/"operstate")=="up",
                          driver=driver.resolve().name if driver.exists() else "",
                          speed=int(speed) if speed.isdecimal() and int(speed)>0 else None,
                          usb=any(re.fullmatch(r"usb[0-9]+",part) for part in dev.resolve().parts))
    aliases={name:f"NIC-{i}" for i,name in enumerate(nics,1)}
    default={x.get("dev") for family in ("-4","-6") for x in routes(family,"route","show","default")}
    client=os.environ.get("SSH_CONNECTION","").split()
    ssh=None
    if client:
        try:
            entry=routes("route","get",str(ipaddress.ip_address(client[0])))
            if entry:
                ssh=aliases.get(entry[0].get("dev"))
        except ValueError:
            pass
    return dict(source="linux",captured=int(time.time()),ssh=ssh,
                defaults=[aliases[n] for n in aliases if n in default],
                devices=[dict(name=aliases[n],**v) for n,v in nics.items()])


if __name__=="__main__":
    if platform.system()!="Linux" or Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        raise SystemExit("Run on a Linux host outside Docker")
    print(json.dumps(collect(),indent=2))
