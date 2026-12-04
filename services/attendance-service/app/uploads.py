import hashlib
import os
from datetime import UTC, date, datetime, time
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
from confluent_kafka import KafkaException, Producer
from fastapi import APIRouter, Depends, HTTPException, UploadFile
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from app.guard import JwksKeySource, JwtGuard, Principal

router = APIRouter()
guard = JwtGuard(JwksKeySource(os.getenv(
    "AUTH_JWKS_URL", "http://localhost:8000/api/auth/.well-known/jwks.json"
)), issuer=os.getenv("JWT_ISSUER", "attendance-auth-service"))
teacher = guard.require_roles("teacher")
Teacher = Annotated[Principal, Depends(teacher)]
SessionReader = Annotated[Principal, Depends(guard.require_roles("teacher", "admin"))]
MAX_BYTES = 8 * 1024 * 1024
SIGNATURES = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}


@router.get("/sessions")
def sessions(module_id: UUID, user: SessionReader):
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row) as db:
        return db.execute("""
            SELECT s.id, s.module_id, s.session_date AS date, s.start_time, s.end_time,
                   s.room, s.status, s.teacher_id, s.created_at, s.official_list_version,
                   (SELECT count(*) FROM attendance.class_photos p WHERE p.session_id = s.id)
                     AS photo_count
            FROM attendance.sessions s WHERE s.module_id = %s AND (%s OR s.teacher_id = %s)
            ORDER BY s.session_date DESC, s.start_time DESC
        """, (module_id, user.has_any("admin"), user.id)).fetchall()


class SessionCreate(BaseModel):
    module_id: UUID
    date: date
    start_time: time
    end_time: time
    room: str | None = Field(default=None, max_length=20)


@router.post("/sessions", status_code=201)
def create_session(body: SessionCreate, user: Teacher):
    if body.end_time <= body.start_time or not user.email:
        raise HTTPException(422, "Vérifier les horaires et l’adresse e-mail de l’enseignant.")
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row) as db:
        module = db.execute("""
            SELECT academic_year FROM students.modules WHERE id = %s AND teacher_id = %s FOR SHARE
        """, (body.module_id, user.id)).fetchone()
        if module is None:
            raise HTTPException(404, "Module introuvable.")
        year = module["academic_year"]
        row = db.execute("""
            INSERT INTO attendance.sessions (
                module_id, teacher_id, teacher_email, session_date,
                start_time, end_time, room, official_list_version
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, (
                SELECT coalesce(max(version), 1) FROM students.official_list_imports
                WHERE module_id = %s AND academic_year = %s
            ))
            RETURNING *, session_date AS date, 0 AS photo_count
        """, (
            body.module_id, user.id, user.email, body.date,
            body.start_time, body.end_time, body.room, body.module_id, year,
        )).fetchone()
        db.execute("""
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
        """, (row["id"], body.module_id, year, body.module_id, year))
    row.pop("teacher_email")
    return row


@router.post("/sessions/{session_id}/photos", status_code=202)
def upload(session_id: UUID, file: UploadFile, user: Teacher):
    content_type = file.content_type
    signature = SIGNATURES.get(content_type)
    if not signature:
        raise HTTPException(415, "Formats acceptés : JPEG et PNG.")
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "La photo dépasse 8 Mio.")
    if not data.startswith(signature):
        raise HTTPException(415, "Le contenu ne correspond pas au format déclaré.")

    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        session = db.execute(
            "SELECT status FROM attendance.sessions WHERE id = %s AND teacher_id = %s",
            (session_id, user.id),
        ).fetchone()
    if session is None:
        raise HTTPException(404, "Séance introuvable.")
    if session[0] not in ("OPEN", "PROCESSING"):
        raise HTTPException(409, "Cette séance ne reçoit plus de photos.")

    photo_id = str(uuid4())
    timestamp = datetime.now(UTC).isoformat()
    headers = {
        "event_id": str(uuid4()),
        "event_type": "photo.uploaded",
        "version": "1",
        "session_id": str(session_id),
        "photo_id": photo_id,
        "content_type": content_type,
        "size_bytes": str(len(data)),
        "sha256": hashlib.sha256(data).hexdigest(),
        "uploaded_by": user.id,
        "timestamp": timestamp,
    }
    delivered = []

    def on_delivery(error, message):
        delivered.append(error is None)

    try:
        producer = Producer({
            "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP", "localhost:9092"),
            "message.max.bytes": 10 * 1024 * 1024,
            "message.timeout.ms": 10000,
            "enable.idempotence": True,
        })
        producer.produce(
            "photo.uploaded", key=str(session_id), value=data,
            headers=list(headers.items()), on_delivery=on_delivery,
        )
        if producer.flush(11) or delivered != [True]:
            raise HTTPException(503, "Kafka indisponible.")
    except (KafkaException, BufferError) as exc:
        raise HTTPException(503, "Kafka indisponible.") from exc
    return {"id": photo_id, "session_id": session_id, "status": "UPLOADED", "uploaded_at": timestamp}
