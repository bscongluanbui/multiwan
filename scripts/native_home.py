"""Only accept HTTPS through the main router or check gateway reachability."""
import json, subprocess as sp, time
from pathlib import Path

PATHS=(("eth0","192.168.1.1"),("eth1","192.168.1.1"))
PROBE_MODE="https"

def probe():
    for dev,gw in PATHS:
        if PROBE_MODE=="link":
            try:
                if Path(f"/sys/class/net/{dev}/carrier").read_text().strip()!="1":
                    continue
                routes=json.loads(sp.check_output(["ip","-j","-4","route","get",gw,"oif",dev],
                                                  timeout=2,stderr=sp.DEVNULL))
                if not routes or routes[0].get("dev")!=dev:
                    continue
                if sp.run(["ping","-c","1","-W","2","-I",dev,gw],
                          stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=4).returncode==0:
                    return dev
            except (OSError,sp.SubprocessError,ValueError): pass
            continue
        for ip in ("1.1.1.1","8.8.8.8"):
            try:
                routes=json.loads(sp.check_output(["ip","-j","-4","route","get",ip,"oif",dev],
                                                  timeout=2,stderr=sp.DEVNULL))
                if not routes or routes[0].get("dev")!=dev or routes[0].get("gateway")!=gw:
                    continue
                code=sp.check_output(["curl","-q","--noproxy","*","-4","--interface","if!"+dev,
                    "--max-time","4","-s","-o","/dev/null","-w","%{http_code}","https://"+ip+"/"],
                    timeout=5,text=True)
                if code in ("200","301","302","307","308"): return dev
            except (OSError,sp.SubprocessError,ValueError): pass
    return ""

if __name__=="__main__":
    while not probe():
        time.sleep(5)
