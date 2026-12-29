import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app, create_demo_app


def test_opt_in(monkeypatch):
    monkeypatch.setenv("MULTIWAN_MODE", "production")
    with pytest.raises(RuntimeError):
        create_demo_app()
    assert TestClient(create_app()).get("/api/v1/overview").status_code == 404


def test_demo(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIWAN_MODE", "demo")
    monkeypatch.setenv("MULTIWAN_DEMO_DIR", str(tmp_path))
    headers = {"X-MultiWAN": "demo"}
    root = "/api/v1/"

    def overview():
        return client.get(root + "overview").json()["wans"]

    with TestClient(create_demo_app()) as client:
        assert "MÔ PHỎNG" in client.get("/").text
        assert client.get("/static/demo.js").status_code == 200
        assert client.post(root + "wans", json={"label": "X"}).status_code == 403
        assert overview_login(client, headers)
        initial = overview()
        assert [w["http"] for w in initial] == [31001, 31002]
        assert client.delete(root + "wans/1", headers=headers).status_code == 409
        for action, state in [("stop", "DISABLED"), ("reconnect", "ONLINE")]:
            payload = dict(request_id=str(uuid4()), wan_id=1, action=action)
            response = client.post(root + "jobs", json=payload, headers=headers)
            assert response.status_code == 202
            for _ in range(50):
                rows = overview()
                if not rows[0]["busy"]:
                    break
                time.sleep(.05)
            assert rows[0]["state"] == state
            assert rows[0]["http"] == 31001 and rows[0]["socks"] == 32001
            assert rows[1] == initial[1]
        assert client.post(root + "wans", headers=headers, json={"label": "Demo"}).status_code == 201
    with TestClient(create_demo_app()) as client:
        assert overview_login(client, headers)
        assert len(overview()) == 3
        assert client.delete(root + "wans/3", headers=headers).status_code == 200
        assert overview() == initial



def overview_login(client, headers):
    path = client.app.state.bootstrap
    auth = dict(headers)
    if path.exists():
        auth["X-Setup"] = path.read_text()
    return client.post("/api/v1/login", headers=auth, json={
        "name":"test-admin", "password":"fixture-only-1234"}).status_code == 200


def test_management(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIWAN_MODE", "demo")
    monkeypatch.setenv("MULTIWAN_DEMO_DIR", str(tmp_path))
    headers = {"X-MultiWAN":"demo"}
    with TestClient(create_demo_app(), headers=headers) as c:
        assert c.get("/api/v1/overview").status_code == 401
        assert overview_login(c, headers)
        backup = c.get("/api/v1/backup").json()
        assert "password" not in str(backup)
        backup["settings"]["ipv6"] = True
        p = backup["lines"][0]["profile"]
        p.update(family="Dual", prefix="2001:db8:1::/56", subnet=256)
        assert c.put("/api/v1/config", json=backup).status_code == 422
        p["subnet"] = 3
        assert c.put("/api/v1/config", json=backup).status_code == 200
        assert c.get("/api/v1/backup").json() == backup
        assert c.post("/api/v1/wans",json={"label":"temporary"}).status_code == 201
        assert c.put("/api/v1/config?restore=true", json=backup).status_code == 200
        assert c.get("/api/v1/backup").json() == backup
        backup["lines"][1]["profile"] = p
        assert c.put("/api/v1/config?restore=true", json=backup).status_code == 422
        assert c.get("/api/v1/backup").json()["lines"][1]["profile"]["prefix"] is None
        user = {"name":"viewer","password":"viewer-only-123","role":"viewer"}
        assert c.post("/api/v1/users", json=user).status_code == 200
        c.post("/api/v1/logout")
        assert c.get("/api/v1/backup").status_code == 401
        user.pop("role")
        assert c.post("/api/v1/login",json=user).status_code == 200
        assert c.get("/api/v1/overview").status_code == 200
        assert c.post("/api/v1/wans",json={"label":"denied"}).status_code == 403
        assert c.get("/api/v1/backup").status_code == 403
        assert c.post("/api/v1/password", json={"current":user["password"],
                      "replacement":"fixture-replacement"}).status_code == 200
        assert c.get("/api/v1/overview").status_code == 401
        assert c.post("/api/v1/login",json=user).status_code == 401
        user["password"] = "fixture-replacement"
        assert c.post("/api/v1/login",json=user).status_code == 200
