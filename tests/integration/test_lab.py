from contextlib import closing
from uuid import uuid4
import sqlite3
import time

from fastapi.testclient import TestClient
import pytest

from app.main import create_demo_app
from app.db.store import connect
from app.operations import lease
from app.manager import Profile
from app.backup import copy_db
from app.services.wan_service import WanService
from app.schemas.control import Command
from app.simulator import FakeAgent


@pytest.fixture
def lab(monkeypatch,tmp_path):
    monkeypatch.setenv("MULTIWAN_MODE","demo")
    monkeypatch.setenv("MULTIWAN_DEMO_DIR",str(tmp_path))
    monkeypatch.delenv("MULTIWAN_SOCKET",raising=False)
    monkeypatch.delenv("MULTIWAN_KEY_DIR",raising=False)
    with TestClient(create_demo_app(),headers={"X-MultiWAN":"demo"}) as c:
        user={"name":"admin","password":"test-password-1"}
        assert c.post("/api/v1/login",json=user).status_code==403
        token=(tmp_path/"setup.token").read_text()
        assert c.post("/api/v1/login",json=user,headers={"X-Setup":token}).status_code==200
        assert not (tmp_path/"setup.token").exists()
        yield c


@pytest.mark.parametrize("size",[48,54,56,60,64])
def test_lease(size):
    p=Profile(prefix=f"2001:db8::/{size}",family="Dual",valid_until=20,preferred_until=10)
    assert lease(p,9)["capacity"]==2**(64-size)
    assert lease(p,9)["source"]=="2001:db8::1"
    assert lease(p,10)["state"]=="DEPRECATED"
    assert lease(p,20)["state"]=="PD_EXPIRED"
    assert "source" not in lease(p,20)
    assert lease(Profile(),1)["state"]=="NO_PD"
    with pytest.raises(ValueError):
        Profile(prefix="2001:db8::/128")


def test_account_limits(lab):
    d=lab.get("/api/v1/backup").json()
    d["settings"]["accounts"]=[dict(kind="ppp",alias="qa",limit=1)]
    for line in d["lines"]:
        line["profile"]["ppp_ref"]="qa"
    assert lab.put("/api/v1/config",json=d).status_code==422
    d["settings"]["accounts"][0]["limit"]=2
    assert lab.put("/api/v1/config",json=d).status_code==200
    secret="secret-fixture-only"
    assert lab.put("/api/v1/secret/ppp.qa",json={"secret":secret}).status_code==200
    assert lab.get("/api/v1/secret").json()==["ppp.qa"]
    assert secret not in lab.get("/api/v1/backup").text
    assert secret not in lab.get("/api/v1/audit").text
    d["lines"][0]["profile"]["lan"]="0.0.0.0/0"
    assert lab.put("/api/v1/config",json=d).status_code==422


def test_16_wans(lab):
    for i in range(14):
        assert lab.post("/api/v1/wans",json={"label":str(i)}).status_code==201
    assert lab.post("/api/v1/wans",json={"label":"17"}).status_code==409
    for i in range(3,17):
        assert lab.post("/api/v1/jobs",json={"request_id":str(uuid4()),"wan_id":i,"action":"start"}).status_code==202
    for _ in range(90):
        rows=lab.get("/api/v1/overview").json()["wans"]
        if all(row["state"]=="ONLINE" for row in rows):
            break
        time.sleep(.08)
    assert len(rows)==16 and all(row["state"]=="ONLINE" for row in rows)
    for down,state in [(True,"DEGRADED"),(False,"ONLINE")]:
        assert lab.post("/api/v1/fault",json={"wan_id":1,"down":down}).status_code==200
        for _ in range(30):
            current=lab.get("/api/v1/overview").json()["wans"]
            if current[0]["state"]==state:
                break
            time.sleep(.05)
        assert current[0]["state"]==state
        assert current[1:]==rows[1:]


def test_backup_and_operator(lab):
    assert lab.post("/api/v1/archives").is_success
    entry=lab.get("/api/v1/archives").json()[0]
    assert lab.get("/api/v1/archives/"+str(entry["id"])).is_success
    assert lab.get("/api/v1/monitor").is_success
    assert lab.get("/api/v1/sessions").json()[0]["current"]
    user={"name":"operator","password":"op-fixture-pw"}
    assert lab.post("/api/v1/users",json=dict(user,role="operator")).is_success
    lab.post("/api/v1/logout")
    assert lab.post("/api/v1/login",json=user).is_success
    assert lab.get("/api/v1/audit").status_code==403
    assert lab.get("/api/v1/secret").status_code==403
    assert lab.post("/api/v1/jobs",json=dict(wan_id=1,action="stop",request_id=str(uuid4()))).is_success


