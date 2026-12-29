import asyncio
import threading, secrets, time, sqlite3, os, ipaddress, subprocess, re
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from pydantic import BaseModel, SecretStr, Field
from native_line import network_snapshot, status, base, profiles, success_file
import native_ipv6_manager as v6
import native_settings as prefs
import native_pppoe as isp
import native_telegram as tg

app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
lan=ipaddress.IPv4Interface(os.environ["MULTIWAN_ADMIN_LAN"])
admin_interfaces=(lan,)+tuple(ipaddress.IPv4Interface(addr) for addr in
    os.getenv("MULTIWAN_ADMIN_EXTRA","").split(",") if addr)
admin_hosts={str(addr.ip) for addr in admin_interfaces}
app.add_middleware(TrustedHostMiddleware,allowed_hosts=sorted(admin_hosts))
sessions={}
attempts=[]
login_lock=asyncio.Lock()
admin_lock=asyncio.Lock()
USER_NAME_RE=re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MAX_ADMINS=16

def session_user(req:Request)->str|None:
    entry=sessions.get(req.cookies.get("mw-native"))
    if isinstance(entry,dict) and entry.get("exp",0)>time.monotonic():
        return entry["user"]
    return None

def revoke_user_sessions(username:str,*,keep_token:str|None=None):
    for tok in [k for k,v in sessions.items() if isinstance(v,dict) and v.get("user")==username and k!=keep_token]:
        sessions.pop(tok,None)

class Login(BaseModel):
    name:str=Field(max_length=32)
    password:SecretStr=Field(max_length=128)

class SelfAccountUpdate(BaseModel,extra="forbid"):
    current_password:SecretStr=Field(min_length=1,max_length=128)
    new_name:str=Field(default="",max_length=32)
    new_password:SecretStr=Field(default=SecretStr(""),max_length=128)

class NewAdmin(BaseModel,extra="forbid"):
    name:str=Field(min_length=1,max_length=32)
    password:SecretStr=Field(min_length=1,max_length=128)

class DeleteAdmin(BaseModel,extra="forbid"):
    name:str=Field(min_length=1,max_length=32)

def list_admins()->list[str]:
    with sqlite3.connect(f"file:{base}/state/simulation.sqlite?mode=ro",uri=True) as db:
        return [r[0] for r in db.execute("SELECT name FROM users WHERE role='admin' ORDER BY LOWER(name), name").fetchall()]

def db_write():
    db=sqlite3.connect(base/"state/simulation.sqlite",timeout=5,isolation_level=None)
    db.execute("PRAGMA busy_timeout=5000")
    db.execute("PRAGMA journal_mode=WAL")
    return db

@app.middleware("http")
async def guard(req:Request,call_next):
    now=time.monotonic()
    peer=ipaddress.ip_address(req.client.host)
    if (not any(peer in addr.network for addr in admin_interfaces)
            or req.headers.get("sec-fetch-site")=="cross-site"
            or req.url.hostname not in admin_hosts
            or (req.scope.get("server") and req.scope["server"][0] in admin_hosts
                and req.scope["server"][0]!=req.url.hostname)):
        return JSONResponse({},403)
    if req.method!="GET" and (req.headers.get("x-multiwan")!="native" or req.headers.get("origin")!=str(req.base_url).rstrip("/")):
        return JSONResponse({},403)
    if req.url.path not in ["/","/login","/healthz"] and not session_user(req):
        return JSONResponse({},401)
    r=await call_next(req)
    if req.method=="POST" and r.status_code<400:
        invalidate_lines()
    r.headers.update({"Cache-Control":"no-store","X-Frame-Options":"DENY","X-Content-Type-Options":"nosniff"})
    return r

@app.get("/")
def home(req:Request):
    html=Path(__file__).with_suffix(".html").read_text()
    if not session_user(req):
        html=html.replace('<form id="auth" class="card" hidden>', '<form id="auth" class="card">',1)
    return HTMLResponse(html)

@app.get("/healthz")
def health():
    status()
    return {"status":"ok","mode":"native"}

