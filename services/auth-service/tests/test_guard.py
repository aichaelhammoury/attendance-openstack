"""Tests du middleware (guard.py), comme l'utilisera un AUTRE service.

Le guide T17 demande : jeton valide, jeton expiré, mauvais rôle. On teste aussi les attaques
courantes : pas de jeton, jeton d'une autre clé, jeton modifié, mauvais émetteur.
"""

import time
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.guard import DEFAULT_ISSUER, JwksKeySource, JwtGuard, Principal, StaticKeySource
from app.jwt_tokens import KeyPair
from app.keystone import Identity

KEYS = KeyPair.generate()  # la clé d'auth-service
OTHER_KEYS = KeyPair.generate()  # une clé d'attaquant
PROF = Identity(id="u-prof", username="prof-test", email=None, keystone_roles=[], roles=["teacher"])
ADMIN = Identity(id="u-admin", username="admin-test", email=None, keystone_roles=[], roles=["admin"])

# Un mini service qui utilise le middleware, comme le feront student-service ou attendance-service
guard = JwtGuard(StaticKeySource(KEYS.jwks()))
mini = FastAPI()


@mini.get("/seances")
def seances(user: Annotated[Principal, Depends(guard.require_roles("teacher", "admin"))]) -> dict:
    return {"id": user.id, "roles": user.roles}


@mini.post("/listes-officielles")
def import_liste(user: Annotated[Principal, Depends(guard.require_roles("admin"))]) -> dict:
    return {"id": user.id}


client = TestClient(mini)


def token(identity=PROF, keys=KEYS, ttl=900, now=None, issuer=DEFAULT_ISSUER) -> str:
    return keys.issue_access_token(identity, ttl, issuer, now)


def call(method: str, path: str, jwt_token: str | None = None) -> httpx.Response:
    headers = {"Authorization": f"Bearer {jwt_token}"} if jwt_token else {}
    return client.request(method, path, headers=headers)


def test_jeton_valide():
    response = call("GET", "/seances", token())
    assert response.status_code == 200
    assert response.json() == {"id": "u-prof", "roles": ["teacher"]}


def test_jeton_expire():
    il_y_a_une_heure = int(time.time()) - 3600
    response = call("GET", "/seances", token(now=il_y_a_une_heure))
    assert response.status_code == 401
    assert response.json()["detail"] == "Jeton expiré."


def test_mauvais_role():
    # Un enseignant ne peut pas importer une liste officielle (réservé à l'admin, contrat T04)
    assert call("POST", "/listes-officielles", token(PROF)).status_code == 403
    assert call("POST", "/listes-officielles", token(ADMIN)).status_code == 200


def test_sans_jeton():
    response = call("GET", "/seances")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_jeton_signe_par_une_autre_cle():
    assert call("GET", "/seances", token(keys=OTHER_KEYS)).status_code == 401


def test_jeton_modifie():
    header, payload, signature = token().split(".")
    falsifie = f"{header}.{payload[:-2]}AA.{signature}"
    assert call("GET", "/seances", falsifie).status_code == 401


def test_jeton_mal_forme():
    assert call("GET", "/seances", "pas-un-jwt").status_code == 401


def test_mauvais_emetteur():
    assert call("GET", "/seances", token(issuer="un-autre-service")).status_code == 401


def test_cle_publique_lue_puis_gardee_en_cache():
    calls = []

    def jwks_endpoint(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json=KEYS.jwks())

    http = httpx.Client(transport=httpx.MockTransport(jwks_endpoint))
    remote_guard = JwtGuard(JwksKeySource("http://auth.test/api/auth/.well-known/jwks.json", client=http))
    for _ in range(3):
        assert remote_guard.verify(token()).id == "u-prof"
    assert calls == ["/api/auth/.well-known/jwks.json"]  # une seule lecture pour 3 vérifications
