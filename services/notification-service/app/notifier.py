"""Traitement des messages Kafka et envoi des e-mails (T29).

Pour chaque message :
  1. contrôle du contrat T09 (sinon : journalisé puis ignoré) ;
  2. verrou sur l'event_id (T39) : si un autre pod traite le même message au même moment (rééquilibrage
     du groupe Kafka avec 2 réplicas), on relira le message plus tard au lieu d'envoyer l'e-mail en double ;
     doublon ? (processed_events) → ignoré ;
  3. une notification PENDING par e-mail, identifiée par l'event_id d'origine (UNIQUE) : rejouer le
     message ne renvoie pas un e-mail déjà parti ;
  4. envoi SMTP avec 2 nouveaux essais rapides ; en cas d'échec : FAILED + raison, relançable par l'admin
     (POST /notifications/{id}/retry). Un serveur SMTP en panne ne bloque donc pas la file Kafka ;
  5. processed_events, puis commit de l'offset (fait par la boucle).
Une panne de PostgreSQL, elle, fait relire le message plus tard (TransientError).
"""

import logging
import time
import uuid
from collections.abc import Callable

from app.contracts import InvalidMessage, parse
from app.mailer import PermanentSmtpError, TransientSmtpError
from app.templates import mask_email, render

log = logging.getLogger(__name__)
ADMINS = "admins"
# Une alerte « absences répétées » par étudiant et par message : identifiant déterministe
ABSENCE_NAMESPACE = uuid.UUID("0b6f5d2e-7c41-4f3a-9e8d-5a2c1b7e9f60")


class TransientError(Exception):
    """PostgreSQL indisponible : le message sera relu, l'offset n'est pas commité."""


class RetryRefused(Exception):
    """La notification ne peut pas être relancée (déjà envoyée, ou données effacées)."""


class Notifier:
    def __init__(
        self,
        repo,
        mailer,
        app_url: str,
        admin_email: str,
        absence_threshold: int = 3,
        quick_retries: tuple[float, ...] = (1, 3),
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.repo, self.mailer = repo, mailer
        self.app_url, self.admin_email = app_url, admin_email
        self.absence_threshold = absence_threshold
        self.quick_retries, self.sleep = quick_retries, sleep

    # --- Kafka --------------------------------------------------------------------------------
    def handle(self, topic: str, value: bytes | None) -> str:
        """Renvoie « SENT », « FAILED » ou « duplicate » ; lève InvalidMessage ou TransientError."""
        doc = parse(topic, value)
        event_id, data = doc["event_id"], doc["data"]
        try:
            if not self.repo.try_lock(event_id):
                raise TransientError(
                    "message en cours de traitement par un autre pod, nouvel essai plus tard"
                )
            try:
                if self.repo.is_processed(event_id):
                    return "duplicate"
                if topic == "attendance.generated":
                    outcomes = [self._attendance_ready(event_id, data)]
                    outcomes += self._repeated_absences(event_id, data)
                else:
                    outcomes = [
                        self.deliver(
                            event_id, data["template"], data["to"], data["params"], data.get("session_id")
                        )
                    ]
                self.repo.mark_processed(event_id, topic)
            finally:
                self.repo.unlock(event_id)
        except (InvalidMessage, TransientError):
            raise
        except Exception as exc:  # psycopg.OperationalError, etc.
            raise TransientError(f"PostgreSQL : {exc}") from exc
        return ", ".join(outcomes)

    def _attendance_ready(self, event_id: str, data: dict) -> str:
        keep = (
            "session_id",
            "module_code",
            "module_name",
            "date",
            "start_time",
            "present",
            "absent",
            "flagged",
            "unknown_faces",
        )
        params = {k: data[k] for k in keep if k in data}
        return self.deliver(event_id, "ATTENDANCE_READY", data["teacher_email"], params, data["session_id"])

    def _repeated_absences(self, event_id: str, data: dict) -> list[str]:
        """Bonus : alerte quand un étudiant atteint 3, 6, 9… absences dans le module."""
        ids = data.get("absent_student_ids") or []
        if self.absence_threshold <= 0 or not ids:
            return []
        outcomes = []
        for a in self.repo.absences(data["session_id"], ids):
            if a.count >= self.absence_threshold and a.count % self.absence_threshold == 0:
                source = str(uuid.uuid5(ABSENCE_NAMESPACE, f"{event_id}:{a.student_id}"))
                params = {"module_code": data["module_code"], "absences": a.count, "first_name": a.first_name}
                outcomes.append(
                    "absence:" + self.deliver(source, "REPEATED_ABSENCE", a.email, params, data["session_id"])
                )
        return outcomes

    # --- Envoi ---------------------------------------------------------------------------------
    def _address(self, to: str) -> str:
        if to == ADMINS:
            if not self.admin_email:
                raise TransientSmtpError("ADMIN_EMAIL n'est pas configuré")
            return self.admin_email
        return to

    def deliver(
        self, source_event_id: str, template: str, to: str, params: dict, session_id: str | None
    ) -> str:
        email = render(template, params, self.app_url)
        masked = ADMINS if to == ADMINS else mask_email(to)
        nid, status = self.repo.claim(
            source_event_id, template, to, masked, email.subject, params, session_id
        )
        if status == "SENT":
            return "duplicate"
        return self._send(nid, to, email, retries=self.quick_retries)

    def _send(self, nid: str, to: str, email, retries: tuple[float, ...]) -> str:
        last: Exception | None = None
        for attempt in range(len(retries) + 1):
            try:
                self.mailer.send(self._address(to), email)
                self.repo.mark_sent(nid)
                return "SENT"
            except PermanentSmtpError as exc:
                last = exc
                break
            except TransientSmtpError as exc:
                last = exc
                if attempt < len(retries):
                    self.sleep(retries[attempt])
        log.warning("notification %s en échec : %s", nid, last)
        self.repo.mark_failed(nid, str(last))
        return "FAILED"

    # --- Relance (API REST, admin) ------------------------------------------------------------
    def retry(self, nid: str) -> str:
        row = self.repo.for_retry(nid)
        if row is None:
            raise LookupError(nid)
        template, recipient, params, status = row
        if status != "FAILED":
            raise RetryRefused(f"la notification est en état {status}, pas FAILED")
        if not recipient or params is None:
            raise RetryRefused("adresse ou paramètres effacés : relance impossible")
        email = render(template, params, self.app_url)
        return self._send(nid, recipient, email, retries=())
