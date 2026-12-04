from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings

client = TestClient(main.app)


def test_erreur_au_format_rfc7807():
    r = client.get("/route-inexistante")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["status"] == 404


def test_ready_503_si_postgres_injoignable(monkeypatch):
    monkeypatch.setattr(main, "settings", Settings(database_url="host=127.0.0.1 port=1 dbname=x user=x"))
    r = client.get("/health/ready")
    assert r.status_code == 503


def test_guard_configure_avec_jwks_et_issuer():
    assert main.guard is not None
