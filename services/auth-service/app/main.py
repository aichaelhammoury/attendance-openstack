"""auth-service (T17, Sprint 04) : connexion via Keystone, JWT RS256 et clé publique.

Contrat : docs/T04-microservices/openapi/auth-service.yaml
Les routes sont sous /api/auth, comme l'attend l'interface web (T19) et la passerelle (T26).
Sondes de T04/T25 : GET /health/live et GET /health/ready.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.guard import Credentials, JwtGuard, Principal, StaticKeySource
from app.jwt_tokens import KeyPair, get_keys
from app.keystone import Identity, InvalidCredentials, KeystoneUnavailable, NoProjectRole, authenticate
from app.problems import ProblemError, install_problem_handlers
from app.rate_limit import RateLimiter, get_login_limiter
from app.refresh_store import InvalidRefreshToken, RefreshStore, RefreshTokenReused, get_refresh_store

SERVICE = "auth-service"
VERSION = os.getenv("APP_VERSION", "0.1.0")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Au démarrage : un client HTTP réutilisé pour Keystone, et la clé JWT chargée tout de suite."""
    async with httpx.AsyncClient(timeout=get_settings().keystone_timeout) as client:
        app.state.http = client
        get_keys()
        yield


app = FastAPI(title=SERVICE, version=VERSION, lifespan=lifespan)
install_problem_handlers(app)


def get_http_client(request: Request) -> httpx.AsyncClient:
    """Client HTTP vers Keystone (remplacé par un faux Keystone dans les tests)."""
    return request.app.state.http


# ---------- Modèles (contrat T04) ----------
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=4096)


class User(BaseModel):
    id: str  # ID utilisateur Keystone
    username: str
    name: str | None = None
    email: str | None = None
    roles: list[str]


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=512)


class TokenPair(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    refresh_token: str | None = None  # absent pour les comptes de service
    user: User


# ---------- Sondes ----------
@app.get("/health/live")
def live() -> dict:
    return {"status": "ok", "service": SERVICE}


@app.get("/health/ready")
def ready() -> dict:
    return {"status": "ok", "service": SERVICE, "version": VERSION}


# ---------- Middleware : qui appelle ? ----------
@lru_cache
def get_guard() -> JwtGuard:
    """auth-service vérifie ses propres jetons avec sa clé publique (pas d'appel HTTP)."""
    return JwtGuard(StaticKeySource(get_keys().jwks()), issuer=get_settings().jwt_issuer)


def current_user(credentials: Credentials) -> Principal:
    return get_guard().authenticate(credentials)


CurrentUser = Annotated[Principal, Depends(current_user)]


# ---------- API /api/auth ----------
router = APIRouter(prefix="/api/auth")


def token_pair(identity: Identity, access: str, refresh: str | None, settings: Settings) -> TokenPair:
    """Réponse commune de /login et /refresh (TokenPair du contrat T04)."""
    user = User(
        id=identity.id,
        username=identity.username,
        name=identity.username,
        email=identity.email,
        roles=identity.roles,
    )
    return TokenPair(
        access_token=access, expires_in=settings.access_token_ttl, refresh_token=refresh, user=user
    )


@router.post("/login", response_model=TokenPair, response_model_exclude_none=True)
async def login(
    body: LoginRequest,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    keys: Annotated[KeyPair, Depends(get_keys)],
    store: Annotated[RefreshStore, Depends(get_refresh_store)],
    limiter: Annotated[RateLimiter, Depends(get_login_limiter)],
) -> TokenPair:
    """Vérifie les identifiants auprès de Keystone, puis renvoie un JWT et un refresh token."""
    # Limite AVANT d'appeler Keystone : un attaquant ne peut pas tester des milliers de mots de passe.
    client_ip = request.client.host if request.client else "inconnu"
    retry_after = limiter.hit(client_ip)
    if retry_after is not None:
        detail = f"Trop de tentatives de connexion. Réessayez dans {retry_after} s."
        headers = {"Retry-After": str(retry_after)}
        raise ProblemError(429, "Trop de tentatives", detail, "too-many-requests", headers)
    try:
        identity = await authenticate(body.username, body.password, settings, client)
    except InvalidCredentials as exc:
        detail = "Nom d'utilisateur ou mot de passe incorrect."
        raise ProblemError(401, "Identifiants invalides", detail, "invalid-credentials") from exc
    except NoProjectRole as exc:
        detail = f"Aucun rôle de l'application sur le projet {settings.keystone_project}."
        raise ProblemError(403, "Accès refusé", detail, "no-project-role") from exc
    except KeystoneUnavailable as exc:
        detail = "Le service d'identité ne répond pas. Réessayez dans quelques instants."
        raise ProblemError(503, "Keystone indisponible", detail, "keystone-unavailable") from exc

    access = keys.issue_access_token(identity, settings.access_token_ttl, settings.jwt_issuer)
    refresh_token = None
    if identity.roles != ["service"]:  # pas de refresh token pour les comptes de service
        # La base est appelée hors de la boucle async pour ne pas bloquer les autres requêtes
        refresh_token = await run_in_threadpool(store.create, identity, settings.refresh_token_ttl)
    return token_pair(identity, access, refresh_token, settings)


@router.post("/refresh", response_model=TokenPair, response_model_exclude_none=True)
def refresh(
    body: RefreshRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    keys: Annotated[KeyPair, Depends(get_keys)],
    store: Annotated[RefreshStore, Depends(get_refresh_store)],
) -> TokenPair:
    """Nouveau JWT sans mot de passe. Rotation : l'ancien refresh token est révoqué."""
    try:
        identity, new_refresh = store.rotate(body.refresh_token, settings.refresh_token_ttl)
    except RefreshTokenReused as exc:
        detail = "Ce jeton a déjà été utilisé : par sécurité, toutes vos sessions ont été fermées."
        raise ProblemError(401, "Jeton déjà utilisé", detail, "refresh-token-reused") from exc
    except InvalidRefreshToken as exc:
        detail = "Jeton de renouvellement invalide ou expiré. Reconnectez-vous."
        raise ProblemError(401, "Jeton invalide", detail, "invalid-refresh-token") from exc
    access = keys.issue_access_token(identity, settings.access_token_ttl, settings.jwt_issuer)
    return token_pair(identity, access, new_refresh, settings)


@router.post("/logout", status_code=204)
def logout(
    body: RefreshRequest,
    _user: CurrentUser,
    store: Annotated[RefreshStore, Depends(get_refresh_store)],
) -> Response:
    """Révoque le refresh token (JWT exigé, contrat T04). Toujours 204 si le jeton est inconnu."""
    store.revoke(body.refresh_token)
    return Response(status_code=204)


@router.get("/me", response_model=User, response_model_exclude_none=True)
def me(user: CurrentUser) -> User:
    """Profil de l'utilisateur connecté, lu dans son JWT (aucun appel à Keystone)."""
    return User(id=user.id, username=user.name or user.id, name=user.name, email=user.email, roles=user.roles)


@router.get("/.well-known/jwks.json")
def jwks(keys: Annotated[KeyPair, Depends(get_keys)]) -> dict:
    """Clé publique : les autres services vérifient les JWT avec elle (à mettre en cache 1 h)."""
    return keys.jwks()


app.include_router(router)
