"""T32 sans base : routes GET /attendance et /export, droits, 409, export CSV/Excel, injection CSV."""

import csv
import io
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from openpyxl import load_workbook

from app import main
from app.attendance import NoPhotos, SessionNotReady, attendance_generated_event
from app.events import PublishError
from app.export import safe_cell, to_csv
from tests.conftest import ADMIN, OTHER_TEACHER, READY_SESSION, SESSION, auth

ROOT = Path(__file__).resolve().parents[3]
STUDENT_P = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
STUDENT_A = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def record(sid, cne, last, first, status, confidence):
    return {
        "student_id": sid,
        "cne": cne,
        "first_name": first,
        "last_name": last,
        "status": status,
        "source": "FACE",
        "confidence": confidence,
        "corrected_by": None,
        "correction_reason": None,
        "updated_at": "2026-12-21T08:45:00+00:00",
    }


SHEET = {
    "session_id": READY_SESSION,
    "counts": {"on_official_list": 2, "present": 1, "absent": 1, "flagged": 1, "unknown_faces": 2},
    "records": [
        record(STUDENT_P, "D134567890", "Bennani", "Imane", "P", 0.834),
        record(STUDENT_A, "D134567891", "Élalami", "Aya", "A", None),
    ],
    "flagged": [{"student_id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc", "cne": "X1", "confidence": 0.71}],
    "session": {
        "module_code": "ASC-GI4",
        "module_name": "Architecture et services cloud",
        "date": "2026-12-21",
        "start_time": "08:30",
        "teacher_email": "prof@exemple.test",
        "status": "READY",
    },
}


class FakeAttendance:
    closed: list[str] = []
    result = "PROCESSING"

    def sheet(self, session_id):
        if session_id != READY_SESSION:
            raise SessionNotReady("PROCESSING")
        return SHEET

    def close(self, session_id, publisher):
        if isinstance(self.result, Exception):
            raise self.result
        self.closed.append(session_id)
        return self.result


@pytest.fixture
def att_client(client):
    FakeAttendance.closed, FakeAttendance.result = [], "PROCESSING"
    main.app.dependency_overrides[main.get_attendance_store] = FakeAttendance
    return client


def url(session=READY_SESSION, tail="attendance"):
    return f"/api/attendance/sessions/{session}/{tail}"


def test_liste_pa_enseignant(att_client):
    r = att_client.get(url(), headers=auth())
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"session_id", "counts", "records", "flagged"}  # AttendanceSheet, sans infos internes
    assert [x["status"] for x in body["records"]] == ["P", "A"]
    assert body["counts"]["present"] == 1


def test_filtre_par_statut(att_client):
    r = att_client.get(url() + "?status=A", headers=auth())
    assert [x["student_id"] for x in r.json()["records"]] == [STUDENT_A]
    assert att_client.get(url() + "?status=X", headers=auth()).status_code == 400


def test_admin_autorise_autre_enseignant_refuse(att_client):
    assert att_client.get(url(), headers=auth(ADMIN, ["admin"])).status_code == 200
    r = att_client.get(url(), headers=auth(OTHER_TEACHER))
    assert r.status_code == 403
    assert r.headers["content-type"] == "application/problem+json"
    assert att_client.get(url()).status_code == 401


def test_detail_de_la_seance(att_client, monkeypatch):
    detail = {"id": SESSION, "module_code": "ASC-GI4", "status": "PROCESSING", "photo_count": 2}
    monkeypatch.setattr(main, "session_detail", lambda _dsn, sid: {**detail, "id": str(sid)})
    one = f"/api/attendance/sessions/{SESSION}"
    r = att_client.get(one, headers=auth())
    assert r.status_code == 200 and r.json()["status"] == "PROCESSING"
    assert att_client.get(one, headers=auth(ADMIN, ["admin"])).status_code == 200
    assert att_client.get(one, headers=auth(OTHER_TEACHER)).status_code == 403
    assert att_client.get(one).status_code == 401
    unknown = "/api/attendance/sessions/33333333-3333-4333-8333-333333333333"
    assert att_client.get(unknown, headers=auth()).status_code == 404


def test_terminer_la_seance(att_client):
    r = att_client.post(url(SESSION, "close"), headers=auth())
    assert r.status_code == 200
    assert r.json() == {"session_id": SESSION, "status": "PROCESSING"}
    assert FakeAttendance.closed == [SESSION]


