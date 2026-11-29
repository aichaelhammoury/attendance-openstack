"""Refresh tokens (durée 8 h). Seul leur hash SHA-256 est gardé, jamais le jeton lui-même.

Cette version garde les jetons en mémoire : elle sert aux tests et au démarrage.
La version PostgreSQL (table auth.refresh_tokens), avec rotation et révocation, arrive à l'étape suivante.
"""

import hashlib
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache


def hash_token(token: str) -> str:
    """SHA-256 en hexadécimal (64 caractères, comme la colonne token_hash)."""
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class RefreshRecord:
    user_id: str
    expires_at: float
    revoked_at: float | None = None


class InMemoryRefreshStore:
    def __init__(self) -> None:
        self._records: dict[str, RefreshRecord] = {}

    def create(self, user_id: str, ttl: int) -> str:
        """Crée un refresh token aléatoire et ne garde que son hash."""
        token = secrets.token_urlsafe(32)
        self._records[hash_token(token)] = RefreshRecord(user_id=user_id, expires_at=time.time() + ttl)
        return token


@lru_cache
def get_refresh_store() -> InMemoryRefreshStore:
    return InMemoryRefreshStore()
