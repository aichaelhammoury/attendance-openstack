"""T34 sans base : PATCH de correction (droits, validation, 404, 409)."""

import pytest

from app import main
from app.attendance import SessionNotReady
from app.corrections import StudentNotOnList
from tests.conftest import ADMIN, OTHER_TEACHER, READY_SESSION, SESSION, TEACHER, auth

STUDENT = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
NOT_ON_LIST = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


class FakeCorrections:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def correct(self, session_id, student_id, body, actor):
        if session_id != READY_SESSION:
            raise SessionNotReady("OPEN")
        if student_id == NOT_ON_LIST:
            raise StudentNotOnList(student_id)
        self.calls.append((session_id, student_id, body.status, body.reason, actor))
        return {
            "student_id": student_id,
            "cne": "D134567891",
            "first_name": "Aya",
            "last_name": "Élalami",
            "status": body.status,
            "source": "MANUAL",
            "confidence": None,
            "corrected_by": actor,
            "correction_reason": body.reason,
            "updated_at": "2026-12-21T09:00:00+00:00",
        }


@pytest.fixture
def store(client):
    fake = FakeCorrections()
    main.app.dependency_overrides[main.get_correction_store] = lambda: fake
    return fake


def patch(client, body, session=READY_SESSION, student=STUDENT, headers=None):
    return client.patch(
        f"/api/attendance/sessions/{session}/attendance/{student}",
        json=body,
        headers=auth() if headers is None else headers,
    )


def test_l_enseignant_corrige_avec_une_raison(client, store):
    r = patch(client, {"status": "P", "reason": "  Visage caché sur la photo  "})
    assert r.status_code == 200
    assert r.json()["source"] == "MANUAL" and r.json()["corrected_by"] == TEACHER
    # raison sans les espaces autour ; corrected_by = sub du JWT, jamais une valeur du corps
    assert store.calls == [(READY_SESSION, STUDENT, "P", "Visage caché sur la photo", TEACHER)]


@pytest.mark.parametrize(
    "headers, code",
    [
        ({}, 401),
        (auth(ADMIN, ["admin"]), 403),  # l'admin consulte la liste mais ne la corrige pas
        (auth(OTHER_TEACHER), 403),  # enseignant d'une autre séance
        (auth("etu", ["student"]), 403),
    ],
)
def test_droits(client, store, headers, code):
    assert patch(client, {"status": "P", "reason": "raison valable"}, headers=headers).status_code == code
    assert store.calls == []


@pytest.mark.parametrize(
    "body",
    [
        {"status": "P", "reason": "ok"},  # moins de 3 caractères
        {"status": "P", "reason": "      "},  # que des espaces
        {"status": "P", "reason": "x" * 201},
        {"status": "X", "reason": "raison valable"},
        {"status": "P"},
        {"reason": "raison valable"},
    ],
)
def test_corps_invalide_400(client, store, body):
    r = patch(client, body)
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("application/problem+json")
    assert store.calls == []


def test_liste_pas_encore_prete_409(client, store):
    assert patch(client, {"status": "P", "reason": "raison valable"}, session=SESSION).status_code == 409


def test_etudiant_hors_liste_officielle_404(client, store):
    assert patch(client, {"status": "P", "reason": "raison valable"}, student=NOT_ON_LIST).status_code == 404


def test_seance_inconnue_404(client, store):
    r = patch(
        client, {"status": "P", "reason": "raison valable"}, session="33333333-3333-4333-8333-333333333333"
    )
    assert r.status_code == 404
