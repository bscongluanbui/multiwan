from ipaddress import IPv4Address, IPv6Network
from secrets import token_urlsafe
from time import monotonic
from typing import Literal
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.db.store import write
from app.security import Credential, store_credentials
from app.network_plan import Network, register
from app.ipv6 import Plan, endpoints, validate_ports
from app.schemas.control import Command, Inventory, Wan
from agent.transport import make_agent


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(BaseModel, extra="forbid"):
    name: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,32}$")
    password: SecretStr = Field(min_length=12, max_length=128)


class PasswordChange(BaseModel, extra="forbid"):
    current: SecretStr = Field(min_length=12, max_length=128)
    replacement: SecretStr = Field(min_length=12, max_length=128)


class User(Login):
    role: Literal["admin", "operator", "viewer"]


class Account(Model):
    alias: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,32}$")
    kind: Literal["ppp","proxy"]
    limit: int = Field(default=1,ge=1,le=16)


class Settings(Model):
    network: Network = Field(default_factory=Network)
    primary_ppp: str = ""
    accounts: list[Account] = Field(default_factory=list,max_length=64)

    def refs(self):
        return {a.kind+"."+a.alias for a in self.accounts}

    title: str = Field(default="MultiWAN", min_length=1, max_length=36)
    interval: int = Field(default=5, ge=5, le=60)
    ipv6: bool = False


class Profile(Model):
    v6: Plan = Field(default_factory=Plan)
    ppp_ref: str = ""
    proxy_ref: str = ""
    http_enabled: bool = True
    socks_enabled: bool = True
    max_connections: int = Field(default=64,ge=1,le=4096)
    preferred_until: int = Field(default=0,ge=0,le=4102444800)
    valid_until: int = Field(default=0,ge=0,le=4102444800)
    lan: str = "127.0.0.1/32"

    family: Literal["IPv4", "IPv6", "Dual"] = "IPv4"
    ipv4: IPv4Address | None = None
    prefix: IPv6Network | None = None
    subnet: int = Field(default=0, ge=0, le=65535)
    account: str = Field(default="", max_length=36)

    @model_validator(mode="after")
    def ranges(self):
        from ipaddress import IPv4Network
        net=IPv4Network(self.lan)
        if not any(net.subnet_of(IPv4Network(n)) for n in
                   ("127.0.0.0/8","192.168.0.0/16","10.0.0.0/8","172.16.0.0/12")):
            raise ValueError("LAN only")
        if self.preferred_until>self.valid_until or (self.valid_until and not self.prefix):
            raise ValueError("invalid lifetime")
        if self.ipv4 and str(self.ipv4).rsplit(".", 1)[0] not in ("192.0.2","198.51.100","203.0.113"):
            raise ValueError("use documentation IPv4")
        if self.prefix:
            if not self.prefix.subnet_of(IPv6Network("2001:db8::/32")) or not 48 <= self.prefix.prefixlen <= 64:
                raise ValueError("use documentation IPv6 prefix")
            if self.subnet >= 1 << (64-self.prefix.prefixlen):
                raise ValueError("invalid subnet")
        elif self.subnet or self.family != "IPv4":
            raise ValueError("missing prefix")
        return self


class Line(Model):
    label: str = Field(min_length=1, max_length=36)
    wan: Wan
    enabled: bool
    profile: Profile


