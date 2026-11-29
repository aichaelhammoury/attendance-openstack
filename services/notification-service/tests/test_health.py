from fastapi.testclient import TestClient

from app.main import SERVICE, app

client = TestClient(app)


def test_live():
    r = client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": SERVICE}


def test_ready():
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
