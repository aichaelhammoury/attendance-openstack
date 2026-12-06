import csv
import hashlib
import io
import json
import os
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4, uuid5

from confluent_kafka import KafkaException, Producer
from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field, ValidationError
from swiftclient.client import Connection
from swiftclient.exceptions import ClientException

from app.catalog import Admin, Student, admin, database, require_row

router = APIRouter(dependencies=[Depends(admin)])
CSV_FIELDS = ["cne", "nom", "prenom", "email"]
IMAGE_SIGNATURES = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}


def parse_csv(data):
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), delimiter=";", strict=True)
        if reader.fieldnames != CSV_FIELDS:
            raise HTTPException(400, "Colonnes attendues : cne;nom;prenom;email.")
        students, errors, seen = [], [], set()
        total = 0
        for row in reader:
            total += 1
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError
                student = Student(
                    cne=row["cne"].strip(),
                    first_name=row["prenom"].strip(),
                    last_name=row["nom"].strip(),
                    email=row["email"].strip(),
                )
                if student.cne in seen:
                    raise ValueError
                seen.add(student.cne)
                students.append(student)
            except (ValidationError, ValueError):
                errors.append({"line": reader.line_num, "message": "Ligne invalide ou CNE en double."})
        if not total:
            raise HTTPException(400, "Le CSV ne contient aucun étudiant.")
        return students, errors, total
    except (UnicodeError, csv.Error) as exc:
        raise HTTPException(400, "CSV UTF-8 invalide.") from exc


@router.post("/official-lists/import", status_code=201)
def import_list(
    file: UploadFile,
    response: Response,
    module_id: Annotated[UUID, Form()],
    dry_run: bool = False,
):
    data = file.file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(413, "Le CSV dépasse 2 Mio.")
    students, errors, total = parse_csv(data)
    report = {"dry_run": dry_run, "total_rows": total, "imported": 0, "created_students": 0, "errors": errors}
    if errors:
        response.status_code = 422
        return report
    with database() as db:
        module = require_row(
            db.execute(
                "SELECT academic_year FROM students.modules WHERE id = %s FOR UPDATE", (module_id,)
            ).fetchone()
        )
        year = module["academic_year"]
        if year is None:
            raise HTTPException(409, "Renseigner l’année universitaire du module.")
        if dry_run:
            response.status_code = 200
            return report
        filename = file.filename or "official-list.csv"
        imported = db.execute(
            """
            INSERT INTO students.official_list_imports (
                module_id, academic_year, version, filename, csv_content
            )
            SELECT %s, %s, coalesce(max(version), 0) + 1, %s, %s
            FROM students.official_list_imports WHERE module_id = %s AND academic_year = %s
            RETURNING id, version
        """,
            (module_id, year, filename, data, module_id, year),
        ).fetchone()
        report.update(official_list_id=imported["id"], version=imported["version"])
        db.execute(
            "DELETE FROM students.official_lists WHERE module_id = %s AND academic_year = %s",
            (module_id, year),
        )
        for student in students:
            row = db.execute(
                """
                INSERT INTO students.students (cne, first_name, last_name, email)
                VALUES (%s, %s, %s, %s) ON CONFLICT (cne) DO NOTHING RETURNING id
            """,
                (student.cne, student.first_name, student.last_name, student.email),
            ).fetchone()
            if row:
                report["created_students"] += 1
            else:
                row = db.execute("SELECT id FROM students.students WHERE cne = %s", (student.cne,)).fetchone()
            db.execute(
                """
                INSERT INTO students.official_lists (module_id, student_id, academic_year, source)
                VALUES (%s, %s, %s, %s)
            """,
                (module_id, row["id"], year, filename[:100]),
            )
        report["imported"] = len(students)
    return report


def swift():
    return Connection(
        authurl=os.environ["OS_AUTH_URL"],
        user=os.getenv("OS_USERNAME", "svc-storage"),
        key=os.environ["OS_PASSWORD"],
        auth_version="3",
        retries=1,
        timeout=15,
        os_options={
            "project_name": os.getenv("OS_PROJECT_NAME", "admin"),
            "user_domain_name": os.getenv("OS_USER_DOMAIN_NAME", "Default"),
            "project_domain_name": os.getenv("OS_PROJECT_DOMAIN_NAME", "Default"),
            "region_name": os.getenv("OS_REGION_NAME", "RegionOne"),
        },
    )


class ConsentForm(BaseModel):
    form_version: str = Field(min_length=1, max_length=20)
    signed_at: AwareDatetime


