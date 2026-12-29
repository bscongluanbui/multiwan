"""Real NetworkManager PPPoE line; no password in argv or files."""
import os, sqlite3, subprocess as sp, sys, fcntl, json, ipaddress
from pathlib import Path
from cryptography.fernet import Fernet

base = Path.home()/".local/share/multiwan-lab"
# The PPP plugin requests credentials after activation starts. Give NM
# a transient system-owned secret and restore the original profile even
# if activation fails. Only the fixed helper, not the secret, is in argv.
ACTIVATE = """
import dbus, subprocess, sys, json
bus=dbus.SystemBus()
name='org.freedesktop.NetworkManager'
settings=dbus.Interface(bus.get_object(name,'/org/freedesktop/NetworkManager/Settings'),name+'.Settings')
path=settings.GetConnectionByUuid(sys.argv[1])
profile=dbus.Interface(bus.get_object(name,path),name+'.Settings.Connection')
original=profile.GetSettings()
cfg=profile.GetSettings()
p=cfg['pppoe']
parents={'mw-first':'eth1',**{f'mw-{n:02}':f'mwlan{n:02}' for n in range(2,65)}}
if (cfg['connection']['id']!=sys.argv[2] or sys.argv[2] not in parents or p.get('parent')!=parents[sys.argv[2]]
        or p.get('password-flags')!=2 or cfg['connection'].get('autoconnect',True)):
    sys.exit(12)
data=json.load(sys.stdin)
password=data["password"]
p["username"]=dbus.String(data["user"],variant_level=1)
if data["service"]:
    p["service"]=dbus.String(data["service"],variant_level=1)
else:
    p.pop("service",None)
if data["mtu"]:
    if not 1280<=data["mtu"]<=1492: sys.exit(12)
    opts=cfg.setdefault("ppp",dbus.Dictionary({},signature="sv"))
    for k in ("mtu","mru"):
        opts[k]=dbus.UInt32(data["mtu"],variant_level=1)
if not password: sys.exit(12)
p['password-flags']=dbus.UInt32(0,variant_level=1)
p['password']=dbus.String(password,variant_level=1)
profile.UpdateUnsaved(cfg)
try:
    result=subprocess.run(['/usr/bin/nmcli','-w','90','con','up','uuid',sys.argv[1]],
                          stdin=subprocess.DEVNULL,timeout=96)
finally:
    profile.UpdateUnsaved(original)
sys.exit(result.returncode)
"""
def run(*args, data=None):
    r=sp.run(args,input=data,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=110)
    return r.returncode,r.stdout.decode().strip()

def nm(*args):
    rc,out=run("nmcli",*args)
    if rc: raise RuntimeError("NetworkManager")
    return out

profiles=("mw-first",)+tuple(f"mw-{n:02}" for n in range(2,65))

def apply_connection(*args):
    if run("sudo","-n","nmcli","-w","15","con",*args)[0]:
        raise RuntimeError("Provision failed")


def prepare_mac(profile):
    """Activate only the parent MACVLAN, never PPPoE or the physical uplink."""
    if profile==profiles[0]:
        return
    parent=parent_for(profile)
    existing=nm("-g","NAME","con","show").splitlines()
    if existing.count(parent)>1:
        raise RuntimeError("Duplicate parent")
    if parent not in existing:
        if not run("ip","link","show",parent)[0]: raise RuntimeError("Existing device")
        apply_connection("add","type","macvlan","con-name",parent,"ifname",parent,
              "macvlan.parent","eth1","macvlan.mode","bridge","ethernet.cloned-mac-address","stable",
              "ipv4.method","disabled","ipv6.method","disabled","connection.autoconnect","yes")
    if nm("-g","connection.interface-name,macvlan.parent,macvlan.mode","con","show",parent).splitlines()!=[parent,"eth1","2"]:
        raise RuntimeError("Existing profile mismatch")
    if parent+":"+parent not in nm("-t","-f","NAME,DEVICE","con","show","--active").splitlines():
        apply_connection("up","id",parent)


