"""storage-worker (T21) : worker Kafka sans API métier, rattaché au domaine présences (T04).

Seules les sondes sont exposées :
  GET /health/live   503 si le thread de consommation est mort (Kubernetes redémarre le pod)
  GET /health/ready  503 tant que la boucle Kafka ne tourne pas
WORKER_ENABLED=0 désactive la boucle (tests, CI).
"""

import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.worker import Health

SERVICE = "storage-worker"
VERSION = os.getenv("APP_VERSION", "0.1.0")

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
health = Health()
stop = threading.Event()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.getenv("WORKER_ENABLED", "1") == "1":
        from app.config import load_settings
        from app.worker import start

        health.thread = threading.Thread(
            target=start, args=(load_settings(), stop, health), name="consumer", daemon=True
        )
        health.thread.start()
    yield
    stop.set()
    if health.thread is not None:
        health.thread.join(timeout=15)


app = FastAPI(title=SERVICE, version=VERSION, lifespan=lifespan)


@app.get("/health/live")
def live():
    if not health.alive():
        return JSONResponse(
            status_code=503, content={"status": "dead", "service": SERVICE, "error": health.error}
        )
    return {"status": "ok", "service": SERVICE}


@app.get("/health/ready")
def ready():
    if os.getenv("WORKER_ENABLED", "1") == "1" and not health.ready():
        return JSONResponse(status_code=503, content={"status": "starting", "service": SERVICE})
    return {"status": "ok", "service": SERVICE, "version": VERSION}
