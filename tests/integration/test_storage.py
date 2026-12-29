from contextlib import closing
from uuid import uuid4

import pytest

from app.db.store import connect
from app.schemas.control import Command, Endpoint
from app.services.wan_service import WanService
from tests.fakes.agent import FakeAgent


@pytest.fixture
def service(tmp_path):
    with closing(connect(tmp_path / "wan.sqlite")) as db:
        yield WanService(db)


def cmd(wan, action="start"):
    return Command(request_id=uuid4(), wan_id=wan.wan_id, action=action)


def test_stable_ids(service):
    a, b = service.create("a"), service.create("b")
    service.delete(a.wan_id)
    c = service.create("c")
    assert c.wan_id > b.wan_id and c.endpoints == a.endpoints
    assert service.inventory().wans == (b, c)


def test_transaction(service):
    service.create("first")
    with pytest.raises(ValueError):
        service.create("duplicate", [Endpoint(protocol="http", port=31001)])
    assert service.db.execute("SELECT count(*) FROM wans").fetchone()[0] == 1
    for i in range(15):
        service.create(str(i))
    with pytest.raises(ValueError):
        service.create("17")


def test_retry(service):
    a = service.create("a")
    request = cmd(a)
    job = service.enqueue(request)
    assert service.enqueue(request) == job
    with pytest.raises(ValueError):
        service.enqueue(request.model_copy(update={"action": "stop"}))
    with pytest.raises(ValueError):
        service.delete(a.wan_id)
    assert service.db.execute("SELECT desired_enabled FROM wans").fetchone()[0] == 1
    assert service.db.execute("SELECT state FROM wan_runtime").fetchone()[0] == "DISABLED"
    agent = FakeAgent(service.inventory())
    done = service.run_next(agent)
    assert done.status == "succeeded" and service.enqueue(request) == done
    assert service.run_next(agent) is None
    service.enqueue(cmd(a, "stop"))
    service.run_next(agent)
    service.delete(a.wan_id)
    assert service.enqueue(request) == done


def test_workers(service, tmp_path):
    a, b = service.create("a"), service.create("b")
    for request in (cmd(a), cmd(a, "stop"), cmd(b)):
        service.enqueue(request)
    assert service.claim().request.wan_id == a.wan_id
    with closing(connect(tmp_path / "wan.sqlite")) as db:
        other = WanService(db)
        assert other.claim().request.wan_id == b.wan_id
        assert other.claim() is None


def test_restart(tmp_path):
    path = tmp_path / "restart.sqlite"
    with closing(connect(path)) as db:
        s = WanService(db)
        a = s.create("a")
        s.enqueue(cmd(a))
        s.run_next(FakeAgent(s.inventory()))
        interrupted, queued = cmd(a, "reconnect"), cmd(a, "stop")
        s.enqueue(interrupted)
        s.claim()
        s.enqueue(queued)
    with closing(connect(path)) as db:
        s = WanService(db)
        s.recover()
        s.recover()
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("SELECT state FROM wan_runtime").fetchone()[0] is None
        assert s.inventory().wans == (a,)
        assert s.enqueue(interrupted).status == "failed"
        assert s.enqueue(queued).status == "queued"
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 3
        agent = FakeAgent(s.inventory(), generations=s.generations())
        assert s.run_next(agent).event.generation == 2
        assert s.run_next(agent) is None


def test_stale(service):
    a = service.create("a")
    service.enqueue(cmd(a))
    service.run_next(FakeAgent(service.inventory()))
    service.enqueue(cmd(a, "stop"))
    assert service.run_next(FakeAgent(service.inventory())).status == "failed"
    assert service.db.execute("SELECT state FROM wan_runtime").fetchone()[0] == "ONLINE"


def test_agent_exception(service):
    class Broken:
        def execute(self, command):
            raise RuntimeError("PRIVATE")

    service.enqueue(cmd(service.create("a")))
    assert service.run_next(Broken()).status == "failed"
    assert "PRIVATE" not in "".join(service.db.iterdump())

