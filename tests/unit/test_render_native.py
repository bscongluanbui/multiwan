from pathlib import Path
import pytest
from scripts.render_native import render

def test_native_render(tmp_path):
    out=tmp_path/"native"
    render("10.50.0.2/24","172.18.0.5/24","enp1s0","wlp2s0",out)
    assert "10.50.0.2/24" in (out/"arm3-native-units.sh").read_text(encoding="utf8")
    assert "enp1s0" in (out/"native_line.py").read_text(encoding="utf8")
    assert "172.18.0.0/24" in (out/"mw-lan-route").read_text()
    assert not any(out.glob("*.key"))
    with pytest.raises(FileExistsError):
        render("10.50.0.2/24","172.18.0.5/24","enp1s0","wlp2s0",out)

@pytest.mark.parametrize("bad",["0.0.0.0/0","8.8.8.8/24","10.50.0.1/24","127.0.0.1/24"])
def test_invalid_lan(tmp_path,bad):
    with pytest.raises(ValueError):
        render("10.50.0.2/24",bad,"eth1","wlan0",tmp_path/"native")

def test_native_admin_extra(tmp_path):
    out=tmp_path/"native"
    render("10.50.0.2/24","172.18.0.5/24","eth1","wlan0",out,
           ["172.18.0.4/24","100.100.10.8/10"])
    unit=(out/"arm3-native-units.sh").read_text()
    assert "MULTIWAN_ADMIN_EXTRA=172.18.0.5/24,127.0.0.1/32,172.18.0.4/24,100.100.10.8/10" in unit
    assert "LimitNOFILE=16384" in (out/"mw-mux.service").read_text()
    for name in ("mw-manage@.service","mw-telegram.service","native_mux.py","native_performance.py","native_telegram.py"):
        assert (out/name).is_file()
    tg_src=(out/"native_telegram.py").read_text(encoding="utf8")
    compile(tg_src,"native_telegram.py","exec")
    assert "enp1s0" not in tg_src and "wlp2s0" not in tg_src and "10.50.0.2" not in tg_src and "172.18.0.5" not in tg_src

@pytest.mark.parametrize("extra",["0.0.0.0/0","8.8.8.8/24","10.50.0.2/24","10.0.0.0/24","100.65.0.1/8"])
def test_invalid_admin_extra(tmp_path,extra):
    with pytest.raises(ValueError):
        render("10.50.0.2/24","172.18.0.5/24","eth1","wlan0",tmp_path/"out",[extra])

def test_home_priority_render(tmp_path):
    out=tmp_path/"native"
    render("10.50.0.2/24","172.18.0.5/24","eth1","wlan0",out)
    assert (out/"native_home.py").exists()
    assert "native_home.py wait" in (out/"20-home-priority.conf").read_text()


def test_home_probe_rejects_ppp(monkeypatch):
    from scripts import native_home
    def fake(cmd, **kwargs):
        assert cmd[0] == "ip"
        return b'[{"dev":"ppp0","gateway":"192.168.1.1"}]'
    monkeypatch.setattr(native_home.sp, "check_output", fake)
    assert native_home.probe() == ""


def test_native_html_auth_marker_and_render(tmp_path):
    source = (Path(__file__).resolve().parents[2] / "scripts" / "native_web.html").read_text(encoding="utf8")
    assert '<form id="auth" class="card" hidden>' in source
    out = tmp_path / "native"
    render("10.50.0.2/24", "172.18.0.5/24", "enp1s0", "wlp2s0", out)
    rendered = (out / "native_web.html").read_text(encoding="utf8")
    assert '<form id="auth" class="card" hidden>' in rendered
    assert "enp1s0" in rendered
    assert "10.50.0.0/24" in rendered
    assert "172.18.0.0/24" in rendered
    assert "192.168.31.0/24" not in rendered
    assert "192.168.1.0/24" not in rendered


@pytest.mark.parametrize("nic", ["ppp15","ppp63","mwlan16","mwlan64"])
def test_reserved_wan_interfaces(tmp_path,nic):
    with pytest.raises(ValueError,match="interface"):
        render("10.50.0.2/24","172.18.0.5/24",nic,"wlan0",tmp_path/"out")