@app.post("/login")
async def login(data:Login):
    async with login_lock:
        return await authenticate(data)

async def authenticate(data:Login):
    now=time.monotonic()
    attempts[:]=[t for t in attempts if now-t<60]
    if len(attempts)>=6: raise HTTPException(429)
    attempts.append(now)
    with sqlite3.connect(f"file:{base}/state/simulation.sqlite?mode=ro",uri=True) as db:
        row=db.execute("SELECT digest FROM users WHERE role='admin' AND name=?",(data.name,)).fetchone()
    try:
        if not row or not await asyncio.to_thread(PasswordHasher().verify,row[0],data.password.get_secret_value()): raise HTTPException(401)
    except VerificationError: raise HTTPException(401)
    attempts.pop()
    for k in list(sessions):
        if not isinstance(sessions[k],dict) or sessions[k].get("exp",0)<=now: sessions.pop(k)
    token=secrets.token_urlsafe(32)
    sessions[token]={"user":data.name,"exp":now+3600}
    r=JSONResponse({"ok":True})
    r.set_cookie("mw-native",token,httponly=True,samesite="strict",max_age=3600)
    return r

@app.post("/logout")
async def logout(req:Request):
    sessions.pop(req.cookies.get("mw-native"),None)
    return {}

@app.get("/admins")
def get_admins(req:Request):
    return {"current":session_user(req),"admins":list_admins()}

@app.post("/admins/self")
async def update_self_admin(req:Request,body:SelfAccountUpdate):
    async with admin_lock:
        cur_token=req.cookies.get("mw-native")
        cur_user=session_user(req)
        if not cur_user: raise HTTPException(401)
        with sqlite3.connect(f"file:{base}/state/simulation.sqlite?mode=ro",uri=True) as db:
            row=db.execute("SELECT digest FROM users WHERE role='admin' AND name=?",(cur_user,)).fetchone()
        if not row: raise HTTPException(401)
        try:
            ok=await asyncio.to_thread(PasswordHasher().verify,row[0],body.current_password.get_secret_value())
        except VerificationError:
            ok=False
        if not ok:
            raise HTTPException(401,"Mật khẩu hiện tại không đúng.")
        target=body.new_name.strip() or cur_user
        new_pw=body.new_password.get_secret_value()
        if target==cur_user and not new_pw:
            raise HTTPException(422,"Hãy nhập tên tài khoản mới hoặc mật khẩu mới.")
        if not USER_NAME_RE.fullmatch(target):
            raise HTTPException(422,"Tên tài khoản phải gồm 3–32 ký tự Latin, số hoặc _ . -")
        new_digest=row[0]
        if new_pw:
            if not 12<=len(new_pw)<=128:
                raise HTTPException(422,"Mật khẩu phải dài 12–128 ký tự.")
            new_digest=await asyncio.to_thread(PasswordHasher().hash,new_pw)
        db=db_write()
        try:
            db.execute("BEGIN IMMEDIATE")
            if target.lower()!=cur_user.lower():
                if db.execute("SELECT 1 FROM users WHERE LOWER(name)=LOWER(?)",(target,)).fetchone():
                    raise HTTPException(409,"Tên tài khoản đã tồn tại.")
            res=db.execute("UPDATE users SET name=?, digest=? WHERE name=? AND role='admin'",(target,new_digest,cur_user))
            if res.rowcount!=1:
                raise HTTPException(409,"Tài khoản không còn tồn tại.")
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction: db.execute("ROLLBACK")
            raise
        finally:
            db.close()
        if cur_token in sessions:
            sessions[cur_token]["user"]=target
        revoke_user_sessions(cur_user,keep_token=cur_token)
        return {"ok":True,"current":target,"admins":list_admins()}

