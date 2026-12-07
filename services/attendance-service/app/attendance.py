"""Comparaison P/A et liste de présence (T32, Sprint 07).

L'enseignant envoie ses photos une par une (séance OPEN), puis termine la séance (POST /close) : elle passe
en PROCESSING et plus aucune photo n'est acceptée. Quand la dernière photo d'une séance PROCESSING est
traitée (RECOGNIZED ou FAILED), ou tout de suite à la clôture si tout est déjà traité, on compare les reconnus
(attendance.recognized_faces, T27) à la liste copiée à la création de la séance (attendance.session_roster) :
  - sur la liste officielle ET reconnu   -> P (confiance = meilleur score sur toutes les photos) ;
  - sur la liste officielle, non reconnu -> A ;
  - reconnu mais hors liste officielle   -> « signalé » (calculé à la lecture, jamais écrit dans attendance).
Le résultat est écrit dans attendance.attendance, la séance passe en READY et attendance.generated est publié.

Une correction manuelle (source = MANUAL, PATCH de T34) n'est jamais écrasée par la reconnaissance.
Si toutes les photos ont échoué, la séance passe en FAILED sans liste : sinon tout le monde serait « absent ».
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

TOPIC_ATTENDANCE_GENERATED = "attendance.generated"
# event_id déterministe par séance : un message relu après un échec produit le même événement,
# que notification-service (T29) ignore grâce à sa table processed_events (pas de second e-mail).
EVENT_NS = uuid.UUID("0b7f2c3e-5d41-4a8e-9c6b-3e2f1a0d7c55")

SQL_PENDING = """
SELECT count(*) FILTER (WHERE status IN ('UPLOADED', 'STORED')),
       count(*) FILTER (WHERE status = 'RECOGNIZED'),
       coalesce(sum(unknown_faces), 0)
FROM attendance.class_photos WHERE session_id = %s
"""
SQL_SESSION_LOCK = "SELECT status FROM attendance.sessions WHERE id = %s FOR UPDATE"
SQL_SET_STATUS = "UPDATE attendance.sessions SET status = %s WHERE id = %s"
SQL_PHOTO_TOTAL = "SELECT count(*) FROM attendance.class_photos WHERE session_id = %s"
# Une ligne par étudiant de la liste officielle ; une correction manuelle reste telle quelle.
SQL_UPSERT_ATTENDANCE = """
INSERT INTO attendance.attendance (session_id, student_id, status, source, confidence)
SELECT r.session_id, r.student_id,
       CASE WHEN best.score IS NULL THEN 'A' ELSE 'P' END, 'FACE', best.score
FROM attendance.session_roster r
LEFT JOIN (
    SELECT student_id, max(score) AS score FROM attendance.recognized_faces
    WHERE session_id = %(session_id)s GROUP BY student_id
) best ON best.student_id = r.student_id
WHERE r.session_id = %(session_id)s AND r.on_official_list
ON CONFLICT (session_id, student_id) DO UPDATE
SET status = EXCLUDED.status, confidence = EXCLUDED.confidence, updated_at = now()
WHERE attendance.attendance.source = 'FACE'
"""
SQL_SESSION_INFO = """
SELECT m.code, m.title, s.session_date, s.start_time, s.teacher_email, s.status
FROM attendance.sessions s JOIN students.modules m ON m.id = s.module_id
WHERE s.id = %s
"""
SQL_RECORDS = """
SELECT a.student_id::text, r.cne, r.first_name, r.last_name, a.status, a.source, a.confidence::float,
       a.corrected_by, a.correction_reason, a.updated_at
FROM attendance.attendance a
JOIN attendance.session_roster r ON r.session_id = a.session_id AND r.student_id = a.student_id
WHERE a.session_id = %s
ORDER BY r.last_name, r.first_name, r.cne
"""
# Reconnus hors liste officielle : inscrits au module (nom connu) ou inconnus de la séance (UUID seul).
SQL_FLAGGED = """
SELECT f.student_id::text, r.cne, r.first_name, r.last_name, max(f.score)::float
FROM attendance.recognized_faces f
LEFT JOIN attendance.session_roster r ON r.session_id = f.session_id AND r.student_id = f.student_id
WHERE f.session_id = %s AND (r.student_id IS NULL OR NOT r.on_official_list)
GROUP BY f.student_id, r.cne, r.first_name, r.last_name
ORDER BY r.last_name NULLS LAST, f.student_id
"""
SQL_UNKNOWN_FACES = (
    "SELECT coalesce(sum(unknown_faces), 0) FROM attendance.class_photos WHERE session_id = %s"
)


class NoPhotos(Exception):
    """Clôture demandée alors qu'aucune photo n'a été envoyée : 409 (la liste serait « tous absents »)."""


class SessionNotReady(Exception):
    """La liste P/A n'existe pas encore (séance OPEN, PROCESSING ou FAILED) : 409."""

    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


def generate_if_complete(conn, session_id: str) -> dict[str, Any] | None:
    """À appeler dans la transaction qui vient d'enregistrer un résultat de photo.

    Renvoie l'événement attendance.generated à publier (avant le COMMIT), ou None si la séance n'est pas
    terminée par l'enseignant (OPEN : d'autres photos peuvent arriver), si des photos sont encore en cours,
    si la liste est déjà produite, ou si toutes ses photos ont échoué (séance FAILED).
    """
    row = conn.execute(SQL_SESSION_LOCK, (session_id,)).fetchone()  # sérialise deux photos simultanées
    if row is None or row[0] != "PROCESSING":
        return None
    pending, recognized, _unknown = conn.execute(SQL_PENDING, (session_id,)).fetchone()
    if pending:
        return None
    if recognized == 0:
        conn.execute(SQL_SET_STATUS, ("FAILED", session_id))
        return None
    conn.execute(SQL_UPSERT_ATTENDANCE, {"session_id": session_id})
    conn.execute(SQL_SET_STATUS, ("READY", session_id))
    return attendance_generated_event(session_id, read_sheet(conn, session_id))


