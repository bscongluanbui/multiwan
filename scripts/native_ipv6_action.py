"""Per-WAN managed IPv6 actions. Keep PPPoE and the router-advertised /64 intact."""
import fcntl
import ipaddress
import secrets
import subprocess
import sys
import time
from pathlib import Path

import native_ipv6_manager as v6
import native_settings as prefs
from native_line import base, profiles, status


def managed(record, key, rows):
    if record.get("session", [])[:2] != key[:2]:
        return []
    net = ipaddress.IPv6Network(record["session"][2])
    return [a for a in record.get("addresses", [])
            if ipaddress.IPv6Address(a) in net and a in rows
            and rows[a]["prefixlen"] == 128 and rows[a].get("noprefixroute")]


def all_managed_128(old, key, live):
    net = ipaddress.IPv6Network(key[2])
    addrs = set(managed(old, key, live))
    for addr, row in live.items():
        if row.get("prefixlen") == 128 and row.get("noprefixroute"):
            try:
                if ipaddress.IPv6Address(addr) in net:
                    addrs.add(addr)
            except ValueError:
                pass
    return sorted(addrs)


def _rotate_wan(index, expected, snap):
    dev = f"ppp{index}"
    key, source, addresses = snap
    old = v6.record(index)
    live = {r["local"]: r for r in addresses if "local" in r}
    previous = all_managed_128(old, key, live)
    prior_addrs = set(old.get("addresses", [])) | set(previous)

    def change(op, addr):
        if int(Path(f"/sys/class/net/{dev}/ifindex").read_text()) != key[1]:
            raise RuntimeError("PPP changed")
        args = ["sudo", "-n", "ip", "-6", "addr", op, addr + "/128", "dev", dev]
        if op == "add":
            args += ["noprefixroute", "valid_lft", str(source["valid_life_time"]),
                     "preferred_lft", str(source["preferred_life_time"])]
        subprocess.run(args, check=True, timeout=5)

    def cleanup(addrs):
        failed = False
        for addr in addrs:
            try:
                change("del", addr)
            except (OSError, RuntimeError, subprocess.SubprocessError):
                failed = True
        return not failed

    network = ipaddress.IPv6Network(key[2])
    fresh = []
    try:
        while len(fresh) < expected:
            addr = str(network.network_address + secrets.randbits(63) + 256)
            if addr not in live and addr not in fresh and addr not in prior_addrs:
                change("add", addr)
                fresh.append(addr)
        for _attempt in range(6):
            check = v6.snapshot(index)
            if not check or check[0] != key:
                raise RuntimeError("PPP changed")
            ready = {a["local"] for a in check[2] if a.get("prefixlen") == 128
                     and not any(a.get(k) for k in ("tentative", "dadfailed", "deprecated"))}
            if ready.issuperset(fresh):
                break
            time.sleep(.5)
        else:
            raise RuntimeError("Addresses not ready")
        v6.write(v6.session_path(index), dict(session=key, addresses=fresh, verified=[]))
    except Exception:
        return "FAILED" if cleanup(fresh) else "CLEANUP"
    return "RENEWED" if cleanup(previous) else "CLEANUP"


def recover(index, expected):
    # No global lock during RA wait. Recheck the profile, ifindex and settings.
    dev=f"ppp{index}"
    def link():
        rows=prefs.load()
        if index>=len(rows) or not rows[index] or rows[index]["count"]!=expected:
            return "STALE"
        if status(profiles[index])["state"]!="activated":
            return "OFFLINE"
        return int(Path(f"/sys/class/net/{dev}/ifindex").read_text())
    initial=link()
    if isinstance(initial,str):
        return initial
    def ready():
        snap=v6.snapshot(index)
        return snap and snap[0][1]==initial
    if not ready():
        for _ in range(3):
            if link()!=initial:
                return "STALE"
            try:
                subprocess.run(["sudo","-n","/usr/local/sbin/mw-ipv6-rs",
                                str(index),str(initial)],check=True,timeout=4)
            except (OSError,subprocess.SubprocessError):
                return "RS_ERROR"
            time.sleep(4)
            if ready():
                break
        else:
            return "NO_RA" if link()==initial else "STALE"
    if link()!=initial:
        return "STALE"
    # Existing timer reconciles missing /128s without rotating healthy ones.
    if expected:
        subprocess.run(["systemctl","--user","start","--no-block","mw-ipv6.service"],
                       check=True,timeout=5)
    return "PREFIX_READY"


