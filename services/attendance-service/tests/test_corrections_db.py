"""T34 avec un vrai PostgreSQL jetable : correction, audit_log, et la comparaison P/A ne l'écrase pas."""

import psycopg
import pytest

from app.attendance import SQL_UPSERT_ATTENDANCE, PostgresAttendanceStore, SessionNotReady
from app.corrections import AUDIT_ACTION, CorrectionBody, PostgresCorrectionStore, StudentNotOnList
from app.recognition import PostgresRecognitionStore
from tests.test_attendance_db import DSN, CapturePublisher, close, db, event, seance, student  # noqa: F401

pytestmark = pytest.mark.skipif(not DSN, reason="Requires disposable pgvector database")


def test_correction_enregistree_auditee_et_jamais_ecrasee(db):  # noqa: F811
    amina, omar = student(db, "Alaoui", "Amina"), student(db, "Bennani", "Omar")
    karim = student(db, "Tazi", "Karim")  # inscrit, hors liste officielle
    sid, (p1,) = seance(db, [amina, omar], [karim], photos=1)
    close(sid)  # l'enseignant a fini d'envoyer ses photos
    PostgresRecognitionStore(DSN, CapturePublisher()).save(event(sid, p1, [(amina, 0.8)]))
    corrections = PostgresCorrectionStore(DSN)

    record = corrections.correct(
        sid, omar, CorrectionBody(status="P", reason="Visage caché"), "kst-teacher-1"
    )
    assert record["status"] == "P" and record["source"] == "MANUAL"
    assert record["corrected_by"] == "kst-teacher-1" and record["correction_reason"] == "Visage caché"
    assert record["last_name"] == "Bennani"

    actor, action, details = db.execute(
        "SELECT actor_id, action, details FROM auth.audit_log WHERE details->>'student_id' = %s", (omar,)
    ).fetchone()
    assert (actor, action) == ("kst-teacher-1", AUDIT_ACTION)
    assert details["before"] == {"status": "A", "source": "FACE"} and details["after"]["status"] == "P"

    # Une nouvelle comparaison (T32) ne touche pas une ligne corrigée à la main
    db.execute(SQL_UPSERT_ATTENDANCE, {"session_id": sid})
    sheet = PostgresAttendanceStore(DSN).sheet(sid)
    omar_row = next(r for r in sheet["records"] if r["student_id"] == omar)
    assert omar_row["status"] == "P" and omar_row["source"] == "MANUAL"
    assert sheet["counts"]["present"] == 2

    with pytest.raises(StudentNotOnList):
        corrections.correct(sid, karim, CorrectionBody(status="P", reason="hors liste"), "kst-teacher-1")


def test_correction_refusee_tant_que_la_liste_n_est_pas_prete(db):  # noqa: F811
    amina = student(db, "Alaoui", "Amina")
    sid, _ = seance(db, [amina], photos=1)
    with pytest.raises(SessionNotReady):
        PostgresCorrectionStore(DSN).correct(sid, amina, CorrectionBody(status="P", reason="trop tôt"), "t")
    with psycopg.connect(DSN) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM attendance.attendance WHERE session_id = %s", (sid,)
            ).fetchone()[0]
            == 0
        )
