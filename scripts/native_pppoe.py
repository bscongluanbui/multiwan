"""Encrypted, versioned PPPoE overrides. Legacy ppp.home is read-only."""
import json, re, sqlite3, tempfile, os, fcntl, secrets
from pathlib import Path
from cryptography.fernet import Fernet

root=Path.home()/".local/share/multiwan-lab"
keyfile=Path.home()/".config/multiwan-lab/vault.key"
default="ppp.home"

def deleted_marker():
    return root/"ppp.home.deleted"

def location(ref):
    if ref!=default and not re.fullmatch("isp-[a-f0-9]{16}",ref):
        raise ValueError("Hồ sơ không hợp lệ.")
    return root/(ref+".enc")

def exists(ref):
    if ref==default:
        return location(default).exists() or not deleted_marker().exists()
    try:
        return location(ref).exists()
    except ValueError:
        return False

def read(ref):
    path=location(ref)
    cipher=Fernet(keyfile.read_bytes())
    if path.exists():
        return json.loads(cipher.decrypt(path.read_bytes()))
    if ref!=default or deleted_marker().exists():
        raise ValueError("Không tìm thấy hồ sơ.")
    with sqlite3.connect(f"file:{root}/state/simulation.sqlite?mode=ro",uri=True) as db:
        def get(k):
            row=db.execute("SELECT ciphertext FROM vault WHERE ref=?",(k,)).fetchone()
            if not row: raise ValueError("Thiếu hồ sơ chính.")
            return cipher.decrypt(row[0]).decode()
        return dict(name=default,user=get("user:"+ref),password=get(ref),service="",mtu=0)

def catalog():
    result=[]
    refs=([default] if exists(default) else [])+sorted(p.stem for p in root.glob("isp-*.enc"))
    for ref in refs:
        if ref==default and not location(ref).exists():
            result.append(dict(ref=ref,name=default,service="",mtu=0,hint="Hồ sơ chính"))
            continue
        item=read(ref)
        result.append(dict(ref=ref,name=item["name"],service=item["service"],mtu=item["mtu"],
                           hint=item["user"][:2]+"•••" if len(item["user"])>3 else "•••"))
    return result

def default_ref():
    if location(default).exists():
        return default
    refs=sorted(p.stem for p in root.glob("isp-*.enc"))
    if refs:
        return refs[0]
    return default if exists(default) else ""

def store(ref,name,user,password,service,mtu):
    with (root/"settings.lock").open("a") as slock, (root/"pppoe.lock").open("a") as lock:
        fcntl.flock(slock,fcntl.LOCK_EX)
        fcntl.flock(lock,fcntl.LOCK_EX)
        was_new=not ref
        if not ref:
            old={}
            ref="isp-"+secrets.token_hex(8)
        elif ref==default and not location(ref).exists():
            if deleted_marker().exists():
                old={}
            else:
                try: old=read(ref)
                except ValueError: old={}
        else:
            old=read(ref)
        name=name.strip()
        if not name or any(r["name"].casefold()==name.casefold() and r["ref"]!=ref for r in catalog()):
            raise ValueError("Tên trống hoặc trùng hồ sơ khác.")
        if user and user!=old.get("user") and not password:
            raise ValueError("Nhập mật khẩu khi đổi tài khoản.")
        user=user or old.get("user","")
        password=password or old.get("password","")
        if not user or not password or any(ord(c)<32 for c in user+password+service+name):
            raise ValueError("Thiếu tài khoản, mật khẩu hoặc ký tự không hợp lệ.")
        if mtu and not 1280<=mtu<=1492:
            raise ValueError("MTU phải bằng 0 hoặc từ 1280 đến 1492.")
        payload=json.dumps(dict(name=name,user=user,password=password,service=service,mtu=mtu)).encode()
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as f:
            f.write(Fernet(keyfile.read_bytes()).encrypt(payload))
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name,location(ref))
        if ref==default:
            deleted_marker().unlink(missing_ok=True)
        if was_new and default_ref()==ref:
            cfg=root/"wan-settings.json"
            if cfg.exists():
                rows=json.loads(cfg.read_text())
                changed=False
                has_def_file=location(default).exists()
                for row in rows:
                    if not row: continue
                    if row.get("ref")=="" or ("ref" not in row and not has_def_file):
                        row["ref"]=ref
                        changed=True
                if changed:
                    with tempfile.NamedTemporaryFile(mode="w",dir=root,delete=False) as tf:
                        json.dump(rows,tf,indent=2)
                        tf.flush()
                        os.fsync(tf.fileno())
                    os.chmod(tf.name,0o600)
                    os.replace(tf.name,cfg)
        if hasattr(os,"O_DIRECTORY"):
            fd=os.open(root,os.O_DIRECTORY)
            try: os.fsync(fd)
            finally: os.close(fd)
        return ref

def remove(ref):
    path=location(ref)
    with (root/"settings.lock").open("a") as slock, (root/"pppoe.lock").open("a") as plock:
        fcntl.flock(slock,fcntl.LOCK_EX)
        fcntl.flock(plock,fcntl.LOCK_EX)
        if not exists(ref):
            raise FileNotFoundError("Không tìm thấy hồ sơ.")
        if ref==default:
            path.unlink(missing_ok=True)
            dbfile=root/"state/simulation.sqlite"
            if dbfile.exists():
                with sqlite3.connect(dbfile,timeout=5) as db:
                    db.execute("DELETE FROM vault WHERE ref IN (?, ?)",(default,"user:"+default))
            marker=deleted_marker()
            with tempfile.NamedTemporaryFile(mode="w",dir=root,delete=False) as mf:
                mf.write("1\n")
                mf.flush()
                os.fsync(mf.fileno())
            os.chmod(mf.name,0o600)
            os.replace(mf.name,marker)
        else:
            path.unlink()
        cfg=root/"wan-settings.json"
        if cfg.exists():
            rows=json.loads(cfg.read_text())
            changed=False
            for row in rows:
                if not row: continue
                if row.get("ref")==ref or (ref==default and "ref" not in row):
                    row["ref"]=""
                    changed=True
            if changed:
                with tempfile.NamedTemporaryFile(mode="w",dir=root,delete=False) as tf:
                    json.dump(rows,tf,indent=2)
                    tf.flush()
                    os.fsync(tf.fileno())
                os.chmod(tf.name,0o600)
                os.replace(tf.name,cfg)
        if hasattr(os,"O_DIRECTORY"):
            fd=os.open(root,os.O_DIRECTORY)
            try: os.fsync(fd)
            finally: os.close(fd)