def run(index, action, expected):
    if action not in ("retry", "delete", "recover") or not 0 <= index < len(profiles):
        return "INVALID"
    if action=="recover":
        return recover(index,expected)
    with (base/"line.lock").open("a") as line, (base/"settings.lock").open("a") as settings:
        for lock in (line, settings):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows = prefs.load()
        if index >= len(rows) or not rows[index] or rows[index]["count"] != expected:
            return "STALE"
        if action == "retry" and not expected:
            return "EMPTY"
        dev = f"ppp{index}"
        old = v6.record(index)
        snap = v6.snapshot(index)
        if action == "retry" and not snap:
            return "NO_PREFIX" if status(profiles[index])["state"] == "activated" else "OFFLINE"
        if action == "retry":
            return _rotate_wan(index, expected, snap)
        devices = [r for r in v6.ip("addr","show") if r.get("ifname") == dev]
        key = [Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
               devices[0]["ifindex"] if devices else None]
        addresses = devices[0]["addr_info"] if devices else []
        live = {r["local"]:r for r in addresses if "local" in r}
        previous = managed(old, key, live)

        def change(op, addr):
            if int(Path(f"/sys/class/net/{dev}/ifindex").read_text()) != key[1]:
                raise RuntimeError("PPP changed")
            subprocess.run(["sudo","-n","ip","-6","addr",op,addr+"/128","dev",dev],
                           check=True, timeout=5)

        def cleanup(addresses):
            failed = False
            for addr in addresses:
                try:
                    change("del",addr)
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    failed = True
            return not failed

        rows[index]["count"] = 0
        prefs.commit(rows)
        if not cleanup(previous):
            return "CLEANUP"
        v6.write(v6.session_path(index), {})
        return "DELETED"


def run_all():
    with (base/"line.lock").open("a") as line, (base/"settings.lock").open("a") as settings:
        for lock in (line, settings):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows = prefs.load()
        active = set(v6.nm("-t", "-f", "NAME,DEVICE,STATE", "con", "show", "--active").splitlines())
        all_links = {x["ifname"]: x for x in v6.ip("addr", "show")
                     if x.get("ifname", "").startswith("ppp")}
        all_routes = {}
        for r in v6.ip("route", "show"):
            d = r.get("dev")
            if d:
                all_routes.setdefault(d, []).append(r)

        renewed, skipped, failed = [], [], []
        for index, row in enumerate(rows):
            if not row:
                continue
            slot = index + 1
            name = row.get("name") or f"WAN {slot:02d}"
            expected = int(row["count"])
            dev = f"ppp{index}"
            if expected <= 0:
                skipped.append({"slot": slot, "name": name, "reason": "EMPTY"})
                continue
            if f"{profiles[index]}:{dev}:activated" not in active:
                skipped.append({"slot": slot, "name": name, "reason": "OFFLINE"})
                continue
            snap = v6.snapshot(index, active=active, all_links=all_links, all_routes=all_routes)
            if not snap:
                skipped.append({"slot": slot, "name": name, "reason": "NO_PREFIX"})
                continue
            try:
                outcome = _rotate_wan(index, expected, snap)
            except Exception:
                outcome = "FAILED"
            if outcome == "RENEWED":
                renewed.append({"slot": slot, "name": name, "count": expected, "prefix": snap[0][2]})
            else:
                failed.append({"slot": slot, "name": name, "reason": outcome})

        if not renewed and not failed:
            result = "EMPTY"
        elif failed and renewed:
            result = "PARTIAL"
        elif failed:
            result = "FAILED"
        else:
            result = "RENEWED_ALL"
        return {"result": result, "renewed": renewed, "skipped": skipped, "failed": failed}


if __name__=="__main__":
    action, number, expected = sys.argv[1].split(":")
    if action == "retry-all":
        try:
            payload = run_all()
        except BlockingIOError:
            payload = {"result": "BUSY"}
        except Exception as exc:
            print(type(exc).__name__, flush=True)
            payload = {"result": "ERROR"}
        v6.write(base/"ipv6-result-all.json", payload)
    else:
        index = int(number)-1
        try:
            result = run(index, action, int(expected))
        except BlockingIOError:
            result = "BUSY"
        except Exception as exc:
            print(type(exc).__name__, flush=True)
            result = "ERROR"
        v6.write(base/f"ipv6-result-{index+1}.json", {"result":result})
