"""Local monitoring and dry-run lifecycle. Traffic samples are synthetic."""
import hashlib
import math
import shutil
import time
from ipaddress import IPv6Address, IPv6Network
from uuid import UUID, uuid4

import psutil
from fastapi import HTTPException
from pydantic import BaseModel

from app.db.store import write
from app.schemas.control import Command, WanId


def audit(db, actor, action, level="INFO", target=None):
    with db:
        db.execute("INSERT INTO audit(actor,level,action,target) VALUES(?,?,?,?)",
                   (actor,level,action,target))
        db.execute("DELETE FROM audit WHERE id <= (SELECT max(id)-2000 FROM audit)")


def archive(db, reason):
    from app.manager import snapshot
    from app.services.wan_service import WanService
    payload = snapshot(WanService(db)).model_dump_json()
    digest = hashlib.sha256(payload.encode()).hexdigest()
    db.execute("INSERT INTO archives(reason,digest,payload) VALUES(?,?,?)",(reason,digest,payload))
    db.execute("DELETE FROM archives WHERE id NOT IN (SELECT id FROM archives ORDER BY id DESC LIMIT 10)")


def lease(p, now):
    if not p.prefix:
        return {"state":"NO_PD","capacity":0}
    n = IPv6Network(p.prefix)
    capacity = 1 << (64-n.prefixlen)
    if p.valid_until and now >= p.valid_until:
        return {"state":"PD_EXPIRED","capacity":capacity}
    subnet = IPv6Network((int(n.network_address)+(p.subnet<<64),64))
    deprecated = p.preferred_until and now >= p.preferred_until
    return {"state":"DEPRECATED" if deprecated else "SIMULATED",
            "capacity":capacity, "network":str(subnet),
            "source":str(IPv6Address(int(subnet.network_address)+1))}


def tick(svc, now, period=5):
    db = svc.db
    bucket = int(now)//60*60
    with write(db):
        for row in db.execute("SELECT wan_id FROM wan_runtime WHERE state='ONLINE'"):
            wid = row[0]
            rx = int((1.4+math.sin(now/20+wid))*125000*period)
            tx = int((.5+.3*math.cos(now/17+wid))*125000*period)
            db.execute("""INSERT INTO traffic VALUES(?,?,?,?) ON CONFLICT(bucket,wid)
                       DO UPDATE SET rx=rx+excluded.rx,tx=tx+excluded.tx""",(bucket,wid,rx,tx))
        db.execute("DELETE FROM traffic WHERE bucket<?",(bucket-7*86400,))
        if not db.execute("SELECT 1 FROM archives WHERE ts>? AND reason='daily'",(now-86400,)).fetchone():
            archive(db,"daily")
        db.execute("""DELETE FROM jobs WHERE status IN ('succeeded','failed')
                   AND completed_at < datetime('now','-7 days')""")


class Fault(BaseModel, extra="forbid"):
    wan_id: WanId
    down: bool


class Cancel(BaseModel, extra="forbid"):
    request_id: UUID


def install_operations(app):
    root = "/api/v1/"
    started = time.monotonic()

    @app.get(root+"monitor")
    async def monitor(wid:int=0, hours:int=24):
        db = app.state.service.db
        now=int(time.time())
        since=now-min(max(hours,1),168)*3600
        series = list(map(dict,db.execute("""SELECT bucket,sum(rx) rx,sum(tx) tx FROM traffic
             WHERE bucket>=? AND (?=0 OR wid=?) GROUP BY bucket ORDER BY bucket""",(since,wid,wid))))
        disk = shutil.disk_usage(app.state.bootstrap.parent)
        temps = []
        if hasattr(psutil,"sensors_temperatures"):
            try:
                temps = [v.current for values in psutil.sensors_temperatures().values()
                         for v in values if v.current is not None and math.isfinite(v.current)]
            except OSError:
                pass
        return dict(cpu=psutil.cpu_percent(), memory=psutil.virtual_memory().percent,
                    disk=round(100*disk.used/disk.total,1),uptime=int(time.monotonic()-started),
                    temperature=max(temps,default=None),series=series,
                    transport="Unix RPC" if hasattr(app.state.agent,"path") else "In-process")

    @app.get(root+"audit")
    async def logs(level:str="",wid:int=0,hours:int=24):
        db=app.state.service.db
        return list(map(dict,db.execute("""SELECT * FROM audit WHERE (?='' OR level=?)
             AND (?=0 OR target=?) AND ts>=? ORDER BY id DESC LIMIT 250""",
             (level,level,wid,wid,time.time()-3600*min(max(hours,1),720)))))

    @app.post(root+"fault")
    async def fault(data:Fault):
        agent=app.state.agent
        if data.wan_id not in agent.wans:
            raise HTTPException(404)
        if data.down:
            agent.link_down.add(data.wan_id)
        else:
            agent.link_down.discard(data.wan_id)
        return app.state.service.enqueue(Command(wan_id=data.wan_id,action="reconnect",request_id=uuid4()))

    @app.post(root+"cancel")
    async def cancel(data:Cancel):
        db=app.state.service.db
        with write(db):
            job=db.execute("""SELECT * FROM jobs WHERE request_id=? AND status='queued'""",
                           (str(data.request_id),)).fetchone()
            if not job or db.execute("SELECT 1 FROM jobs WHERE target_id=? AND id>?",
                                     (job["target_id"],job["id"])).fetchone():
                raise HTTPException(409,"Chỉ hủy được tác vụ cuối đang chờ")
            db.execute("UPDATE wans SET desired_enabled=? WHERE id=?",(job["prior_enabled"],job["target_id"]))
            db.execute("""UPDATE jobs SET status='failed',sanitized_error='CANCELLED',
                       completed_at=CURRENT_TIMESTAMP WHERE id=?""",(job["id"],))
        return {"cancelled":True}

    @app.get(root+"archives")
    async def archives():
        return list(map(dict,app.state.service.db.execute(
            "SELECT id,ts,reason,digest FROM archives ORDER BY id DESC")))

    @app.post(root+"archives")
    async def create():
        db=app.state.service.db
        with write(db):
            archive(db,"manual")
        return {"ok":True}

    @app.get(root+"archives/{identifier}")
    async def fetch(identifier:int):
        from app.manager import Snapshot
        row=app.state.service.db.execute("SELECT digest,payload FROM archives WHERE id=?",(identifier,)).fetchone()
        if not row or hashlib.sha256(row[1].encode()).hexdigest()!=row[0]:
            raise HTTPException(409,"Sai checksum")
        return Snapshot.model_validate_json(row[1])