@app.post("/admins/add")
async def add_admin(req:Request,body:NewAdmin):
    async with admin_lock:
        cur_user=session_user(req)
        if not cur_user: raise HTTPException(401)
        name=body.name.strip()
        pw=body.password.get_secret_value()
        if not USER_NAME_RE.fullmatch(name):
            raise HTTPException(422,"Tên tài khoản phải gồm 3–32 ký tự Latin, số hoặc _ . -")
        if not 12<=len(pw)<=128:
            raise HTTPException(422,"Mật khẩu phải dài 12–128 ký tự.")
        digest=await asyncio.to_thread(PasswordHasher().hash,pw)
        db=db_write()
        try:
            db.execute("BEGIN IMMEDIATE")
            count=db.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
            if count>=MAX_ADMINS:
                raise HTTPException(422,"Tối đa 16 tài khoản quản trị.")
            if db.execute("SELECT 1 FROM users WHERE LOWER(name)=LOWER(?)",(name,)).fetchone():
                raise HTTPException(409,"Tên tài khoản đã tồn tại.")
            db.execute("INSERT INTO users(name, digest, role) VALUES(?, ?, 'admin')",(name,digest))
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction: db.execute("ROLLBACK")
            raise
        finally:
            db.close()
        return {"ok":True,"current":cur_user,"admins":list_admins()}

@app.post("/admins/delete")
async def delete_admin(req:Request,body:DeleteAdmin):
    async with admin_lock:
        cur_user=session_user(req)
        if not cur_user: raise HTTPException(401)
        target=body.name.strip()
        if target==cur_user:
            raise HTTPException(422,"Không thể xóa tài khoản đang đăng nhập.")
        db=db_write()
        try:
            db.execute("BEGIN IMMEDIATE")
            count=db.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
            if count<=1:
                raise HTTPException(422,"Phải giữ ít nhất một tài khoản quản trị.")
            res=db.execute("DELETE FROM users WHERE name=? AND role='admin'",(target,))
            if res.rowcount!=1:
                raise HTTPException(404,"Không tìm thấy tài khoản quản trị.")
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction: db.execute("ROLLBACK")
            raise
        finally:
            db.close()
        revoke_user_sessions(target)
        return {"ok":True,"current":cur_user,"admins":list_admins()}

operations=[threading.Lock() for _ in profiles]

def ctl(*args):
    return subprocess.run(["systemctl","--user",*args],capture_output=True,timeout=6)

_line_lock=threading.Lock()
_line_cache=None
_line_generation=0

def invalidate_lines():
    global _line_generation
    _line_generation+=1

@app.get("/line")
def line():
    global _line_cache
    with _line_lock:
        generation=_line_generation
        if _line_cache and _line_cache[0]==generation and time.monotonic()<_line_cache[1]:
            return _line_cache[2]
        try:
            data=collect_lines()
        except (OSError,subprocess.SubprocessError,RuntimeError,ValueError) as exc:
            raise HTTPException(503,"Chưa đọc được trạng thái WAN. Hãy thử lại.") from exc
        _line_cache=(generation,time.monotonic()+2,data)
        return data

