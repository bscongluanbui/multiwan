import importlib.util
import ipaddress
import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace as NS

from argon2 import PasswordHasher
from fastapi.testclient import TestClient
import pytest

from app.db.store import connect

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("phase,result,attempts", [
    ("absent","NO_RA",3),("present","PREFIX_READY",0),
    ("received","PREFIX_READY",1),("changed","STALE",1),
    ("offline","OFFLINE",0),("error","RS_ERROR",1),
])
def test_ipv6_recover(monkeypatch,tmp_path,phase,result,attempts):
    calls=[]
    def invoke(args,**kw):
        calls.append(args)
        if phase=="error":
            raise OSError()
    def snapshot(i):
        if phase=="present" or (phase=="received" and calls):
            return (["boot",25,"2001:db8::/64"],{},[])
    state="offline" if phase=="offline" else "activated"
    for name,obj in {
        "fcntl":NS(), "native_settings":NS(load=lambda:[{"count":10}]),
        "native_line":NS(base=tmp_path,profiles=["mw-first"],status=lambda _:{"state":state}),
        "native_ipv6_manager":NS(snapshot=snapshot),
    }.items():
        monkeypatch.setitem(sys.modules,name,obj)
    mod=runpy.run_path(str(ROOT/"scripts/native_ipv6_action.py"))
    env=mod["recover"].__globals__
    env["Path"]=lambda _:NS(read_text=lambda:"26" if phase=="changed" and calls else "25")
    env["time"]=NS(sleep=lambda _:None)
    monkeypatch.setattr(env["subprocess"],"run",invoke)
    assert mod["run"](0,"recover",10)==result
    expected=[["sudo","-n","/usr/local/sbin/mw-ipv6-rs","0","25"]]*attempts
    if result=="PREFIX_READY":
        expected.append(["systemctl","--user","start","--no-block","mw-ipv6.service"])
    assert calls==expected


def _setup_action_env(monkeypatch, tmp_path, rows, active_set, all_links, all_routes, records, fail_dev=None):
    calls = []
    boot = "boot-test"
    records_state = {k: dict(v) for k, v in records.items()}

    def snapshot(index=0, active=None, all_links=None, all_routes=None):
        dev = f"ppp{index}"
        link = (all_links if all_links is not None else live_links).get(dev)
        if not link or f"{profiles[index]}:{dev}:activated" not in (active if active is not None else active_set):
            return None
        routes = (all_routes if all_routes is not None else globals_routes).get(dev, [])
        if not any(r.get("dst") == "default" for r in routes):
            return None
        pools = {}
        for a in link["addr_info"]:
            if (a.get("prefixlen") != 64 or not a.get("dynamic") or a.get("temporary")
                    or a.get("deprecated") or a.get("tentative") or a.get("dadfailed")
                    or not a.get("preferred_life_time") or not a.get("local")):
                continue
            net = ipaddress.ip_network(a["local"] + "/64", strict=False)
            if (net.is_global or net.subnet_of(ipaddress.IPv6Network("2001:db8::/32"))) and any(r.get("dst") == str(net) for r in routes):
                pools[net] = a
        if not pools:
            return None
        net = max(pools, key=lambda n: pools[n]["preferred_life_time"])
        return [boot, link["ifindex"], str(net)], pools[net], list(link["addr_info"])

    live_links = {
        dev: {"ifindex": info["ifindex"], "flags": list(info["flags"]), "addr_info": [dict(a) for a in info["addr_info"]]}
        for dev, info in all_links.items()
    }
    globals_routes = all_routes
    profiles = tuple("mw-first" if i == 0 else f"mw-{i+1:02d}" for i in range(6))

    v6_stub = NS(
        nm=lambda *a: "\n".join(active_set),
        ip=lambda *a: {dev: link for dev, link in live_links.items()} if False else (
            [dict(info, ifname=dev) for dev, info in live_links.items()] if a[:2] == ("addr", "show")
            else [r for rs in all_routes.values() for r in rs]
        ),
        record=lambda i: records_state.get(i, {}),
        snapshot=snapshot,
        session_path=lambda i: tmp_path / (f"ipv6-session-{i+1}.json" if i else "ipv6-session.json"),
        write=lambda path, data: records_state.__setitem__(path.name, data) if path.name.startswith("ipv6-result") else Path(path).write_text(json.dumps(data)),
    )
    monkeypatch.setitem(sys.modules, "fcntl", NS(LOCK_EX=1, LOCK_NB=2, flock=lambda *_: None))
    monkeypatch.setitem(sys.modules, "native_settings", NS(load=lambda: rows))
    monkeypatch.setitem(sys.modules, "native_line", NS(base=tmp_path, profiles=profiles, status=lambda p: {"state": "offline"}))
    monkeypatch.setitem(sys.modules, "native_ipv6_manager", v6_stub)

    mod = runpy.run_path(str(ROOT / "scripts/native_ipv6_action.py"))
    env = mod["run_all"].__globals__
    env["time"] = NS(sleep=lambda _: None)

    def fake_path(p):
        p_str = str(p)
        if p_str.endswith("/ifindex"):
            dev = p_str.split("/")[-2]
            return NS(read_text=lambda: str(live_links[dev]["ifindex"]))
        if p_str.endswith("boot_id"):
            return NS(read_text=lambda: boot)
        return Path(p)

    env["Path"] = fake_path

    def fake_run(cmd, **kw):
        calls.append(cmd)
        # ['sudo', '-n', 'ip', '-6', 'addr', op, addr+'/128', 'dev', dev, ...]
        op = cmd[5]
        addr = cmd[6].split("/")[0]
        dev = cmd[8]
        if op == "add":
            if fail_dev == dev:
                raise RuntimeError("boom")
            live_links[dev]["addr_info"].append(
                {"local": addr, "prefixlen": 128, "noprefixroute": True}
            )
        elif op == "del":
            live_links[dev]["addr_info"] = [
                a for a in live_links[dev]["addr_info"] if a.get("local") != addr
            ]
        return NS(returncode=0)

    monkeypatch.setattr(env["subprocess"], "run", fake_run)
    return mod, live_links, calls, records_state


