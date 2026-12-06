import logging
import os
from contextlib import asynccontextmanager
from threading import Event, Thread

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.catalog import database
from app.catalog import router as catalog_router
from app.imports import publish_pending
from app.imports import router as imports_router
from app.problems import install_problem_handlers

SERVICE = "student-service"
VERSION = os.getenv("APP_VERSION", "0.1.0")
log = logging.getLogger(__name__)


def outbox_loop(stop):
    while not stop.is_set():
        try:
            if publish_pending():
                continue
        except Exception:
            log.exception("Publication des photos de référence indisponible")
        stop.wait(5)


@asynccontextmanager
async def lifespan(app):
    stop = Event()
    thread = Thread(target=outbox_loop, args=(stop,), daemon=True)
    if os.getenv("DATABASE_URL"):
        thread.start()
    yield
    stop.set()
    if thread.is_alive():
        thread.join(timeout=7)


app = FastAPI(title=SERVICE, version=VERSION, lifespan=lifespan)
install_problem_handlers(app)
app.include_router(catalog_router)
app.include_router(imports_router)


@app.get("/health/live")
def live():
    return {"status": "ok", "service": SERVICE}


@app.get("/health/ready")
def ready():
    if os.getenv("DATABASE_URL"):
        try:
            with database() as db:
                db.execute("SELECT 1 FROM faces.reference_photo_outbox LIMIT 1")
        except Exception:
            return JSONResponse({"status": "unavailable", "service": SERVICE}, status_code=503)
    return {"status": "ok", "service": SERVICE, "version": VERSION}