def test_home_gateway(tmp_path):
    out=tmp_path/"out"
    args=("10.50.0.2/24","172.18.0.5/24","eno1","wlan0",out)
    for gw in ("172.18.0.5","172.18.0.255","192.168.1.1"):
        with pytest.raises(ValueError):
            render(*args,home_gateway=gw)
    render(*args,home_gateway="172.18.0.254")
    assert "PATHS=(('eno1', '172.18.0.254'),)" in (out/"native_home.py").read_text()
    assert (out/"mw-ipv6-action@.service").is_file()


@pytest.fixture
def native(monkeypatch,tmp_path):
    import sys, runpy
    from types import SimpleNamespace as NS
    def stub(name,**values):
        monkeypatch.setitem(sys.modules,name,NS(**values))
    stub("fcntl",LOCK_EX=1,flock=lambda *_:None)
    stub("crypt")
    stub("native_line",base=tmp_path,profiles=("mw-first","mw-02","mw-03","mw-04","mw-05"),
         nm=None,status=None)
    stub("native_performance",load=dict,tail_host=lambda:None,budget=lambda *_:None)
    def load(name):
        return NS(**runpy.run_path(str(Path(__file__).parents[2]/"scripts"/(name+".py"))))
    settings=load("native_settings")
    monkeypatch.setitem(sys.modules,"native_settings",settings)
    return settings,load


def test_wan_ports_and_reuse(native,monkeypatch):
    prefs,_=native
    monkeypatch.setattr(prefs.subprocess,"check_output",lambda *a,**kw:"")
    for i,port in [(0,"31001-31002"),(1,"31010-31012")]:
        with pytest.raises(ValueError):
            prefs.save(dict(prefs.defaults()[i],ipv4=port),index=i)
    rows=prefs.defaults()
    rows[1]=None
    import json
    def persist(value):
        prefs.path.write_text(json.dumps(value))
    # The production commit fsyncs a Linux directory descriptor.
    monkeypatch.setitem(prefs.save.__globals__,"commit",persist)
    persist(rows)
    prefs.save(rows)
    assert prefs.save([],add_name="")["ipv4"]=="31002"
    assert prefs.load()[3]==rows[3]


def test_ipv6_sync_continues(native,monkeypatch):
    _,load=native
    v6=load("native_ipv6_manager")
    seen=[]
    def fake(index,**kwargs):
        if index==0:
            raise OSError()
        return True
    env=v6.sync_rows.__globals__
    monkeypatch.setitem(env,"snapshot",fake)
    monkeypatch.setitem(env,"reconcile",lambda snap,count,i:seen.append(i))
    with pytest.raises(RuntimeError,match="WAN"):
        v6.sync_rows([(0,{"count":1}),(1,{"count":2})],set(),{},{})
    assert seen==[1]


def test_worker_session(native,monkeypatch,tmp_path):
    import json
    prefs,load=native
    mux=load("native_mux")
    row=prefs.defaults()[0]
    row["count"]=1
    env=mux.snapshot.__globals__
    boot=tmp_path/"boot"
    boot.write_text("A")
    monkeypatch.setitem(env,"Path",lambda _:boot)
    monkeypatch.setitem(env,"load",lambda:[row])
    addr={"scope":"global","local":"2001:db8::3"}
    raw=[dict(ifname="eth1",addr_info=[dict(scope="global",local=mux.hosts[0])]),
         dict(ifname="ppp0",ifindex=8,flags=["UP","POINTOPOINT"],
              addr_info=[dict(scope="global",local="192.0.2.3"),addr])]
    nm="mw-02:ppp0:activated"
    monkeypatch.setattr(mux.subprocess,"check_output",lambda cmd,**kw:
                        nm if cmd[0]=="nmcli" else json.dumps(raw))
    assert mux.snapshot()=={}
    nm="mw-first:ppp0:activated"
    rec=dict(session=["A",7,"2001:db8::/64"],addresses=[addr["local"]])
    monkeypatch.setitem(env,"read",lambda _:rec)
    assert set(mux.snapshot())=={(mux.hosts[0],31001)}
    monkeypatch.setitem(env,"tail","100.64.0.5")
    raw.append(dict(ifname="tailscale0",addr_info=[dict(scope="global",local="100.64.0.5")]))
    assert set(mux.snapshot())=={(mux.hosts[0],31001),("100.64.0.5",31001)}
    assert ("100.64.0.5",32001) not in mux.snapshot()
    rec["session"][1]=8
    assert (mux.hosts[0],33001) in mux.snapshot()
    addr["deprecated"]=True
    assert (mux.hosts[0],33001) not in mux.snapshot()


