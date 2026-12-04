"""JWT signés RS256 par auth-service, et clé publique (JWKS) pour les autres services.

- La clé PRIVÉE signe les jetons : elle reste dans auth-service (fichier hors Git, Secret Kubernetes).
- La clé PUBLIQUE est publiée sur /.well-known/jwks.json : les autres services vérifient les jetons
  avec elle, sans rappeler Keystone ni auth-service à chaque requête.
"""

import base64
import hashlib
import logging
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Self

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import get_settings
from app.keystone import Identity

log = logging.getLogger("auth-service")
ALGORITHM = "RS256"


def _b64url_uint(value: int) -> str:
    """Entier -> base64url sans « = » (format des clés JWK)."""
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class KeyPair:
    """Paire de clés RSA : signe les jetons et fournit la clé publique au format JWK."""

    def __init__(self, private_key: rsa.RSAPrivateKey) -> None:
        self.private_key = private_key
        numbers = private_key.public_key().public_numbers()
        n, e = _b64url_uint(numbers.n), _b64url_uint(numbers.e)
        # kid : empreinte courte de la clé publique, pour savoir quelle clé a signé un jeton
        self.kid = hashlib.sha256(n.encode()).hexdigest()[:16]
        self.jwk = {"kty": "RSA", "use": "sig", "alg": ALGORITHM, "kid": self.kid, "n": n, "e": e}

    @classmethod
    def from_pem_file(cls, path: str) -> Self:
        key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise ValueError("JWT_PRIVATE_KEY_FILE doit contenir une clé privée RSA")
        return cls(key)

    @classmethod
    def generate(cls) -> Self:
        return cls(rsa.generate_private_key(public_exponent=65537, key_size=2048))

    def jwks(self) -> dict:
        return {"keys": [self.jwk]}

    def issue_access_token(self, identity: Identity, ttl: int, issuer: str, now: int | None = None) -> str:
        """Jeton d'accès. Claims du contrat T04 : sub, name, email, roles, iat, exp."""
        now = int(time.time()) if now is None else now
        claims = {
            "iss": issuer,
            "sub": identity.id,  # ID utilisateur Keystone
            "name": identity.username,
            "roles": identity.roles,
            "iat": now,
            "exp": now + ttl,
            "jti": uuid.uuid4().hex,  # identifiant unique du jeton
        }
        if identity.email:
            claims["email"] = identity.email
        return jwt.encode(claims, self.private_key, algorithm=ALGORITHM, headers={"kid": self.kid})


@lru_cache
def get_keys() -> KeyPair:
    """Clé chargée une seule fois. Sans fichier : clé temporaire (les jetons meurent au redémarrage)."""
    path = get_settings().jwt_private_key_file
    if path:
        return KeyPair.from_pem_file(path)
    log.warning("JWT_PRIVATE_KEY_FILE absent : clé temporaire générée (développement seulement)")
    return KeyPair.generate()