class Snapshot(Model):
    version: Literal["multiwan-demo-1"]
    settings: Settings
    lines: list[Line] = Field(max_length=16)

    @model_validator(mode="after")
    def validate_config(self):
        Inventory(wans=[line.wan for line in self.lines])
        limits={a.kind+"."+a.alias:a.limit for a in self.settings.accounts}
        if len(limits)!=len(self.settings.accounts):
            raise ValueError("duplicate account")
        if self.settings.primary_ppp and "ppp."+self.settings.primary_ppp not in limits:
            raise ValueError("unknown main PPPoE")
        validate_ports(self.lines)
        prefixes, addresses = [], set()
        for line in self.lines:
            p = line.profile
            for kind,alias in (("ppp",p.ppp_ref),("proxy",p.proxy_ref)):
                if alias:
                    key=kind+"."+alias
                    if key not in limits or limits[key]<=0:
                        raise ValueError("account missing or over limit")
                    limits[key]-=1
            if any(e.family!="IPv4" for e in line.wan.endpoints) or line.wan.wan_id > 2147483647 or {e.protocol for e in line.wan.endpoints} != {"http","socks5"}:
                raise ValueError("invalid WAN")
            if not self.settings.ipv6 and p.family != "IPv4":
                raise ValueError("enable IPv6 first")
            if p.prefix:
                if any(p.prefix.overlaps(other) for other in prefixes):
                    raise ValueError("prefix conflict")
                prefixes.append(p.prefix)
            if p.ipv4:
                if p.ipv4 in addresses:
                    raise ValueError("IPv4 conflict")
                addresses.add(p.ipv4)
        return self


class AccountUpdate(Model):
    config: Snapshot
    ref: str
    credentials: Credential


def snapshot(svc):
    settings = Settings.model_validate_json(svc.db.execute("SELECT data FROM preferences").fetchone()[0])
    wans = {w.wan_id:w for w in svc.inventory().wans}
    lines = [Line(label=r[1], enabled=bool(r[2]), wan=wans[r[0]],
                  profile=Profile.model_validate_json(r[3] or "{}"))
             for r in svc.db.execute("""SELECT id,label,desired_enabled,data FROM wans
             LEFT JOIN profiles ON id=wan_id ORDER BY id""")]
    return Snapshot(version="multiwan-demo-1", settings=settings, lines=lines)


