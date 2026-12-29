"""Reconcile only managed /128 addresses, never the router-advertised /64."""
import fcntl
import ipaddress
import json
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

from native_line import base, nm, profiles
import native_settings

state = base / "ipv6-session.json"
setting = base / "ipv6-count.json"
limit = 256

def write(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, path)

def desired():
    count = json.loads(setting.read_text()) if setting.exists() else 30
    if type(count) is not int or not 0 <= count <= limit:
        raise ValueError("Invalid IPv6 count")
    return count

def session_path(index):
    return state if not index else base / f"ipv6-session-{index+1}.json"

def record(index=0):
    file=session_path(index)
    return json.loads(file.read_text()) if file.exists() else {}

def display_record(index):
    data=record(index)
    if not isinstance(data,dict) or not isinstance(data.get("addresses",[]),list):
        raise ValueError("Invalid IPv6 record")
    if data.get("addresses"):
        key=data.get("session")
        if not isinstance(key,list) or len(key)!=3 or not isinstance(key[2],str):
            raise ValueError("Invalid IPv6 session")
    return data

def ip(*args):
    return json.loads(subprocess.check_output(["ip","-j","-6",*args]))

def snapshot(index=0, active=None, all_links=None, all_routes=None):
    dev=f"ppp{index}"
    if active is None:
        active = set(nm("-t","-f","NAME,DEVICE,STATE","con","show","--active").splitlines())
    if f"{profiles[index]}:{dev}:activated" not in active:
        return None
    if all_links is None:
        links = ip("addr","show","dev",dev)
        link = links[0] if links else None
    else:
        link = all_links.get(dev)
    if not link or "POINTOPOINT" not in link["flags"]:
        return None
    routes = ip("route","show","dev",dev) if all_routes is None else all_routes.get(dev,[])
    if not any(r.get("dst")=="default" for r in routes):
        return None
    pools = {}
    for a in link["addr_info"]:
        if (a.get("prefixlen")!=64 or not a.get("dynamic") or a.get("temporary")
                or a.get("deprecated") or a.get("tentative") or a.get("dadfailed")
                or not a.get("preferred_life_time") or not a.get("local")):
            continue
        net = ipaddress.ip_network(a["local"]+"/64", strict=False)
        if net.is_global and any(r.get("dst")==str(net) for r in routes):
            pools[net]=a
    if not pools:
        return None
    net = max(pools, key=lambda n:pools[n]["preferred_life_time"])
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return [boot,link["ifindex"],str(net)],pools[net],link["addr_info"]

def reconcile(snap, count, index=0):
    dev=f"ppp{index}"
    key, source, rows = snap
    prefix = ipaddress.ip_network(key[2])
    old = record(index)
    prior = old.get("session",[])
    live = {a["local"]:a for a in rows if a.get("local")}
    def change(op,addr):
        if int(Path(f"/sys/class/net/{dev}/ifindex").read_text()) != key[1]:
            raise RuntimeError("PPP changed")
        args=["sudo","-n","ip","-6","addr",op,addr+"/128","dev",dev]
        if op!="del":
            args += ["noprefixroute","valid_lft",str(source["valid_life_time"]),
                     "preferred_lft",str(source["preferred_life_time"])]
        subprocess.run(args,check=True,timeout=5)
    keep=[]
    if prior[:2]==key[:2]:
        previous = ipaddress.ip_network(prior[2])
        for addr in old.get("addresses",[]):
            if ipaddress.ip_address(addr) not in previous or addr in keep:
                continue
            row=live.get(addr)
            if row and (row["prefixlen"]!=128 or not row.get("noprefixroute")):
                continue
            if prior!=key or len(keep)>=count or (row and row.get("dadfailed")):
                if row:
                    change("del",addr)
                continue
            keep.append(addr)
    while len(keep)<count:
        addr=str(prefix.network_address + secrets.randbits(63)+256)
        if addr not in live and addr not in keep:
            keep.append(addr)
    new={"session":key,"addresses":keep,
         "verified":[a for a in old.get("verified",[]) if a in keep and a in live and prior==key]}
    if new!=old:
        write(session_path(index),new)
    for addr in keep:
        if addr not in live:
            change("add",addr)
        elif live[addr].get("preferred_life_time",0)<min(3600,source["preferred_life_time"]//2):
            change("change",addr)

def sync_rows(needed, active, all_links, all_routes):
    failed=[]
    for index,row in needed:
        try:
            snap=snapshot(index, active=active, all_links=all_links, all_routes=all_routes)
            if snap:
                reconcile(snap,row["count"],index)
        except Exception as exc:
            failed.append(index+1)
            print(f"WAN {index+1:02}: {type(exc).__name__}",flush=True)
    if failed:
        raise RuntimeError(f"IPv6 sync failed for WAN {failed}")

if __name__=="__main__":
    with (base/"line.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        rows = native_settings.load()
        needed = [(index, row) for index, row in enumerate(rows)
                  if row and (row["count"] or session_path(index).exists())]
        if needed:
            active = set(nm("-t","-f","NAME,DEVICE,STATE","con","show","--active").splitlines())
            all_links = {x["ifname"]: x for x in ip("addr","show")
                         if x.get("ifname","").startswith("ppp")}
            all_routes = {}
            for r in ip("route","show"):
                d = r.get("dev")
                if d:
                    all_routes.setdefault(d,[]).append(r)
            sync_rows(needed, active, all_links, all_routes)
