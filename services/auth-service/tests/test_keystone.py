"""Tests de l'appel à Keystone, avec un FAUX Keystone (aucun DevStack nécessaire, comme dans la CI)."""

import asyncio
import json

import httpx
import pytest

from app.config import Settings, parse_role_map
from app.keystone import InvalidCredentials, KeystoneUnavailable, NoProjectRole, authenticate, map_roles

SETTINGS = Settings(keystone_url="http://keystone.test/v3")


def fake_keystone(roles=("teacher",), password="secret", email="prof@exemple.test"):
    """Imite POST /v3/auth/tokens et GET /v3/users/{id}."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"user": {"id": "u-1", "email": email}})
        body = json.loads(request.content)
        if body["auth"]["identity"]["password"]["user"]["password"] != password:
            return httpx.Response(401, json={"error": {"code": 401}})
        scoped = "scope" in body["auth"]
        if scoped and not roles:
            return httpx.Response(401, json={"error": {"code": 401}})  # aucun rôle sur le projet
        token_roles = [{"name": r} for r in roles] if scoped else []
        token = {"user": {"id": "u-1", "name": "prof-test"}, "roles": token_roles}
        return httpx.Response(201, headers={"X-Subject-Token": "tok"}, json={"token": token})

    return httpx.MockTransport(handler)


def login(transport: httpx.MockTransport, password: str = "secret"):
    async def go():
        async with httpx.AsyncClient(transport=transport) as client:
            return await authenticate("prof-test", password, SETTINGS, client)

    return asyncio.run(go())


def test_enseignant_valide():
    identity = login(fake_keystone(roles=("member", "teacher")))
    assert identity.id == "u-1"
    assert identity.roles == ["teacher"]
    assert identity.keystone_roles == ["member", "teacher"]
    assert identity.email == "prof@exemple.test"


def test_mauvais_mot_de_passe():
    with pytest.raises(InvalidCredentials):
        login(fake_keystone(), password="faux")


def test_aucun_role_sur_le_projet():
    with pytest.raises(NoProjectRole):
        login(fake_keystone(roles=()))


def test_role_keystone_sans_equivalent():
    # « member » existe dans Keystone mais ne donne aucun rôle dans l'application
    with pytest.raises(NoProjectRole):
        login(fake_keystone(roles=("member",)))


def test_keystone_injoignable():
    def down(request):
        raise httpx.ConnectError("connexion refusée")

    with pytest.raises(KeystoneUnavailable):
        login(httpx.MockTransport(down))


def test_keystone_erreur_500():
    with pytest.raises(KeystoneUnavailable):
        login(httpx.MockTransport(lambda request: httpx.Response(500)))


def test_traduction_des_roles():
    role_map = parse_role_map("teacher=teacher,attendance-admin=admin,swift-service=service")
    assert map_roles(["swift-service", "attendance-admin", "member"], role_map) == ["admin", "service"]


def test_role_map_invalide():
    with pytest.raises(ValueError):
        parse_role_map("admin=superuser")
