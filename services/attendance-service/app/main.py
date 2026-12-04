import os

import psycopg
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.uploads import router

SERVICE = "attendance-service"
VERSION = os.getenv("APP_VERSION", "0.1.0")
app = FastAPI(title=SERVICE, version=VERSION)
app.include_router(router)


@app.get("/health/live")
def live():
    return {"status": "ok", "service": SERVICE}


@app.get("/health/ready")
def ready():
    dsn = os.getenv("DATABASE_URL")
    if dsn:
        try:
            with psycopg.connect(dsn, connect_timeout=3) as db:
                db.execute("SELECT 1 FROM attendance.sessions LIMIT 1")
        except psycopg.Error:
            return JSONResponse({"status": "unavailable", "service": SERVICE}, status_code=503)
    return {"status": "ok", "service": SERVICE, "version": VERSION}
