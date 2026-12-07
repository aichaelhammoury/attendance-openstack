"""T32 avec un vrai PostgreSQL jetable (V1 + V7) : la séance est terminée par l'enseignant (POST /close),
puis la comparaison P/A est déclenchée par la dernière photo traitée (ou tout de suite si tout est traité).

Lancé seulement si ATTENDANCE_TEST_DATABASE_URL est défini (base vide pgvector, jamais celle de l'équipe).
"""

import json
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from jsonschema import Draft202012Validator, FormatChecker

from app.attendance import NoPhotos, PostgresAttendanceStore, SessionNotReady
from app.events import PublishError
from app.photos import CheckedPhoto
from app.recognition import PostgresRecognitionStore, TransientError, parse_event
from app.repository import PostgresRepository, SessionClosed
from app.sessions import session_detail

ROOT = Path(__file__).resolve().parents[3]
DSN = os.getenv("ATTENDANCE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="Requires disposable pgvector database")
SCHEMA = json.loads((ROOT / "docs/events/attendance.generated.schema.json").read_text("utf-8"))


class CapturePublisher:
    def __init__(self, fail: bool = False) -> None:
        self.events: list[tuple[str, str, dict]] = []
        self.fail = fail

    def publish_event(self, topic, key, event):
        if self.fail:
            raise PublishError("broker indisponible")
        self.events.append((topic, key, event))


@pytest.fixture(scope="module")
def db():
    with psycopg.connect(DSN, autocommit=True) as conn:
        if not conn.execute("SELECT to_regclass('attendance.recognized_faces')").fetchone()[0]:
            for name in ("V1__schema.sql", "V7__attendance_recognized.sql"):
                conn.execute((ROOT / "infra/db/migrations" / name).read_text("utf-8"))
        yield conn


def student(db, last, first):
    cne = "T32" + uuid.uuid4().hex[:10]
    return str(
        db.execute(
            "INSERT INTO students.students (cne, first_name, last_name, email) VALUES (%s, %s, %s, %s) "
            "RETURNING id",
            (cne, first, last, f"{cne}@exemple.test"),
        ).fetchone()[0]
    )


def seance(db, official, enrolled_only=(), photos=2):
    """Séance avec sa liste (official = sur la liste officielle) et des photos STORED."""
    module = db.execute(
        "INSERT INTO students.modules (code, title) VALUES (%s, 'Cloud') RETURNING id",
        ("M" + uuid.uuid4().hex[:8],),
    ).fetchone()[0]
    sid = str(
        db.execute(
            "INSERT INTO attendance.sessions (module_id, teacher_id, teacher_email, session_date, "
            "start_time, end_time) "
            "VALUES (%s, 'teacher', 'prof@exemple.test', '2026-12-21', '08:30', '10:30') RETURNING id",
            (module,),
        ).fetchone()[0]
    )
    for stu, on_list in [(s, True) for s in official] + [(s, False) for s in enrolled_only]:
        db.execute(
            "INSERT INTO attendance.session_roster (session_id, student_id, cne, first_name, last_name, "
            "on_official_list) "
            "SELECT %s, id, cne, first_name, last_name, %s FROM students.students WHERE id = %s",
            (sid, on_list, stu),
        )
    ids = [
        str(
            db.execute(
                "INSERT INTO attendance.class_photos (session_id, status, swift_object, content_type, "
                "size_bytes, checksum, uploaded_by) "
                "VALUES (%s, 'STORED', %s, 'image/jpeg', 1000, %s, 'teacher') RETURNING id",
                (sid, uuid.uuid4().hex, "a" * 64),
            ).fetchone()[0]
        )
        for _ in range(photos)
    ]
    return sid, ids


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


def session_status(db, sid):
    return db.execute("SELECT status FROM attendance.sessions WHERE id = %s", (sid,)).fetchone()[0]


def close(sid, pub=None):
    """POST /close de l'enseignant."""
    return PostgresAttendanceStore(DSN).close(sid, pub or CapturePublisher())


def test_flux_complet_derniere_photo(db):
    amina, omar = student(db, "Alaoui", "Amina"), student(db, "Bennani", "Omar")
    sara = student(db, "Chraibi", "Sara")
    karim = student(db, "Tazi", "Karim")  # inscrit au module, absent de la liste officielle
    stranger = str(uuid.uuid4())  # reconnu, inconnu de la séance
    sid, (p1, p2) = seance(db, [amina, omar, sara], [karim])
    pub = CapturePublisher()
    store = PostgresRecognitionStore(DSN, pub)
    sheets = PostgresAttendanceStore(DSN)

    assert str(store.save(event(sid, p1, [(amina, 0.61), (karim, 0.7)], unknown=1))) == "SAVED"
    assert pub.events == [] and session_status(db, sid) == "OPEN"  # une photo encore en cours
    with pytest.raises(SessionNotReady):
        sheets.sheet(sid)
    assert close(sid, pub) == "PROCESSING"  # l'enseignant a fini ; p2 pas encore traitée

    assert str(store.save(event(sid, p2, [(amina, 0.834), (omar, 0.55), (stranger, 0.5)], unknown=1))) == (
        "SAVED+ATTENDANCE"
    )
    assert session_status(db, sid) == "READY"

    sheet = sheets.sheet(sid)
    got = {(r["last_name"], r["status"], r["confidence"], r["source"]) for r in sheet["records"]}
    assert got == {
        ("Alaoui", "P", 0.834, "FACE"),
        ("Bennani", "P", 0.55, "FACE"),
        ("Chraibi", "A", None, "FACE"),
    }
    expected = {"on_official_list": 3, "present": 2, "absent": 1, "flagged": 2, "unknown_faces": 2}
    assert sheet["counts"] == expected
    flagged = {f["student_id"]: f for f in sheet["flagged"]}
    assert flagged[karim]["last_name"] == "Tazi" and flagged[karim]["confidence"] == 0.7
    assert flagged[stranger] == {"student_id": stranger, "confidence": 0.5}  # UUID seul

    [(topic, key, ev)] = pub.events
    assert (topic, key) == ("attendance.generated", sid)
    assert list(Draft202012Validator(SCHEMA, format_checker=FormatChecker()).iter_errors(ev)) == []
    assert ev["data"]["absent_student_ids"] == [sara]
    assert ev["data"]["teacher_email"] == "prof@exemple.test"


def test_correction_manuelle_jamais_ecrasee(db):
    amina, omar = student(db, "Alaoui", "Amina"), student(db, "Bennani", "Omar")
    sid, (p1,) = seance(db, [amina, omar], photos=1)
    # Correction déjà faite par l'enseignant (T34) avant la fin de la reconnaissance
    db.execute(
        "INSERT INTO attendance.attendance (session_id, student_id, status, source, corrected_by, "
        "corrected_at, correction_reason) VALUES (%s, %s, 'P', 'MANUAL', 'teacher', now(), 'Visage caché')",
        (sid, omar),
    )
    store = PostgresRecognitionStore(DSN, CapturePublisher())
    assert close(sid) == "PROCESSING"
    assert str(store.save(event(sid, p1, [(amina, 0.8)]))) == "SAVED+ATTENDANCE"
    rows = dict(
        db.execute(
            "SELECT student_id::text, status || '/' || source FROM attendance.attendance "
            "WHERE session_id = %s",
            (sid,),
        ).fetchall()
    )
    assert rows == {amina: "P/FACE", omar: "P/MANUAL"}  # la reconnaissance l'aurait mis A


def test_kafka_indisponible_tout_est_annule_puis_rejoue(db):
    amina = student(db, "Alaoui", "Amina")
    sid, (p1,) = seance(db, [amina], photos=1)
    msg = event(sid, p1, [(amina, 0.8)])
    close(sid)

    with pytest.raises(TransientError):
        PostgresRecognitionStore(DSN, CapturePublisher(fail=True)).save(msg)
    photo = db.execute("SELECT status FROM attendance.class_photos WHERE id = %s", (p1,)).fetchone()[0]
    sql_count = "SELECT count(*) FROM attendance.attendance WHERE session_id = %s"
    count = db.execute(sql_count, (sid,)).fetchone()[0]
    assert (photo, session_status(db, sid), count) == ("STORED", "PROCESSING", 0)  # rien n'a été validé

    pub = CapturePublisher()
    assert str(PostgresRecognitionStore(DSN, pub).save(msg)) == "SAVED+ATTENDANCE"  # même message relu
    assert len(pub.events) == 1 and session_status(db, sid) == "READY"


def test_toutes_les_photos_echouent_seance_failed_sans_liste(db):
    amina = student(db, "Alaoui", "Amina")
    sid, (p1, p2) = seance(db, [amina])
    pub = CapturePublisher()
    store = PostgresRecognitionStore(DSN, pub)
    close(sid, pub)
    store.save(event(sid, p1, [], status="FAILED"))
    assert str(store.save(event(sid, p2, [], status="FAILED"))) == "SAVED"
    assert session_status(db, sid) == "FAILED" and pub.events == []
    with pytest.raises(SessionNotReady):
        PostgresAttendanceStore(DSN).sheet(sid)


def test_une_photo_echouee_et_une_reussie_donnent_une_liste(db):
    amina, omar = student(db, "Alaoui", "Amina"), student(db, "Bennani", "Omar")
    sid, (p1, p2) = seance(db, [amina, omar])
    store = PostgresRecognitionStore(DSN, CapturePublisher())
    close(sid)
    store.save(event(sid, p1, [], status="FAILED"))
    assert str(store.save(event(sid, p2, [(omar, 0.9)]))) == "SAVED+ATTENDANCE"
    counts = PostgresAttendanceStore(DSN).sheet(sid)["counts"]
    assert (counts["present"], counts["absent"]) == (1, 1)


def test_lecture_seule_sans_producteur_ne_genere_rien(db):
    amina = student(db, "Alaoui", "Amina")
    sid, (p1,) = seance(db, [amina], photos=1)
    db.execute("UPDATE attendance.sessions SET status = 'PROCESSING' WHERE id = %s", (sid,))
    assert str(PostgresRecognitionStore(DSN).save(event(sid, p1, [(amina, 0.8)]))) == "SAVED"
    assert session_status(db, sid) == "PROCESSING"


# --- Séance terminée par l'enseignant (POST /close) ------------------------------------------
def send_photo(sid):
    """Nouvel envoi par l'API (T24), puis le storage-worker la range dans Swift (STORED)."""
    pid = str(uuid.uuid4())
    PostgresRepository(DSN).create_photo(
        sid, pid, CheckedPhoto(b"img", "image/jpeg", "b" * 64), "teacher", 5, publish=lambda: None
    )
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute(
            "UPDATE attendance.class_photos SET status = 'STORED', swift_object = %s WHERE id = %s",
            (uuid.uuid4().hex, pid),
        )
    return pid


def test_photos_envoyees_une_par_une(db):
    """Le cas trouvé par T35 : la 1re photo est traitée avant l'envoi de la 2e."""
    amina, omar = student(db, "Alaoui", "Amina"), student(db, "Bennani", "Omar")
    sid, (p1,) = seance(db, [amina, omar], photos=1)
    pub = CapturePublisher()
    store = PostgresRecognitionStore(DSN, pub)

    assert str(store.save(event(sid, p1, [(amina, 0.8)]))) == "SAVED"
    assert session_status(db, sid) == "OPEN" and pub.events == []  # plus de READY trop tôt

    p2 = send_photo(sid)  # avant : 409 « liste déjà produite »
    assert close(sid, pub) == "PROCESSING"
    assert str(store.save(event(sid, p2, [(omar, 0.7)]))) == "SAVED+ATTENDANCE"
    counts = PostgresAttendanceStore(DSN).sheet(sid)["counts"]
    assert (counts["present"], counts["absent"], len(pub.events)) == (2, 0, 1)


def test_cloture_apres_traitement_liste_immediate(db):
    amina, omar = student(db, "Alaoui", "Amina"), student(db, "Bennani", "Omar")
    sid, (p1, p2) = seance(db, [amina, omar])
    store = PostgresRecognitionStore(DSN, CapturePublisher())
    store.save(event(sid, p1, [(amina, 0.8)]))
    store.save(event(sid, p2, [], status="FAILED"))
    assert session_status(db, sid) == "OPEN"

    pub = CapturePublisher()
    assert close(sid, pub) == "READY"
    [(topic, key, ev)] = pub.events
    assert (topic, key) == ("attendance.generated", sid)
    assert list(Draft202012Validator(SCHEMA, format_checker=FormatChecker()).iter_errors(ev)) == []
    assert ev["data"]["absent_student_ids"] == [omar]

    assert close(sid, pub) == "READY" and len(pub.events) == 1  # double clic : rien de plus


def test_cloture_toutes_echouees_failed(db):
    amina = student(db, "Alaoui", "Amina")
    sid, (p1,) = seance(db, [amina], photos=1)
    PostgresRecognitionStore(DSN, CapturePublisher()).save(event(sid, p1, [], status="FAILED"))
    pub = CapturePublisher()
    assert close(sid, pub) == "FAILED" and pub.events == []


def test_cloture_sans_photo_refusee(db):
    amina = student(db, "Alaoui", "Amina")
    sid, _ = seance(db, [amina], photos=0)
    with pytest.raises(NoPhotos):
        close(sid)
    assert session_status(db, sid) == "OPEN"


def test_photo_refusee_apres_cloture(db):
    amina = student(db, "Alaoui", "Amina")
    sid, _ = seance(db, [amina], photos=1)
    close(sid)
    with pytest.raises(SessionClosed):
        send_photo(sid)
    sql = "SELECT count(*) FROM attendance.class_photos WHERE session_id = %s"
    assert db.execute(sql, (sid,)).fetchone()[0] == 1  # la photo refusée n'est pas enregistrée


def test_cloture_kafka_indisponible_rien_ne_change(db):
    amina = student(db, "Alaoui", "Amina")
    sid, (p1,) = seance(db, [amina], photos=1)
    PostgresRecognitionStore(DSN, CapturePublisher()).save(event(sid, p1, [(amina, 0.9)]))
    with pytest.raises(PublishError):
        close(sid, CapturePublisher(fail=True))
    assert session_status(db, sid) == "OPEN"  # l'enseignant peut réessayer
    assert close(sid) == "READY"


def test_seance_inconnue(db):
    with pytest.raises(LookupError):
        close(str(uuid.uuid4()))


def test_detail_suit_le_statut_apres_cloture(db):
    amina = student(db, "Alaoui", "Amina")
    sid, (p1,) = seance(db, [amina], photos=1)
    detail = session_detail(DSN, uuid.UUID(sid))
    assert (detail["status"], detail["photo_count"], detail["module_code"][:1]) == ("OPEN", 1, "M")
    close(sid)
    assert session_detail(DSN, uuid.UUID(sid))["status"] == "PROCESSING"
    PostgresRecognitionStore(DSN, CapturePublisher()).save(event(sid, p1, [(amina, 0.9)]))
    assert session_detail(DSN, uuid.UUID(sid))["status"] == "READY"
    assert session_detail(DSN, uuid.uuid4()) is None