def test_offline_restore(tmp_path):
    src=tmp_path/"db.sqlite"
    with closing(connect(src)) as db:
        WanService(db).create("persistent")
        copy_db(src,tmp_path/"copy.sqlite")
    copy_db(tmp_path/"copy.sqlite",tmp_path/"restored.sqlite",True)
    with closing(connect(tmp_path/"restored.sqlite")) as db:
        assert db.execute("SELECT label FROM wans").fetchone()[0]=="persistent"
    (tmp_path/"copy.sha256").write_text("bad")
    with pytest.raises(ValueError):
        copy_db(tmp_path/"copy.sqlite",tmp_path/"broken.sqlite",True)


def test_power_loss(tmp_path):
    path=tmp_path/"db.sqlite"
    db=connect(path)
    s=WanService(db)
    a=s.create("a")
    s.enqueue(Command(request_id=uuid4(),wan_id=a.wan_id,action="start"))
    s.claim()
    db.execute("UPDATE wans SET label='uncommitted'")
    db.close()
    with closing(connect(path)) as db:
        WanService(db).recover()
        assert db.execute("SELECT label FROM wans").fetchone()[0]=="a"
        assert db.execute("SELECT sanitized_error FROM jobs").fetchone()[0]=="INTERRUPTED"


def test_primary_and_blank(lab):
    cfg=lab.get("/api/v1/backup").json()
    cfg["settings"].update(primary_ppp="main",accounts=[dict(kind="ppp",alias="main",limit=3)])
    for line in cfg["lines"]:
        line["profile"]["ppp_ref"]="main"
    assert lab.put("/api/v1/config",json=cfg).is_success
    assert lab.post("/api/v1/wans",json={"label":"  "}).status_code==201
    assert lab.post("/api/v1/wans",json={}).status_code==409
    view=lab.get("/api/v1/overview").json()
    assert [w["label"] for w in view["wans"]]==["WAN 01","WAN 02","WAN 03"]
    assert all(p["ppp_ref"]=="main" for p in view["profiles"])
    assert lab.delete("/api/v1/wans/3").is_success
    assert lab.post("/api/v1/wans",json={}).json()["wan_id"]==4
    assert lab.get("/api/v1/overview").json()["wans"][-1]["label"]=="WAN 03"


def test_v6_plan(lab):
    cfg=lab.get("/api/v1/backup").json()
    cfg["settings"]["ipv6"]=True
    p=cfg["lines"][0]["profile"]
    p.update(family="Dual",prefix="2001:db8:a::/56")
    plan=p["v6"]
    plan.update(count=3,port=31003,protocol="socks5",layout="subnet")
    preview=lab.post("/api/v1/ipv6/preview",json=cfg).json()["1"]
    assert [ep["port"] for ep in preview]==[31003,31004,31005]
    assert preview[-1]["source"]=="2001:db8:a:2::1"
    assert lab.put("/api/v1/config",json=cfg).is_success
    assert lab.get("/api/v1/overview").json()["v6_endpoints"][0]==preview
    assert lab.post("/api/v1/wans",json={}).is_success
    assert lab.get("/api/v1/overview").json()["wans"][-1]["http"]==31006
    for count,port in [(65,33001),(4,31001),(3,65535),(2,8084),(1,22)]:
        plan.update(count=count,port=port)
        assert lab.post("/api/v1/ipv6/preview",json=cfg).status_code==422
    p["prefix"]="2001:db8:a::/64"
    plan.update(count=2,port=34001)
    assert lab.post("/api/v1/ipv6/preview",json=cfg).status_code==422
    plan.update(layout="address")
    assert lab.post("/api/v1/ipv6/preview",json=cfg).json()["1"][1]["source"]=="2001:db8:a::2"


