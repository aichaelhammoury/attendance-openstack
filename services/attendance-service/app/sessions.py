"""Séances (Sprint 05, PR #41) : liste, détail et création d'une séance par l'enseignant.

L'upload des photos reste dans main.py (T24). Requêtes sur le schéma de la migration V4.
"""

from datetime import date, time
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.guard import Principal
from app.problems import ProblemError


class SessionCreate(BaseModel):
    module_id: UUID
    date: date
    start_time: time
    end_time: time
    room: str | None = Field(default=None, max_length=20)


def _connect(dsn: str):
    return psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row)


def list_sessions(dsn: str, module_id: UUID, user: Principal) -> list[dict[str, Any]]:
    if not user.has_any("teacher", "admin"):
        raise ProblemError(403, "Accès refusé", slug="forbidden")
    with _connect(dsn) as db:
        return db.execute(
            """
            SELECT s.id, s.module_id, s.session_date AS date, s.start_time, s.end_time,
                   s.room, s.status, s.teacher_id, s.created_at, s.official_list_version,
                   (SELECT count(*) FROM attendance.class_photos p WHERE p.session_id = s.id)
                     AS photo_count
            FROM attendance.sessions s WHERE s.module_id = %s AND (%s OR s.teacher_id = %s)
            ORDER BY s.session_date DESC, s.start_time DESC
            """,
            (module_id, user.has_any("admin"), user.id),
        ).fetchall()


SQL_SESSION_DETAIL = """
SELECT s.id, s.module_id, m.code AS module_code, s.session_date AS date, s.start_time, s.end_time,
       s.room, s.status, s.teacher_id, s.created_at, s.official_list_version,
       (SELECT count(*) FROM attendance.class_photos p WHERE p.session_id = s.id) AS photo_count
FROM attendance.sessions s JOIN students.modules m ON m.id = s.module_id
WHERE s.id = %s
"""


def session_detail(dsn: str, session_id: UUID) -> dict[str, Any] | None:
    """GET /sessions/{id} (contrat T04) : la page d'upload suit le statut, la page de résultats l'en-tête.

    Les droits (enseignant de la séance ou admin) sont vérifiés avant, dans main.py.
    """
    with _connect(dsn) as db:
        return db.execute(SQL_SESSION_DETAIL, (session_id,)).fetchone()


def create_session(dsn: str, body: SessionCreate, user: Principal) -> dict[str, Any]:
    if not user.has_any("teacher"):
        raise ProblemError(403, "Accès refusé", "Seul un enseignant crée une séance.", "forbidden")
    if body.end_time <= body.start_time or not user.email:
        raise ProblemError(
            422,
            "Données invalides",
            "Vérifier les horaires et l'adresse e-mail de l'enseignant.",
            "validation",
        )
    with _connect(dsn) as db:
        module = db.execute(
            "SELECT academic_year FROM students.modules WHERE id = %s AND teacher_id = %s FOR SHARE",
            (body.module_id, user.id),
        ).fetchone()
        if module is None:
            raise ProblemError(404, "Module introuvable", slug="not-found")
        year = module["academic_year"]
        row = db.execute(
            """
            INSERT INTO attendance.sessions (
                module_id, teacher_id, teacher_email, session_date,
                start_time, end_time, room, official_list_version
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, (
                SELECT coalesce(max(version), 1) FROM students.official_list_imports
                WHERE module_id = %s AND academic_year = %s
            ))
            RETURNING *, session_date AS date, 0 AS photo_count
            """,
            (
                body.module_id,
                user.id,
                user.email,
                body.date,
                body.start_time,
                body.end_time,
                body.room,
                body.module_id,
                year,
            ),
        ).fetchone()
        db.execute(
            """
            INSERT INTO attendance.session_roster (
                session_id, student_id, cne, first_name, last_name, on_official_list, enrolled
            )
            SELECT %s, s.id, s.cne, s.first_name, s.last_name, o.id IS NOT NULL, e.id IS NOT NULL
            FROM students.students s
            LEFT JOIN students.official_lists o
                ON o.student_id = s.id AND o.module_id = %s AND o.academic_year = %s
            LEFT JOIN students.enrollments e
                ON e.student_id = s.id AND e.module_id = %s AND e.academic_year = %s
            WHERE o.id IS NOT NULL OR e.id IS NOT NULL
            """,
            (row["id"], body.module_id, year, body.module_id, year),
        )
    row.pop("teacher_email", None)
    return row
