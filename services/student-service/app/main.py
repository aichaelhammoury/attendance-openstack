"""student-service (T22) : étudiants, consentements, photos de référence, modules, listes officielles.

Contrat : docs/T04-microservices/openapi/student-service.yaml.
Toutes les erreurs sortent au format RFC 7807 (problems.py, repris de T17).
Les routes protégées vérifient le JWT d'auth-service avec guard.py (clé publique, sans appel à Keystone).
Sondes (T25) : /health/live (le processus tourne), /health/ready (PostgreSQL répond).
"""

import os

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.guard import JwksKeySource, JwtGuard
from app.problems import install_problem_handlers

SERVICE = "student-service"
VERSION = os.getenv("APP_VERSION", "0.1.0")

settings = get_settings()
# Clé publique lue sur auth-service au premier jeton reçu, puis gardée en cache 1 h.
guard = JwtGuard(JwksKeySource(settings.jwks_url), issuer=settings.jwt_issuer)

app = FastAPI(title=SERVICE, version=VERSION)
install_problem_handlers(app)


def database_ok() -> bool:
    """PostgreSQL répond-il ? Sans DATABASE_URL (tests, CI), on ne vérifie pas."""
    if not settings.database_url:
        return True
    try:
        import psycopg

        with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@app.get("/health/live")
def live() -> dict:
    return {"status": "ok", "service": SERVICE}


@app.get("/health/ready")
def ready():
    if not database_ok():
        return JSONResponse(status_code=503, content={"status": "unavailable", "service": SERVICE})
    return {"status": "ok", "service": SERVICE, "version": VERSION}
