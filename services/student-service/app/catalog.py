import os
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from psycopg import sql
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.guard import JwksKeySource, JwtGuard, Principal

router = APIRouter()
guard = JwtGuard(
    JwksKeySource(os.getenv("AUTH_JWKS_URL", "http://localhost:8000/api/auth/.well-known/jwks.json")),
    issuer=os.getenv("JWT_ISSUER", "attendance-auth-service"),
)
admin = guard.require_roles("admin")
module_reader = guard.require_roles("admin", "teacher", "service")
staff = guard.require_roles("admin", "teacher")
Admin = Annotated[Principal, Depends(admin)]
ModuleReader = Annotated[Principal, Depends(module_reader)]
Staff = Annotated[Principal, Depends(staff)]
YEAR_PATTERN = r"^\d{4}-\d{4}$"


class Student(BaseModel):
    cne: str = Field(min_length=1, max_length=20)
    first_name: str = Field(min_length=1, max_length=50)
    last_name: str = Field(min_length=1, max_length=50)
    email: str = Field(min_length=3, max_length=100)
    filiere: str | None = Field(default=None, max_length=100)


class Module(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    teacher_id: str = Field(min_length=1, max_length=64)
    academic_year: str = Field(pattern=YEAR_PATTERN)
    semester: str | None = Field(default=None, max_length=5)


class Enrollment(BaseModel):
    student_id: UUID
    module_id: UUID
    academic_year: str = Field(pattern=YEAR_PATTERN)


@contextmanager
def database():
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row) as db:
            yield db
    except (psycopg.errors.UniqueViolation, psycopg.errors.ForeignKeyViolation) as exc:
        raise HTTPException(409, "Donnée en double ou liée à un autre enregistrement.") from exc
    except psycopg.OperationalError as exc:
        raise HTTPException(503, "PostgreSQL indisponible.") from exc


def require_row(row):
    if row is None:
        raise HTTPException(404, "Enregistrement introuvable.")
    return row


def register_catalog(path, table, schema, with_list=True):
    target = sql.Identifier("students", table)
    columns = sql.SQL("*, title AS name") if table == "modules" else sql.SQL("*")
    reader = ModuleReader if table == "modules" else Admin

    def fields(body):
        data = body.model_dump()
        if table == "modules":
            data["title"] = data.pop("name")
        return data

    def list_rows(user: reader):
        query = sql.SQL("SELECT {} FROM {}").format(columns, target)
        with database() as db:
            if table == "modules" and not user.has_any("admin", "service"):
                visible = query + sql.SQL(" WHERE teacher_id = %s ORDER BY id")
                return db.execute(visible, (user.id,)).fetchall()
            return db.execute(query + sql.SQL(" ORDER BY id")).fetchall()

    if with_list:
        router.get(path)(list_rows)

    @router.get(path + "/{item_id}")
    def get_row(item_id: UUID, user: reader):
        query = sql.SQL("SELECT {} FROM {} WHERE id = %s").format(columns, target)
        with database() as db:
            row = require_row(db.execute(query, (item_id,)).fetchone())
        if table == "modules" and not user.has_any("admin", "service") and row["teacher_id"] != user.id:
            raise HTTPException(404, "Module introuvable.")
        return row

    @router.post(path, status_code=201, dependencies=[Depends(admin)])
    def create(body: schema):
        values = fields(body)
        query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING {}").format(
            target,
            sql.SQL(", ").join(map(sql.Identifier, values)),
            sql.SQL(", ").join(sql.Placeholder() for _ in values),
            columns,
        )
        with database() as db:
            return db.execute(query, tuple(values.values())).fetchone()

    @router.put(path + "/{item_id}", dependencies=[Depends(admin)])
    def update(item_id: UUID, body: schema):
        values = fields(body)
        assignments = sql.SQL(", ").join(
            sql.SQL("{} = %s").format(sql.Identifier(column)) for column in values
        )
        query = sql.SQL("UPDATE {} SET {} WHERE id = %s RETURNING {}").format(target, assignments, columns)
        with database() as db:
            return require_row(db.execute(query, (*values.values(), item_id)).fetchone())

    @router.delete(path + "/{item_id}", status_code=204, dependencies=[Depends(admin)])
    def delete(item_id: UUID):
        with database() as db:
            query = sql.SQL("DELETE FROM {} WHERE id = %s RETURNING id").format(target)
            require_row(db.execute(query, (item_id,)).fetchone())
        return Response(status_code=204)


register_catalog("/students", "students", Student, with_list=False)
register_catalog("/modules", "modules", Module)
register_catalog("/enrollments", "enrollments", Enrollment)