def test_topology(lab):
    url="/api/v1/network"
    before=lab.get(url).json()
    assert before["plan"]["mode"]=="wifi"
    old=lab.get("/api/v1/backup").json()
    plan=before["plan"]
    plan.update(mode="dual",management="eth0",uplink="eth1")
    assert not lab.post(url+"/check",json=plan).json()["errors"]
    change=dict(revision=before["revision"],plan=plan)
    assert lab.put(url,json=change).is_success
    assert lab.put(url,json=change).status_code==409
    assert lab.put("/api/v1/config",json=old).status_code==409
    saved=lab.get(url).json()
    assert saved["can_undo"] and saved["plan"]["mode"]=="dual"
    assert lab.get("/api/v1/backup").json()["settings"]["network"]["current"]==plan
    assert lab.post(url+"/undo",params={"revision":saved["revision"]}).json()["plan"]["mode"]=="wifi"
    plan["report"]["ssh"]="eth1"
    assert lab.post(url+"/check",json=plan).json()["errors"]
    assert lab.put(url,json=change).status_code==422
    assert lab.get(url).json()["plan"]["mode"]=="wifi"


def test_ppp_username(lab):
    cfg=lab.get("/api/v1/backup").json()
    cfg["settings"]["accounts"]=[{"kind":"ppp","alias":"main","limit":16}]
    req=dict(config=cfg,ref="ppp.main",credentials={"username":"lab@isp","secret":"fixture-only-password"})
    assert lab.put("/api/v1/account",json=req).is_success
    addr="/api/v1/secret/ppp.main"
    assert lab.get(addr).json()=={"username":"lab@isp"}
    req["credentials"]={"username":"changed@isp"}
    assert lab.put("/api/v1/account",json=req).is_success
    assert lab.get(addr).json()=={"username":"changed@isp"}
    assert "ppp.main" in lab.get("/api/v1/secret").json()
    for endpoint in ["backup","audit","overview"]:
        body=lab.get("/api/v1/"+endpoint).text
        assert "changed@isp" not in body and "fixture-only-password" not in body
    cfg["settings"]["accounts"]=[]
    assert lab.put("/api/v1/config",json=cfg).is_success
    assert lab.get("/api/v1/secret").json()==[]


def test_dual_ports(lab):
    config=lab.get("/api/v1/backup").json()
    config["settings"]["ipv6"]=True
    line=config["lines"][0]
    line["profile"].update(family="Dual",prefix="2001:db8:1::/56",
                           v6=dict(count=3,port=6000,socks_port=7001,protocol="both",layout="subnet"))
    assert lab.put("/api/v1/config",json=config).is_success
    rows=lab.get("/api/v1/overview").json()["v6_endpoints"][0]
    assert [r["port"] for r in rows]==[6000,7001,6001,7002,6002,7003]
    assert len({r["network"] for r in rows})==3
    assert rows[0]["source"]==rows[1]["source"]
    base=lab.app.state.agent.wans[1].endpoints
    assert {(e.family,e.protocol) for e in base}=={(f,p) for f in ("IPv4","IPv6") for p in ("http","socks5")}
    exported=lab.get("/api/v1/backup").json()
    assert lab.put("/api/v1/config?restore=true",json=exported).is_success
    assert lab.get("/api/v1/overview").json()["v6_endpoints"][0]==rows
    for port in (6002,31002,65535,8085):
        line["profile"]["v6"]["socks_port"]=port
        assert lab.post("/api/v1/ipv6/preview",json=config).status_code==422
    line["profile"]["v6"]["socks_port"]=7001
    line["profile"]["prefix"]="2001:db8:1::/64"
    assert lab.post("/api/v1/ipv6/preview",json=config).status_code==422
    line["profile"]["v6"]["count"]=1
    assert lab.post("/api/v1/ipv6/preview",json=config).is_success


def test_16_dual_endpoint_profiles(lab):
    for _ in range(14):
        assert lab.post("/api/v1/wans",json={}).is_success
    cfg=lab.get("/api/v1/backup").json()
    cfg["settings"]["ipv6"]=True
    for n,line in enumerate(cfg["lines"],1):
        line["profile"].update(family="Dual",prefix=f"2001:db8:{n:x}::/56",
            v6=dict(count=1,port=6000+n,socks_port=7000+n,protocol="both",layout="subnet"))
    assert lab.put("/api/v1/config",json=cfg).is_success
    wans=lab.app.state.agent.wans
    assert len(wans)==16
    assert len({ep.port for wan in wans.values() for ep in wan.endpoints})==64
    assert all(len(w.endpoints)==4 for w in wans.values())
    other=cfg["lines"][-1]["profile"]["v6"]
    other["socks_port"]=6001
    assert lab.put("/api/v1/config",json=cfg).status_code==422
