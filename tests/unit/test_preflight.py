import json
import subprocess

import pytest

from scripts import preflight as pf


@pytest.fixture
def box():
    return dict(os='PRETTY_NAME="Ubuntu"', arch="aarch64", kernel="6.6",
                log="boot ok", ram="MemTotal: 2048000 kB", cmd="quiet token=PRIVATE",
                disk="/dev/root 7000000 1000000 6000000 15% /",
                interfaces={"eth0": {"driver": "mac"}, "eth1": {"driver": "usb"}},
                routes="default via 192.0.2.1 dev eth0", ppp=True,
                plugins=["rp-pppoe.so"], missing=[])


@pytest.mark.parametrize("change,status,code", [
    ({}, "PASS", 0), ({"plugins": []}, "BLOCK", 2),
    ({"log": ""}, "UNKNOWN", 1), ({"log": "Oops: PRIVATE"}, "BLOCK", 2),
    ({"log": "usb 1: reset"}, "WARN", 1), ({"routes": ""}, "UNKNOWN", 1),
    ({"missing": ["nft"]}, "BLOCK", 2), ({"cmd": "mem=512M"}, "WARN", 1),
    ({"log": "", "plugins": []}, "BLOCK", 2),
])
def test_report(box, change, status, code, monkeypatch, capsys):
    monkeypatch.setattr(pf.platform, "system", lambda: "Linux")
    monkeypatch.setattr(pf, "collect", lambda: box | change)
    assert pf.main() == code
    raw = capsys.readouterr().out
    assert "PRIVATE" not in raw and "192.0.2.1" not in raw
    report = json.loads(raw)
    assert report["status"] == status
    assert report["checks"]["root_free_kib"]["value"] == 6000000


def test_denied_log(monkeypatch):
    def denied(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "dmesg")
    monkeypatch.setattr(subprocess, "run", denied)
    assert pf.run("dmesg") == ""


def test_non_linux(monkeypatch):
    monkeypatch.setattr(pf.platform, "system", lambda: "Windows")
    assert pf.main() == 2

@pytest.mark.parametrize("arch", ["aarch64", "arm64", "x86_64", "AMD64", "armv7l", "i686"])
def test_arch(box, arch):
    expected = "BLOCK" if arch in ("armv7l", "i686") else "PASS"
    assert pf.evaluate(box | {"arch": arch})["status"] == expected


@pytest.mark.parametrize("container", [True, False])
def test_p0(box, container):
    box["interfaces"]["enx001122334455"] = {"driver": "r8152", "usb": True}
    box["routes"] = "default via 192.0.2.1 dev enx001122334455"
    box["ram"] += "\nMemAvailable: 12345 kB"
    report = pf.hardware_report(box, ["47200", "bad", ""], container)
    raw = json.dumps(report)
    for secret in ["enx001122334455", "eth0", "192.0.2.1", "PRIVATE"]:
        assert secret not in raw
    checks = report["checks"]
    alias = checks["default_ipv4_devices"]["value"][0]
    assert checks["interfaces"]["value"][alias]["usb"]
    assert report["thermal_zones_c"] == [47.2]
    assert report["available_ram_kib"] == 12345
    assert report["p0"] == ("BLOCKED" if container else "REVIEW_REQUIRED")


def test_p0_oops(box):
    result = pf.hardware_report(box | {"log": "Oops: PRIVATE"}, [], False)
    assert result["p0"] == "BLOCKED"
    assert result["thermal_zones_c"] == []
    assert "PRIVATE" not in json.dumps(result)
