"""auth-service (T17, Sprint 04) : connexion via Keystone, JWT RS256 et clé publique.

Contrat : docs/T04-microservices/openapi/auth-service.yaml
Les routes sont sous /api/auth, comme l'attend l'interface web (T19) et la passerelle (T26).
Sondes de T04/T25 : GET /health/live et GET /health/ready.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.jwt_tokens import KeyPair, get_keys
from app.keystone import InvalidCredentials, KeystoneUnavailable, NoProjectRole, authenticate
from app.problems import ProblemError, install_problem_handlers
from app.refresh_store import InMemoryRefreshStore, get_refresh_store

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


# ---------- API /api/auth ----------
router = APIRouter(prefix="/api/auth")


@router.post("/login", response_model=TokenPair, response_model_exclude_none=True)
async def login(
    body: LoginRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    keys: Annotated[KeyPair, Depends(get_keys)],
    store: Annotated[InMemoryRefreshStore, Depends(get_refresh_store)],
) -> TokenPair:
    """Vérifie les identifiants auprès de Keystone, puis renvoie un JWT et un refresh token."""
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
    is_service = identity.roles == ["service"]
    refresh = None if is_service else store.create(identity.id, settings.refresh_token_ttl)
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


@router.get("/.well-known/jwks.json")
def jwks(keys: Annotated[KeyPair, Depends(get_keys)]) -> dict:
    """Clé publique : les autres services vérifient les JWT avec elle (à mettre en cache 1 h)."""
    return keys.jwks()


app.include_router(router)
