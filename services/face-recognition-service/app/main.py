"""Health probes and lifecycle for the face-recognition Kafka worker."""

import os
from contextlib import asynccontextmanager
from threading import Event, Thread

from fastapi import FastAPI, Response

from .recognition import SERVICE
from .worker import run

VERSION = os.getenv("APP_VERSION", "0.1.0")
worker_ready = Event()


@asynccontextmanager
async def lifespan(_app):
    stop = Event()
    thread = Thread(target=run, args=(stop, worker_ready), daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)
        worker_ready.clear()


app = FastAPI(title=SERVICE, version=VERSION, lifespan=lifespan)


@app.get("/health/live")
def live() -> dict:
    return {"status": "ok", "service": SERVICE}


@app.get("/health/ready")
def ready(response: Response) -> dict:
    available = worker_ready.is_set()
    if not available:
        response.status_code = 503
    return {"status": "ok" if available else "unavailable", "service": SERVICE, "version": VERSION}