def collect_lines():
    snapshot=network_snapshot()
    s=status(snapshot=snapshot)
    result=ctl("list-units","--all","--plain","--no-legend","--no-pager","mw-*.timer","mw-*.service")
    result.check_returncode()
    states={fields[0]:fields[2] for row in result.stdout.decode().splitlines()
            if len(fields:=row.split())>=3}
    s["proxy_lan"]=[]
    s["proxy_mux"]=states.get("mw-mux.service")=="active"
    s["telegram_active"]=states.get("mw-telegram.service")=="active"
    s["extra"]=[]
    rows=prefs.load()
    s["slots"]=[i+1 for i,r in enumerate(rows) if r]
    s["next_slot"]=rows.index(None)+1 if None in rows else len(rows)+1
    s["settings"]=[r for r in rows if r]
    s["pending"]=operations[0].locked() or states.get("mw-up.service")=="activating"
    s["limit"]=prefs.limit()
    for idx,name in enumerate(profiles[1:len(rows)],1):
        if not rows[idx]: continue
        item=status(name,snapshot)
        item["retry"]=states.get(f"mw-retry@{name}.timer")=="active"
        item["pending"]=operations[idx].locked() or states.get(f"mw-up@{name}.service")=="activating"
        last=base/("last-result-"+name)
        item["last"]=last.read_text()[:100] if last.exists() else ""
        s["extra"].append(item)
    s["retry"]=states.get("mw-retry.timer")=="active"
    result=base/"last-result"
    s["last"]=result.read_text()[:100] if result.exists() else ""
    s["accounts"]=isp.catalog()
    extra=s.pop("extra")
    items=([{k:s[k] for k in ("state","addresses","prefixes","device","parent","mac","retry","pending","last")}] if rows[0] else [])+extra
    s["lines"]=items
    rec={}
    for slot,item in zip(s["slots"],items):
        i=slot-1
        stamp=success_file(profiles[i])
        item["last_success"]=stamp.read_text().strip() if stamp.exists() else None
        row=rows[i]
        port=prefs.span(row["ipv6"],row["count"])[0]
        try:
            record=v6.display_record(i)
        except (OSError,ValueError):
            record={}
            item["ipv6_error"]="Không đọc được trạng thái IPv6."
        if i==0:
            rec=record
        item["bindings"]=[{"ip":a,"port":port+j} for j,a in enumerate(record.get("addresses",[]))
                          if j<row["count"] and a in item["addresses"]]
    managed=[a for a in rec.get("addresses",[]) if a in s["addresses"]]
    s["ipv6"]={"count":rows[0]["count"] if rows[0] else 0,"managed":managed,
               "prefix":rec["session"][2] if managed else None,
               "enabled":states.get("mw-ipv6.timer")=="active",
               "failed":states.get("mw-ipv6.service")=="failed"}
    return s

class NewWan(BaseModel,extra="forbid"):
    name:str=Field(default="",max_length=48)

class WanLimit(BaseModel,extra="forbid"):
    limit:int=Field(strict=True,ge=1,le=64)

def request_mac(profile):
    from native_line import read_mac
    try:
        subprocess.run(["systemctl","--user","start",f"mw-mac@{profile}.service"],
                       capture_output=True,check=True,timeout=45)
        return read_mac(profile)
    except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
        raise HTTPException(503,"Chưa cấp được MAC. WAN chưa lưu, hãy thử lại.") from exc

@app.post("/wan/add")
def add_wan(body:NewWan):
    try: return prefs.save(None,add_name=body.name,prepare=request_mac)
    except ValueError as exc: raise HTTPException(422,str(exc)) from None

@app.post("/wan/limit")
def wan_limit(body:WanLimit):
    try: return {"limit":prefs.set_limit(body.limit)}
    except ValueError as exc: raise HTTPException(422,str(exc)) from None

class IPv6Action(BaseModel,extra="forbid"):
    count:int=Field(strict=True,ge=0,le=256)

@app.post("/ipv6/retry-all")
def ipv6_retry_all():
    rows=prefs.load()
    acquired=[]
    try:
        for i,row in enumerate(rows):
            if not row: continue
            if not operations[i].acquire(False):
                raise HTTPException(409,"Có WAN đang bận thao tác khác. Hãy thử lại sau vài giây.")
            acquired.append(operations[i])
        result=base/"ipv6-result-all.json"
        result.unlink(missing_ok=True)
        subprocess.run(["systemctl","--user","start","mw-ipv6-action@retry-all:0:0.service"],
                       capture_output=True,timeout=250,check=True)
        payload=json.loads(result.read_text())
        code=payload["result"]
        if code in ("RENEWED_ALL","PARTIAL"):
            return payload
        errors={
            "EMPTY":"Không có WAN trực tuyến nào có IPv6 bổ sung và prefix /64 để tái tạo.",
            "BUSY":"Đang đồng bộ mạng. Hãy thử lại sau vài giây.",
            "CLEANUP":"Chưa gỡ hết địa chỉ IPv6 cũ. Kiểm tra lại trạng thái IPv6.",
            "FAILED":"Tái tạo IPv6 chưa thành công trên các WAN trực tuyến.",
        }
        raise HTTPException(409,errors.get(code,"Lỗi tái tạo tất cả IPv6."))
    except HTTPException:
        raise
    except (OSError,subprocess.SubprocessError,ValueError,KeyError):
        raise HTTPException(503,"Không xác nhận được kết quả tái tạo tất cả IPv6.")
    finally:
        for lock in reversed(acquired):
            lock.release()
        invalidate_lines()

