"""Réglages d'auth-service, lus dans les variables d'environnement.

Aucun secret n'est écrit dans le code : tout vient de l'environnement (fichier .env en local,
Secret Kubernetes plus tard).
"""

import os
from dataclasses import dataclass, field
from functools import lru_cache

# Rôles de l'application (contrat T04) : ce sont les seuls autorisés dans le JWT.
APP_ROLES = {"teacher", "admin", "service"}

# Traduction rôle Keystone (T07) -> rôle de l'application (T04).
# - « attendance-admin » est un rôle limité au projet : le rôle « admin » de Keystone
#   vaut pour tout le cloud, il n'est donné à personne.
# - « swift-service » est le rôle des comptes de service (svc-storage, svc-recognition).
DEFAULT_ROLE_MAP = "teacher=teacher,attendance-admin=admin,swift-service=service"


def parse_role_map(text: str) -> dict[str, str]:
    """Transforme « role_keystone=role_appli,... » en dictionnaire."""
    mapping: dict[str, str] = {}
    for pair in text.split(","):
        pair = pair.strip()
        if not pair:
            continue
        keystone_role, _, app_role = pair.partition("=")
        keystone_role, app_role = keystone_role.strip(), app_role.strip()
        if not keystone_role or app_role not in APP_ROLES:
            raise ValueError(f"ROLE_MAP invalide : « {pair} » (rôles permis : {sorted(APP_ROLES)})")
        mapping[keystone_role] = app_role
    return mapping


def keystone_v3_url(url: str) -> str:
    """Accepte OS_AUTH_URL tel quel (…/identity) ou déjà complet (…/identity/v3)."""
    url = url.rstrip("/")
    return url if url.endswith("/v3") else url + "/v3"


@dataclass(frozen=True)
class Settings:
    # Keystone de DevStack : OS_AUTH_URL de ~/devstack/openrc (« /v3 » est ajouté si absent)
    keystone_url: str = "http://127.0.0.1/identity/v3"
    keystone_project: str = "attendance"
    keystone_project_domain: str = "Default"
    keystone_user_domain: str = "Default"
    keystone_timeout: float = 5.0
    role_map: dict[str, str] = field(default_factory=lambda: parse_role_map(DEFAULT_ROLE_MAP))
    # JWT (contrat T04) : jeton d'accès 15 min, refresh token 8 h
    jwt_private_key_file: str = ""  # vide = clé temporaire générée au démarrage (dev seulement)
    jwt_issuer: str = "attendance-auth-service"
    access_token_ttl: int = 900
    refresh_token_ttl: int = 28800
    # PostgreSQL (refresh tokens) : vide = stockage en mémoire (tests, CI)
    database_url: str = ""
    # Contrat T04 : 5 tentatives de connexion par minute et par adresse IP, puis 429
    login_rate_limit: int = 5
    login_rate_window: float = 60.0


@lru_cache
def get_settings() -> Settings:
    """Lit l'environnement une seule fois, au premier appel."""
    return Settings(
        keystone_url=keystone_v3_url(os.getenv("KEYSTONE_URL", Settings.keystone_url)),
        keystone_project=os.getenv("KEYSTONE_PROJECT", Settings.keystone_project),
        keystone_project_domain=os.getenv("KEYSTONE_PROJECT_DOMAIN", Settings.keystone_project_domain),
        keystone_user_domain=os.getenv("KEYSTONE_USER_DOMAIN", Settings.keystone_user_domain),
        keystone_timeout=float(os.getenv("KEYSTONE_TIMEOUT", Settings.keystone_timeout)),
        role_map=parse_role_map(os.getenv("ROLE_MAP", DEFAULT_ROLE_MAP)),
        jwt_private_key_file=os.getenv("JWT_PRIVATE_KEY_FILE", Settings.jwt_private_key_file),
        jwt_issuer=os.getenv("JWT_ISSUER", Settings.jwt_issuer),
        access_token_ttl=int(os.getenv("ACCESS_TOKEN_TTL", Settings.access_token_ttl)),
        refresh_token_ttl=int(os.getenv("REFRESH_TOKEN_TTL", Settings.refresh_token_ttl)),
        database_url=os.getenv("DATABASE_URL", Settings.database_url),
        login_rate_limit=int(os.getenv("LOGIN_RATE_LIMIT", Settings.login_rate_limit)),
        login_rate_window=float(os.getenv("LOGIN_RATE_WINDOW", Settings.login_rate_window)),
    )
