from app.main import SERVICE


def test_live(client):
    r = client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": SERVICE}


def test_ready(client):
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"] == {"postgres": True, "kafka": True, "consumer": True}


def test_not_ready_without_kafka(client, publisher):
    publisher.fail = True
    r = client.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["kafka"] is False
