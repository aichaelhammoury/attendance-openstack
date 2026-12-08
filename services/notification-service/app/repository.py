"""Accès à PostgreSQL : schéma notification (T12 + V6). Lit aussi attendance et students pour le bonus
« absences répétées » et pour qu'un enseignant ne voie que les notifications de ses séances."""

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)

COLUMNS = (
    "id::text, template, channel, recipient_masked, subject, status, attempts, last_error, "
    "session_id::text, source_event_id::text, created_at, sent_at"
)
SQL_CLAIM = (
    "INSERT INTO notification.notifications (template, recipient_masked, recipient, subject, params, "
    "session_id, source_event_id) VALUES (%s, %s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (source_event_id) DO NOTHING"
)
SQL_BY_EVENT = "SELECT id::text, status FROM notification.notifications WHERE source_event_id = %s"
# T39 : un seul pod traite un même message à la fois (verrou PostgreSQL lié à la connexion, libéré
# automatiquement si le pod meurt). Même principe que faces.processed_events dans face-recognition.
SQL_TRY_LOCK = "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))"
SQL_UNLOCK = "SELECT pg_advisory_unlock(hashtextextended(%s, 0))"
SQL_SENT = (
    "UPDATE notification.notifications SET status = 'SENT', sent_at = now(), attempts = attempts + 1, "
    "last_error = NULL, recipient = NULL, params = NULL WHERE id = %s"
)
SQL_FAILED = (
    "UPDATE notification.notifications SET status = 'FAILED', attempts = attempts + 1, last_error = %s "
    "WHERE id = %s"
)
SQL_GET = f"SELECT {COLUMNS} FROM notification.notifications WHERE id = %s"
SQL_FOR_RETRY = "SELECT template, recipient, params, status FROM notification.notifications WHERE id = %s"
SQL_IS_PROCESSED = "SELECT 1 FROM notification.processed_events WHERE event_id = %s"
SQL_MARK_PROCESSED = (
    "INSERT INTO notification.processed_events (event_id, event_type) VALUES (%s, %s) ON CONFLICT DO NOTHING"
)
SQL_PURGE = "DELETE FROM notification.notifications WHERE created_at < now() - make_interval(days => %s)"
SQL_TEACHER_OF = "SELECT teacher_id FROM attendance.sessions WHERE id = %s"
# Bonus : nombre d'absences de chaque étudiant dans le module de la séance (toutes séances confondues)
SQL_ABSENCES = """
SELECT st.id::text, st.email, st.first_name, count(*) AS absences
FROM attendance.attendance a
JOIN attendance.sessions s  ON s.id = a.session_id
JOIN students.students st   ON st.id = a.student_id
WHERE a.status = 'A'
  AND a.student_id = ANY(%s::uuid[])
  AND s.module_id = (SELECT module_id FROM attendance.sessions WHERE id = %s)
GROUP BY st.id, st.email, st.first_name
"""


@dataclass(frozen=True)
class Absences:
    student_id: str
    email: str
    first_name: str
    count: int


def to_api(row: tuple) -> dict[str, Any]:
    (nid, template, channel, masked, subject, status, attempts, error, sid, source, created, sent) = row
    return {
        "id": nid,
        "template": template,
        "channel": channel,
        "recipient_masked": masked,  # jamais l'adresse complète
        "subject": subject,
        "status": status,
        "attempts": attempts,
        "last_error": error,
        "session_id": sid,
        "source_event_id": source,
        "created_at": created.isoformat(),
        "sent_at": sent.isoformat() if isinstance(sent, datetime) else None,
    }


class Repository:
    """Connexion unique en autocommit, rouverte automatiquement après une panne."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self._conn = None

    def _connection(self):
        import psycopg

        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.dsn, autocommit=True, connect_timeout=10)
        return self._conn

    def _run(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            with self._connection().cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall() if cur.description else []
        except Exception:
            if self._conn is not None:
                self._conn.close()
            self._conn = None
            raise

    # --- Envoi -------------------------------------------------------------------------------
    def claim(
        self,
        source_event_id: str,
        template: str,
        recipient: str,
        masked: str,
        subject: str,
        params: dict,
        session_id: str | None,
    ) -> tuple[str, str]:
        """Crée la notification PENDING (ou retrouve celle de cet événement). Renvoie (id, status)."""
        self._run(
            SQL_CLAIM, (template, masked, recipient, subject, json.dumps(params), session_id, source_event_id)
        )
        nid, status = self._run(SQL_BY_EVENT, (source_event_id,))[0]
        return nid, status

    def mark_sent(self, notification_id: str) -> None:
        self._run(SQL_SENT, (notification_id,))

    def mark_failed(self, notification_id: str, error: str) -> None:
        self._run(SQL_FAILED, (error[:500], notification_id))

    def try_lock(self, event_id: str) -> bool:
        """True si ce pod obtient le message ; False si un autre pod le traite en ce moment."""
        return bool(self._run(SQL_TRY_LOCK, ("notification:" + event_id,))[0][0])

    def unlock(self, event_id: str) -> None:
        try:
            self._run(SQL_UNLOCK, ("notification:" + event_id,))
        except Exception:  # connexion perdue : PostgreSQL a déjà libéré le verrou
            log.warning("verrou %s : connexion perdue, verrou déjà libéré", event_id)

    def is_processed(self, event_id: str) -> bool:
        return bool(self._run(SQL_IS_PROCESSED, (event_id,)))

    def mark_processed(self, event_id: str, event_type: str) -> None:
        self._run(SQL_MARK_PROCESSED, (event_id, event_type))

    def absences(self, session_id: str, student_ids: list[str]) -> list[Absences]:
        if not student_ids:
            return []
        return [Absences(*row) for row in self._run(SQL_ABSENCES, (student_ids, session_id))]

    def purge(self, days: int) -> int:
        with self._connection().cursor() as cur:
            cur.execute(SQL_PURGE, (days,))
            return cur.rowcount

    # --- API REST -----------------------------------------------------------------------------
    def get(self, notification_id: str) -> dict[str, Any] | None:
        rows = self._run(SQL_GET, (notification_id,))
        return to_api(rows[0]) if rows else None

    def for_retry(self, notification_id: str) -> tuple[str, str | None, dict | None, str] | None:
        rows = self._run(SQL_FOR_RETRY, (notification_id,))
        return rows[0] if rows else None

    def teacher_of(self, session_id: str | None) -> str | None:
        if not session_id:
            return None
        rows = self._run(SQL_TEACHER_OF, (session_id,))
        return rows[0][0] if rows else None

    def list(
        self, template: str | None, status: str | None, session_id: str | None, teacher_id: str | None
    ) -> list[dict[str, Any]]:
        where, params = [], []
        for column, value in (("template", template), ("status", status), ("session_id", session_id)):
            if value:
                where.append(f"{column} = %s")
                params.append(value)
        if teacher_id is not None:  # un enseignant ne voit que les notifications de ses séances
            where.append("session_id IN (SELECT id FROM attendance.sessions WHERE teacher_id = %s)")
            params.append(teacher_id)
        sql = f"SELECT {COLUMNS} FROM notification.notifications"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY created_at DESC LIMIT 200"
        return [to_api(r) for r in self._run(sql, tuple(params))]

    def ping(self) -> None:
        self._run("SELECT 1")
