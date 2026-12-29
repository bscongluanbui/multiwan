import json
import pytest
from app.network_plan import Plan, Network, example
from scripts import network_inventory as inv


@pytest.mark.parametrize("fields",[
    {},
    dict(mode="dual",management="eth0",uplink="eth1"),
    dict(mode="vlan",management="eth0",management_vlan=1,wan_vlan=4094,confirmed=True),
    dict(mode="shared",management="eth0",confirmed=True)])
def test_valid_models(fields):
    p=Plan(**fields)
    assert not p.issues()
    assert p.review()["dry_run"]


@pytest.mark.parametrize("fields",[
    dict(management="eth0"),
    dict(uplink="wlan0"),
    dict(uplink="absent"),
    dict(mode="dual",management="eth0"),
    dict(mode="shared",management="eth0"),
    dict(mode="shared",management="eth1",confirmed=True),
    dict(mode="vlan",management="eth0",management_vlan=10,wan_vlan=10,confirmed=True),
    dict(mode="vlan",management="eth0",management_vlan=10,wan_vlan=4095,confirmed=True),
    dict(mode="wifi",management_vlan=12)])
def test_reject(fields):
    with pytest.raises(ValueError):
        Network(current=Plan(**fields))


def test_management_locks():
    data=example()
    data.ssh="eth0"
    assert Plan(report=data).issues()
    data.ssh=None
    data.defaults=["eth0"]
    assert Plan(report=data).issues()
    data.defaults=[]
    data.devices[1].kind="virtual"
    assert Plan(report=data).issues()


def test_linux_inventory(tmp_path,monkeypatch):
    for name in ("wifi0","enx123456789abc","veth1"):
        nic=tmp_path/name
        nic.mkdir()
        if name!="veth1":
            (nic/"device").mkdir()
        if name=="wifi0":
            (nic/"wireless").mkdir()
        (nic/"type").write_text("1")
        (nic/"operstate").write_text("up")
    monkeypatch.setenv("SSH_CONNECTION","192.0.2.1 55555 192.0.2.2 22")
    monkeypatch.setattr(inv,"routes",lambda *args:[{"dev":"wifi0"}])
    d=inv.collect(tmp_path)
    assert "192.0.2" not in json.dumps(d) and "enx123456789abc" not in json.dumps(d)
    assert d["ssh"]==d["defaults"][0]
    assert {n["kind"] for n in d["devices"]}=={"ethernet","wifi","virtual"}


def test_box_dual_and_tag_ownership():
    p=Plan(mode="dual",management="eth1",uplink="eth0",address_mode="dhcp_static",
           management_cidr="192.168.1.210/24",bridge="modem")
    assert p.review()["uplink"]=="eth0" and not p.issues()
    assert p.model_copy(update={"service_vlan":10}).issues()
    assert p.model_copy(update={"bridge":"host"}).issues()
    host=p.model_copy(update={"bridge":"host","service_vlan":10})
    assert not host.issues() and "VLAN 10" in host.review()["uplink"]
    assert p.model_copy(update={"management_cidr":"192.168.1.255/24"}).issues()
    assert p.model_copy(update={"management_cidr":"8.8.8.8/24"}).issues()
    assert p.model_copy(update={"management_cidr":""}).issues()
