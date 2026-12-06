"""attendance-service : upload des photos de classe (T24, Sprint 05).

Contrat : docs/T04-microservices/openapi/attendance-service.yaml
  GET  /health/live, /health/ready
  GET  /api/attendance/sessions?module_id=…           (teacher du module ou admin)
  POST /api/attendance/sessions                        (teacher du module) → 201
  POST /api/attendance/sessions/{session_id}/photos   (teacher de la séance) → 202 + photo.uploaded
  GET  /api/attendance/sessions/{session_id}/photos   (teacher de la séance ou admin)
  GET  /api/attendance/sessions/{session_id}/recognized (teacher de la séance ou admin) — T27
Consommateur Kafka faces.recognized (T27, app/worker.py) lancé au démarrage si CONSUMER_ENABLED=true.
Les autres routes (présences, export) arrivent avec T32 et T34.
"""

import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Header, UploadFile
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.events import KafkaPublisher, Publisher, PublishError, photo_uploaded_headers
from app.guard import Credentials, JwksKeySource, JwtGuard, Principal
from app.photos import read_photo
from app.problems import ProblemError, install_problem_handlers
from app.recognition import PostgresRecognitionStore, RecognitionStore
from app.repository import PhotoLimitReached, PostgresRepository, Repository, SessionNotFound
from app.sessions import SessionCreate, create_session, list_sessions
from app.worker import Health
from app.worker import start as start_worker

SERVICE = "attendance-service"
VERSION = os.getenv("APP_VERSION", "0.1.0")
PREFIX = "/api/attendance"
# Espace de noms des photo_id dérivés de l'Idempotency-Key (même clé = même photo)
IDEMPOTENCY_NS = uuid.UUID("6f1c3a52-2b8e-4d1e-9a3b-24a7e1f0c901")
CLOSED_STATUSES = {"READY", "FAILED"}

health = Health()


@asynccontextmanager
async def lifespan(_app):
    settings = get_settings()
    stop = threading.Event()
    if settings.consumer_enabled:
        logging.basicConfig(level=logging.INFO)
        store = PostgresRecognitionStore(settings.database_url)
        health.thread = threading.Thread(
            target=start_worker, args=(settings, store, stop, health), name="faces-recognized", daemon=True
        )
        health.thread.start()
    yield
    stop.set()
    if health.thread is not None:
        health.thread.join(timeout=5)


app = FastAPI(title=SERVICE, version=VERSION, lifespan=lifespan)
install_problem_handlers(app)


# --- Dépendances (remplacées par des faux dans les tests) ----------------------------------
class _Lazy:
    """Crée les clients au premier appel : le service démarre même si Kafka ou la base sont absents."""

    guard: JwtGuard | None = None
    repo: Repository | None = None
    publisher: Publisher | None = None
    recognition: RecognitionStore | None = None


def get_guard() -> JwtGuard:
    if _Lazy.guard is None:
        s = get_settings()
        _Lazy.guard = JwtGuard(JwksKeySource(s.jwks_url), issuer=s.jwt_issuer)
    return _Lazy.guard


def get_repo() -> Repository:
    if _Lazy.repo is None:
        _Lazy.repo = PostgresRepository(get_settings().database_url)
    return _Lazy.repo


def get_publisher() -> Publisher:
    if _Lazy.publisher is None:
        s = get_settings()
        _Lazy.publisher = KafkaPublisher(s.kafka_bootstrap, s.kafka_timeout_s)
    return _Lazy.publisher


def get_recognition_store() -> RecognitionStore:
    if _Lazy.recognition is None:
        _Lazy.recognition = PostgresRecognitionStore(get_settings().database_url)
    return _Lazy.recognition


def current_user(credentials: Credentials, guard: Annotated[JwtGuard, Depends(get_guard)]) -> Principal:
    """JWT RS256 d'auth-service vérifié localement (guard.py de T17) : 401 si absent, invalide ou expiré."""
    return guard.authenticate(credentials)