@app.post("/ipv6/{number}/{action}")
def ipv6_action(number:int,action:str,body:IPv6Action):
    if not 1<=number<=len(profiles) or action not in ("retry","delete","recover"):
        raise HTTPException(404)
    lock=operations[number-1]
    if not lock.acquire(False): raise HTTPException(409,"WAN đang bận.")
    try:
        result=base/f"ipv6-result-{number}.json"
        result.unlink(missing_ok=True)
        unit=f"mw-ipv6-action@{action}:{number}:{body.count}.service"
        subprocess.run(["systemctl","--user","start",unit],capture_output=True,timeout=250,check=True)
        code=json.loads(result.read_text())["result"]
        if code in ("RENEWED","DELETED","PREFIX_READY"): return {"result":code}
        errors={"NO_RA":"Đã yêu cầu 3 lần nhưng chưa có prefix /64 và tuyến IPv6 hợp lệ. Giữ nguyên IPv4 và PPPoE.",
                "RS_ERROR":"Không gửi được yêu cầu IPv6. Kiểm tra helper mw-ipv6-rs trên box.",
                "NO_PREFIX":"WAN chưa có prefix /64 hoặc tuyến IPv6 mặc định. Giữ nguyên IPv4. Kiểm tra nhà mạng hoặc quay lại PPPoE ở Tổng quan.",
                "OFFLINE":"WAN đang ngoại tuyến.","EMPTY":"Hãy lưu số IPv6 lớn hơn 0 trước.",
                "BUSY":"Đang đồng bộ mạng. Hãy thử lại sau vài giây.",
                "STALE":"Cấu hình đã đổi. Hãy tải lại.",
                "CLEANUP":"Chưa gỡ hết địa chỉ cũ. Kiểm tra lại IPv6.",
                "FAILED":"Tạo IPv6 chưa thành công. Chưa thay danh sách cũ."}
        raise HTTPException(409,errors.get(code,"Lỗi đồng bộ IPv6."))
    except (OSError,subprocess.SubprocessError,ValueError,KeyError):
        raise HTTPException(503,"Không xác nhận được kết quả IPv6.")
    finally:
        lock.release()
        invalidate_lines()

@app.post("/settings/{number}")
def single(number:int,row:dict):
    rows=prefs.load()
    if not 1<=number<=len(rows) or not rows[number-1]: raise HTTPException(404)
    try:
        prefs.save(row,index=number-1)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    invalidate_lines()
    if ctl("start","--no-block","mw-ipv6.service").returncode:
        raise HTTPException(503,"Đã lưu nhưng đồng bộ chưa chạy.")
    return {"saved":True}

class Account(BaseModel,extra="forbid"):
    ref:str=Field(default="",max_length=32)
    name:str=Field(min_length=1,max_length=48)
    user:str=Field(default="",max_length=128)
    password:SecretStr=Field(default=SecretStr(""),max_length=128)
    service:str=Field(default="",max_length=64)
    mtu:int=Field(default=0,strict=True)

@app.post("/pppoe")
async def account(req:Request):
    try:
        payload=Account.model_validate(await req.json())
    except ValueError:
        raise HTTPException(422,"Kiểm tra dữ liệu PPPoE.") from None
    try:
        ref=isp.store(payload.ref,payload.name,payload.user.strip(),
                      payload.password.get_secret_value(),payload.service.strip(),payload.mtu)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    return {"ref":ref}

class DeleteAccount(BaseModel,extra="forbid"):
    ref:str=Field(min_length=1,max_length=32)

