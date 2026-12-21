"""attendance-service : séances, photos de classe, présences P/A et export (T24, T27, T32).

Contrat : docs/T04-microservices/openapi/attendance-service.yaml
  GET  /health/live, /health/ready
  GET  /api/attendance/sessions?module_id=…           (teacher du module ou admin)
  POST /api/attendance/sessions                        (teacher du module) → 201
  GET  /api/attendance/sessions/{session_id}         (teacher de la séance ou admin) → détail et statut
  POST /api/attendance/sessions/{session_id}/photos   (teacher de la séance) → 202 + photo.uploaded
  POST /api/attendance/sessions/{session_id}/close    (teacher de la séance) → fin de l'envoi des photos
  GET  /api/attendance/sessions/{session_id}/photos   (teacher de la séance ou admin)
  GET  /api/attendance/sessions/{session_id}/recognized (teacher de la séance ou admin) — T27
  GET  /api/attendance/sessions/{session_id}/attendance?status=P|A (teacher de la séance ou admin) — T32
  GET  /api/attendance/sessions/{session_id}/export?format=csv|xlsx (teacher de la séance ou admin) — T32
  PATCH /api/attendance/sessions/{session_id}/attendance/{student_id} (teacher de la séance) — T34
Consommateur Kafka faces.recognized (T27, app/worker.py) lancé au démarrage si CONSUMER_ENABLED=true ;
une fois la séance terminée (POST /close), la dernière photo traitée déclenche la comparaison P/A et
attendance.generated (T32) ; si tout est déjà traité, /close la déclenche lui-même.
La correction manuelle (PATCH, T34) passe la ligne en MANUAL et écrit dans auth.audit_log
(app/corrections.py).
"""

import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import anyio
from fastapi import Depends, FastAPI, File, Header, Query, UploadFile
from fastapi.responses import JSONResponse, Response

from app.attendance import AttendanceStore, NoPhotos, PostgresAttendanceStore, SessionNotReady
from app.config import get_settings
from app.corrections import CorrectionBody, CorrectionStore, PostgresCorrectionStore, StudentNotOnList
from app.events import KafkaPublisher, Publisher, PublishError, photo_uploaded_headers
from app.export import CSV_TYPE, XLSX_TYPE, filename, to_csv, to_xlsx
from app.guard import Credentials, JwksKeySource, JwtGuard, Principal
from app.photos import read_photo
from app.problems import ProblemError, install_problem_handlers
from app.recognition import PostgresRecognitionStore, RecognitionStore
from app.repository import (
    PhotoLimitReached,
    PostgresRepository,
    Repository,
    SessionClosed,
    SessionNotFound,
)
from app.sessions import SessionCreate, create_session, list_sessions, session_detail
from app.worker import Health
from app.worker import start as start_worker

SERVICE = "attendance-service"
VERSION = os.getenv("APP_VERSION", "0.1.0")
PREFIX = "/api/attendance"
# Espace de noms des photo_id dérivés de l'Idempotency-Key (même clé = même photo)
IDEMPOTENCY_NS = uuid.UUID("6f1c3a52-2b8e-4d1e-9a3b-24a7e1f0c901")

health = Health()


@asynccontextmanager
async def lifespan(_app):
    settings = get_settings()
    stop = threading.Event()
    if settings.consumer_enabled:
        logging.basicConfig(level=logging.INFO)
        # Producteur dédié au consommateur : il publie attendance.generated (T32)
        store = PostgresRecognitionStore(
            settings.database_url, KafkaPublisher(settings.kafka_bootstrap, settings.kafka_timeout_s)
        )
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
    attendance: AttendanceStore | None = None
    corrections: CorrectionStore | None = None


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


def get_attendance_store() -> AttendanceStore:
    if _Lazy.attendance is None:
        _Lazy.attendance = PostgresAttendanceStore(get_settings().database_url)
    return _Lazy.attendance


def get_correction_store() -> CorrectionStore:
    if _Lazy.corrections is None:
        _Lazy.corrections = PostgresCorrectionStore(get_settings().database_url)
    return _Lazy.corrections


def current_user(credentials: Credentials, guard: Annotated[JwtGuard, Depends(get_guard)]) -> Principal:
    """JWT RS256 d'auth-service vérifié localement (guard.py de T17) : 401 si absent, invalide ou expiré."""
    return guard.authenticate(credentials)