def read_mac(profile):
    import re
    value=Path("/sys/class/net",parent_for(profile),"address").read_text().strip().lower()
    if (not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}",value)
            or value=="00:00:00:00:00:00" or int(value[:2],16)&1):
        raise RuntimeError("Invalid MAC")
    return value


def provision(profile):
    index=profiles.index(profile)
    if not index: return
    prepare_mac(profile)
    parent=parent_for(profile)
    device=f"ppp{index}"
    if profile not in nm("-g","NAME","con","show").splitlines():
        metric=str(750+index)
        apply_connection("add","type","pppoe","ifname",device,"con-name",profile,
              "pppoe.parent",parent,"pppoe.username","pending","pppoe.password-flags","2",
              "connection.autoconnect","no","ipv4.method","auto","ipv6.method","auto",
              "ipv4.ignore-auto-dns","yes","ipv6.ignore-auto-dns","yes","ipv4.may-fail","no",
              "ipv4.route-metric",metric,"ipv6.route-metric",metric)

def parent_for(profile):
    index=profiles.index(profile)
    return "eth1" if index==0 else f"mwlan{index+1:02}"

def network_snapshot():
    active=sp.check_output(["nmcli","-t","-f","NAME,DEVICE,STATE","con","show","--active"],
                           text=True,timeout=5).splitlines()
    raw=sp.check_output(["ip","-j","addr","show","type","ppp"],timeout=4)
    return active,{r["ifname"]:r for r in json.loads(raw) if "ifname" in r}

def status(profile="mw-first",snapshot=None):
    device="ppp"+str(profiles.index(profile))
    active,devices=network_snapshot() if snapshot is None else snapshot
    state=next((v.split(":")[-1] for v in active if v.startswith(profile+":"+device+":")),"offline")
    links=[devices[device]] if device in devices else []
    addresses=[]
    prefixes=[]
    if state=="activated" and len(links)==1:
        for a in links[0]["addr_info"]:
            if a["scope"]=="global" and (a["family"]=="inet" or ipaddress.ip_address(a["local"]).is_global):
                addresses.append(a["local"])
                if (a["family"]=="inet6" and a["prefixlen"]<128
                        and not a.get("deprecated") and not a.get("tentative")):
                    network=str(ipaddress.ip_network((a["local"],a["prefixlen"]),strict=False))
                    if network not in prefixes:
                        prefixes.append(network)
    parent=parent_for(profile)
    try:
        mac=Path("/sys/class/net",parent,"address").read_text().strip()
    except OSError:
        mac=None
    return dict(state=state,addresses=addresses,prefixes=prefixes,device=links[0]["ifname"] if len(links)==1 else None,parent=parent,mac=mac)

def success_file(profile):
    if profile not in profiles:
        raise ValueError("Unknown WAN")
    return base/("last-success-"+profile)

def save_success(profile, stamp):
    dest=success_file(profile)
    tmp=dest.with_suffix(".tmp")
    with tmp.open("w") as f:
        f.write(stamp)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,dest)

def disconnect(profile,delete=False):
    import time, native_settings
    from native_ipv6_manager import session_path
    i=profiles.index(profile)
    parent=parent_for(profile)
    device=f"ppp{i}"
    existing=nm("-g","NAME","con","show").splitlines()
    def checked(name,fields,expected):
        if name not in existing: return None
        if existing.count(name)!=1: raise ValueError("Duplicate profile")
        values=nm("-g","connection.uuid,"+fields,"con","show","id",name).splitlines()
        if values[1:]!=expected: raise ValueError("Profile mismatch")
        return values[0]
    uuid=checked(profile,"connection.interface-name,pppoe.parent,pppoe.password-flags",[device,parent,"2"])
    virtual=None
    if delete and i:
        virtual=checked(parent,"connection.interface-name,macvlan.parent,macvlan.mode",[parent,"eth1","2"])
    def change(op,key):
        return run("sudo","-n","nmcli","-w","25","con",op,"uuid",key)[0]==0
    if status(profile)["state"]!="offline":
        if not uuid or not change("down",uuid): return "DOWN_FAILED"
    for _ in range(40):
        if run("ip","link","show",device)[0] and status(profile)["state"]=="offline": break
        time.sleep(.25)
    else: return "DOWN_FAILED"
    if not delete: return "DOWN"
    # WAN01 uses a shared physical uplink. Retain the original NM template.
    if i:
        for key in (uuid,virtual):
            if key and not change("delete",key): return "DELETE_FAILED"
    elif Path("/etc/systemd/system/mw-lan.service").exists() and run("sudo","-n","systemctl","stop","mw-lan.service")[0]:
        return "DELETE_FAILED"
    for path in (success_file(profile),session_path(i),base/("last-result-"+profile if i else "last-result")):
        path.unlink(missing_ok=True)
    native_settings.remove(i)
    return "DELETED"

