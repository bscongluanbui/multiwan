import asyncio
from ipaddress import IPv4Interface, IPv4Address
import time
from app.operations import audit, tick, install_operations, lease
import os
from contextlib import asynccontextmanager, closing, suppress
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.db.store import connect
from app.manager import install, snapshot, Profile
from app.ipv6 import validate_ports, endpoints
from app.schemas.control import Command
from app.services.wan_service import WanService
from agent.transport import make_agent

ROOT = Path(__file__).parent


class NewWan(BaseModel, extra="forbid"):
    model_config = ConfigDict(str_strip_whitespace=True)
    label: str = Field(default="", max_length=36)


def build():
    if os.getenv("MULTIWAN_MODE") != "demo":
        raise RuntimeError("Set MULTIWAN_MODE=demo explicitly")
    path = Path(os.getenv("MULTIWAN_DEMO_DIR", ".demo")) / "simulation.sqlite"
    template = Environment(loader=FileSystemLoader(ROOT / "templates"),
                           autoescape=select_autoescape()).get_template("demo.html")

    @asynccontextmanager
    async def lifespan(app):
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(path)) as db:
            svc = WanService(db)
            app.state.service = svc
            from app.security import init
            keydir = Path(os.getenv("MULTIWAN_KEY_DIR",str(path.parent)))
            keydir.mkdir(parents=True,exist_ok=True)
            init(app,keydir)
            svc.recover()
            if not db.execute("SELECT 1 FROM sqlite_sequence WHERE name='wans'").fetchone():
                for label in ("WAN 01", "WAN 02"):
                    svc.create(label)
                db.execute("UPDATE wans SET desired_enabled=1")
                db.commit()
            agent = make_agent(svc)
            app.state.agent = agent
            for row in db.execute("""SELECT id,desired_enabled FROM wans WHERE NOT EXISTS
                    (SELECT 1 FROM jobs WHERE target_id=wans.id AND status='queued')""").fetchall():
                svc.enqueue(Command(request_id=uuid4(), wan_id=row[0],
                                    action="start" if row[1] else "stop"))
            while svc.run_next(app.state.agent):
                pass

            from app.alerts import Alerts
            alerts = Alerts()
            async def worker():
                last = 0
                while True:
                    await asyncio.sleep(0.2)
                    result=svc.run_next(app.state.agent)
                    if result:
                        audit(db,"worker",result.request.action+" "+result.status,
                              "INFO" if result.status=="succeeded" else "ERROR",result.request.wan_id)
                        if result.status=="failed" and alerts.file:
                            outcome=await asyncio.to_thread(alerts.send,result.request.wan_id)
                            audit(db,"alerts",outcome,"WARN" if outcome=="FAILED" else "INFO")
                    if time.monotonic()-last>=5:
                        tick(svc,time.time())
                        last=time.monotonic()

            task = asyncio.create_task(worker())
            app.state.worker = task
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
    hosts = ["127.0.0.1", "localhost", "testserver"]
    lan = None
    if address := os.getenv("MULTIWAN_ADMIN_LAN"):
        lan = IPv4Interface(address)
        if not lan.ip.is_private or lan.network.prefixlen < 16 or lan.ip.is_loopback:
            raise ValueError("Expected a private management LAN with prefix /16 or narrower")
        hosts.append(str(lan.ip))
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.mount("/static", StaticFiles(directory=ROOT / "static"))

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if lan:
            try:
                peer = IPv4Address(request.client.host if request.client else "")
            except ValueError:
                return HTMLResponse("Forbidden", 403)
            if peer not in lan.network and not peer.is_loopback:
                return HTMLResponse("Forbidden", 403)
        if request.method not in ("GET", "HEAD") and request.headers.get("x-multiwan") != "demo":
            return HTMLResponse("Forbidden", 403)
        return await call_next(request)

    @app.get("/healthz")
    async def health():
        if app.state.worker.done():
            raise HTTPException(503, "Worker offline")
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    async def page():
        return template.render(limit=16)

    @app.get("/api/v1/overview")
    async def overview():
        db = app.state.service.db
        rows = db.execute("""SELECT w.id,label,state,
            (SELECT listen_port FROM proxy_endpoints WHERE wan_id=w.id AND protocol='http') http,
            (SELECT listen_port FROM proxy_endpoints WHERE wan_id=w.id AND protocol='socks5') socks,
            EXISTS(SELECT 1 FROM jobs WHERE target_id=w.id AND status IN ('queued','running')) busy
            FROM wans w JOIN wan_runtime r ON w.id=r.wan_id ORDER BY w.id""")
        jobs = db.execute("""SELECT id,request_id,target_id,action,status,sanitized_error,json_extract(event_json,'$.path') AS trace FROM jobs ORDER BY id DESC LIMIT 8""")
        config = snapshot(app.state.service)
        now = time.time()
        return {"wans": list(map(dict, rows)),
                "v6_endpoints":[endpoints(x.profile) if lease(x.profile,now)["state"]=="SIMULATED" else [] for x in config.lines], "jobs": list(map(dict, jobs)),
                "settings": config.settings.model_dump(exclude={"accounts","network"}),
                "leases":[lease(line.profile,time.time()) for line in config.lines],
                "down":list(app.state.agent.link_down), "profiles": [line.profile for line in config.lines]}

    @app.post("/api/v1/wans", status_code=201)
    async def create(data: NewWan):
        config = snapshot(app.state.service)
        primary = config.settings.primary_ppp
        if primary:
            limit = next(a.limit for a in config.settings.accounts if a.kind=="ppp" and a.alias==primary)
            if sum(x.profile.ppp_ref==primary for x in config.lines)>=limit:
                raise HTTPException(409,"PPPoE chính đã đạt giới hạn WAN. Kiểm tra hồ sơ PPPoE.")
        try:
            wan = app.state.service.create(data.label, profile=Profile(ppp_ref=primary),
                                           reserved=validate_ports(config.lines))
        except ValueError:
            raise HTTPException(409, "Đã đủ 16 WAN hoặc không còn cặp cổng mặc định trống.") from None
        app.state.agent.wans[wan.wan_id] = wan
        return wan

    @app.delete("/api/v1/wans/{wid}")
    async def delete(wid: int):
        try:
            app.state.service.delete(wid)
        except ValueError:
            raise HTTPException(409, "Hãy tắt WAN trước khi xóa.") from None
        app.state.agent.wans.pop(wid, None)
        return {"deleted": wid}

    @app.post("/api/v1/jobs", status_code=202)
    async def submit(cmd: Command):
        try:
            job = app.state.service.enqueue(cmd)
        except ValueError:
            raise HTTPException(409, "WAN hoặc yêu cầu không hợp lệ.") from None
        return {"job_id": cmd.request_id, "status": job.status}

    install_operations(app)
    install(app)
    return app

