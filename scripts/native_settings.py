"""Durable WAN port and boot assignments for the unified mw-mux proxy."""
import json, os, re, tempfile, fcntl, subprocess, sys
from pathlib import Path
from native_line import base, profiles, status

path=base/"wan-settings.json"

def defaults():
    legacy=base/"ipv6-count.json"
    first=json.loads(legacy.read_text()) if legacy.exists() else 30
    return [{"boot":True,"count":first if i==0 else 0,
             "ipv4":str(31001+i),"ipv6":str(33001+300*i)} for i in range(4)]

def span(spec, count):
    if not isinstance(spec,str) or not re.fullmatch(r"[0-9]{1,5}(-[0-9]{1,5})?",spec):
        raise ValueError("Nhập cổng hoặc dải dạng 33001-33030.")
    a,sep,b=spec.partition("-")
    start=int(a)
    end=int(b) if sep else start+max(1,count)-1
    if not 1024<=start<=end<=65535 or end-start+1<count:
        raise ValueError("Cổng phải từ 1024 đến 65535 và đủ cho số IP.")
    return start,end

def validate(rows, busy=()):
    if not isinstance(rows,list) or not 4<=len(rows)<=len(profiles):
        raise ValueError("Thiếu cấu hình WAN.")
    names=set()
    reserved=set(busy)|{8085}
    for i,row in enumerate(rows,1):
        if row is None:
            continue
        if not isinstance(row,dict) or set(row)-{"ref","name"}!={"boot","count","ipv4","ipv6"} or type(row["boot"])!=bool:
            raise ValueError("Sai cấu hình WAN.")
        name=row.get("name",f"WAN {i:02}")
        if not isinstance(name,str) or not name.strip() or len(name)>48 or not name.isprintable() or name.casefold() in names:
            raise ValueError("Tên WAN không hợp lệ hoặc đã tồn tại.")
        names.add(name.casefold())
        if "ref" in row:
            import native_pppoe as isp
            ref=row["ref"]
            if not isinstance(ref,str) or (ref and not isp.exists(ref)):
                raise ValueError("Hồ sơ PPPoE không tồn tại.")
        if type(row["count"])!=int or not 0<=row["count"]<=256:
            raise ValueError("Số IPv6 phải từ 0 đến 256.")
        for family,n in [("ipv4",1),("ipv6",row["count"])]:
            a,b=span(row[family],n)
            clash=reserved.intersection(range(a,b+1))
            if clash:
                raise ValueError(f"WAN {i} {family}: cổng {min(clash)} đã dùng hoặc đã dành trước.")
            reserved.update(range(a,b+1))
    return rows

def load():
    return validate(json.loads(path.read_text()) if path.exists() else defaults())

limit_path=base/"wan-limit.json"

def limit():
    return int(limit_path.read_text()) if limit_path.exists() else 16

def set_limit(n):
    with (base/"settings.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not max(1,sum(bool(r) for r in load()))<=n<=len(profiles):
            raise ValueError("Giới hạn phải từ số WAN hiện có đến 64.")
        tmp=limit_path.with_suffix(".tmp")
        tmp.write_text(str(n))
        os.replace(tmp,limit_path)
        return n

def save(rows,index=None,*,add_name=None,prepare=None):
    with (base/"settings.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        current=load()
        if add_name is not None:
            n=current.index(None)+1 if None in current else len(current)+1
            if sum(bool(r) for r in current)>=limit(): raise ValueError("Đã đạt giới hạn WAN.")
            name=add_name.strip() or f"WAN {n:02}"
            new=dict(name=name,boot=False,count=1,ipv4=str(31000+n),ipv6=str(33001+300*(n-1)))
            try:
                import native_pppoe as isp
                ref=isp.default_ref() if hasattr(isp,"default_ref") else ""
                if ref: new["ref"]=ref
            except ImportError:
                pass
            rows=current[:n-1]+[new]+current[n:]
        else:
            if index is not None:
                if not 0<=index<len(current) or current[index] is None: raise ValueError("WAN không tồn tại.")
                rows=current[:index]+[rows]+current[index+1:]
            if len(rows)!=len(current): raise ValueError("Hãy tải lại danh sách WAN.")
            for old,new in zip(current,rows):
                if old is None:
                    if new is not None: raise ValueError("WAN đã xóa.")
                    continue
                if not isinstance(new,dict): raise ValueError("Sai cấu hình WAN.")
                if new.get("ipv4")!=old.get("ipv4"):
                    start,end=span(new.get("ipv4"),1)
                    if start!=end:
                        raise ValueError("Mỗi WAN chỉ nhận một cổng IPv4.")
                if "name" in old: new["name"]=old["name"]
                else: new.pop("name",None)
        sockets=subprocess.check_output(["ss","-H","-ltnp"],text=True)
        pid=subprocess.run(["systemctl","--user","show","mw-mux.service","-p","MainPID","--value"],
                           capture_output=True,text=True,timeout=5).stdout.strip() if (base/"native_mux.py").exists() else ""
        busy={int(line.split()[3].rsplit(":",1)[1]) for line in sockets.splitlines()
              if not pid or f"pid={pid}," not in line}
        if add_name is not None:
            taken=busy|{8085}
            for r in current:
                if not r: continue
                for k,c in (("ipv4",1),("ipv6",r["count"])):
                    lo,hi=span(r[k],c)
                    taken.update(range(lo,hi+1))
            for k in ("ipv4","ipv6"):
                port=next((p for p in range(int(new[k]),65536) if p not in taken),None)
                if not port: raise ValueError("Không còn cổng trống.")
                new[k]=str(port)
                taken.add(port)
        validate(rows,busy)
        import native_performance as perf
        perf.budget(rows,perf.load())
        # Keep the slot reserved until NetworkManager confirms its real MAC.
        # The helper does not acquire line.lock or settings.lock.
        if add_name is not None and prepare is not None:
            mac=prepare(profiles[n-1])
            commit(rows)
            return dict(new,mac=mac)
        commit(rows)
        return new if add_name is not None else None

def remove(index):
    # Preserve slot numbers: PPP interface, port and IPv6 state are indexed by slot.
    with (base/"settings.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        rows=load()
        if not 0<=index<len(rows) or not rows[index]: raise ValueError("WAN không tồn tại.")
        rows[index]=None
        commit(rows)

def commit(rows):
    with tempfile.NamedTemporaryFile(mode="w",dir=base,delete=False) as tmp:
        json.dump(rows,tmp,indent=2)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name,path)
    directory=os.open(base,os.O_DIRECTORY)
    try: os.fsync(directory)
    finally: os.close(directory)

def restore(dry=False):
    for i,row in enumerate(load()):
        name=profiles[i]
        if not row or not row["boot"] or status(name)["state"]!="offline":
            continue
        suffix="@"+name if i else ""
        units=["mw-retry"+suffix+".timer","mw-up"+suffix+".service"]
        print(name,*units)
        if not dry:
            subprocess.run(["systemctl","--user","start","--no-block",*units],check=True)

if __name__=="__main__":
    if sys.argv[1:]==["init"]:
        if not path.exists(): save(defaults())
        load()
    elif sys.argv[1:]==["restore"]: restore()
    elif sys.argv[1:]==["check"]: restore(True)
    else: sys.exit(2)