def test_bad_session_is_not_overwritten(native):
    _,load=native
    v6=load("native_ipv6_manager")
    path=v6.session_path(0)
    path.write_text('{"addresses":["2001:db8::1"]}')
    with pytest.raises(ValueError):
        v6.display_record(0)
    assert v6.display_record(1)=={}
    assert path.read_text()=='{"addresses":["2001:db8::1"]}'


def test_create_mac_before_commit(native,monkeypatch):
    prefs,_=native
    events=[]
    monkeypatch.setattr(prefs.subprocess,"check_output",lambda *a,**kw:"")
    monkeypatch.setitem(prefs.save.__globals__,"commit",lambda rows:events.append(rows[-1]))
    def prepare(profile):
        events.append(profile)
        return "02:01:02:03:04:05"
    result=prefs.save(None,add_name="",prepare=prepare)
    assert events[0]=="mw-05" and events[1]["boot"] is False
    assert "mac" not in events[1] and result["mac"]=="02:01:02:03:04:05"
    events.clear()
    def fail(profile):
        raise RuntimeError("No MAC")
    with pytest.raises(RuntimeError):
        prefs.save(None,add_name="",prepare=fail)
    with pytest.raises(ValueError):
        prefs.save(None,add_name="WAN 01",prepare=prepare)
    assert not events


def test_parent_only_without_dial(native,monkeypatch):
    _,load=native
    line=load("native_line")
    calls=[]
    def nm(*args):
        if "connection.interface-name,macvlan.parent,macvlan.mode" in args:
            return "mwlan13\neth1\n2"
        return ""
    env=line.prepare_mac.__globals__
    monkeypatch.setitem(env,"nm",nm)
    monkeypatch.setitem(env,"run",lambda *args:(1,""))
    monkeypatch.setitem(env,"apply_connection",lambda *args:calls.append(args))
    line.prepare_mac("mw-first")
    assert not calls
    line.prepare_mac("mw-13")
    assert calls[0][:5]==("add","type","macvlan","con-name","mwlan13")
    assert calls[1:]==[("up","id","mwlan13")]
    assert "pppoe" not in calls[0]