def install(app):
    sessions, failures = {}, []
    from app.security import install_security
    install_security(app,sessions)
    register(app)
    hasher = PasswordHasher()
    root = "/api/v1/"

    def service():
        return app.state.service

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        errors = {
            "account missing or over limit":"Hồ sơ không tồn tại hoặc vượt số WAN cho phép.",
            "port overflow":"Cổng cuối vượt 65535.",
            "subnet overflow":"Không đủ subnet /64 từ chỉ số đã chọn.",
            "IPv6 port conflict":"Dải cổng IPv6 trùng cổng quản trị, proxy hoặc WAN khác.",
            "missing IPv6 mode":"Chọn IPv6 hoặc Dual và nhập prefix mẫu.",
            "prefix conflict":"Prefix trùng với WAN khác.",
            "invalid subnet":"Chỉ số subnet ngoài prefix.",
            "enable IPv6 first":"Bật IPv6 trong Cài đặt trước.",
            "use documentation IPv6 prefix":"Dùng prefix mẫu 2001:db8::/32, độ dài /48–/64.",
        }
        key = str(exc.errors()[0].get("ctx",{}).get("error",""))
        return JSONResponse({"detail":errors.get(key,"Kiểm tra dữ liệu, số lượng, cổng và dải IP mẫu.")},422)

    @app.middleware("http")
    async def guard(req: Request, call_next):
        path = req.url.path
        session = sessions.get(req.cookies.get("mw"))
        if req.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail":"Forbidden"},403)
        if not req.headers.get("content-length","0").isdigit() or int(req.headers.get("content-length","0"))>262144:
            return JSONResponse({"detail":"Too large"},413)
        if req.method not in ("GET","HEAD") and req.headers.get("x-multiwan") != "demo":
            return JSONResponse({"detail":"Forbidden"}, 403)
        if not path.startswith("/static/") and path not in ("/","/healthz",root+"login",root+"session"):
            session = sessions.get(req.cookies.get("mw"))
            if not session or session[2] <= monotonic():
                return JSONResponse({"detail":"Đăng nhập lại"}, 401)
            operate = session[1]=="operator" and path in (root+"jobs", root+"cancel",root+"fault")
            if not operate and session[1] != "admin" and path not in (root+"logout", root+"overview", root+"password", root+"monitor") :
                return JSONResponse({"detail":"Chỉ dành cho quản trị viên"}, 403)
        response = await call_next(req)
        if req.method not in ("GET","HEAD") and path.startswith(root):
            from app.operations import audit
            audit(service().db,session[0] if session else "guest",req.method+" "+path.split("/")[3][:32],
                  "WARN" if response.status_code>=400 else "INFO")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.get(root+"session")
    async def session(req: Request):
        s = sessions.get(req.cookies.get("mw"))
        if s and s[2] > monotonic():
            return {"name":s[0],"role":s[1]}
        return {"setup":not service().db.execute("SELECT 1 FROM users").fetchone()}

    @app.post(root+"login")
    async def login(data: Login, req: Request):
        now = monotonic()
        failures[:] = [t for t in failures if now-t < 60]
        if len(failures) >= 6:
            raise HTTPException(429, "Thử lại sau một phút")
        db = service().db
        password = data.password.get_secret_value()
        with write(db):
            if not db.execute("SELECT 1 FROM users").fetchone():
                from secrets import compare_digest
                setup = app.state.bootstrap
                if not compare_digest(req.headers.get("x-setup","").encode(),setup.read_bytes()):
                    raise HTTPException(403,"Cần mã thiết lập tại máy chủ")
                db.execute("INSERT INTO users VALUES(?,?,'admin')",(data.name,hasher.hash(password)))
            row = db.execute("SELECT digest,role FROM users WHERE name=?",(data.name,)).fetchone()
            try:
                if not row or not hasher.verify(row[0],password):
                    raise VerificationError()
            except VerificationError:
                failures.append(now)
                raise HTTPException(401,"Sai tài khoản hoặc mật khẩu") from None
        app.state.bootstrap.unlink(missing_ok=True)
        token = token_urlsafe(32)
        for key in list(sessions):
            if sessions[key][2] <= now:
                del sessions[key]
        sessions[token] = (data.name,row[1],now+3600)
        response = JSONResponse({"role":row[1]})
        response.set_cookie("mw",token,max_age=3600,httponly=True,samesite="strict",secure=req.url.scheme=="https")
        return response

    @app.post(root+"logout")
    async def logout(req: Request):
        sessions.pop(req.cookies.get("mw"),None)
        response = JSONResponse({})
        response.delete_cookie("mw")
        return response

    @app.post(root+"password")
    async def password(req: Request, data: PasswordChange):
        name = sessions[req.cookies["mw"]][0]
        db = service().db
        with write(db):
            digest = db.execute("SELECT digest FROM users WHERE name=?", (name,)).fetchone()[0]
            try:
                hasher.verify(digest, data.current.get_secret_value())
            except VerificationError:
                raise HTTPException(400, "Mật khẩu hiện tại không đúng") from None
            db.execute("UPDATE users SET digest=? WHERE name=?",
                       (hasher.hash(data.replacement.get_secret_value()), name))
        for key in list(sessions):
            if sessions[key][0] == name:
                del sessions[key]
        return {}

    @app.get(root+"users")
    async def users():
        return list(map(dict,service().db.execute("SELECT name,role FROM users ORDER BY name")))

    @app.post(root+"users")
    async def add(data: User):
        db = service().db
        with write(db):
            if db.execute("SELECT 1 FROM users WHERE name=?",(data.name,)).fetchone():
                raise HTTPException(409,"Tên đã tồn tại")
            db.execute("INSERT INTO users VALUES(?,?,?)",
                       (data.name,hasher.hash(data.password.get_secret_value()),data.role))
        return {}

    @app.delete(root+"users/{name}")
    async def remove(name: str, req: Request):
        if sessions[req.cookies["mw"]][0] == name:
            raise HTTPException(409,"Không thể xóa tài khoản đang dùng")
        db = service().db
        with write(db):
            db.execute("DELETE FROM users WHERE name=?",(name,))
        for key in list(sessions):
            if sessions[key][0] == name:
                del sessions[key]
        return {}

    @app.get(root+"backup")
    async def backup():
        return snapshot(service())

    def check_lease(data):
        import time
        from app.operations import lease
        current = {x.wan.wan_id:x.profile for x in snapshot(service()).lines}
        for line in data.lines:
            p = line.profile
            if p.v6.count and p != current.get(line.wan.wan_id) and lease(p,time.time())["state"] != "SIMULATED":
                raise HTTPException(409,"Prefix đã hết hạn hoặc hết thời gian ưu tiên.")

    @app.post(root+"ipv6/preview")
    async def preview_ipv6(data: Snapshot):
        check_lease(data)
        return {line.wan.wan_id:endpoints(line.profile) for line in data.lines}

    @app.post(root+"preview")
    async def preview(data: Snapshot):
        old=snapshot(service())
        before={x.wan.wan_id:x for x in old.lines}
        after={x.wan.wan_id:x for x in data.lines}
        return dict(added=len(after.keys()-before.keys()),removed=len(before.keys()-after.keys()),
                    changed=sum(before[k]!=after[k] for k in before.keys() & after.keys()))

    @app.put(root+"config")
    async def save(data: Snapshot, restore: bool = False):
        return apply_settings(data,restore)

    @app.put(root+"account")
    async def save_account(data: AccountUpdate):
        if data.ref not in data.config.settings.refs():
            raise HTTPException(422,"Hồ sơ không hợp lệ")
        return apply_settings(data.config,False,data)

    def apply_settings(data,restore,update=None):
        svc = service()
        if not restore:
            check_lease(data)
        db = svc.db
        with write(db):
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('running','queued')").fetchone():
                raise HTTPException(409,"Đợi tác vụ hoàn tất")
            if not restore:
                existing = snapshot(svc)
                if data.settings.network != existing.settings.network:
                    raise HTTPException(409,"Cấu hình mạng đã thay đổi, hãy tải lại trang.")
                if [(x.wan.wan_id,x.enabled) for x in existing.lines] != [(x.wan.wan_id,x.enabled) for x in data.lines]:
                    raise HTTPException(409,"Cấu hình đã đổi. Hãy tải lại.")
            else:
                from app.operations import archive
                archive(db,"pre-restore")
                db.execute("DELETE FROM traffic")
                db.execute("DELETE FROM jobs")
                db.execute("DELETE FROM wans")
            for ref, in db.execute("SELECT ref FROM vault").fetchall():
                if restore or ref.removeprefix("user:") not in data.settings.refs():
                    db.execute("DELETE FROM vault WHERE ref=?",(ref,))
            if update:
                store_credentials(app,db,update.ref,update.credentials)
            db.execute("UPDATE preferences SET data=?", (data.settings.model_dump_json(),))
            db.execute("DELETE FROM proxy_endpoints")
            for line in data.lines:
                wid = line.wan.wan_id
                if restore:
                    db.execute("INSERT INTO wans(id,label,desired_enabled) VALUES(?,?,?)",
                               (wid,line.label,line.enabled))
                    db.execute("INSERT INTO wan_runtime(wan_id,state) VALUES(?,'DISABLED')",(wid,))
                else:
                    db.execute("UPDATE wans SET label=? WHERE id=?",(line.label,wid))
                db.execute("INSERT OR REPLACE INTO profiles VALUES(?,?)",(wid,line.profile.model_dump_json()))
                db.executemany("INSERT INTO proxy_endpoints(wan_id,protocol,listen_port) VALUES(?,?,?)",
                               [(wid,e.protocol,e.port) for e in line.wan.endpoints])
                if restore and line.enabled:
                    db.execute("INSERT INTO jobs(request_id,target_id,action,status) VALUES(?,?,'start','queued')",
                               (str(uuid4()),wid))
        old=app.state.agent
        app.state.agent = make_agent(svc)
        if not restore:
            app.state.agent.link_down.update(old.link_down)
        return {"saved":True}


