"""Étudiants (T22) : GET /students (contrat T04, StudentPage).

ABAC : un admin voit tous les étudiants ; un enseignant ne voit que ceux inscrits à ses modules
(students.modules.teacher_id = ID Keystone du JWT).
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.deps import require_staff
from app.guard import Principal
from app.problems import ProblemError

router = APIRouter(prefix="/api/students", tags=["Students"])

# Filtres communs à la page et au total. Un paramètre NULL désactive son filtre.
WHERE = """
FROM students.students s
WHERE (%(like)s::text IS NULL
       OR s.cne ILIKE %(like)s OR s.first_name ILIKE %(like)s OR s.last_name ILIKE %(like)s)
  AND (%(filiere)s::text IS NULL OR s.filiere = %(filiere)s)
  AND (%(teacher)s::text IS NULL OR EXISTS (
        SELECT 1 FROM students.enrollments e JOIN students.modules m ON m.id = e.module_id
        WHERE e.student_id = s.id AND m.teacher_id = %(teacher)s))
"""
SQL_PAGE = (
    "SELECT s.id, s.cne, s.first_name, s.last_name, s.email, s.filiere, s.niveau, s.created_at, "
    "EXISTS (SELECT 1 FROM faces.consents c "
    "WHERE c.student_id = s.id AND c.revoked_at IS NULL) AS has_consent, "
    "(SELECT count(*) FROM faces.reference_photos p WHERE p.student_id = s.id) AS photo_count "
    + WHERE
    + " ORDER BY s.last_name, s.first_name, s.id LIMIT %(size)s OFFSET %(offset)s"
)
SQL_TOTAL = "SELECT count(*) AS total " + WHERE


class Student(BaseModel):
    id: UUID
    cne: str
    first_name: str
    last_name: str
    email: str
    filiere: str | None = None  # facultatif en base : l'import CSV ne le fournit pas (V4)
    niveau: str | None = None
    has_consent: bool
    photo_count: int
    created_at: datetime


class StudentPage(BaseModel):
    items: list[Student]
    page: int
    size: int
    total: int


def like_pattern(q: str | None) -> str | None:
    """Recherche « contient », en échappant les jokers SQL tapés par l’utilisateur."""
    if not q:
        return None
    bs = chr(92)  # antislash
    us = chr(95)  # tiret bas
    escaped = q.replace(bs, bs + bs).replace("%", bs + "%").replace(us, bs + us)
    return f"%{escaped}%"


class StudentRepository:
    def __init__(self, dsn: str):
        self.dsn = dsn

    def list_students(
        self, q: str | None, filiere: str | None, page: int, size: int, teacher_id: str | None
    ) -> tuple[list[dict], int]:
        import psycopg
        from psycopg.rows import dict_row

        params = {
            "like": like_pattern(q),
            "filiere": filiere,
            "teacher": teacher_id,
            "size": size,
            "offset": page * size,
        }
        with psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5) as conn:
            items = conn.execute(SQL_PAGE, params).fetchall()
            total = conn.execute(SQL_TOTAL, params).fetchone()["total"]
        return items, total


def get_repository() -> StudentRepository:
    from app.deps import settings

    if not settings.database_url:
        raise ProblemError(503, "Base de données non configurée", slug="service-unavailable")
    return StudentRepository(settings.database_url)


@router.get("/students", response_model=StudentPage)
def list_students(
    user: Annotated[Principal, Depends(require_staff)],
    repo: Annotated[StudentRepository, Depends(get_repository)],
    q: Annotated[str | None, Query(max_length=100)] = None,
    filiere: Annotated[str | None, Query(max_length=30)] = None,
    page: Annotated[int, Query(ge=0)] = 0,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> StudentPage:
    teacher_id = None if user.has_any("admin") else user.id  # ABAC : enseignant limité à ses modules
    items, total = repo.list_students(q, filiere, page, size, teacher_id)
    return StudentPage(items=items, page=page, size=size, total=total)