def test_single_lan_and_helper_render(tmp_path):
    out=tmp_path/"single"
    render("192.168.2.11/24","192.168.2.11/24","eth0","eth0",out,
           admin_extra=["100.64.0.10/10"],home_gateway="192.168.2.1",
           single_lan=True,dns_nameservers="127.0.0.1 192.168.2.1",
           activate_helper="/usr/local/sbin/mw-nm-activate")
    line=(out/"native_line.py").read_text(encoding="utf8")
    assert "'mw-first':'mwlan01'" in line
    assert 'return f"mwlan{index+1:02}"' in line
    assert "if profile==profiles[0]:" not in line
    assert "if not index: return" not in line
    assert 'if cmd=="up" and profile not in' in line
    assert "'/usr/local/sbin/mw-nm-activate'" in line
    assert "ACTIVATE,uuid" not in line
    helper=(out/"mw-nm-activate").read_text(encoding="utf8")
    assert helper.startswith("#!/usr/bin/python3 -I\n")
    assert "'mw-first':'mwlan01'" in helper
    compile(helper,"mw-nm-activate","exec")
    assert 'hosts = ("192.168.2.11",)' in (out/"native_mux.py").read_text(encoding="utf8")
    assert "32001" not in (out/"native_mux.py").read_text(encoding="utf8")
    assert 's["proxy_mux"]=states.get("mw-mux.service")=="active"' in (out/"native_web.py").read_text(encoding="utf8")
    assert 'LAN = tuple(map(ipaddress.ip_network, ("192.168.2.0/24","100.64.0.0/10")))' in (out/"native_acl.py").read_text(encoding="utf8")
    assert "(1+int(tail))" in (out/"native_performance.py").read_text(encoding="utf8")
    assert "192.168.2.0/24, 192.168.2.0/24" not in (out/"native_web.html").read_text(encoding="utf8")
    assert "PATHS=(('eth0', '192.168.2.1'),)" in (out/"native_home.py").read_text(encoding="utf8")
    units=(out/"arm3-native-units.sh").read_text(encoding="utf8")
    assert "MULTIWAN_ADMIN_LAN=192.168.2.11/24" in units
    assert "MULTIWAN_ADMIN_EXTRA=127.0.0.1/32,100.64.0.10/10" in units
    conf=(out/"mw-lan.conf").read_text(encoding="utf8")
    assert conf.count("http_port 192.168.2.11:31001")==1
    assert "acl managed_clients src 192.168.2.0/24\n" in conf
    assert "dns_nameservers 127.0.0.1 192.168.2.1" in conf
    assert "LogsDirectory=squid" in (out/"mw-lan.service").read_text(encoding="utf8")
    route=(out/"mw-lan-route").read_text(encoding="utf8")
    assert route.count("ip -4 route replace throw 192.168.2.0/24 table 31001")==1
    with pytest.raises(ValueError,match="Single LAN"):
        render("192.168.2.11/24","192.168.3.11/24","eth0","eth0",tmp_path/"bad1",single_lan=True)
    with pytest.raises(ValueError,match="Single LAN"):
        render("192.168.2.11/24","192.168.2.11/24","eth0","eth1",tmp_path/"bad2",single_lan=True)


def test_single_subnet_dual_nic_render(tmp_path):
    out=tmp_path/"dual"
    render("192.168.1.5/24","192.168.1.5/24","eth1","eth0",out,
           admin_extra=["100.64.0.10/10"],home_gateway="192.168.1.1",
           single_subnet=True,dns_nameservers="127.0.0.1 192.168.1.1",
           activate_helper="/usr/local/sbin/mw-nm-activate")
    line=(out/"native_line.py").read_text(encoding="utf8")
    assert "'mw-first':'eth1'" in line
    assert 'return "eth1" if index==0 else f"mwlan{index+1:02}"' in line
    assert "if profile==profiles[0]:" in line
    assert "'/usr/local/sbin/mw-nm-activate'" in line
    assert "ACTIVATE,uuid" not in line
    helper=(out/"mw-nm-activate").read_text(encoding="utf8")
    assert helper.startswith("#!/usr/bin/python3 -I\n")
    assert "'mw-first':'eth1'" in helper
    compile(helper,"mw-nm-activate","exec")
    assert "PATHS=(('eth0', '192.168.1.1'),)" in (out/"native_home.py").read_text(encoding="utf8")
    assert 'hosts = ("192.168.1.5",)' in (out/"native_mux.py").read_text(encoding="utf8")
    assert "32001" not in (out/"native_mux.py").read_text(encoding="utf8")
    assert 's["proxy_mux"]=states.get("mw-mux.service")=="active"' in (out/"native_web.py").read_text(encoding="utf8")
    acl=(out/"native_acl.py").read_text(encoding="utf8")
    assert 'LAN = tuple(map(ipaddress.ip_network, ("192.168.1.0/24","100.64.0.0/10")))' in acl
    assert 'socket.create_connection(("192.168.1.5",31001)' in acl
    assert "(1+int(tail))" in (out/"native_performance.py").read_text(encoding="utf8")
    assert "192.168.1.0/24, 192.168.1.0/24" not in (out/"native_web.html").read_text(encoding="utf8")
    units=(out/"arm3-native-units.sh").read_text(encoding="utf8")
    assert "MULTIWAN_ADMIN_LAN=192.168.1.5/24" in units
    assert "MULTIWAN_ADMIN_EXTRA=127.0.0.1/32,100.64.0.10/10" in units
    conf=(out/"mw-lan.conf").read_text(encoding="utf8")
    assert conf.count("http_port 192.168.1.5:31001")==1
    assert "acl managed_clients src 192.168.1.0/24\n" in conf
    assert "dns_nameservers 127.0.0.1 192.168.1.1" in conf
    assert "LogsDirectory=squid" in (out/"mw-lan.service").read_text(encoding="utf8")
    route=(out/"mw-lan-route").read_text(encoding="utf8")
    assert route.count("ip -4 route replace throw 192.168.1.0/24 table 31001")==1
    with pytest.raises(ValueError,match="either --single-lan or --single-subnet"):
        render("192.168.1.5/24","192.168.1.5/24","eth1","eth0",tmp_path/"bad1",single_lan=True,single_subnet=True)
    with pytest.raises(ValueError,match="Single subnet"):
        render("192.168.1.5/24","192.168.1.5/24","eth0","eth0",tmp_path/"bad2",single_subnet=True)
    with pytest.raises(ValueError,match="Single subnet"):
        render("192.168.1.5/24","192.168.2.5/24","eth1","eth0",tmp_path/"bad3",single_subnet=True)


