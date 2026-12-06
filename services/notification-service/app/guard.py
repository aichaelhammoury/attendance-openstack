"""Middleware d'authentification réutilisable (T17) : valider le JWT et lire le rôle.

Les autres services (student, attendance, face-recognition, notification) copient ce fichier
dans leur dossier app/ : il ne dépend que de PyJWT, httpx et FastAPI, pas du reste d'auth-service.

Exemple dans un autre service :

    from app.guard import JwksKeySource, JwtGuard, Principal

    guard = JwtGuard(JwksKeySource("http://auth-service:8000/api/auth/.well-known/jwks.json"))

    @app.get("/sessions")
    def list_sessions(user: Annotated[Principal, Depends(guard.require_roles("teacher", "admin"))]):
        ...  # user.id = ID Keystone, user.roles = ["teacher"]

Le jeton est vérifié localement avec la clé publique (gardée en cache 1 h) : aucun appel à
Keystone ni à auth-service à chaque requête.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Protocol

import httpx
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

ALGORITHMS = ["RS256"]
DEFAULT_ISSUER = "attendance-auth-service"

# Lit l'en-tête « Authorization: Bearer <jeton> » (auto_error=False : on gère nous-mêmes le 401)
bearer_scheme = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]


@dataclass(frozen=True)
class Principal:
    """L'utilisateur authentifié, tel que décrit par le JWT."""

    id: str  # ID utilisateur Keystone (claim « sub »)
    name: str | None
    email: str | None
    roles: list[str]

    def has_any(self, *roles: str) -> bool:
        return any(role in self.roles for role in roles)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _keys_from_jwks(jwks: dict) -> dict[str | None, Any]:
    return {jwk.get("kid"): jwt.PyJWK(jwk).key for jwk in jwks["keys"]}


class KeySource(Protocol):
    def get_key(self, kid: str | None) -> Any: ...


class StaticKeySource:
    """Clés connues d'avance : auth-service lui-même et les tests."""

    def __init__(self, jwks: dict) -> None:
        self._keys = _keys_from_jwks(jwks)

    def get_key(self, kid: str | None) -> Any:
        return self._keys[kid]  # KeyError si la clé est inconnue


class JwksKeySource:
    """Clé publique lue sur /.well-known/jwks.json et gardée en cache."""

    def __init__(
        self,
        url: str,
        cache_ttl: float = 3600,
        timeout: float = 5.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._url, self._cache_ttl, self._timeout, self._client = url, cache_ttl, timeout, client
        self._keys: dict[str | None, Any] = {}
        self._fetched_at = float("-inf")

    def _fetch(self) -> None:
        client = self._client or httpx.Client(timeout=self._timeout)
        try:
            response = client.get(self._url)
            response.raise_for_status()
            self._keys = _keys_from_jwks(response.json())
            self._fetched_at = time.monotonic()
        finally:
            if self._client is None:
                client.close()

    def get_key(self, kid: str | None) -> Any:
        age = time.monotonic() - self._fetched_at
        # Recharger si le cache est trop vieux, ou si la clé est inconnue (auth-service a peut-être
        # changé de clé) — au plus une fois toutes les 30 s, pour ne pas surcharger auth-service.
        if age > self._cache_ttl or (kid not in self._keys and age > 30):
            self._fetch()
        return self._keys[kid]


class JwtGuard:
    """Vérifie les JWT d'auth-service et contrôle les rôles."""

    def __init__(self, keys: KeySource, issuer: str = DEFAULT_ISSUER, leeway: int = 10) -> None:
        self._keys, self._issuer, self._leeway = keys, issuer, leeway

    def verify(self, token: str) -> Principal:
        try:
            kid = jwt.get_unverified_header(token).get("kid")
            claims = jwt.decode(
                token,
                self._keys.get_key(kid),
                algorithms=ALGORITHMS,  # jamais « none » ni HS256 : seul RS256 est accepté
                issuer=self._issuer,
                leeway=self._leeway,  # tolérance de 10 s sur l'horloge
                options={"require": ["exp", "iat", "sub", "iss"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise _unauthorized("Jeton expiré.") from exc
        except (jwt.InvalidTokenError, KeyError) as exc:
            raise _unauthorized("Jeton invalide.") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail="Clé publique indisponible.") from exc
        roles = claims.get("roles")
        if not isinstance(roles, list):
            raise _unauthorized("Jeton invalide.")
        return Principal(id=claims["sub"], name=claims.get("name"), email=claims.get("email"), roles=roles)

    def authenticate(self, credentials: HTTPAuthorizationCredentials | None) -> Principal:
        if credentials is None:
            raise _unauthorized("Jeton manquant.")
        return self.verify(credentials.credentials)

    def current_user(self) -> Callable[..., Principal]:
        """Dépendance FastAPI : n'importe quel utilisateur connecté."""

        def dependency(credentials: Credentials) -> Principal:
            return self.authenticate(credentials)

        return dependency

    def require_roles(self, *roles: str) -> Callable[..., Principal]:
        """Dépendance FastAPI : refuse (403) si l'utilisateur n'a aucun des rôles demandés."""

        def dependency(credentials: Credentials) -> Principal:
            user = self.authenticate(credentials)
            if not user.has_any(*roles):
                raise HTTPException(status_code=403, detail="Rôle insuffisant.")
            return user

        return dependency