@app.post("/pppoe/delete")
def delete_account(body:DeleteAccount):
    try:
        isp.remove(body.ref.strip())
    except FileNotFoundError as exc:
        raise HTTPException(404,str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    invalidate_lines()
    return {"deleted":body.ref.strip()}

@app.post("/settings")
def configure(rows:list[dict | None]):
    try:
        prefs.save(rows)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    invalidate_lines()
    if ctl("start","--no-block","mw-ipv6.service").returncode:
        raise HTTPException(503,"Đã lưu nhưng đồng bộ chưa chạy.")
    return {"saved":True}

@app.post("/line/{cmd}")
def control(cmd:str):
    return extra_control(1,"stop" if cmd=="down" else cmd)

@app.post("/wan/{number}/{cmd}")
def extra_control(number:int,cmd:str):
    if not 1<=number<=len(profiles) or cmd not in ("up","retry","cancel","stop","reconnect","delete"):
        raise HTTPException(404)
    lock=operations[number-1]
    if not lock.acquire(False): raise HTTPException(409,"WAN đang xử lý.")
    try:
        rows=prefs.load()
        if number>len(rows) or not rows[number-1]: raise HTTPException(404,"WAN không tồn tại.")
        profile=profiles[number-1]
        suffix="@"+profile if number>1 else ""
        timer=f"mw-retry{suffix}.timer"
        up=f"mw-up{suffix}.service"
        if cmd in ("stop","reconnect","delete"):
            if ctl("stop",timer).returncode: raise HTTPException(503,"Không dừng được lịch thử lại.")
            if ctl("show",up,"-p","ActiveState","--value").stdout.strip() in (b"activating",b"active"):
                raise HTTPException(409,"Đang quay PPPoE. Hãy chờ rồi thử lại.")
            job=f"mw-manage@{cmd}:{profile}.service"
            result=subprocess.run(["systemctl","--user","start",job],capture_output=True,timeout=605)
            if result.returncode:
                raise HTTPException(503,"Thao tác chưa hoàn tất. Kiểm tra trạng thái và kết quả gần nhất.")
            if cmd=="reconnect": ctl("start","--no-block","mw-ipv6.service")
            return {"completed":cmd}
        if cmd!="cancel" and status(profile)["state"]!="offline": raise HTTPException(409)
        units=[timer,up] if cmd=="up" else [timer]
        if ctl("stop" if cmd=="cancel" else "start","--no-block",*units).returncode: raise HTTPException(503)
        return {"accepted":True}
    finally:
        lock.release()

# Proxy policy is independent of dashboard and PPP credentials.
import native_acl
import json, fcntl, tempfile, re

policy_path=base/"access.json"

def read_policy():
    if policy_path.exists():
        return json.loads(policy_path.read_text())
    return {"auth":False,"restrict":False,"users":{},"ips":[]}

def public_policy(d):
    return {"auth":d["auth"],"restrict":d["restrict"],"ips":d["ips"],"users":list(d["users"])}

@app.get("/access")
def get_access(req:Request):
    return {**public_policy(read_policy()),"client":req.client.host}

def parse_accounts(raw):
    from urllib.parse import urlsplit,unquote
    users={}
    for line in raw.splitlines():
        line=line.strip()
        if not line: continue
        if "://" in line:
            u=urlsplit(line)
            name,pw=unquote(u.username or ""),unquote(u.password or "")
        else:
            parts=line.split(":",3)
            if len(parts)==4 and parts[1].isdigit() and "." in parts[0]:
                name,pw=parts[2:]
            else:
                parts=re.split(r"[:|]",line,maxsplit=1)
                if len(parts)!=2: raise ValueError("Sai định dạng tài khoản.")
                name,pw=parts
        if not re.fullmatch(r"[a-zA-Z0-9_.@-]{1,64}",name) or name in users:
            raise ValueError("Tên tài khoản không hợp lệ hoặc trùng.")
        if not 8<=len(pw)<=128 or not all(33<=ord(c)<=126 for c in pw):
            raise ValueError("Mật khẩu cần 8–128 ký tự ASCII in được, không có khoảng trắng.")
        if len(users)>=32: raise ValueError("Tối đa 32 tài khoản.")
        users[name]=subprocess.run(["openssl","passwd","-6","-stdin"],input=pw+"\n",text=True,
                                    capture_output=True,timeout=4,check=True).stdout.strip()
    return users

def apply_access(body):
    with (base/"access.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        d=read_policy()
        d["auth"]=body["auth"]
        d["restrict"]=body["restrict"]
        d["ips"]=native_acl.networks(body["ips"])
        if body.get("accounts","").strip(): d["users"]=parse_accounts(body["accounts"])
        native_acl.validate(d)
        pending=base/"access.pending"
        with tempfile.NamedTemporaryFile(mode="w",dir=base,delete=False) as tmp:
            json.dump(d,tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name,pending)
        try:
            if Path("/etc/systemd/system/mw-lan.service").exists():
                subprocess.run(["systemctl","--user","start","mw-access.service"],check=True,
                               timeout=75,capture_output=True)
            os.replace(pending,policy_path)
        finally:
            pending.unlink(missing_ok=True)
        return public_policy(d)

@app.post("/access")
async def set_access(req:Request):
    from starlette.concurrency import run_in_threadpool
    try:
        if int(req.headers.get("content-length","0"))>16384: raise HTTPException(413)
        body=await req.json()
        return await run_in_threadpool(apply_access,body)
    except (ValueError,KeyError,TypeError,AttributeError) as exc:
        message=str(exc) if type(exc)==ValueError and str(exc).startswith(("Hãy ","Tên ","Sai định dạng tài khoản","Mật khẩu","Tối đa","IP hoặc","Chỉ cho")) else "Dữ liệu không hợp lệ."
        raise HTTPException(422,message) from None
    except subprocess.SubprocessError:
        raise HTTPException(503,"Không áp dụng được cấu hình. Kiểm tra dịch vụ proxy.") from None
import native_performance as perf

@app.get("/performance")
def performance():
    cfg=perf.load()
    try: tasks=perf.tasks()
    except (OSError,ValueError,subprocess.SubprocessError): tasks=None
    try:
        report=json.loads((Path("/run/user")/str(os.getuid())/"mw-performance.json").read_text())
        if time.time()-report["time"]>12: report=None
    except (OSError,ValueError,KeyError): report=None
    return dict(config=cfg,defaults=perf.defaults,spec=perf.spec,tasks=tasks,report=report,
                fd_limit=perf.FD_LIMIT,budget=perf.budget(prefs.load(),cfg))

@app.post("/performance")
def tune(body:dict):
    try:
        perf.save(body)
        return performance()
    except ValueError as exc: raise HTTPException(422,str(exc)) from None
    except (OSError,subprocess.SubprocessError):
        raise HTTPException(503,"Chưa xác minh được cài đặt worker. Kiểm tra systemd.") from None

class TelegramConfigUpdate(BaseModel,extra="forbid"):
    enabled:bool
    token:SecretStr=Field(default=SecretStr(""),max_length=160)
    clear_token:bool=False
    chat_ids:str=Field(default="",max_length=512)
    notify_down:bool=True
    notify_up:bool=True
    notify_added:bool=True
    notify_deleted:bool=True
    notify_ip_change:bool=True
    notify_fail:bool=False
    allow_control:bool=True
    poll_interval:int=Field(default=15,strict=True,ge=5,le=300)

class TelegramTestRequest(BaseModel,extra="forbid"):
    token:SecretStr=Field(default=SecretStr(""),max_length=160)
    chat_ids:str=Field(default="",max_length=512)

def telegram_status_payload()->dict:
    service_active=False
    try:
        service_active=ctl("is-active","--quiet","mw-telegram.service").returncode==0
    except (OSError,subprocess.SubprocessError):
        service_active=False
    return {
        "config":tg.public_config(),
        "runtime":tg.read_runtime_status(),
        "service_active":service_active,
    }

@app.get("/telegram")
def get_telegram():
    return telegram_status_payload()

@app.post("/telegram")
def set_telegram(body:TelegramConfigUpdate):
    try:
        saved=tg.save_config({
            "enabled":body.enabled,
            "token":body.token.get_secret_value(),
            "clear_token":body.clear_token,
            "chat_ids":body.chat_ids,
            "notify_down":body.notify_down,
            "notify_up":body.notify_up,
            "notify_added":body.notify_added,
            "notify_deleted":body.notify_deleted,
            "notify_ip_change":body.notify_ip_change,
            "notify_fail":body.notify_fail,
            "allow_control":body.allow_control,
            "poll_interval":body.poll_interval,
        })
        unit=Path.home()/".config/systemd/user/mw-telegram.service"
        if unit.exists():
            if saved["enabled"]:
                ctl("enable","mw-telegram.service")
                res=ctl("restart","mw-telegram.service")
                if res.returncode:
                    raise HTTPException(503,"Đã lưu nhưng chưa khởi động được dịch vụ mw-telegram.service.")
            else:
                ctl("stop","mw-telegram.service")
        invalidate_lines()
        return telegram_status_payload()
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    except (OSError,subprocess.SubprocessError):
        raise HTTPException(503,"Chưa áp dụng được dịch vụ mw-telegram.service.") from None

@app.post("/telegram/test")
async def test_telegram(body:TelegramTestRequest):
    from starlette.concurrency import run_in_threadpool
    try:
        return await run_in_threadpool(
            tg.test_connection,body.token.get_secret_value(),body.chat_ids
        )
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    except tg.TelegramAPIError as exc:
        raise HTTPException(502,str(exc)) from None

@app.get("/proxy-export")
def proxy_export(req:Request,wan:int|None=None):
    allowed=None
    if wan is not None:
        rows=prefs.load()
        if not 1<=wan<=len(rows) or not rows[wan-1]:
            raise HTTPException(404,"WAN không còn tồn tại. Hãy tải lại danh sách.")
        row=rows[wan-1]
        v4=prefs.span(row["ipv4"],1)[0]
        start=prefs.span(row["ipv6"],row["count"])[0]
        allowed={v4,*range(start,start+row["count"])}
    from native_mux import snapshot,hosts,tail
    pid=ctl("show","mw-mux.service","-p","MainPID","--value").stdout.strip().decode()
    if not pid.isdigit() or int(pid)<1:
        raise HTTPException(503,"Worker chưa chạy.")
    host=req.url.hostname
    if host not in hosts and host!=tail:
        host=next((h for h in hosts if ipaddress.ip_address(h) in
                   next(i.network for i in admin_interfaces if str(i.ip)==req.url.hostname)),str(lan.ip))
    try:
        bindings=snapshot()
        sockets=subprocess.check_output(["ss","-Hltnp"],text=True,timeout=5)
    except (OSError,ValueError,subprocess.SubprocessError):
        raise HTTPException(503,"Không đọc được các cổng đang hoạt động.") from None
    active={line.split()[3].replace("%tailscale0","") for line in sockets.splitlines() if f"pid={pid}," in line}
    policy=read_policy()
    result={"host":host,"ipv4":[],"ipv6":[],"auth":policy["auth"],
            "users":list(policy["users"]) if policy["auth"] else []}
    for (addr,port),(_,src) in bindings.items():
        if allowed is not None and port not in allowed: continue
        if addr==host and f"{addr}:{port}" in active:
            result["ipv6" if ":" in src else "ipv4"].append(port)
    return result

if __name__=="__main__":
    import socket,uvicorn
    from contextlib import ExitStack
    with ExitStack() as stack:
        sockets=[]
        for host in sorted(admin_hosts):
            sock=stack.enter_context(socket.socket(socket.AF_INET,socket.SOCK_STREAM))
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            # Linux IP_FREEBIND: LAN DHCP or Tailscale may start after the dashboard.
            sock.setsockopt(socket.IPPROTO_IP,getattr(socket,"IP_FREEBIND",15),1)
            sock.bind((host,8085))
            sockets.append(sock)
        uvicorn.Server(uvicorn.Config(app,proxy_headers=False)).run(sockets=sockets)