User = Annotated[Principal, Depends(current_user)]
Repo = Annotated[Repository, Depends(get_repo)]
Pub = Annotated[Publisher, Depends(get_publisher)]
Recognition = Annotated[RecognitionStore, Depends(get_recognition_store)]
Attendance = Annotated[AttendanceStore, Depends(get_attendance_store)]
Corrections = Annotated[CorrectionStore, Depends(get_correction_store)]


def _session_for(repo: Repository, session_id: uuid.UUID, user: Principal, allow_admin: bool):
    session = repo.get_session(str(session_id))
    if session is None:
        raise ProblemError(404, "Séance introuvable", slug="not-found")
    if session.teacher_id == user.id and user.has_any("teacher"):
        return session
    if allow_admin and user.has_any("admin"):
        return session
    raise ProblemError(403, "Accès refusé", "Cette séance n'appartient pas à cet enseignant.", "forbidden")


# Les envois de photos attendent PostgreSQL puis Kafka : ils passent par des threads à part, pour que le
# service réponde toujours à /health/live (défaut trouvé par T40). Chaque envoi tient une connexion
# PostgreSQL : le nombre d'envois simultanés par pod est donc limité, les suivants attendent leur tour.
MAX_PARALLEL_UPLOADS = 10
_upload_slots = anyio.CapacityLimiter(MAX_PARALLEL_UPLOADS)


# --- Routes ---------------------------------------------------------------------------------
@app.get("/health/live")
async def live() -> dict:  # async : répond même si tous les threads sont occupés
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


@app.get(PREFIX + "/sessions/{session_id}")
def get_session(session_id: uuid.UUID, user: User, repo: Repo) -> dict[str, Any]:
    """Détail et statut de la séance (OPEN, PROCESSING, READY, FAILED) : l'UI le suit après /close."""
    _session_for(repo, session_id, user, allow_admin=True)
    detail = session_detail(get_settings().database_url, session_id)
    if detail is None:  # supprimée entre les deux lectures
        raise ProblemError(404, "Séance introuvable", slug="not-found")
    return detail


@app.get(PREFIX + "/sessions/{session_id}/photos")
def list_photos(session_id: uuid.UUID, user: User, repo: Repo) -> list[dict[str, Any]]:
    _session_for(repo, session_id, user, allow_admin=True)
    return repo.list_photos(str(session_id))


@app.get(PREFIX + "/sessions/{session_id}/recognized")
def recognized(session_id: uuid.UUID, user: User, repo: Repo, store: Recognition) -> dict[str, Any]:
    """IDs reconnus et meilleure confiance par étudiant, avant la comparaison P/A (T27, RecognizedSummary)."""
    _session_for(repo, session_id, user, allow_admin=True)
    return store.summary(str(session_id))


def _ready_sheet(store: AttendanceStore, session_id: uuid.UUID) -> dict[str, Any]:
    try:
        return store.sheet(str(session_id))
    except SessionNotReady as exc:
        raise ProblemError(
            409,
            "Liste pas encore prête",
            f"La reconnaissance de cette séance n'est pas terminée (statut {exc.status}).",
            "not-ready",
        ) from exc


@app.get(PREFIX + "/sessions/{session_id}/attendance")
def attendance_sheet(
    session_id: uuid.UUID,
    user: User,
    repo: Repo,
    store: Attendance,
    status: Annotated[Literal["P", "A"] | None, Query()] = None,
) -> dict[str, Any]:
    """Liste P/A de la séance (T32, AttendanceSheet) ; 409 tant que la séance n'est pas READY."""
    _session_for(repo, session_id, user, allow_admin=True)
    sheet = _ready_sheet(store, session_id)
    records = [r for r in sheet["records"] if status is None or r["status"] == status]
    return {
        "session_id": sheet["session_id"],
        "counts": sheet["counts"],
        "records": records,
        "flagged": sheet["flagged"],
    }


