import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr


def private_file(path, generate):
    if not path.exists():
        with open(path,"wb",opener=lambda p,f: os.open(p,f,0o600)) as out:
            out.write(generate())
    return path.read_bytes()


def init(app, directory):
    keyfile=directory/"vault.key"
    if not keyfile.exists() and app.state.service.db.execute("SELECT 1 FROM vault").fetchone():
        raise RuntimeError("Restore matching vault key before startup")
    app.state.key = Fernet(private_file(keyfile,Fernet.generate_key))
    for row in app.state.service.db.execute("SELECT ciphertext FROM vault"):
        app.state.key.decrypt(row[0])
    app.state.bootstrap = directory/"setup.token"
    if not app.state.service.db.execute("SELECT 1 FROM users").fetchone():
        private_file(app.state.bootstrap, lambda: secrets.token_urlsafe(24).encode())


class Credential(BaseModel, extra="forbid"):
    username: str | None = Field(default=None, max_length=128, pattern=r"^\S+$")
    secret: SecretStr | None = Field(default=None,min_length=8,max_length=128)


def store_credentials(app, db, ref, data):
    if not data.username and not data.secret:
        raise HTTPException(422,"Thiếu tên đăng nhập hoặc mật khẩu mẫu.")
    for key,value in ((ref,data.secret.get_secret_value() if data.secret else None),
                      ("user:"+ref,data.username)):
        if value:
            db.execute("INSERT OR REPLACE INTO vault VALUES(?,?)",
                       (key,app.state.key.encrypt(value.encode())))


def install_security(app, sessions):
    from hashlib import sha256
    from time import monotonic
    from fastapi import Request

    def sid(token):
        return sha256(token.encode()).hexdigest()[:16]

    @app.get("/api/v1/sessions")
    async def active(req: Request):
        return [{"id":sid(k),"name":v[0],"role":v[1],"current":k==req.cookies.get("mw"),
                 "seconds":int(v[2]-monotonic())} for k,v in sessions.items() if v[2]>monotonic()]

    @app.delete("/api/v1/sessions/{identifier}")
    async def revoke(identifier: str):
        for key in list(sessions):
            if sid(key)==identifier:
                del sessions[key]
                return {"ok":True}
        raise HTTPException(404)

    @app.put("/api/v1/secret/{ref}")
    async def secret(ref: str, data: Credential):
        from app.manager import snapshot
        svc = app.state.service
        if ref not in snapshot(svc).settings.refs():
            raise HTTPException(404)
        with svc.db:
            store_credentials(app,svc.db,ref,data)
        return {"stored":True}

    @app.get("/api/v1/secret/{ref}")
    async def read_login(ref: str):
        from app.manager import snapshot
        svc=app.state.service
        if ref not in snapshot(svc).settings.refs():
            raise HTTPException(404)
        row=svc.db.execute("SELECT ciphertext FROM vault WHERE ref=?",("user:"+ref,)).fetchone()
        return {"username":app.state.key.decrypt(row[0]).decode() if row else ""}

    @app.get("/api/v1/secret")
    async def stored():
        return [r[0] for r in app.state.service.db.execute("SELECT ref FROM vault")]
