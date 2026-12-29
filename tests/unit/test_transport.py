import json
import socket
import threading
from uuid import uuid4

import pytest

from agent.transport import Client, Packet, simulate
from app.alerts import Alerts
from app.lifecycle import transitions
from app.schemas.control import Command, Endpoint, Inventory, Wan


def test_trace():
    assert transitions("stop",False)==("STOPPING","DISABLED")
    assert transitions("start",True)[-1]=="DEGRADED"
    assert transitions("reconnect",False)[-1]=="ONLINE"
    with pytest.raises(ValueError):
        transitions("other",False)
    cmd=Command(request_id=uuid4(),wan_id=1,action="start")
    wan=Wan(wan_id=1,endpoints=[Endpoint(protocol="http",port=31001)])
    result=simulate(Packet(command=cmd,wan=wan,generation=12))
    assert result.event.path[-1]==result.event.state=="ONLINE"
    assert result.event.generation==13
    with pytest.raises(ValueError):
        simulate(Packet(command=cmd,wan=wan.model_copy(update={"wan_id":2}),generation=12))


def test_alerts_offline(tmp_path,monkeypatch):
    monkeypatch.delenv("MULTIWAN_TELEGRAM_FILE",raising=False)
    a=Alerts()
    assert a.send(1)=="OFF"
    a.file=tmp_path/"missing"
    assert a.send(1,10)=="FAILED"
    assert a.send(1,11)=="LIMITED"


def test_retry(monkeypatch):
    calls=[]
    def offline(*args):
        calls.append(1)
        raise TimeoutError()
    monkeypatch.setattr(socket,"AF_UNIX",1,raising=False)
    monkeypatch.setattr(socket,"socket",offline)
    wan=Wan(wan_id=1,endpoints=[Endpoint(protocol="http",port=31001)])
    client=Client(Inventory(wans=[wan]),{},"unused")
    with pytest.raises(TimeoutError):
        client.execute(Command(request_id=uuid4(),wan_id=1,action="stop"))
    assert len(calls)==3
