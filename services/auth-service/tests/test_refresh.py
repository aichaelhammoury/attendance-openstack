"""Tests de /refresh (rotation, réutilisation) et /logout, avec le stockage en mémoire."""

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.keystone import Identity
from app.main import app, get_http_client
from app.refresh_store import InMemoryRefreshStore, InvalidRefreshToken, RefreshTokenReused, get_refresh_store
from tests.test_keystone import fake_keystone

SETTINGS = Settings(keystone_url="http://keystone.test/v3")
PROF = Identity(id="u-1", username="prof-test", email=None, keystone_roles=[], roles=["teacher"])


@pytest.fixture
def client():
    """Client de test : faux Keystone et stockage en mémoire tout neuf pour chaque test."""

    async def fake_http():
        async with httpx.AsyncClient(transport=fake_keystone()) as http:
            yield http

    store = InMemoryRefreshStore()
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_http_client] = fake_http
    app.dependency_overrides[get_refresh_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(client: TestClient) -> dict:
    response = client.post("/api/auth/login", json={"username": "prof-test", "password": "secret"})
    assert response.status_code == 200
    return response.json()


def refresh(client: TestClient, token: str) -> httpx.Response:
    return client.post("/api/auth/refresh", json={"refresh_token": token})


def test_refresh_donne_de_nouveaux_jetons(client):
    first = login(client)
    response = refresh(client, first["refresh_token"])
    assert response.status_code == 200
    second = response.json()
    assert second["refresh_token"] != first["refresh_token"]  # rotation
    assert second["user"]["roles"] == ["teacher"]
    claims = jwt.decode(second["access_token"], options={"verify_signature": False})
    assert claims["sub"] == "u-1"


def test_ancien_jeton_refuse_apres_rotation(client):
    first = login(client)
    second = refresh(client, first["refresh_token"]).json()
    reused = refresh(client, first["refresh_token"])
    assert reused.status_code == 401
    assert reused.json()["type"].endswith("refresh-token-reused")
    # Par sécurité, le jeton obtenu juste avant est aussi révoqué (vol probable)
    assert refresh(client, second["refresh_token"]).status_code == 401


def logout(client: TestClient, tokens: dict, refresh_token: str) -> httpx.Response:
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}  # le JWT est exigé (contrat T04)
    return client.post("/api/auth/logout", json={"refresh_token": refresh_token}, headers=headers)


def test_logout_puis_refresh_refuse(client):
    tokens = login(client)
    assert logout(client, tokens, tokens["refresh_token"]).status_code == 204
    assert refresh(client, tokens["refresh_token"]).status_code == 401


def test_logout_jeton_inconnu_204(client):
    assert logout(client, login(client), "inconnu").status_code == 204


def test_logout_sans_jwt_401(client):
    tokens = login(client)
    response = client.post("/api/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 401


def test_jeton_inconnu_401(client):
    response = refresh(client, "inconnu")
    assert response.status_code == 401
    assert response.json()["type"].endswith("invalid-refresh-token")


def test_jeton_expire():
    store = InMemoryRefreshStore()
    token = store.create(PROF, ttl=-1)  # déjà expiré
    with pytest.raises(InvalidRefreshToken):
        store.rotate(token, ttl=60)


def test_reutilisation_ferme_toutes_les_sessions():
    store = InMemoryRefreshStore()
    phone = store.create(PROF, ttl=60)
    laptop = store.create(PROF, ttl=60)
    _, new_phone = store.rotate(phone, ttl=60)
    with pytest.raises(RefreshTokenReused):
        store.rotate(phone, ttl=60)
    for token in (laptop, new_phone):
        with pytest.raises(InvalidRefreshToken):
            store.rotate(token, ttl=60)
