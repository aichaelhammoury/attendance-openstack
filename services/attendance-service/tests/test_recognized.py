"""T27 : validation de faces.recognized, boucle Kafka et GET /sessions/{id}/recognized."""

import copy
import json
import threading
from pathlib import Path

import pytest

from app import main
from app.recognition import InvalidMessage, SaveResult, TransientError, handle, parse_event
from app.worker import Health, run
from tests.conftest import ADMIN, OTHER_TEACHER, SESSION, auth

EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[3] / "docs/events/examples/faces.recognized.json").read_text("utf-8")
)
URL = f"/api/attendance/sessions/{SESSION}/recognized"
SUMMARY = {
    "session_id": SESSION,
    "photos_total": 2,
    "photos_processed": 1,
    "unknown_faces": 2,
    "recognized": [{"student_id": "9a1b4c6d-8e2f-4a3b-9c5d-7e1f2a3b4c5d", "confidence": 0.71}],
}


class FakeStore:
    def __init__(self, fail_times: int = 0) -> None:
        self.saved: list[dict] = []
        self.fail_times = fail_times

    def save(self, event):
        if self.fail_times:
            self.fail_times -= 1
            raise TransientError("PostgreSQL indisponible")
        if any(e["event_id"] == event["event_id"] for e in self.saved):
            return SaveResult("DUPLICATE")
        self.saved.append(event)
        return SaveResult("SAVED")

    def summary(self, session_id):
        return {**SUMMARY, "session_id": session_id}


def raw(event=None) -> bytes:
    return json.dumps(event or EXAMPLE).encode()


# --- Validation du message (schéma T09) --------------------------------------------------------
def test_exemple_officiel_valide():
    assert parse_event(raw())["data"]["recognized"][0]["score"] == 0.71


def test_echec_sans_error_code_refuse():
    event = copy.deepcopy(EXAMPLE)
    event["data"]["status"] = "FAILED"
    with pytest.raises(InvalidMessage):
        parse_event(raw(event))
    event["data"]["error_code"] = "NO_FACE_DETECTED"
    assert parse_event(raw(event))["data"]["status"] == "FAILED"


@pytest.mark.parametrize(
    "change",
    [
        lambda e: e.pop("event_id"),
        lambda e: e["data"].update(session_id="pas-un-uuid"),
        lambda e: e["data"]["recognized"][0].update(score=1.5),
        lambda e: e["data"].update(champ_inconnu=1),
    ],
)
def test_messages_invalides(change):
    event = copy.deepcopy(EXAMPLE)
    change(event)
    with pytest.raises(InvalidMessage):
        parse_event(raw(event))


def test_json_illisible():
    with pytest.raises(InvalidMessage):
        parse_event(b"{pas du json")


def test_doublon_ignore():
    store = FakeStore()
    assert handle(store, raw()).startswith("SAVED")
    assert handle(store, raw()).startswith("DUPLICATE")
    assert len(store.saved) == 1


# --- Boucle Kafka : commit après traitement --------------------------------------------------
class FakeMessage:
    def __init__(self, value, offset):
        self._value, self._offset = value, offset

    def value(self):
        return self._value

    def error(self):
        return None

    def topic(self):
        return "faces.recognized"

    def partition(self):
        return 0

    def offset(self):
        return self._offset


class FakeConsumer:
    def __init__(self, messages, stop):
        self.queue, self.stop = list(messages), stop
        self.commits, self.seeks = [], []

    def subscribe(self, topics):
        assert topics == ["faces.recognized"]

    def poll(self, timeout):
        if not self.queue:
            self.stop.set()
            return None
        return self.queue.pop(0)

    def seek(self, partition):
        self.seeks.append(partition.offset)
        self.queue.insert(0, FakeMessage(raw(), partition.offset))  # Kafka relit le même message

    def commit(self, message, asynchronous):
        self.commits.append(message.offset())


def test_boucle_commit_apres_traitement_et_message_invalide_ignore():
    stop = threading.Event()
    consumer = FakeConsumer([FakeMessage(b"{}", 0), FakeMessage(raw(), 1)], stop)
    store = FakeStore()
    run(consumer, store, stop, Health())
    assert consumer.commits == [0, 1]  # l'invalide est commité (ignoré), le valide après l'enregistrement
    assert len(store.saved) == 1


def test_boucle_relit_si_postgres_indisponible(monkeypatch):
    monkeypatch.setattr("app.worker.BACKOFF_SECONDS", (0,))
    stop = threading.Event()
    consumer = FakeConsumer([FakeMessage(raw(), 7)], stop)
    store = FakeStore(fail_times=1)
    run(consumer, store, stop, Health())
    assert consumer.seeks == [7] and consumer.commits == [7]
    assert len(store.saved) == 1


# --- GET /sessions/{id}/recognized ----------------------------------------------------------
@pytest.fixture
def recognized_client(client):
    main.app.dependency_overrides[main.get_recognition_store] = lambda: FakeStore()
    return client


def test_enseignant_de_la_seance(recognized_client):
    r = recognized_client.get(URL, headers=auth())
    assert r.status_code == 200
    assert r.json() == SUMMARY


def test_admin_autorise(recognized_client):
    assert recognized_client.get(URL, headers=auth(ADMIN, ["admin"])).status_code == 200


def test_autre_enseignant_403(recognized_client):
    r = recognized_client.get(URL, headers=auth(OTHER_TEACHER))
    assert r.status_code == 403
    assert r.headers["content-type"].startswith("application/problem+json")


def test_seance_inconnue_404(recognized_client):
    url = "/api/attendance/sessions/33333333-3333-4333-8333-333333333333/recognized"
    assert recognized_client.get(url, headers=auth()).status_code == 404


def test_sans_jeton_401(recognized_client):
    assert recognized_client.get(URL).status_code == 401