def test_network_snapshot_ignores_empty_iproute2_entries(native,monkeypatch):
    _,load=native
    line=load("native_line")
    def fake_check_output(cmd,**kwargs):
        if cmd[0]=="nmcli":
            return ""
        assert cmd==["ip","-j","addr","show","type","ppp"]
        return b'[{},{},{"ifname":"ppp0","addr_info":[]}]'
    monkeypatch.setattr(line.sp,"check_output",fake_check_output)
    active,devices=line.network_snapshot()
    assert active==[]
    assert set(devices)=={"ppp0"}
    st=line.status("mw-first",snapshot=(active,devices))
    assert st["state"]=="offline"
    assert st["addresses"]==[]


def test_single_lan_link_home_probe_render(tmp_path,monkeypatch):
    import runpy, subprocess
    from types import SimpleNamespace
    out=tmp_path/"single_link"
    render("192.168.1.5/24","192.168.1.5/24","eth0","eth0",out,
           admin_extra=["100.64.0.10/10"],home_gateway="192.168.1.1",
           single_lan=True,home_probe="link",dns_nameservers="127.0.0.1 1.1.1.1",
           activate_helper="/usr/local/sbin/mw-nm-activate")
    home_src=(out/"native_home.py").read_text(encoding="utf8")
    assert "PATHS=(('eth0', '192.168.1.1'),)" in home_src
    assert "PROBE_MODE='link'" in home_src
    line=(out/"native_line.py").read_text(encoding="utf8")
    assert "'mw-first':'mwlan01'" in line
    assert '"eth0"' in line
    helper=(out/"mw-nm-activate").read_text(encoding="utf8")
    assert "'mw-first':'mwlan01'" in helper
    conf=(out/"mw-lan.conf").read_text(encoding="utf8")
    assert "http_port 192.168.1.5:31001" in conf
    assert "dns_nameservers 127.0.0.1 1.1.1.1" in conf

    ns=runpy.run_path(str(out/"native_home.py"))
    probe_fn=ns["probe"]
    state={"carrier":"0","route":b'[{"dev":"eth0"}]',"ping":0}
    class FakePath:
        def __init__(self,p): self.p=p
        def read_text(self): return state["carrier"]
    monkeypatch.setitem(probe_fn.__globals__,"Path",FakePath)
    monkeypatch.setitem(probe_fn.__globals__,"sp",SimpleNamespace(
        DEVNULL=subprocess.DEVNULL,
        SubprocessError=subprocess.SubprocessError,
        check_output=lambda cmd,**kw:state["route"],
        run=lambda cmd,**kw:SimpleNamespace(returncode=state["ping"]),
    ))
    assert probe_fn()==""
    state["carrier"]="1"
    state["route"]=b'[{"dev":"ppp0"}]'
    assert probe_fn()==""
    state["route"]=b'[{"dev":"eth0"}]'
    assert probe_fn()=="eth0"
    state["ping"]=1
    assert probe_fn()==""
    with pytest.raises(ValueError,match="Invalid home probe mode"):
        render("192.168.1.5/24","192.168.1.5/24","eth0","eth0",tmp_path/"bad_probe",
               single_lan=True,home_probe="invalid")