def close_session(conn, session_id: str) -> tuple[str, dict[str, Any] | None]:
    """L'enseignant termine la séance (POST /close) : OPEN -> PROCESSING, plus aucune photo acceptée.

    Si toutes les photos sont déjà traitées, la comparaison est faite tout de suite (même transaction).
    Renvoie (nouveau statut, événement à publier avant le COMMIT ou None). Un second appel ne change rien
    (double clic, nouvel essai après une coupure) : il renvoie le statut actuel.
    """
    row = conn.execute(SQL_SESSION_LOCK, (session_id,)).fetchone()
    if row is None:
        raise LookupError(session_id)
    if row[0] != "OPEN":
        return row[0], None
    if conn.execute(SQL_PHOTO_TOTAL, (session_id,)).fetchone()[0] == 0:
        raise NoPhotos(session_id)
    conn.execute(SQL_SET_STATUS, ("PROCESSING", session_id))
    event = generate_if_complete(conn, session_id)
    (status,) = conn.execute(SQL_SESSION_LOCK, (session_id,)).fetchone()
    return status, event


def read_sheet(conn, session_id: str) -> dict[str, Any]:
    """Liste P/A au format AttendanceSheet du contrat, plus les infos de séance (export, événement)."""
    info = conn.execute(SQL_SESSION_INFO, (session_id,)).fetchone()
    if info is None:
        raise LookupError(session_id)
    code, title, date, start, teacher_email, status = info
    records = [
        {
            "student_id": sid,
            "cne": cne,
            "first_name": first,
            "last_name": last,
            "status": st,
            "source": source,
            "confidence": round(conf, 3) if conf is not None else None,
            "corrected_by": by,
            "correction_reason": reason,
            "updated_at": updated.isoformat(),
        }
        for sid, cne, first, last, st, source, conf, by, reason, updated in conn.execute(
            SQL_RECORDS, (session_id,)
        ).fetchall()
    ]
    flagged = [
        {
            k: v
            for k, v in {
                "student_id": sid,
                "cne": cne,
                "first_name": first,
                "last_name": last,
                "confidence": round(conf, 3),
            }.items()
            if v is not None
        }
        for sid, cne, first, last, conf in conn.execute(SQL_FLAGGED, (session_id,)).fetchall()
    ]
    (unknown,) = conn.execute(SQL_UNKNOWN_FACES, (session_id,)).fetchone()
    present = sum(1 for r in records if r["status"] == "P")
    return {
        "session_id": session_id,
        "counts": {
            "on_official_list": len(records),
            "present": present,
            "absent": len(records) - present,
            "flagged": len(flagged),
            "unknown_faces": int(unknown),
        },
        "records": records,
        "flagged": flagged,
        "session": {
            "module_code": code,
            "module_name": title,
            "date": date.isoformat(),
            "start_time": start.strftime("%H:%M"),
            "teacher_email": teacher_email,
            "status": status,
        },
    }


def attendance_generated_event(session_id: str, sheet: dict[str, Any]) -> dict[str, Any]:
    """Événement conforme à docs/events/attendance.generated.schema.json (contrat T09)."""
    s, c = sheet["session"], sheet["counts"]
    return {
        "event_id": str(uuid.uuid5(EVENT_NS, session_id)),
        "event_type": TOPIC_ATTENDANCE_GENERATED,
        "version": 1,
        "occurred_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "producer": "attendance-service",
        "data": {
            "session_id": session_id,
            "module_code": s["module_code"],
            "module_name": s["module_name"],
            "date": s["date"],
            "start_time": s["start_time"],
            "teacher_email": s["teacher_email"],
            "present": c["present"],
            "absent": c["absent"],
            "flagged": c["flagged"],
            "unknown_faces": c["unknown_faces"],
            "absent_student_ids": [r["student_id"] for r in sheet["records"] if r["status"] == "A"],
        },
    }


class AttendanceStore(Protocol):
    def sheet(self, session_id: str) -> dict[str, Any]: ...

    def close(self, session_id: str, publisher: Any) -> str: ...


class PostgresAttendanceStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def sheet(self, session_id: str) -> dict[str, Any]:
        """Lève SessionNotReady si la liste n'est pas encore produite."""
        import psycopg

        with psycopg.connect(self._dsn, connect_timeout=5) as conn:
            sheet = read_sheet(conn, session_id)
        if sheet["session"]["status"] != "READY":
            raise SessionNotReady(sheet["session"]["status"])
        return sheet

    def close(self, session_id: str, publisher: Any) -> str:
        """Termine la séance ; publie attendance.generated avant le COMMIT si la liste est produite.

        Si Kafka refuse (PublishError), la transaction est annulée : la séance reste OPEN, on peut réessayer.
        """
        import psycopg

        with psycopg.connect(self._dsn, connect_timeout=5) as conn, conn.transaction():
            status, event = close_session(conn, session_id)
            if event is not None:
                publisher.publish_event(TOPIC_ATTENDANCE_GENERATED, session_id, event)
        return status
