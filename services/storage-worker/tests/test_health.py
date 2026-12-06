import os

os.environ["WORKER_ENABLED"] = "0"  # pas de Kafka dans les tests

from fastapi.testclient import TestClient  # noqa: E402

from app.main import SERVICE, app  # noqa: E402


def test_live_et_ready():
    with TestClient(app) as client:
        assert client.get("/health/live").json() == {"status": "ok", "service": SERVICE}
        assert client.get("/health/ready").status_code == 200
