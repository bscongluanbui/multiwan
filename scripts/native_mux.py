"""LAN HTTP and SOCKS5 CONNECT; one kernel-bound source per configured port."""
import asyncio as a
import base64, crypt, hmac, ipaddress, json, os, socket, subprocess, time
from collections import Counter, OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit
import h11
import native_performance as perf

cfg=perf.load()
counts=Counter()
rejected=0

DNS_TTL=60.0
DNS_MAX=2048
dns_cache=OrderedDict()
_policy_cache={"mtime":None,"data":None,"nets":()}

class FairRate:
    """Byte deficit round robin: one queue per PPP device, not per IP."""
    def __init__(self,key):
        self.key=key
        self.queues={}
        self.ring=deque()
        self.credit=0
        self.last=time.monotonic()
        self.timer=None
        self.sent=0

    async def take(self,dev,size):
        if not self.ring:
            now=time.monotonic()
            rate=cfg[self.key]*125000*(100-cfg["reserve"])/100
            self.credit=min(max(65536,rate*.02),self.credit+(now-self.last)*rate)
            self.last=now
            if self.credit>=size:
                self.credit-=size
                return
        loop=a.get_running_loop()
        future=loop.create_future()
        if dev not in self.queues:
            self.queues[dev]=deque()
            self.ring.append(dev)
        self.queues[dev].append([size,future])
        if self.timer is None: self.pump()
        await future

    def pump(self):
        self.timer=None
        now=time.monotonic()
        rate=cfg[self.key]*125000*(100-cfg["reserve"])/100
        self.credit=min(max(65536,rate*.02),self.credit+(now-self.last)*rate)
        self.last=now
        while self.ring:
            dev=self.ring[0]
            q=self.queues[dev]
            size,waiter=q[0]
            quantum=min(size,32768)
            if waiter.done():
                q.popleft()
            elif self.credit<quantum:
                self.timer=a.get_running_loop().call_later(max(.002,(quantum-self.credit)/rate),self.pump)
                return
            else:
                self.credit-=quantum
                q[0][0]-=quantum
                if not q[0][0]:
                    q.popleft()
                    waiter.set_result(None)
            self.ring.popleft()
            if q: self.ring.append(dev)
            else: del self.queues[dev]

up=FairRate("upload")
down=FairRate("download")
from native_settings import base, profiles, load, span

hosts = ("192.168.31.93", "192.168.1.5")
lan = tuple(ipaddress.ip_network(h+"/24", strict=False) for h in hosts)
tail=perf.tail_host()
tail_net=ipaddress.ip_network("100.64.0.0/10")
live = {}

def allowed_peer(peer,local):
    if tail and local==tail:
        return peer in tail_net
    return local in hosts and any(peer in net for net in lan)

def load_policy():
    p=base/"access.json"
    mtime=p.stat().st_mtime_ns
    if _policy_cache["mtime"]!=mtime:
        data=json.loads(p.read_text())
        _policy_cache["data"]=data
        _policy_cache["nets"]=tuple(ipaddress.ip_network(x) for x in data["ips"])
        _policy_cache["mtime"]=mtime
    return _policy_cache["data"],_policy_cache["nets"]

async def listen(key,link):
    callback=lambda r,w:client(r,w,link)
    if key[0]!=tail:
        return await a.start_server(callback,*key)
    sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,b"tailscale0\0")
        sock.bind(key)
        sock.setblocking(False)
        return await a.start_server(callback,sock=sock)
    except BaseException:
        sock.close()
        raise

def read(name):
    return json.loads((base/name).read_text())

def snapshot():
    active=set(subprocess.check_output(
        ["nmcli","-t","-f","NAME,DEVICE,STATE","con","show","--active"],
        text=True,timeout=5).splitlines())
    raw = json.loads(subprocess.check_output(["ip","-j","addr"],timeout=4))
    up_ppp = {x["ifname"]:x["ifindex"] for x in raw if x.get("ifname","").startswith("ppp") and "UP" in x.get("flags",()) and "POINTOPOINT" in x.get("flags",())}
    addresses = {x["ifname"]:[y["local"] for y in x.get("addr_info",())
        if y["scope"]=="global" and not y.get("tentative") and not y.get("dadfailed")
        and not y.get("deprecated") and y.get("preferred_life_time",1)]
        for x in raw if "ifname" in x}
    boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    result={}
    for i,row in enumerate(load()):
        if not row: continue
        dev=f"ppp{i}"
        if dev not in up_ppp or f"{profiles[i]}:{dev}:activated" not in active: continue
        ips=addresses.get(dev,[])
        for ip in ips:
            if ":" not in ip:
                result[span(row["ipv4"],1)[0]]=(dev,ip)
                break
        if not row["count"]: continue
        try: rec=read("ipv6-session"+(f"-{i+1}" if i else "")+".json")
        except (OSError,ValueError): continue
        addrs=rec.get("addresses") if isinstance(rec,dict) else None
        if not isinstance(addrs,list) or not addrs: continue
        session=rec.get("session")
        if not isinstance(session,list) or session[:2]!=[boot,up_ppp[dev]]: continue
        start=span(row["ipv6"],row["count"])[0]
        for n,ip in enumerate(addrs[:row["count"]]):
            if ip in ips and ":" in ip: result[start+n]=(dev,ip)
    wanted={(h,p):v for p,v in result.items() for h in hosts
            if any(h in ips for ips in addresses.values())}

    if tail and tail in addresses.get("tailscale0",[]):
        wanted.update({(tail,p):v for p,v in result.items()})
    return wanted