def test_ipv6_retry_all_preserves_subnets_and_skips_ineligible(monkeypatch, tmp_path):
    boot = "boot-test"
    rows = [
        {"name": "WAN 01", "count": 2},
        {"name": "WAN 02", "count": 2},
        {"name": "WAN 03", "count": 3},   # offline
        {"name": "WAN 04", "count": 0},   # count == 0
        {"name": "WAN 05", "count": 2},   # online but no prefix
        None,
    ]
    active_set = {"mw-first:ppp0:activated", "mw-02:ppp1:activated", "mw-05:ppp4:activated"}
    all_links = {
        "ppp0": {
            "ifname": "ppp0",
            "ifindex": 10,
            "flags": ["UP", "POINTOPOINT"],
            "addr_info": [
                {"local": "2001:db8:100::1", "prefixlen": 64, "dynamic": True, "preferred_life_time": 3600, "valid_life_time": 7200},
                {"local": "fe80::1", "prefixlen": 64},
                {"local": "2001:db8:100::aa", "prefixlen": 128, "noprefixroute": True},
                {"local": "2001:db8:100::bb", "prefixlen": 128, "noprefixroute": True},
                {"local": "2001:db8:100::cc", "prefixlen": 128, "noprefixroute": True},  # orphan managed /128
            ],
        },
        "ppp1": {
            "ifname": "ppp1",
            "ifindex": 11,
            "flags": ["UP", "POINTOPOINT"],
            "addr_info": [
                {"local": "2001:db8:200::1", "prefixlen": 64, "dynamic": True, "preferred_life_time": 3600, "valid_life_time": 7200},
                {"local": "2001:db8:200::aa", "prefixlen": 128, "noprefixroute": True},
            ],
        },
        "ppp4": {
            "ifname": "ppp4",
            "ifindex": 14,
            "flags": ["UP", "POINTOPOINT"],
            "addr_info": [{"local": "fe80::4", "prefixlen": 64}],
        },
    }
    all_routes = {
        "ppp0": [{"dst": "default", "dev": "ppp0"}, {"dst": "2001:db8:100::/64", "dev": "ppp0"}],
        "ppp1": [{"dst": "default", "dev": "ppp1"}, {"dst": "2001:db8:200::/64", "dev": "ppp1"}],
        "ppp4": [{"dst": "default", "dev": "ppp4"}],
    }
    records = {
        0: {"session": [boot, 10, "2001:db8:100::/64"], "addresses": ["2001:db8:100::aa", "2001:db8:100::bb"]},
        1: {"session": [boot, 11, "2001:db8:200::/64"], "addresses": ["2001:db8:200::aa"]},
    }
    mod, live_links, calls, _ = _setup_action_env(monkeypatch, tmp_path, rows, active_set, all_links, all_routes, records)
    res = mod["run_all"]()
    assert res["result"] == "RENEWED_ALL"
    assert [(r["slot"], r["prefix"], r["count"]) for r in res["renewed"]] == [
        (1, "2001:db8:100::/64", 2),
        (2, "2001:db8:200::/64", 2),
    ]
    assert [(s["slot"], s["reason"]) for s in res["skipped"]] == [
        (3, "OFFLINE"),
        (4, "EMPTY"),
        (5, "NO_PREFIX"),
    ]
    assert res["failed"] == []

    # Check ppp0 & ppp1: old + orphan /128 deleted, /64 dynamic and fe80 preserved, fresh addresses strictly inside own /64
    for idx, net_str, old_set in [
        (0, "2001:db8:100::/64", {"2001:db8:100::aa", "2001:db8:100::bb", "2001:db8:100::cc"}),
        (1, "2001:db8:200::/64", {"2001:db8:200::aa"}),
    ]:
        dev = f"ppp{idx}"
        net = ipaddress.IPv6Network(net_str)
        addrs = {a["local"]: a for a in live_links[dev]["addr_info"]}
        assert str(net.network_address + 1) in addrs
        assert addrs[str(net.network_address + 1)]["prefixlen"] == 64
        for o in old_set:
            assert o not in addrs
        ses = json.loads((tmp_path / (f"ipv6-session-{idx+1}.json" if idx else "ipv6-session.json")).read_text())
        assert ses["session"][2] == net_str
        assert len(ses["addresses"]) == 2
        for fresh in ses["addresses"]:
            assert fresh in addrs
            assert fresh not in old_set
            assert ipaddress.IPv6Address(fresh) in net
    assert "fe80::1" in {a["local"] for a in live_links["ppp0"]["addr_info"]}


