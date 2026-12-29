from fastapi.testclient import TestClient

from app.main import create_app


def test_liveness():
    with TestClient(create_app()) as client:
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert client.post("/healthz").status_code == 405