@router.post("/students/{student_id}/consent", status_code=201)
def record_consent(student_id: UUID, body: ConsentForm, user: Admin):
    now = datetime.now(UTC)
    if body.signed_at > now:
        raise HTTPException(400, "La signature est datée dans le futur.")
    with database() as db:
        require_row(
            db.execute(
                "SELECT id FROM students.students WHERE id = %s FOR NO KEY UPDATE", (student_id,)
            ).fetchone()
        )
        previous = db.execute(
            """
            SELECT revoked_at FROM faces.consents WHERE student_id = %s
            ORDER BY consented_at DESC, id DESC LIMIT 1
        """,
            (student_id,),
        ).fetchone()
        if previous and (previous["revoked_at"] is None or body.signed_at <= previous["revoked_at"]):
            raise HTTPException(409, "Un consentement plus récent est déjà enregistré.")
        row = db.execute(
            """
            INSERT INTO faces.consents (student_id, form_version, consented_at, recorded_by, recorded_at)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, student_id, form_version, consented_at AS signed_at, recorded_by, recorded_at
        """,
            (student_id, body.form_version, body.signed_at, user.id, now),
        ).fetchone()
    return row


@router.post("/students/{student_id}/photos", status_code=201)
def reference_photo(student_id: UUID, file: UploadFile):
    limit = int(os.getenv("MAX_UPLOAD_BYTES", "8388608"))
    signature = IMAGE_SIGNATURES.get(file.content_type)
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "Photo trop volumineuse.")
    if not signature or not data.startswith(signature):
        raise HTTPException(415, "Formats acceptés : JPEG et PNG.")
    checksum = hashlib.sha256(data).hexdigest()
    photo_id = uuid5(student_id, checksum)
    container = os.getenv("SWIFT_CONTAINER", "reference-photos")
    object_name = str(photo_id)
    now = datetime.now(UTC)
    with database() as db:
        require_row(
            db.execute(
                "SELECT id FROM students.students WHERE id = %s FOR NO KEY UPDATE", (student_id,)
            ).fetchone()
        )
        consent = db.execute(
            """
            SELECT revoked_at FROM faces.consents
            WHERE student_id = %s AND consented_at <= now()
            ORDER BY consented_at DESC, id DESC LIMIT 1 FOR UPDATE
        """,
            (student_id,),
        ).fetchone()
        if consent is None or consent["revoked_at"] is not None:
            raise HTTPException(403, "Consentement étudiant requis.")
        photos = db.execute(
            "SELECT id FROM faces.reference_photos WHERE student_id = %s ORDER BY uploaded_at, id",
            (student_id,),
        ).fetchall()
        photo_ids = [row["id"] for row in photos]
        if photo_id not in photo_ids:
            if len(photo_ids) >= 5:
                raise HTTPException(409, "Cet étudiant a déjà cinq portraits de référence.")
            photo_ids.append(photo_id)
        try:
            swift().put_object(container, object_name, contents=data, content_type=file.content_type)
        except (ClientException, OSError) as exc:
            raise HTTPException(503, "Swift indisponible.") from exc
        db.execute(
            """
            INSERT INTO faces.reference_photos (id, student_id, swift_container, swift_object, checksum)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING
        """,
            (photo_id, student_id, container, object_name, checksum),
        )
        event = {
            "event_id": str(uuid4()),
            "event_type": "reference.photo.uploaded",
            "version": 1,
            "occurred_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "producer": "student-service",
            "data": {
                "student_id": str(student_id),
                "photo_ids": [str(item) for item in photo_ids],
                "swift_container": container,
            },
        }
        db.execute(
            """
            INSERT INTO faces.reference_photo_outbox (photo_id, payload)
            VALUES (%s, %s) ON CONFLICT (photo_id) DO NOTHING
        """,
            (photo_id, Jsonb(event)),
        )
    return {
        "id": photo_id,
        "student_id": student_id,
        "swift_container": container,
        "object_name": object_name,
        "size_bytes": len(data),
        "checksum": checksum,
        "uploaded_at": now,
    }


def publish_pending():
    with database() as db:
        row = db.execute("""
            SELECT photo_id, payload FROM faces.reference_photo_outbox
            WHERE published_at IS NULL ORDER BY photo_id LIMIT 1 FOR UPDATE SKIP LOCKED
        """).fetchone()
        if row is None:
            return False
        event = row["payload"]
        producer = Producer(
            {
                "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP", "localhost:9092"),
                "message.timeout.ms": 5000,
                "enable.idempotence": True,
            }
        )
        delivered = []
        producer.produce(
            "reference.photo.uploaded",
            key=event["data"]["student_id"],
            value=json.dumps(event).encode(),
            on_delivery=lambda error, message: delivered.append(error is None),
        )
        if producer.flush(6) or delivered != [True]:
            raise KafkaException("Publication en attente de Kafka")
        db.execute(
            "UPDATE faces.reference_photo_outbox SET published_at = now() WHERE photo_id = %s",
            (row["photo_id"],),
        )
        return True