# GET /students (contrat T04, StudentPage) : recherche, filtre filière, pagination.
# ABAC : un admin voit tous les étudiants ; un enseignant ne voit que ceux inscrits à ses modules.
STUDENT_FILTER = """
FROM students.students s
WHERE (%(like)s::text IS NULL
       OR s.cne ILIKE %(like)s OR s.first_name ILIKE %(like)s OR s.last_name ILIKE %(like)s)
  AND (%(filiere)s::text IS NULL OR s.filiere = %(filiere)s)
  AND (%(teacher)s::text IS NULL OR EXISTS (
        SELECT 1 FROM students.enrollments e JOIN students.modules m ON m.id = e.module_id
        WHERE e.student_id = s.id AND m.teacher_id = %(teacher)s))
"""
STUDENT_PAGE = (
    "SELECT s.id, s.cne, s.first_name, s.last_name, s.email, s.filiere, s.created_at, "
    "EXISTS (SELECT 1 FROM faces.consents c "
    "WHERE c.student_id = s.id AND c.revoked_at IS NULL) AS has_consent, "
    "(SELECT count(*) FROM faces.reference_photos p WHERE p.student_id = s.id) AS photo_count "
    + STUDENT_FILTER
    + " ORDER BY s.last_name, s.first_name, s.id LIMIT %(size)s OFFSET %(offset)s"
)
STUDENT_TOTAL = "SELECT count(*) AS total " + STUDENT_FILTER


def like_pattern(q):
    """Recherche « contient », en échappant les jokers SQL tapés par l’utilisateur."""
    if not q:
        return None
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_students(q, filiere, page, size, teacher_id):
    params = {
        "like": like_pattern(q),
        "filiere": filiere,
        "teacher": teacher_id,
        "size": size,
        "offset": page * size,
    }
    with database() as db:
        items = db.execute(STUDENT_PAGE, params).fetchall()
        total = db.execute(STUDENT_TOTAL, params).fetchone()["total"]
    return items, total


@router.get("/students")
def list_students(
    user: Staff,
    q: Annotated[str | None, Query(max_length=100)] = None,
    filiere: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=0)] = 0,
    size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    teacher_id = None if user.has_any("admin") else user.id
    items, total = search_students(q, filiere, page, size, teacher_id)
    return {"items": items, "page": page, "size": size, "total": total}


class EnrollmentBatch(BaseModel):
    student_ids: list[UUID] = Field(min_length=1)


def get_module(db, module_id, user):
    module = require_row(
        db.execute(
            "SELECT id, academic_year, teacher_id FROM students.modules WHERE id = %s", (module_id,)
        ).fetchone()
    )
    if not user.has_any("admin", "service") and module["teacher_id"] != user.id:
        raise HTTPException(404, "Module introuvable.")
    return module


@router.get("/modules/{module_id}/enrollments")
def module_enrollments(module_id: UUID, user: ModuleReader):
    with database() as db:
        year = get_module(db, module_id, user)["academic_year"]
        return db.execute(
            """
            SELECT s.id AS student_id, s.cne, s.first_name, s.last_name
            FROM students.enrollments e JOIN students.students s ON s.id = e.student_id
            WHERE e.module_id = %s AND e.academic_year = %s ORDER BY s.cne
        """,
            (module_id, year),
        ).fetchall()


@router.get("/modules/{module_id}/official-list")
def official_list(module_id: UUID, user: ModuleReader):
    with database() as db:
        year = get_module(db, module_id, user)["academic_year"]
        current = require_row(
            db.execute(
                """
            SELECT id, module_id, version, imported_at
            FROM students.official_list_imports
            WHERE module_id = %s AND academic_year = %s ORDER BY version DESC LIMIT 1
        """,
                (module_id, year),
            ).fetchone()
        )
        current["students"] = db.execute(
            """
            SELECT s.id AS student_id, s.cne, s.first_name, s.last_name
            FROM students.official_lists o JOIN students.students s ON s.id = o.student_id
            WHERE o.module_id = %s AND o.academic_year = %s ORDER BY s.cne
        """,
            (module_id, year),
        ).fetchall()
    return current


@router.post("/modules/{module_id}/enrollments", status_code=201)
def enroll_students(module_id: UUID, body: EnrollmentBatch, user: Admin):
    enrolled, existing = [], []
    with database() as db:
        year = get_module(db, module_id, user)["academic_year"]
        if year is None:
            raise HTTPException(409, "Renseigner l’année universitaire du module.")
        for student_id in dict.fromkeys(body.student_ids):
            student = db.execute("SELECT id FROM students.students WHERE id = %s", (student_id,)).fetchone()
            require_row(student)
            row = db.execute(
                """
                INSERT INTO students.enrollments (student_id, module_id, academic_year)
                VALUES (%s, %s, %s) ON CONFLICT DO NOTHING RETURNING id
            """,
                (student_id, module_id, year),
            ).fetchone()
            (enrolled if row else existing).append(student_id)
    return {"enrolled": enrolled, "already_enrolled": existing}


@router.delete("/modules/{module_id}/enrollments/{student_id}", status_code=204)
def unenroll_student(module_id: UUID, student_id: UUID, user: Admin):
    with database() as db:
        year = get_module(db, module_id, user)["academic_year"]
        require_row(
            db.execute(
                """
            DELETE FROM students.enrollments
            WHERE module_id = %s AND student_id = %s AND academic_year = %s RETURNING id
        """,
                (module_id, student_id, year),
            ).fetchone()
        )
    return Response(status_code=204)
