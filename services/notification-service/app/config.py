"""Configuration de notification-service, lue dans les variables d'environnement (ConfigMap/Secret T25)."""

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    database_url: str
    kafka_bootstrap: str
    kafka_group: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    smtp_from: str
    smtp_starttls: bool
    admin_email: str
    app_url: str
    jwks_url: str
    jwt_issuer: str
    repeated_absence_threshold: int
    retention_days: int

    def __repr__(self) -> str:  # jamais de mot de passe dans les journaux
        return f"Settings(kafka={self.kafka_bootstrap}, smtp={self.smtp_host}:{self.smtp_port})"


@lru_cache
def get_settings() -> Settings:
    return Settings(
        database_url=os.getenv("DATABASE_URL", ""),
        kafka_bootstrap=os.getenv("KAFKA_BOOTSTRAP", "attendance-kafka-bootstrap.kafka.svc:9092"),
        kafka_group=os.getenv("KAFKA_GROUP", "notification-service"),
        # Mailtrap (sandbox) pour les tests : sandbox.smtp.mailtrap.io, port 2525 ou 587, STARTTLS
        smtp_host=os.getenv("SMTP_HOST", "localhost"),
        smtp_port=int(os.getenv("SMTP_PORT", "587")),
        smtp_user=os.getenv("SMTP_USER", ""),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        smtp_from=os.getenv("SMTP_FROM", "Présences ENSA <no-reply@presence.ensa.local>"),
        smtp_starttls=os.getenv("SMTP_STARTTLS", "1") == "1",
        # Boîte de l'administration (destinataire « admins » de notification.send)
        admin_email=os.getenv("ADMIN_EMAIL", ""),
        app_url=os.getenv("APP_URL", "https://presence.ensa.local"),
        jwks_url=os.getenv("JWKS_URL", "http://auth-service:8000/api/auth/.well-known/jwks.json"),
        jwt_issuer=os.getenv("JWT_ISSUER", "attendance-auth-service"),
        repeated_absence_threshold=int(os.getenv("REPEATED_ABSENCE_THRESHOLD", "3")),
        retention_days=int(os.getenv("RETENTION_DAYS", "90")),
    )
