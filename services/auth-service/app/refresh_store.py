"""Refresh tokens (durée 8 h) : création, rotation, révocation.

- Seul le hash SHA-256 du jeton est gardé, jamais le jeton lui-même.
- Rotation : chaque /refresh révoque l'ancien jeton et en donne un nouveau.
- Réutilisation : si un jeton déjà révoqué revient, il a sans doute été volé ; on ferme alors
  toutes les sessions de l'utilisateur.

Deux versions avec les mêmes méthodes :
- InMemoryRefreshStore : tests et développement sans base (la CI n'a pas PostgreSQL) ;
- PostgresRefreshStore : table auth.refresh_tokens (V1 + V2), utilisée dès que DATABASE_URL est défini.
"""

import hashlib
import secrets
import time
from dataclasses import dataclass, field
from functools import lru_cache

from app.config import get_settings
from app.keystone import Identity


class InvalidRefreshToken(Exception):
    """Jeton inconnu, expiré ou révoqué (-> 401)."""


class RefreshTokenReused(InvalidRefreshToken):
    """Jeton déjà utilisé : toutes les sessions de l'utilisateur ont été fermées (-> 401)."""


def hash_token(token: str) -> str:
    """SHA-256 en hexadécimal (64 caractères, comme la colonne token_hash)."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    """32 octets imprévisibles (module secrets, jamais random)."""
    return secrets.token_urlsafe(32)


def _identity(user_id: str, username: str, email: str | None, roles: list[str]) -> Identity:
    return Identity(id=user_id, username=username, email=email, keystone_roles=[], roles=list(roles))


# ---------------------------------------------------------------- version en mémoire
@dataclass
class RefreshRecord:
    user_id: str
    username: str
    email: str | None
    roles: list[str] = field(default_factory=list)
    expires_at: float = 0.0
    revoked_at: float | None = None


class InMemoryRefreshStore:
    def __init__(self) -> None:
        self._records: dict[str, RefreshRecord] = {}

    def create(self, identity: Identity, ttl: int) -> str:
        token = new_token()
        self._records[hash_token(token)] = RefreshRecord(
            user_id=identity.id,
            username=identity.username,
            email=identity.email,
            roles=list(identity.roles),
            expires_at=time.time() + ttl,
        )
        return token

    def rotate(self, token: str, ttl: int) -> tuple[Identity, str]:
        record = self._records.get(hash_token(token))
        if record is None:
            raise InvalidRefreshToken("jeton inconnu")
        if record.revoked_at is not None:
            self._revoke_user(record.user_id)
            raise RefreshTokenReused("jeton déjà utilisé")
        if record.expires_at <= time.time():
            raise InvalidRefreshToken("jeton expiré")
        record.revoked_at = time.time()
        identity = _identity(record.user_id, record.username, record.email, record.roles)
        return identity, self.create(identity, ttl)

    def revoke(self, token: str) -> None:
        record = self._records.get(hash_token(token))
        if record is not None and record.revoked_at is None:
            record.revoked_at = time.time()

    def _revoke_user(self, user_id: str) -> None:
        for record in self._records.values():
            if record.user_id == user_id and record.revoked_at is None:
                record.revoked_at = time.time()


# ---------------------------------------------------------------- version PostgreSQL
SQL_FIND = "SELECT user_id, revoked_at FROM auth.refresh_tokens WHERE token_hash = %s"
SQL_REVOKE_USER = (
    "UPDATE auth.refresh_tokens SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL"
)
SQL_REVOKE_ONE = (
    "UPDATE auth.refresh_tokens SET revoked_at = now() WHERE token_hash = %s AND revoked_at IS NULL"
)


class PostgresRefreshStore:
    """Une connexion par opération : simple et suffisant ici (pool de connexions plus tard)."""

    def __init__(self, database_url: str) -> None:
        import psycopg  # importé ici : les tests sans base n'en ont pas besoin

        self._psycopg = psycopg
        self._url = database_url

    def _connect(self):
        return self._psycopg.connect(self._url)

    @staticmethod
    def _insert(cur, identity: Identity, ttl: int) -> str:
        token = new_token()
        cur.execute(
            """INSERT INTO auth.refresh_tokens (user_id, token_hash, expires_at, username, email, roles)
               VALUES (%s, %s, now() + make_interval(secs => %s), %s, %s, %s)""",
            (identity.id, hash_token(token), ttl, identity.username, identity.email, list(identity.roles)),
        )
        return token

    def create(self, identity: Identity, ttl: int) -> str:
        with self._connect() as conn, conn.cursor() as cur:
            return self._insert(cur, identity, ttl)

    def rotate(self, token: str, ttl: int) -> tuple[Identity, str]:
        token_hash = hash_token(token)
        with self._connect() as conn, conn.cursor() as cur:
            # Un seul UPDATE : deux requêtes simultanées ne peuvent pas utiliser le même jeton.
            cur.execute(
                """UPDATE auth.refresh_tokens SET revoked_at = now()
                   WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > now()
                   RETURNING user_id, username, email, roles""",
                (token_hash,),
            )
            row = cur.fetchone()
            if row is not None:
                identity = _identity(*row)
                return identity, self._insert(cur, identity, ttl)

            cur.execute(SQL_FIND, (token_hash,))
            found = cur.fetchone()
            if found is not None and found[1] is not None:
                cur.execute(SQL_REVOKE_USER, (found[0],))
                conn.commit()  # la fermeture des sessions doit rester, même si on lève une erreur
                raise RefreshTokenReused("jeton déjà utilisé")
        raise InvalidRefreshToken("jeton inconnu ou expiré")

    def revoke(self, token: str) -> None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(SQL_REVOKE_ONE, (hash_token(token),))


RefreshStore = InMemoryRefreshStore | PostgresRefreshStore


@lru_cache
def get_refresh_store() -> RefreshStore:
    """PostgreSQL si DATABASE_URL est défini, sinon mémoire (tests, CI)."""
    url = get_settings().database_url
    return PostgresRefreshStore(url) if url else InMemoryRefreshStore()
