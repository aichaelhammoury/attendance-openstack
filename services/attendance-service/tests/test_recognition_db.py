"""T27 avec un vrai PostgreSQL jetable (V1 + V7) : enregistrement, doublon, échec et résumé par séance.

Lancé seulement si ATTENDANCE_TEST_DATABASE_URL est défini (base vide pgvector, jamais celle de l'équipe).
"""

import copy
import json
import os
import uuid
from pathlib import Path

import psycopg
import pytest

from app.recognition import PostgresRecognitionStore, parse_event

ROOT = Path(__file__).resolve().parents[3]
DSN = os.getenv("ATTENDANCE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Requires disposable pgvector database")


@pytest.fixture(scope="module")
def db():
    with psycopg.connect(DSN, autocommit=True) as conn:
        if not conn.execute("SELECT to_regclass('attendance.recognized_faces')").fetchone()[0]:
            for name in ("V1__schema.sql", "V7__attendance_recognized.sql"):
                conn.execute((ROOT / "infra/db/migrations" / name).read_text("utf-8"))
        yield conn


def new_session_with_photos(db, count=2):
    module = db.execute(
        "INSERT INTO students.modules (code, title) VALUES (%s, 'T27') RETURNING id", (uuid.uuid4().hex[:12],)
    ).fetchone()[0]
    session = db.execute(
        "INSERT INTO attendance.sessions (module_id, teacher_id, teacher_email, session_date, start_time, "
        "end_time) VALUES (%s, 'teacher', 't@example.test', '2026-12-21', '08:30', '10:30') RETURNING id",
        (module,),
    ).fetchone()[0]
    photos = [
        db.execute(
            "INSERT INTO attendance.class_photos (session_id, status, swift_object, content_type, "
            "size_bytes, checksum, uploaded_by) "
            "VALUES (%s, 'STORED', %s, 'image/jpeg', 1000, %s, 'teacher') RETURNING id",
            (session, uuid.uuid4().hex, "a" * 64),
        ).fetchone()[0]
        for _ in range(count)
    ]
    return str(session), [str(p) for p in photos]


def event(session, photo, recognized, unknown=0, status="COMPLETED"):
    data = {
        "session_id": session,
        "photo_id": photo,
        "status": status,
        "faces_detected": len(recognized) + unknown,
        "recognized": [{"student_id": s, "score": score} for s, score in recognized],
        "unknown_faces": unknown,
    }
    if status == "FAILED":
        data["error_code"] = "NO_FACE_DETECTED"
    raw = {
        "event_id": str(uuid.uuid4()),
        "event_type": "faces.recognized",
        "version": 1,
        "occurred_at": "2026-12-21T08:45:00Z",
        "producer": "face-recognition-service",
        "data": data,
    }
    return parse_event(json.dumps(raw).encode())


def test_resultats_enregistres_et_meilleur_score(db):
    store = PostgresRecognitionStore(DSN)
    session, (photo1, photo2) = new_session_with_photos(db)
    amina, omar = str(uuid.uuid4()), str(uuid.uuid4())

    first = event(session, photo1, [(amina, 0.612), (omar, 0.55)], unknown=1)
    assert str(store.save(first)) == "SAVED"
    assert str(store.save(copy.deepcopy(first))) == "DUPLICATE"  # même event_id : rien n'est compté deux fois

    half = store.summary(session)
    assert (half["photos_total"], half["photos_processed"], half["unknown_faces"]) == (2, 1, 1)

    assert str(store.save(event(session, photo2, [(amina, 0.8344)], unknown=2))) == "SAVED"
    done = store.summary(session)
    assert (done["photos_processed"], done["unknown_faces"]) == (2, 3)
    assert done["recognized"] == [
        {"student_id": amina, "confidence": 0.834},  # meilleur score sur les deux photos
        {"student_id": omar, "confidence": 0.55},
    ]
    status = db.execute("SELECT status FROM attendance.class_photos WHERE id = %s", (photo2,)).fetchone()[0]
    assert status == "RECOGNIZED"


def test_echec_et_photo_inconnue(db):
    store = PostgresRecognitionStore(DSN)
    session, (photo,) = new_session_with_photos(db, count=1)
    assert str(store.save(event(session, photo, [], status="FAILED"))) == "SAVED"
    row = db.execute(
        "SELECT status, error_code FROM attendance.class_photos WHERE id = %s", (photo,)
    ).fetchone()
    assert row == ("FAILED", "NO_FACE_DETECTED")
    summary = store.summary(session)
    assert (summary["photos_processed"], summary["recognized"]) == (1, [])

    assert str(store.save(event(session, str(uuid.uuid4()), []))) == "UNKNOWN_PHOTO"
