"""Local, read-only inventory. Never print raw logs or network addresses."""
import argparse
from datetime import datetime, timezone
import json
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path


def read(path):
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


def run(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True,
                                errors="replace", timeout=8, check=True)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def speed(nic):
    value = read(nic / "speed")
    return int(value) if value.isdecimal() and int(value) > 0 else None


def collect():
    interfaces = {}
    for nic in Path("/sys/class/net").glob("*"):
        if nic.name != "lo":
            driver = nic / "device/driver"
            interfaces[nic.name] = {
                "state": read(nic / "operstate"),
                "usb": any(re.fullmatch(r"usb\d+", p) for p in nic.resolve().parts),
                "speed_mbps": speed(nic),
                "driver": driver.resolve().name if driver.exists() else None,
            }
    plugins = {p.name for base in ("/usr/lib", "/lib", "/usr/lib64")
               for p in Path(base).glob("**/pppd/*/*pppoe.so")
               if p.is_file() and p.name in ("pppoe.so", "rp-pppoe.so")}
    return dict(os=read("/etc/os-release"), arch=platform.machine(),
                kernel=platform.release(), log=run("dmesg"),
                ram=read("/proc/meminfo"), cmd=read("/proc/cmdline"),
                disk=run("df", "-Pk", "/"), interfaces=interfaces,
                routes=run("ip", "-4", "route", "show", "default"),
                ppp=Path("/dev/ppp").is_char_device(), plugins=sorted(plugins),
                missing=[t for t in ("ip", "nft", "pppd", "ethtool", "lsusb")
                         if not shutil.which(t)])


def evaluate(data):
    rows = {}

    def add(key, status, value):
        rows[key] = {"status": status, "value": value}

    os_name = re.search(r'^PRETTY_NAME=(.+)$', data["os"], re.M)
    add("os", "PASS" if os_name else "UNKNOWN", os_name[1].strip('"') if os_name else None)
    add("arch", "PASS" if data["arch"].lower() in ("aarch64", "arm64", "x86_64", "amd64") else "BLOCK", data["arch"])
    add("kernel", "PASS" if data["kernel"] else "UNKNOWN", data["kernel"])
    log = data["log"]
    if not log.strip():
        add("kernel_log", "UNKNOWN", "empty or inaccessible")
    elif re.search(r"\boops\b|kernel panic|paging request|I/O error", log, re.I):
        add("kernel_log", "BLOCK", "critical kernel event")
    elif re.search(r"usb.*reset", log, re.I):
        add("kernel_log", "WARN", "USB reset")
    else:
        add("kernel_log", "PASS", "no matching event in visible log")

    ram = re.search(r"^MemTotal:\s+(\d+) kB", data["ram"], re.M)
    add("ram_kib", "PASS" if ram else "UNKNOWN", int(ram[1]) if ram else None)
    limit = re.search(r"(?:^|\s)mem=(\d+[KMG]?)\b", data["cmd"], re.I)
    add("mem_limit", "WARN" if limit else ("PASS" if data["cmd"] else "UNKNOWN"),
        limit[1] if limit else None)
    disk = re.search(r"\s(\d+)\s+\d+%\s+/$", data["disk"])
    add("root_free_kib", "PASS" if disk else "UNKNOWN", int(disk[1]) if disk else None)
    nics = data["interfaces"]
    add("interfaces", "WARN" if len(nics) < 2 or any(not i["driver"] for i in nics.values())
        else "PASS", nics)
    routes = sorted(set(re.findall(r"\bdev\s+(\S+)", data["routes"])))
    add("default_ipv4_devices", "PASS" if len(routes) == 1 else "UNKNOWN", routes)
    add("ppp_device", "PASS" if data["ppp"] else "WARN", data["ppp"])
    add("pppoe_plugins", "PASS" if data["plugins"] else "BLOCK", data["plugins"])
    add("missing_tools", "BLOCK" if {"ip", "nft", "pppd"}.intersection(data["missing"])
        else ("WARN" if data["missing"] else "PASS"), data["missing"])
    status = max((row["status"] for row in rows.values()),
                 key=("PASS", "WARN", "UNKNOWN", "BLOCK").index)
    return {"status": status, "checks": rows}


def hardware_report(data, temps, container):
    report = evaluate(data)
    checks = report["checks"]
    devices = checks["interfaces"]["value"]
    routes = checks["default_ipv4_devices"]["value"]
    names = sorted(set(devices) | set(routes))
    aliases = {name: f"NIC-{i}" for i, name in enumerate(names, 1)}
    checks["interfaces"]["value"] = {aliases[k]: v for k, v in devices.items()}
    checks["default_ipv4_devices"]["value"] = [aliases[k] for k in routes]
    available = re.search(r"^MemAvailable:\s+(\d+) kB", data["ram"], re.M)
    report.update(
        captured_utc=datetime.now(timezone.utc).isoformat(),
        p0="BLOCKED" if container or report["status"] == "BLOCK" else "REVIEW_REQUIRED",
        container_detected=container,
        available_ram_kib=int(available[1]) if available else None,
        thermal_zones_c=[int(t) / 1000 for t in temps if re.fullmatch(r"-?\d+", t)],
    )
    return report


def main(argv=()):
    parser = argparse.ArgumentParser()
    parser.add_argument("--p0", action="store_true", help="Alias NICs and include hardware snapshot")
    args = parser.parse_args(argv)
    if platform.system() != "Linux":
        print(json.dumps({"status": "BLOCK", "reason": "Linux required"}))
        return 2
    data = collect()
    if args.p0:
        temps = [read(p) for p in Path("/sys/class/thermal").glob("thermal_zone*/temp")]
        container = any(Path(p).exists() for p in ("/.dockerenv", "/run/.containerenv"))
        report = hardware_report(data, temps, container)
    else:
        report = evaluate(data)
    print(json.dumps(report, indent=2))
    if report.get("p0") == "BLOCKED":
        return 2
    return {"PASS": 0, "WARN": 1, "UNKNOWN": 1, "BLOCK": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))


