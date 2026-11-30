"""face-recognition-service : squelette minimal (T20, Sprint 04).

Chaque service expose les sondes de T04/T25 :
  GET /health/live   le processus tourne
  GET /health/ready  le service peut recevoir du trafic (dépendances prêtes)
Le responsable du service remplace ensuite ce squelette par le vrai code
(contrat : docs/T04-microservices/openapi/face-recognition-service.yaml).
"""

import os

from fastapi import FastAPI

SERVICE = "face-recognition-service"
VERSION = os.getenv("APP_VERSION", "0.1.0")

app = FastAPI(title=SERVICE, version=VERSION)


@app.get("/health/live")
def live() -> dict:
    return {"status": "ok", "service": SERVICE}


@app.get("/health/ready")
def ready() -> dict:
    # À compléter par le responsable : vérifier PostgreSQL, Kafka, Swift…
    return {"status": "ok", "service": SERVICE, "version": VERSION}
