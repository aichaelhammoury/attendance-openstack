"""Tests de la limite de 5 tentatives de connexion par minute et par adresse IP (429)."""

import httpx
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app, get_http_client
from app.rate_limit import RateLimiter
from tests.test_keystone import fake_keystone


class FakeClock:
    """Horloge qu'on avance à la main : pas besoin d'attendre une vraie minute."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_cinq_tentatives_puis_blocage():
    clock = FakeClock()
    limiter = RateLimiter(limit=5, window=60, clock=clock)
    assert all(limiter.hit("1.2.3.4") is None for _ in range(5))
    assert limiter.hit("1.2.3.4") == 60  # 6e tentative : attendre 60 s


def test_une_autre_adresse_n_est_pas_bloquee():
    limiter = RateLimiter(limit=5, window=60, clock=FakeClock())
    for _ in range(5):
        limiter.hit("1.2.3.4")
    assert limiter.hit("5.6.7.8") is None


def test_debloque_apres_une_minute():
    clock = FakeClock()
    limiter = RateLimiter(limit=5, window=60, clock=clock)
    for _ in range(5):
        limiter.hit("1.2.3.4")
    clock.now += 45
    assert limiter.hit("1.2.3.4") == 15  # encore 15 s à attendre
    clock.now += 16
    assert limiter.hit("1.2.3.4") is None


def test_sixieme_connexion_429_avec_retry_after():
    async def fake_http():
        async with httpx.AsyncClient(transport=fake_keystone()) as http:
            yield http

    app.dependency_overrides[get_settings] = lambda: Settings(keystone_url="http://keystone.test/v3")
    app.dependency_overrides[get_http_client] = fake_http
    try:
        client = TestClient(app)
        bad = {"username": "prof-test", "password": "faux"}
        for _ in range(5):
            assert client.post("/api/auth/login", json=bad).status_code == 401
        blocked = client.post("/api/auth/login", json={"username": "prof-test", "password": "secret"})
    finally:
        app.dependency_overrides.clear()
    # Même avec le BON mot de passe, la 6e tentative de la minute est refusée
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0
    assert blocked.headers["content-type"].startswith("application/problem+json")