@app.patch(PREFIX + "/sessions/{session_id}/attendance/{student_id}")
def correct_attendance(
    session_id: uuid.UUID,
    student_id: uuid.UUID,
    body: CorrectionBody,
    user: User,
    repo: Repo,
    store: Corrections,
) -> dict[str, Any]:
    """Correction manuelle (T34) : enseignant de la séance seulement, raison obligatoire, audit_log."""
    _session_for(repo, session_id, user, allow_admin=False)  # l'admin consulte mais ne corrige pas
    try:
        return store.correct(str(session_id), str(student_id), body, user.id)
    except SessionNotReady as exc:
        raise ProblemError(
            409,
            "Liste pas encore prête",
            f"La reconnaissance de cette séance n'est pas terminée (statut {exc.status}).",
            "not-ready",
        ) from exc
    except StudentNotOnList as exc:
        raise ProblemError(
            404,
            "Étudiant introuvable",
            "Cet étudiant n'est pas sur la liste officielle de la séance.",
            "not-found",
        ) from exc
    except LookupError as exc:
        raise ProblemError(404, "Séance introuvable", slug="not-found") from exc


@app.get(PREFIX + "/sessions/{session_id}/export")
def export_sheet(
    session_id: uuid.UUID,
    user: User,
    repo: Repo,
    store: Attendance,
    format: Annotated[Literal["csv", "xlsx", "pdf"], Query()] = "csv",  # noqa: A002 (nom du contrat)
) -> Response:
    """Export CSV ou Excel (T32) : colonnes cne;nom;prenom;statut. PDF = bonus, pas encore disponible."""
    _session_for(repo, session_id, user, allow_admin=True)
    if format == "pdf":
        raise ProblemError(400, "Format non disponible", "L'export PDF (bonus) n'est pas encore disponible.")
    sheet = _ready_sheet(store, session_id)
    body, media = (to_csv(sheet), CSV_TYPE) if format == "csv" else (to_xlsx(sheet), XLSX_TYPE)
    disposition = f'attachment; filename="{filename(sheet, format)}"'
    return Response(body, media_type=media, headers={"Content-Disposition": disposition})


def _closed(status: str) -> ProblemError:
    return ProblemError(
        409, "Séance terminée", f"Plus aucune photo n'est acceptée (statut {status}).", "conflict"
    )


@app.post(PREFIX + "/sessions/{session_id}/close")
def close_session(
    session_id: uuid.UUID, user: User, repo: Repo, store: Attendance, publisher: Pub
) -> dict[str, Any]:
    """L'enseignant a envoyé toutes ses photos : la séance passe en PROCESSING, puis READY (ou FAILED).

    READY tout de suite si les photos sont déjà traitées. Un second appel renvoie le statut actuel.
    """
    _session_for(repo, session_id, user, allow_admin=False)
    try:
        status = store.close(str(session_id), publisher)
    except NoPhotos as exc:
        raise ProblemError(
            409, "Aucune photo", "Envoyez au moins une photo avant de terminer la séance.", "no-photos"
        ) from exc
    except PublishError as exc:
        raise ProblemError(
            503, "Service indisponible", "La séance n'a pas pu être terminée, réessayez.", "unavailable"
        ) from exc
    except LookupError as exc:
        raise ProblemError(404, "Séance introuvable", slug="not-found") from exc
    return {"session_id": str(session_id), "status": status}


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

    def check_session() -> None:
        session = _session_for(repo, session_id, user, allow_admin=False)
        if session.status != "OPEN":
            raise _closed(session.status)

    await anyio.to_thread.run_sync(check_session, limiter=_upload_slots)
    photo = await read_photo(file, settings.max_photo_bytes)

    sid = str(session_id)
    if idempotency_key:
        photo_id = str(uuid.uuid5(IDEMPOTENCY_NS, f"{sid}|{user.id}|{idempotency_key}"))
    else:
        photo_id = str(uuid.uuid4())
    headers = photo_uploaded_headers(photo, sid, photo_id, user.id)

    def save_and_publish() -> dict[str, Any]:
        saved, _created = repo.create_photo(
            sid,
            photo_id,
            photo,
            user.id,
            settings.max_photos_per_session,
            publish=lambda: publisher.publish_photo(sid, photo.data, headers),
        )
        return saved

    try:
        return await anyio.to_thread.run_sync(save_and_publish, limiter=_upload_slots)
    except SessionNotFound as exc:
        raise ProblemError(404, "Séance introuvable", slug="not-found") from exc
    except SessionClosed as exc:
        raise _closed(exc.status) from exc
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


@app.get(PREFIX + "/sessions")
def get_sessions(module_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
    return list_sessions(get_settings().database_url, module_id, user)


@app.post(PREFIX + "/sessions", status_code=201)
def post_session(body: SessionCreate, user: User) -> dict[str, Any]:
    return create_session(get_settings().database_url, body, user)
