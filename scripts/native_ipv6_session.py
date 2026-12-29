"""Add session-only IPv6 addresses to the active PPP link and test each source."""
import ipaddress, json, secrets, socket, ssl, subprocess, sys, time
from pathlib import Path

dev = "ppp0"
state = Path.home()/".local/share/multiwan-lab/ipv6-session.json"
def ip(*args):
    return json.loads(subprocess.check_output(["ip","-j","-6",*args]))
def link():
    return ip("addr","show","dev",dev,"scope","global")[0]
def change(op,addr,*args):
    subprocess.run(["sudo","-n","ip","-6","addr",op,addr+"/128","dev",dev,*args],check=True)
def save():
    tmp=state.with_suffix(".tmp")
    tmp.write_text(json.dumps(record,indent=2))
    tmp.replace(state)
def probe(addr):
    with socket.socket(socket.AF_INET6,socket.SOCK_STREAM) as s:
        s.settimeout(5)
        s.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,dev.encode()+b"\0")
        s.bind((addr,0))
        s.connect((target,443))
        with ctx.wrap_socket(s,server_hostname=host) as tls:
            tls.sendall(b"GET /cdn-cgi/trace HTTP/1.0\r\nHost: www.cloudflare.com\r\nConnection: close\r\n\r\n")
            data=tls.makefile("rb").read(16384)
            return b" 200 " in data.splitlines()[0] and ("ip="+addr).encode() in data.splitlines()

if __name__=="__main__":
    info=link()
    assertion=next(a for a in info["addr_info"] if a.get("dynamic") and a["prefixlen"]==64 and not a.get("temporary") and ipaddress.ip_address(a["local"]).is_global)
    prefix=ipaddress.ip_interface(assertion["local"]+"/64").network
    key=[Path("/proc/sys/kernel/random/boot_id").read_text().strip(),info["ifindex"],str(prefix)]
    record=json.loads(state.read_text()) if state.exists() else {}
    if record.get("session")!=key:
        record={"session":key,"addresses":[],"verified":[]}
    existing={a["local"] for a in info["addr_info"] if a.get("local")}
    if sys.argv[1:]==["remove"]:
        for addr in record["addresses"]:
            if addr in existing and ipaddress.ip_address(addr) in prefix:
                change("del",addr)
        print("Removed session aliases")
        sys.exit()
    if sys.argv[1:]!=["apply"]: sys.exit("apply or remove")
    if not any(r["dst"]=="default" for r in ip("route","show","dev",dev)): sys.exit("No PPP default")
    host="www.cloudflare.com"
    target=socket.getaddrinfo(host,443,socket.AF_INET6,socket.SOCK_STREAM)[0][4][0]
    ctx=ssl.create_default_context()
    while len(record["addresses"])<30:
        addr=str(prefix.network_address+secrets.randbits(63)+256)
        if addr not in existing and addr not in record["addresses"]: record["addresses"].append(addr)
    record["verified"]=[]
    save()
    for n,addr in enumerate(record["addresses"]):
        if link()["ifindex"]!=key[1]: sys.exit("PPP changed")
        if addr not in existing:
            change("add",addr,"noprefixroute","valid_lft",str(assertion["valid_life_time"]),"preferred_lft",str(assertion["preferred_life_time"]))
        if n==0: time.sleep(1)
        try:
            ok=probe(addr)
        except OSError as e:
            print(n+1,type(e).__name__,e.errno,flush=True)
            ok=False
        if ok: record["verified"].append(addr)
        save()
        if n==0 and not ok: sys.exit("First probe failed")
        time.sleep(.25)
    print("Verified",len(record["verified"]),"of 30")
    sys.exit(int(len(record["verified"])!=30))