def test_ipv6_retry_all_partial_and_empty(monkeypatch, tmp_path):
    boot = "boot-test"
    rows = [{"name": "WAN 01", "count": 1}, {"name": "WAN 02", "count": 1}]
    active_set = {"mw-first:ppp0:activated", "mw-02:ppp1:activated"}
    all_links = {
        "ppp0": {
            "ifname": "ppp0",
            "ifindex": 10,
            "flags": ["UP", "POINTOPOINT"],
            "addr_info": [
                {"local": "2001:db8:100::1", "prefixlen": 64, "dynamic": True, "preferred_life_time": 3600, "valid_life_time": 7200},
                {"local": "2001:db8:100::aa", "prefixlen": 128, "noprefixroute": True},
            ],
        },
        "ppp1": {
            "ifname": "ppp1",
            "ifindex": 11,
            "flags": ["UP", "POINTOPOINT"],
            "addr_info": [
                {"local": "2001:db8:200::1", "prefixlen": 64, "dynamic": True, "preferred_life_time": 3600, "valid_life_time": 7200},
                {"local": "2001:db8:200::aa", "prefixlen": 128, "noprefixroute": True},
            ],
        },
    }
    all_routes = {
        "ppp0": [{"dst": "default", "dev": "ppp0"}, {"dst": "2001:db8:100::/64", "dev": "ppp0"}],
        "ppp1": [{"dst": "default", "dev": "ppp1"}, {"dst": "2001:db8:200::/64", "dev": "ppp1"}],
    }
    records = {
        0: {"session": [boot, 10, "2001:db8:100::/64"], "addresses": ["2001:db8:100::aa"]},
        1: {"session": [boot, 11, "2001:db8:200::/64"], "addresses": ["2001:db8:200::aa"]},
    }
    mod, live_links, _, _ = _setup_action_env(monkeypatch, tmp_path, rows, active_set, all_links, all_routes, records, fail_dev="ppp0")
    res = mod["run_all"]()
    assert res["result"] == "PARTIAL"
    assert [r["slot"] for r in res["renewed"]] == [2]
    assert res["failed"] == [{"slot": 1, "name": "WAN 01", "reason": "FAILED"}]
    # WAN 01 kept its old address on failure
    assert "2001:db8:100::aa" in {a["local"] for a in live_links["ppp0"]["addr_info"]}

    # Empty case when no WANs are online
    mod2, _, _, _ = _setup_action_env(monkeypatch, tmp_path, rows, set(), {}, {}, {})
    assert mod2["run_all"]()["result"] == "EMPTY"


def test_web_ipv6_retry_all_endpoint(monkeypatch, tmp_path):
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
    stub("native_settings", load=lambda: [{"count": 2}, {"count": 2}], limit=lambda: 16, span=lambda s, c: (33001, 33001))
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
        test_connection=lambda *a: {"ok": True},
    )

    spec = importlib.util.spec_from_file_location(
        f"native_web_v6all_{id(tmp_path)}", ROOT / "scripts" / "native_web.py"
    )
    web_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(web_mod)

    outcome = {"result": "RENEWED_ALL", "renewed": [{"slot": 1, "name": "WAN 01", "count": 2, "prefix": "2001:db8::/64"}], "skipped": [], "failed": []}

    def fake_subproc_run(cmd, **kw):
        if cmd[:3] == ["systemctl", "--user", "start"] and cmd[3] == "mw-ipv6-action@retry-all:0:0.service":
            (tmp_path / "ipv6-result-all.json").write_text(json.dumps(outcome))
            return NS(returncode=0, stdout=b"")
        return NS(returncode=1, stdout=b"")

    monkeypatch.setattr(web_mod.subprocess, "run", fake_subproc_run)

    c = TestClient(
        web_mod.app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        headers={"Origin": "http://127.0.0.1", "X-MultiWAN": "native"},
    )
    assert c.post("/ipv6/retry-all", json={}).status_code == 401
    html_text = c.get("/").text
    assert 'id="retryAllV6"' in html_text and "/ipv6/retry-all" in html_text

    assert c.post("/login", json={"name": "admin", "password": "InitialPass123!"}).status_code == 200
    ok_res = c.post("/ipv6/retry-all", json={})
    assert ok_res.status_code == 200
    assert ok_res.json()["result"] == "RENEWED_ALL"

    outcome.clear()
    outcome.update({"result": "EMPTY", "renewed": [], "skipped": [], "failed": []})
    assert c.post("/ipv6/retry-all", json={}).status_code == 409

    outcome.clear()
    outcome.update({"result": "BUSY"})
    assert c.post("/ipv6/retry-all", json={}).status_code == 409
