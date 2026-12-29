from uuid import uuid4

import pytest

from agent.rpc import dispatch
from app.schemas.control import Command, Endpoint, Inventory, Wan
from tests.fakes.agent import FakeAgent


def wan(wid, port):
    return Wan(wan_id=wid, endpoints=[Endpoint(protocol="http", port=port)])


def cmd(wid, action):
    return Command(request_id=uuid4(), wan_id=wid, action=action)


@pytest.fixture
def agent():
    return FakeAgent(Inventory(wans=[wan(1, 31001), wan(2, 31002)]), clock=lambda: 123)


@pytest.mark.parametrize("wid,port", [(0, 31002), (1, 31002), (2, 31001),
                                      (2, 8080), (2, 22), (2, 65536)])
def test_bad_config(wid, port):
    with pytest.raises(ValueError):
        Inventory(wans=[wan(1, 31001), wan(wid, port)])


def test_wire(agent):
    request = cmd(1, "start")
    job = dispatch(agent, request.model_dump_json().encode())
    assert job.event.timestamp == 123
    assert agent.execute(request) == job
    with pytest.raises(ValueError):
        agent.execute(request.model_copy(update={"wan_id": 2}))
    with pytest.raises(ValueError):
        agent.execute(cmd(3, "start"))


@pytest.mark.parametrize("field", ['"action":"PRIVATE"', '"password":"PRIVATE"'])
def test_invalid_message(agent, field):
    raw = '{"request_id":"' + str(uuid4()) + '","wan_id":1,' + field + '}'
    with pytest.raises(ValueError) as error:
        dispatch(agent, raw.encode())
    assert "PRIVATE" not in str(error.value)
    assert not agent.events


def test_isolation_and_late_event(agent):
    first = agent.execute(cmd(1, "start"))
    other = agent.execute(cmd(2, "start"))
    agent.link_down.add(1)
    failed = agent.execute(cmd(1, "reconnect"))
    assert failed.status == "failed" and failed.event.state == "DEGRADED"
    assert not agent.accept(first.event)
    assert agent.execute(cmd(1, "stop")).event.state == "DISABLED"
    agent.link_down.clear()
    assert agent.execute(cmd(1, "reconnect")).event.state == "ONLINE"
    assert agent.events[2] == other.event
    assert agent.wans[1].endpoints[0].port == 31001
