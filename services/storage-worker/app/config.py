"""Configuration du storage-worker, lue dans les variables d'environnement (jamais dans Git)."""

from __future__ import annotations

import os
from dataclasses import dataclass

MAX_MESSAGE_BYTES = 10 * 1024 * 1024  # topic photo.uploaded (docs/kafka-topics.md)
DEFAULT_RETENTION_SECONDS = 30 * 24 * 3600  # 30 jours (T11 : retention-days = 30 sur class-photos)


class ConfigError(Exception):
    """Variable d'environnement obligatoire absente ou invalide."""


@dataclass(frozen=True)
class Settings:
    kafka_bootstrap: str
    kafka_group: str
    topic_in: str
    topic_out: str
    swift_container: str
    default_retention_seconds: int
    os_auth_url: str
    os_username: str
    os_password: str
    os_project_name: str
    os_user_domain_name: str
    os_project_domain_name: str
    os_region_name: str
    database_url: str

    def __repr__(self) -> str:  # ne jamais afficher les secrets dans les journaux
        return f"Settings(kafka={self.kafka_bootstrap}, swift={self.os_auth_url}, user={self.os_username})"


def load_settings(env: dict[str, str] | None = None) -> Settings:
    env = dict(os.environ if env is None else env)
    required = ("OS_AUTH_URL", "OS_PASSWORD", "DATABASE_URL")
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise ConfigError(f"variables manquantes : {', '.join(missing)}")
    try:
        retention = int(env.get("RETENTION_SECONDS", DEFAULT_RETENTION_SECONDS))
    except ValueError as exc:
        raise ConfigError("RETENTION_SECONDS doit être un entier") from exc
    if retention <= 0:
        raise ConfigError("RETENTION_SECONDS doit être positif")
    return Settings(
        kafka_bootstrap=env.get("KAFKA_BOOTSTRAP", "attendance-kafka-bootstrap.kafka.svc:9092"),
        kafka_group=env.get("KAFKA_GROUP", "storage-worker"),
        topic_in=env.get("TOPIC_IN", "photo.uploaded"),
        topic_out=env.get("TOPIC_OUT", "photo.stored"),
        swift_container=env.get("SWIFT_CONTAINER", "class-photos"),
        default_retention_seconds=retention,
        os_auth_url=env["OS_AUTH_URL"],
        os_username=env.get("OS_USERNAME", "svc-storage"),
        os_password=env["OS_PASSWORD"],
        # Les conteneurs class-photos / reference-photos sont dans le compte Swift du projet admin (T11) :
        # svc-storage y a seulement le rôle swift-service (aucun droit OpenStack, vérifié en T07).
        os_project_name=env.get("OS_PROJECT_NAME", "admin"),
        os_user_domain_name=env.get("OS_USER_DOMAIN_NAME", "Default"),
        os_project_domain_name=env.get("OS_PROJECT_DOMAIN_NAME", "Default"),
        os_region_name=env.get("OS_REGION_NAME", "RegionOne"),
        database_url=env["DATABASE_URL"],
    )
