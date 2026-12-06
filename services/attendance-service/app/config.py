"""Configuration d'attendance-service, lue dans les variables d'environnement (ConfigMap/Secret T25)."""

import os
from dataclasses import dataclass
from functools import lru_cache

MAX_PHOTO_BYTES = 8 * 1024 * 1024  # 8 Mo : contrat T04 et CHECK de class_photos (T12)


@dataclass(frozen=True)
class Settings:
    database_url: str
    kafka_bootstrap: str
    jwks_url: str
    jwt_issuer: str
    max_photo_bytes: int
    max_photos_per_session: int
    kafka_timeout_s: float
    kafka_group: str = "attendance-service"
    consumer_enabled: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings(
        # Exemple : postgresql://attendance:***@postgres:5432/attendance (mot de passe dans un Secret)
        database_url=os.getenv("DATABASE_URL", ""),
        kafka_bootstrap=os.getenv("KAFKA_BOOTSTRAP", "localhost:9092"),
        jwks_url=os.getenv("JWKS_URL", "http://auth-service:8000/api/auth/.well-known/jwks.json"),
        jwt_issuer=os.getenv("JWT_ISSUER", "attendance-auth-service"),
        max_photo_bytes=int(os.getenv("MAX_PHOTO_BYTES", str(MAX_PHOTO_BYTES))),
        max_photos_per_session=int(os.getenv("MAX_PHOTOS_PER_SESSION", "5")),
        kafka_timeout_s=float(os.getenv("KAFKA_TIMEOUT_S", "10")),
        kafka_group=os.getenv("KAFKA_GROUP", "attendance-service"),
        # T27 : consommateur faces.recognized ; désactivé par défaut (tests, CI), activé dans le ConfigMap
        consumer_enabled=os.getenv("CONSUMER_ENABLED", "false").lower() in ("1", "true", "yes"),
    )
