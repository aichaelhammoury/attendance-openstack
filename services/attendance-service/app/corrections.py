"""Correction manuelle de la liste P/A par l'enseignant (T34, Sprint 07).

PATCH /api/attendance/sessions/{session_id}/attendance/{student_id}  {"status": "P"|"A", "reason": "..."}

Dans une seule transaction :
  1. la ligne attendance passe en source = MANUAL, avec corrected_by (ID Keystone), corrected_at
     et la raison ;
     la comparaison P/A (T32) ne l'écrasera plus jamais ;
  2. une ligne est écrite dans auth.audit_log : qui, quand, ancien et nouveau statut, raison.
Seul l'enseignant de la séance corrige (vérifié dans main.py) ; la liste doit être produite (READY).
"""

from typing import Any, Literal, Protocol

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from app.attendance import SessionNotReady

AUDIT_ACTION = "ATTENDANCE_CORRECTED"


class CorrectionBody(BaseModel):
    """AttendanceCorrection du contrat T04."""

    status: Literal["P", "A"]
    reason: str = Field(min_length=3, max_length=200)

    @field_validator("reason", mode="before")
    @classmethod
    def _strip(cls, value: Any) -> Any:
        # « ␣␣ » ne doit pas passer pour une raison : on enlève les espaces avant de compter
        return value.strip() if isinstance(value, str) else value


class StudentNotOnList(Exception):
    """L'étudiant n'a pas de ligne de présence dans cette séance (absent de la liste officielle) : 404."""


SQL_SESSION_STATUS = "SELECT status FROM attendance.sessions WHERE id = %s"
SQL_LOCK = """
SELECT id, status, source FROM attendance.attendance
WHERE session_id = %s AND student_id = %s FOR UPDATE
"""
SQL_UPDATE = """
UPDATE attendance.attendance
SET status = %(status)s, source = 'MANUAL', corrected_by = %(actor)s, corrected_at = now(),
    correction_reason = %(reason)s, updated_at = now()
WHERE id = %(id)s
"""
SQL_AUDIT = """
INSERT INTO auth.audit_log (actor_id, action, table_name, record_id, details)
VALUES (%s, %s, 'attendance.attendance', %s, %s)
"""
SQL_RECORD = """
SELECT a.student_id::text, r.cne, r.first_name, r.last_name, a.status, a.source, a.confidence::float,
       a.corrected_by, a.correction_reason, a.updated_at
FROM attendance.attendance a
JOIN attendance.session_roster r ON r.session_id = a.session_id AND r.student_id = a.student_id
WHERE a.id = %s
"""


def correct(conn, session_id: str, student_id: str, body: CorrectionBody, actor: str) -> dict[str, Any]:
    """À appeler dans une transaction. Renvoie l'AttendanceRecord corrigé (format du contrat)."""
    session = conn.execute(SQL_SESSION_STATUS, (session_id,)).fetchone()
    if session is None:
        raise LookupError(session_id)
    if session[0] != "READY":
        raise SessionNotReady(session[0])
    row = conn.execute(SQL_LOCK, (session_id, student_id)).fetchone()
    if row is None:
        raise StudentNotOnList(student_id)
    attendance_id, before_status, before_source = row
    conn.execute(
        SQL_UPDATE, {"status": body.status, "actor": actor, "reason": body.reason, "id": attendance_id}
    )
    details = {
        "session_id": session_id,
        "student_id": student_id,
        "before": {"status": before_status, "source": before_source},
        "after": {"status": body.status, "source": "MANUAL"},
        "reason": body.reason,
    }
    conn.execute(SQL_AUDIT, (actor, AUDIT_ACTION, attendance_id, Jsonb(details)))
    sid, cne, first, last, status, source, conf, by, reason, updated = conn.execute(
        SQL_RECORD, (attendance_id,)
    ).fetchone()
    return {
        "student_id": sid,
        "cne": cne,
        "first_name": first,
        "last_name": last,
        "status": status,
        "source": source,
        "confidence": round(conf, 3) if conf is not None else None,
        "corrected_by": by,
        "correction_reason": reason,
        "updated_at": updated.isoformat(),
    }


class CorrectionStore(Protocol):
    def correct(
        self, session_id: str, student_id: str, body: CorrectionBody, actor: str
    ) -> dict[str, Any]: ...


class PostgresCorrectionStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def correct(self, session_id: str, student_id: str, body: CorrectionBody, actor: str) -> dict[str, Any]:
        import psycopg

        # with connect : COMMIT si tout passe, ROLLBACK sinon (correction et audit ensemble ou rien)
        with psycopg.connect(self._dsn, connect_timeout=5) as conn:
            return correct(conn, session_id, student_id, body, actor)