async def resolve(family,host,port):
    try:
        ip=ipaddress.ip_address(host)
    except ValueError:
        ip=None
    if ip is not None:
        if (ip.version==6)!=(family==socket.AF_INET6) or not ip.is_global or ip.is_multicast or getattr(ip,"ipv4_mapped",None):
            raise ConnectionError()
        return [(str(ip),port)]
    now=time.monotonic()
    ckey=(family,host.lower())
    entry=dns_cache.get(ckey)
    if entry is not None:
        if entry[0]>now:
            dns_cache.move_to_end(ckey)
            return [(addr,port) for addr in entry[1]]
        dns_cache.pop(ckey,None)
    loop=a.get_running_loop()
    async with a.timeout(cfg["timeout_dns"]):
        targets=await loop.getaddrinfo(host,port,family=family,type=socket.SOCK_STREAM)
    seen=set()
    ips=[]
    for _,_,_,_,dst in targets:
        addr=dst[0]
        if addr in seen: continue
        ip=ipaddress.ip_address(addr)
        if not ip.is_global or ip.is_multicast or getattr(ip,"ipv4_mapped",None): continue
        seen.add(addr)
        ips.append(addr)
    if not ips:
        raise ConnectionError()
    dns_cache[ckey]=(time.monotonic()+DNS_TTL,tuple(ips))
    dns_cache.move_to_end(ckey)
    while len(dns_cache)>DNS_MAX:
        dns_cache.popitem(last=False)
    return [(addr,port) for addr in ips]

async def dial(dev,src,host,port):
    family=socket.AF_INET6 if ":" in src else socket.AF_INET
    loop=a.get_running_loop()
    targets=await resolve(family,host,port)
    deadline=loop.time()+cfg["timeout_connect"]
    n_targets=len(targets)
    for idx,dst in enumerate(targets):
        rem=deadline-loop.time()
        if rem<=0: break
        step=min(rem,max(3.0,min(4.0,rem/(n_targets-idx)))) if idx<n_targets-1 else rem
        s=socket.socket(family,socket.SOCK_STREAM)
        try:
            s.setblocking(False)
            s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            s.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,dev.encode()+b"\0")
            s.bind((src,0))
            async with a.timeout(step):
                await loop.sock_connect(s,dst)
                return await a.open_connection(sock=s)
        except (OSError,TimeoutError):
            s.close()
        except BaseException:
            s.close()
            raise
    raise ConnectionError()

async def valid(policy,user,password):
    digest=policy["users"].get(user)
    return digest and hmac.compare_digest(await a.to_thread(crypt.crypt,password,digest),digest)

async def pipe(r,w,dev,rate,idle):
    loop=a.get_running_loop()
    while data:=await r.read(65536):
        idle.reschedule(loop.time()+cfg["timeout_idle"])
        await rate.take(dev,len(data))
        w.write(data)
        await w.drain()
        idle.reschedule(loop.time()+cfg["timeout_idle"])
        rate.sent+=len(data)
    if w.can_write_eof():
        try:
            w.write_eof()
        except OSError:
            pass

async def client(r,w,link):
    global rejected
    peer=w.get_extra_info("peername")
    local=w.get_extra_info("sockname")
    if not peer or not local:
        w.close()
        return
    keys={"total":"all","wan":link[0],"client":peer[0],"max_connections":local[1]}
    if any(counts[(k,v)]>=cfg[k] for k,v in keys.items()):
        rejected+=1
        w.close()
        return
    counts.update(keys.items())
    try:
        await session(r,w,link)
    finally:
        for pair in keys.items():
            counts[pair]-=1
            if not counts[pair]: del counts[pair]