def test_terminer_droits(att_client):
    assert att_client.post(url(SESSION, "close")).status_code == 401
    assert att_client.post(url(SESSION, "close"), headers=auth(OTHER_TEACHER)).status_code == 403
    # l'admin consulte mais ne termine pas la séance d'un enseignant
    assert att_client.post(url(SESSION, "close"), headers=auth(ADMIN, ["admin"])).status_code == 403
    assert FakeAttendance.closed == []


def test_terminer_sans_photo_409(att_client):
    FakeAttendance.result = NoPhotos(SESSION)
    r = att_client.post(url(SESSION, "close"), headers=auth())
    assert r.status_code == 409
    assert r.json()["type"].endswith("no-photos")


def test_terminer_kafka_indisponible_503(att_client):
    FakeAttendance.result = PublishError("broker indisponible")
    assert att_client.post(url(SESSION, "close"), headers=auth()).status_code == 503


def test_terminer_seance_inconnue_404(att_client):
    other = "33333333-3333-4333-8333-333333333333"
    assert att_client.post(url(other, "close"), headers=auth()).status_code == 404


def test_liste_pas_prete_409(att_client):
    r = att_client.get(url(SESSION), headers=auth())
    assert r.status_code == 409
    assert "PROCESSING" in r.json()["detail"]
    assert att_client.get(url(SESSION, "export"), headers=auth()).status_code == 409


def test_export_csv(att_client):
    r = att_client.get(url(tail="export"), headers=auth())
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == 'attachment; filename="ASC-GI4_2026-12-21.csv"'
    assert r.content.startswith(b"\xef\xbb\xbf")  # BOM : accents lisibles dans Excel
    lines = r.content.decode("utf-8-sig").splitlines()
    assert lines == ["cne;nom;prenom;statut", "D134567890;Bennani;Imane;P", "D134567891;Élalami;Aya;A"]


def test_export_excel(att_client):
    r = att_client.get(url(tail="export") + "?format=xlsx", headers=auth())
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert r.headers["content-disposition"].endswith('ASC-GI4_2026-12-21.xlsx"')
    ws = load_workbook(io.BytesIO(r.content)).active
    assert [[c.value for c in row] for row in ws.iter_rows()] == [
        ["cne", "nom", "prenom", "statut"],
        ["D134567890", "Bennani", "Imane", "P"],
        ["D134567891", "Élalami", "Aya", "A"],
    ]


def test_export_pdf_et_format_inconnu(att_client):
    assert att_client.get(url(tail="export") + "?format=pdf", headers=auth()).status_code == 400
    assert att_client.get(url(tail="export") + "?format=doc", headers=auth()).status_code == 400


def test_export_droits(att_client):
    assert att_client.get(url(tail="export"), headers=auth(OTHER_TEACHER)).status_code == 403
    assert att_client.get(url(tail="export")).status_code == 401


@pytest.mark.parametrize("value", ['=HYPERLINK("x")', "+1", "-2", "@SUM(A1)", "\tx"])
def test_injection_csv_neutralisee(value):
    assert safe_cell(value) == "'" + value
    sheet = {**SHEET, "records": [record(STUDENT_P, "C1", value, "Ok", "P", 0.9)]}
    written = list(csv.reader(io.StringIO(to_csv(sheet).decode("utf-8-sig")), delimiter=";"))
    assert written[1][1] == "'" + value  # relu comme Excel le ferait : texte, jamais une formule


def test_noms_normaux_inchanges():
    assert safe_cell("Ben-Ali") == "Ben-Ali"
    assert safe_cell("D134567890") == "D134567890"


def test_evenement_conforme_au_schema_t09():
    schema = json.loads((ROOT / "docs/events/attendance.generated.schema.json").read_text("utf-8"))
    event = attendance_generated_event(READY_SESSION, SHEET)
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(event))
    assert errors == []
    assert event["data"]["absent_student_ids"] == [STUDENT_A]
    assert (event["data"]["present"], event["data"]["absent"], event["data"]["flagged"]) == (1, 1, 1)
    # Même séance -> même event_id : notification-service ignore un second envoi
    assert attendance_generated_event(READY_SESSION, SHEET)["event_id"] == event["event_id"]
