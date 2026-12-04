"""Réglages de student-service, lus dans les variables d'environnement (jamais de secret dans Git)."""

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    jwks_url: str = "http://auth-service:8000/api/auth/.well-known/jwks.json"
    jwt_issuer: str = "attendance-auth-service"

    def __repr__(self) -> str:
        return f"Settings(jwks_url={self.jwks_url}, database={'oui' if self.database_url else 'non'})"


@lru_cache
def get_settings() -> Settings:
    """Lit l'environnement une seule fois, au premier appel."""
    return Settings(
        database_url=os.getenv("DATABASE_URL", Settings.database_url),
        jwks_url=os.getenv("JWKS_URL", Settings.jwks_url),
        jwt_issuer=os.getenv("JWT_ISSUER", Settings.jwt_issuer),
    )