async def session(r,w,link):
    out=None
    socks=None
    connected=False
    take=r.readexactly
    sock=w.get_extra_info("socket")
    if sock is not None:
        with suppress(OSError):
            sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
    async def field():
        return (await take((await take(1))[0])).decode()
    try:
        async with a.timeout(20):
            peer=ipaddress.ip_address(w.get_extra_info("peername")[0])
            if not allowed_peer(peer,w.get_extra_info("sockname")[0]): return
            policy,nets=load_policy()
            if policy["restrict"] and not any(peer in net for net in nets): return
            first=await take(1)
            socks=first==b"\x05"
            request=b""
            if socks:
                methods=await take((await take(1))[0])
                method=2 if policy["auth"] else 0
                if method not in methods:
                    w.write(b"\x05\xff"); return
                w.write(bytes([5,method]))
                if method:
                    if await take(1)!=b"\x01" or not await valid(policy,await field(),await field()):
                        w.write(b"\x01\x01"); return
                    w.write(b"\x01\x00")
                if await take(3)!=b"\x05\x01\x00": raise ValueError()
                kind=(await take(1))[0]
                if kind==3: host=await field()
                elif kind in (1,4): host=str(ipaddress.ip_address(await take(4 if kind==1 else 16)))
                else: raise ValueError()
                port=int.from_bytes(await take(2),"big")
            else:
                parser=h11.Connection(h11.SERVER)
                parser.receive_data(first+await r.readuntil(b"\r\n\r\n"))
                req=parser.next_event()
                headers=dict(req.headers)
                if policy["auth"]:
                    token=headers.get(b"proxy-authorization",b"")
                    ok=False
                    if token.lower().startswith(b"basic "):
                        u,p=base64.b64decode(token[6:],validate=True).decode().split(":",1)
                        ok=await valid(policy,u,p)
                    if not ok:
                        w.write(b'HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm="MultiWAN"\r\nContent-Length: 0\r\n\r\n'); return
                tunnel=req.method==b"CONNECT"
                url=urlsplit(("//" if tunnel else "")+req.target.decode("ascii"))
                host,port=url.hostname,url.port or (443 if tunnel else 80)
                if not tunnel:
                    if url.scheme!="http" or b"transfer-encoding" in headers: raise ValueError()
                    path=(url.path or "/")+("?"+url.query if url.query else "")
                    clean=[(k,v) for k,v in req.headers if not k.startswith(b"proxy-") and k!=b"connection"]
                    request=h11.Connection(h11.CLIENT).send(h11.Request(method=req.method,target=path.encode(),headers=clean+[(b"connection",b"close")]))
            if not host or not 1 <= port <= 65535: raise ValueError()
        remote,out=await dial(*link,host,port)
        connected=True
        if socks: w.write(bytes([5,0,0,1])+bytes(6))
        elif request:
            await up.take(link[0],len(request))
            out.write(request)
        else: w.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        async with a.timeout(cfg["timeout_idle"]) as idle:
            async with a.TaskGroup() as group:
                group.create_task(pipe(r,out,link[0],up,idle))
                group.create_task(pipe(remote,w,link[0],down,idle))
    except Exception:
        if not connected and socks is not None:
            w.write(bytes([5,4,0,1])+bytes(6) if socks else b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
    finally:
        if out: out.close()
        w.close()

async def monitor():
    global cfg
    path=Path("/run/user")/str(os.getuid())/"mw-performance.json"
    last=time.monotonic()
    prev=[0,0]
    last_mtime=None
    while True:
        await a.sleep(3)
        try:
            perf_mtime=perf.path.stat().st_mtime_ns if perf.path.exists() else None
            if perf_mtime!=last_mtime:
                new=perf.load()
                perf.validate(new)
                cfg=new
                last_mtime=perf_mtime
            now=time.monotonic()
            sent=[down.sent,up.sent]
            speeds=[round((v-u)*8e-6/(now-last),2) for u,v in zip(prev,sent)]
            prev,last=sent,now
            perf.atomic(path,json.dumps(dict(time=time.time(),config=cfg,speed=speeds,
                active=counts[("total","all")],rejected=rejected,listeners=len(live),
                by_wan={v:n for (k,v),n in counts.items() if k=="wan"})))
        except (OSError,ValueError,TypeError) as exc:
            print(type(exc).__name__,flush=True)

async def main():
    a.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=32,thread_name_prefix="mux"))
    monitor_task=a.create_task(monitor())
    failures=0
    while True:
        try:
            wanted=await a.to_thread(snapshot)
            failures=0
        except Exception as e:
            print(type(e).__name__,flush=True)
            failures+=1
            if failures==1:
                await a.sleep(10)
                continue
            wanted={}  # stop accepting stale bindings until discovery recovers
        for key,(link,srv) in list(live.items()):
            if wanted.get(key)!=link:
                srv.close()
                del live[key]
        for key,link in wanted.items():
            if key not in live:
                try:
                    srv=await listen(key,link)
                    live[key]=(link,srv)
                except OSError as e: print(key,e.errno,flush=True)
        await a.sleep(10)

if __name__=="__main__": a.run(main())
