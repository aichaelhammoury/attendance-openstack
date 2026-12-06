"""notification-service (T29, Sprint 06) : e-mails déclenchés par Kafka + historique REST.

Contrat : docs/T04-microservices/openapi/notification-service.yaml
  Kafka   attendance.generated → « liste prête » à l'enseignant (+ bonus absences répétées)
          notification.send    → e-mail demandé par un autre service
  REST    GET  /api/notifications/notifications            admin : tout ; teacher : ses séances
          GET  /api/notifications/notifications/{id}
          POST /api/notifications/notifications/{id}/retry admin, notification FAILED seulement
  Sondes  GET /health/live (thread Kafka vivant), GET /health/ready (boucle Kafka active)
WORKER_ENABLED=0 désactive la boucle Kafka (tests, CI).
"""

import logging
import os
import threading
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.guard import Credentials, JwksKeySource, JwtGuard, Principal
from app.mailer import PermanentSmtpError, SmtpMailer, TransientSmtpError
from app.notifier import Notifier, RetryRefused
from app.problems import ProblemError, install_problem_handlers
from app.templates import TEMPLATES
from app.worker import Health

SERVICE = "notification-service"
VERSION = os.getenv("APP_VERSION", "0.1.0")
PREFIX = "/api/notifications/notifications"

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
health = Health()
stop = threading.Event()


class _Deps:
    """Clients créés à la demande : remplacés par des faux dans les tests."""

    guard: JwtGuard | None = None
    repo = None
    notifier: Notifier | None = None


def get_repo():
    if _Deps.repo is None:
        from app.repository import Repository

        _Deps.repo = Repository(get_settings().database_url)
    return _Deps.repo


def build_notifier(repo) -> Notifier:
    s = get_settings()
    mailer = SmtpMailer(s.smtp_host, s.smtp_port, s.smtp_user, s.smtp_password, s.smtp_from, s.smtp_starttls)
    return Notifier(repo, mailer, s.app_url, s.admin_email, s.repeated_absence_threshold)


def get_notifier() -> Notifier:
    if _Deps.notifier is None:
        _Deps.notifier = build_notifier(get_repo())
    return _Deps.notifier


def get_guard() -> JwtGuard:
    if _Deps.guard is None:
        s = get_settings()
        _Deps.guard = JwtGuard(JwksKeySource(s.jwks_url), issuer=s.jwt_issuer)
    return _Deps.guard


def current_user(credentials: Credentials, guard: Annotated[JwtGuard, Depends(get_guard)]) -> Principal:
    return guard.authenticate(credentials)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.getenv("WORKER_ENABLED", "1") == "1":
        from app.repository import Repository
        from app.worker import start

        # Connexion PostgreSQL propre au thread Kafka (psycopg : une connexion par thread)
        repo = Repository(get_settings().database_url)
        health.thread = threading.Thread(
            target=start,
            args=(get_settings(), build_notifier(repo), repo, stop, health),
            name="consumer",
            daemon=True,
        )
        health.thread.start()
    yield
    stop.set()
    if health.thread is not None:
        health.thread.join(timeout=15)


app = FastAPI(title=SERVICE, version=VERSION, lifespan=lifespan)
install_problem_handlers(app)

User = Annotated[Principal, Depends(current_user)]
Repo = Annotated[Any, Depends(get_repo)]
NotifierDep = Annotated[Notifier, Depends(get_notifier)]
Status = Literal["PENDING", "SENT", "FAILED"]


def _require_staff(user: Principal) -> bool:
    """True pour l'admin (voit tout), False pour un enseignant (voit ses séances) ; 403 sinon."""
    if user.has_any("admin"):
        return True
    if user.has_any("teacher"):
        return False
    raise ProblemError(403, "Accès refusé", "Rôle insuffisant.", "forbidden")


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


@app.get(PREFIX)
def list_notifications(
    user: User,
    repo: Repo,
    template: Literal[TEMPLATES] | None = None,  # type: ignore[valid-type]
    status: Status | None = None,
    session_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    is_admin = _require_staff(user)
    return repo.list(template, status, str(session_id) if session_id else None, None if is_admin else user.id)


def _visible(repo, user: Principal, notification_id: uuid.UUID) -> dict[str, Any]:
    is_admin = _require_staff(user)
    found = repo.get(str(notification_id))
    if found is None:
        raise ProblemError(404, "Notification introuvable", slug="not-found")
    if not is_admin and repo.teacher_of(found["session_id"]) != user.id:
        raise ProblemError(
            403, "Accès refusé", "Cette notification ne concerne pas vos séances.", "forbidden"
        )
    return found


@app.get(PREFIX + "/{notification_id}")
def get_notification(notification_id: uuid.UUID, user: User, repo: Repo) -> dict[str, Any]:
    return _visible(repo, user, notification_id)


@app.post(PREFIX + "/{notification_id}/retry", status_code=202)
def retry_notification(
    notification_id: uuid.UUID, user: User, repo: Repo, notifier: NotifierDep
) -> dict[str, Any]:
    if not user.has_any("admin"):
        raise ProblemError(403, "Accès refusé", "Seul l'administrateur peut relancer un envoi.", "forbidden")
    nid = str(notification_id)
    try:
        outcome = notifier.retry(nid)
    except LookupError as exc:
        raise ProblemError(404, "Notification introuvable", slug="not-found") from exc
    except RetryRefused as exc:
        raise ProblemError(409, "Relance impossible", str(exc), "conflict") from exc
    except (TransientSmtpError, PermanentSmtpError) as exc:  # ne devrait pas sortir de retry()
        raise ProblemError(503, "Serveur SMTP indisponible", str(exc), "unavailable") from exc
    if outcome != "SENT":
        detail = (repo.get(nid) or {}).get("last_error") or "envoi refusé"
        raise ProblemError(503, "Serveur SMTP indisponible", detail, "unavailable")
    return repo.get(nid)
