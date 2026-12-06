from fastapi.testclient import TestClient

from app.main import SERVICE, app, worker_ready

client = TestClient(app)


def test_live():
    r = client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": SERVICE}


def test_ready():
    worker_ready.clear()
    r = client.get("/health/ready")
    assert r.status_code == 503
    worker_ready.set()
    try:
        r = client.get("/health/ready")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"
    finally:
        worker_ready.clear()