def action(cmd,profile="mw-first"):
    device="ppp"+str(profiles.index(profile))
    lock=open(base/"line.lock","a")
    fcntl.flock(lock,fcntl.LOCK_EX)
    if cmd=="up" and os.getenv("MW_RETRY_JOB")=="1":
        timer="mw-retry@"+profile+".timer"
        if run("systemctl","--user","is-active","--quiet",timer)[0]:
            return "CANCELLED"
    import native_settings
    index=profiles.index(profile)
    rows=native_settings.load()
    if index>=len(rows) or rows[index] is None: return "UNKNOWN_WAN"
    if cmd in ("up","reconnect"):
        from native_home import probe
        if not probe(): return "HOME_OFFLINE"
    if cmd in ("stop","reconnect","delete"):
        outcome=disconnect(profile,cmd=="delete")
        if outcome!="DOWN" or cmd!="reconnect": return outcome
        cmd="up"
    if cmd=="up" and index and profile not in nm("-g","NAME","con","show").splitlines():
        try: provision(profile)
        except RuntimeError: return "PROVISION_FAILED"
    fields=nm("-g","connection.interface-name,pppoe.parent,pppoe.password-flags","con","show",profile).splitlines()
    if fields!=[device,parent_for(profile),"2"]: return "PROFILE_MISMATCH"
    s=status(profile)
    if cmd=="up" and s["state"]=="activated": return "ACTIVATED"
    if cmd=="down":
        return "DOWN" if run("sudo","-n","nmcli","con","down",profile)[0]==0 else "DOWN_FAILED"
    if cmd!="up" or s["state"]!="offline" or run("ip","link","show",device)[0]==0: return "BUSY"
    import native_settings, native_pppoe
    row=native_settings.load()[profiles.index(profile)]
    ref=row.get("ref",native_pppoe.default)
    if not ref: return "NO_PPPOE_PROFILE"
    try: credentials=native_pppoe.read(ref)
    except ValueError: return "NO_PPPOE_PROFILE"
    uuid=nm("-g","connection.uuid","con","show",profile)
    rc,_=run("sudo","-n","/usr/bin/python3","-I","-c",ACTIVATE,uuid,profile,data=json.dumps(credentials).encode())
    if rc in (1,12): return "NM_PROFILE_ERROR"
    if rc:
        return "ACTIVATION_FAILED"
    from datetime import datetime, timezone, timedelta
    if index==0 and Path("/etc/systemd/system/mw-lan.service").exists():
        run("sudo","-n","systemctl","start","mw-lan.service")
    save_success(profile,datetime.now(timezone(timedelta(hours=7))).isoformat(timespec="seconds"))
    return "ACTIVATED"

if __name__=="__main__":
    try:
        profile=sys.argv[2] if len(sys.argv)==3 else profiles[0]
        cmd=sys.argv[1]
        if cmd=="mac":
            if profile not in profiles:
                sys.exit(2)
            prepare_mac(profile)
            print(read_mac(profile))
            sys.exit(0)
        if cmd=="manage":
            cmd,profile=profile.split(":",1)
            if cmd not in ("stop","reconnect","delete"): sys.exit(2)
        result=action(cmd,profile)
        if result=="DELETED": sys.exit(0)
        import time
        (base/("last-result" if profile==profiles[0] else "last-result-"+profile)).write_text(time.strftime("%F %T %Z ")+result)
        print(result,status(profile))
        sys.exit(0 if result in ("DOWN","ACTIVATED") else 1)
    except Exception as e:
        print(type(e).__name__)
        sys.exit(2)