User = Annotated[Principal, Depends(current_user)]
Repo = Annotated[Repository, Depends(get_repo)]
Pub = Annotated[Publisher, Depends(get_publisher)]
Recognition = Annotated[RecognitionStore, Depends(get_recognition_store)]


def _session_for(repo: Repository, session_id: uuid.UUID, user: Principal, allow_admin: bool):
    session = repo.get_session(str(session_id))
    if session is None:
        raise ProblemError(404, "Séance introuvable", slug="not-found")
    if session.teacher_id == user.id and user.has_any("teacher"):
        return session
    if allow_admin and user.has_any("admin"):
        return session
    raise ProblemError(403, "Accès refusé", "Cette séance n'appartient pas à cet enseignant.", "forbidden")


# --- Routes ---------------------------------------------------------------------------------
@app.get("/health/live")
def live() -> dict:
    return {"status": "ok", "service": SERVICE}


@app.get("/health/ready")
def ready(repo: Repo, publisher: Pub) -> JSONResponse:
    checks = {
        "postgres": repo.is_ready(),
        "kafka": getattr(publisher, "is_ready", lambda: True)(),
        "consumer": health.ready(),
    }
    ok = all(checks.values())
    body = {"status": "ok" if ok else "unavailable", "service": SERVICE, "version": VERSION, "checks": checks}
    return JSONResponse(body, status_code=200 if ok else 503)


@app.get(PREFIX + "/sessions/{session_id}/photos")
def list_photos(session_id: uuid.UUID, user: User, repo: Repo) -> list[dict[str, Any]]:
    _session_for(repo, session_id, user, allow_admin=True)
    return repo.list_photos(str(session_id))


@app.get(PREFIX + "/sessions/{session_id}/recognized")
def recognized(session_id: uuid.UUID, user: User, repo: Repo, store: Recognition) -> dict[str, Any]:
    """IDs reconnus et meilleure confiance par étudiant, avant la comparaison P/A (T27, RecognizedSummary)."""
    _session_for(repo, session_id, user, allow_admin=True)
    return store.summary(str(session_id))


@app.post(PREFIX + "/sessions/{session_id}/photos", status_code=202)
async def upload_photo(
    session_id: uuid.UUID,
    user: User,
    repo: Repo,
    publisher: Pub,
    file: Annotated[UploadFile, File(description="JPEG ou PNG, 8 Mo maximum")],
    idempotency_key: Annotated[uuid.UUID | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any]:
    settings = get_settings()
    session = _session_for(repo, session_id, user, allow_admin=False)
    if session.status in CLOSED_STATUSES:
        raise ProblemError(409, "Séance terminée", "La liste de cette séance est déjà produite.", "conflict")

    photo = await read_photo(file, settings.max_photo_bytes)

    sid = str(session_id)
    if idempotency_key:
        photo_id = str(uuid.uuid5(IDEMPOTENCY_NS, f"{sid}|{user.id}|{idempotency_key}"))
    else:
        photo_id = str(uuid.uuid4())
    headers = photo_uploaded_headers(photo, sid, photo_id, user.id)

    try:
        saved, _created = repo.create_photo(
            sid,
            photo_id,
            photo,
            user.id,
            settings.max_photos_per_session,
            publish=lambda: publisher.publish_photo(sid, photo.data, headers),
        )
    except SessionNotFound as exc:
        raise ProblemError(404, "Séance introuvable", slug="not-found") from exc
    except PhotoLimitReached as exc:
        raise ProblemError(
            409,
            "Limite de photos atteinte",
            f"{settings.max_photos_per_session} photos maximum par séance.",
            "photo-limit",
        ) from exc
    except PublishError as exc:
        raise ProblemError(
            503, "Service indisponible", "La photo n'a pas pu être transmise, réessayez.", "unavailable"
        ) from exc
    return saved


@app.get(PREFIX + "/sessions")
def get_sessions(module_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
    return list_sessions(get_settings().database_url, module_id, user)


@app.post(PREFIX + "/sessions", status_code=201)
def post_session(body: SessionCreate, user: User) -> dict[str, Any]:
    return create_session(get_settings().database_url, body, user)
