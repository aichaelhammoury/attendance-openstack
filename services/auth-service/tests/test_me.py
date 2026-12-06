"""Tests de GET /api/auth/me (profil lu dans le JWT)."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app, get_http_client
from tests.test_keystone import fake_keystone

SETTINGS = Settings(keystone_url="http://keystone.test/v3")


@pytest.fixture
def client():
    async def fake_http():
        async with httpx.AsyncClient(transport=fake_keystone(roles=("teacher",))) as http:
            yield http

    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_http_client] = fake_http
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_me_avec_jwt(client):
    tokens = client.post("/api/auth/login", json={"username": "prof-test", "password": "secret"}).json()
    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert response.status_code == 200
    assert response.json()["id"] == "u-1"
    assert response.json()["roles"] == ["teacher"]


def test_me_sans_jwt_401_au_format_rfc7807(client):
    response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["title"] == "Jeton manquant."
