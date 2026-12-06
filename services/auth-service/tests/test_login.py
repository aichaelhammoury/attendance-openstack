"""Tests de POST /api/auth/login et de la clé publique, avec un faux Keystone."""

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app, get_http_client
from tests.test_keystone import fake_keystone

SETTINGS = Settings(keystone_url="http://keystone.test/v3")


@pytest.fixture
def make_client():
    """Fabrique un client de test branché sur un faux Keystone donné."""

    def build(transport: httpx.MockTransport) -> TestClient:
        async def fake_http():
            async with httpx.AsyncClient(transport=transport) as client:
                yield client

        app.dependency_overrides[get_settings] = lambda: SETTINGS
        app.dependency_overrides[get_http_client] = fake_http
        return TestClient(app)

    yield build
    app.dependency_overrides.clear()


def login(client: TestClient, password: str = "secret") -> httpx.Response:
    return client.post("/api/auth/login", json={"username": "prof-test", "password": password})


def test_login_valide_renvoie_un_jwt_signe(make_client):
    client = make_client(fake_keystone(roles=("teacher",)))
    response = login(client)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 900
    assert body["refresh_token"]
    assert body["user"] == {
        "id": "u-1",
        "username": "prof-test",
        "name": "prof-test",
        "email": "prof@exemple.test",
        "roles": ["teacher"],
    }

    # Le jeton se vérifie avec la clé publique publiée, comme le feront les autres services
    jwk = client.get("/api/auth/.well-known/jwks.json").json()["keys"][0]
    assert jwt.get_unverified_header(body["access_token"])["kid"] == jwk["kid"]
    claims = jwt.decode(body["access_token"], jwt.PyJWK(jwk).key, algorithms=["RS256"])
    assert claims["sub"] == "u-1"
    assert claims["roles"] == ["teacher"]
    assert claims["exp"] - claims["iat"] == 900


def test_mauvais_mot_de_passe_401(make_client):
    response = login(make_client(fake_keystone()), password="faux")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 401


def test_aucun_role_403(make_client):
    response = login(make_client(fake_keystone(roles=("member",))))
    assert response.status_code == 403


def test_keystone_en_panne_503(make_client):
    def down(request):
        raise httpx.ConnectError("connexion refusée")

    response = login(make_client(httpx.MockTransport(down)))
    assert response.status_code == 503


def test_corps_invalide_400(make_client):
    client = make_client(fake_keystone())
    response = client.post("/api/auth/login", json={"username": "prof-test", "password": ""})
    assert response.status_code == 400
    assert response.json()["errors"][0]["field"] == "password"


def test_compte_de_service_sans_refresh_token(make_client):
    response = login(make_client(fake_keystone(roles=("swift-service",))))
    assert response.status_code == 200
    assert response.json()["user"]["roles"] == ["service"]
    assert "refresh_token" not in response.json()
