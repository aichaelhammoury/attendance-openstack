import json
import pathlib
import threading
from datetime import timedelta

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from app.photo import InvalidMessage, stored_event_id
from app.worker import Health, StorageWorker, TransientError, run
from tests.conftest import (
    JPEG,
    NOW,
    PHOTO,
    SESSION,
    STUDENTS,
    FakeProducer,
    FakeRepo,
    FakeStore,
    make_headers,
)

SCHEMA = json.loads(
    (pathlib.Path(__file__).resolve().parents[3] / "docs/events/photo.stored.schema.json").read_text(
        encoding="utf-8"
    )
)


def test_chemin_nominal(worker, deps):
    store, repo, producer = deps
    headers = make_headers()
    assert worker.handle(headers, JPEG) == "stored"

    obj = store.objects[f"{SESSION}/{PHOTO}.jpg"]
    assert obj["data"] == JPEG and obj["delete_after"] == 2592000  # X-Delete-After : 30 jours

    assert repo.photos[PHOTO]["delete_at"] == NOW + timedelta(days=30)

    (sent,) = producer.sent
    event = json.loads(sent["value"])
    Draft202012Validator(SCHEMA, format_checker=FormatChecker()).validate(event)  # contrat T09
    assert sent["topic"] == "photo.stored" and sent["key"] == SESSION
    assert event["data"]["candidate_student_ids"] == STUDENTS
    assert event["event_id"] == stored_event_id(dict(headers)["event_id"].decode())
    assert sent["headers"]["traceparent"].startswith(b"00-")
    assert b"photo-de-classe" not in sent["value"]  # l'image ne repart jamais dans Kafka

    assert dict(headers)["event_id"].decode() in repo.processed


def test_doublon_ignore(worker, deps):
    store, _repo, producer = deps
    headers = make_headers()
    worker.handle(headers, JPEG)
    store.objects.clear()
    assert worker.handle(headers, JPEG) == "duplicate"
    assert not store.objects and len(producer.sent) == 1


def test_seance_inconnue(deps):
    store, _repo, producer = deps
    w = StorageWorker(
        store, FakeRepo(sessions={}), producer, "photo.stored", "class-photos", 60, clock=lambda: NOW
    )
    with pytest.raises(InvalidMessage, match="séance inconnue"):
        w.handle(make_headers(), JPEG)
    assert not store.objects


@pytest.mark.parametrize(
    ("store", "repo", "producer", "message"),
    [
        (FakeStore(fail=True), FakeRepo(), FakeProducer(), "Swift"),
        (FakeStore(), FakeRepo(fail_on="save_photo"), FakeProducer(), "PostgreSQL"),
        (FakeStore(), FakeRepo(), FakeProducer(fail=True), "Kafka"),
        (FakeStore(), FakeRepo(fail_on="mark_processed"), FakeProducer(), "PostgreSQL"),
    ],
)
def test_panne_passagere_rien_n_est_marque_traite(store, repo, producer, message):
    w = StorageWorker(store, repo, producer, "photo.stored", "class-photos", 60, clock=lambda: NOW)
    headers = make_headers()
    with pytest.raises(TransientError, match=message):
        w.handle(headers, JPEG)
    assert dict(headers)["event_id"].decode() not in repo.processed  # le message sera relu


class FakeMessage:
    def __init__(self, headers, value, offset):
        self._headers, self._value, self._offset = headers, value, offset

    def error(self):
        return None

    def topic(self):
        return "photo.uploaded"

    def partition(self):
        return 0

    def offset(self):
        return self._offset

    def headers(self):
        return self._headers

    def value(self):
        return self._value


class FakeConsumer:
    def __init__(self, messages, stop):
        self.messages, self.stop = list(messages), stop
        self.commits, self.seeks = [], []

    def subscribe(self, topics):
        self.topics = topics

    def poll(self, _timeout):
        if not self.messages:
            self.stop.set()
            return None
        return self.messages.pop(0)

    def commit(self, message, asynchronous):
        self.commits.append(message.offset())

    def seek(self, tp):
        self.seeks.append(tp.offset)


def test_boucle_commit_apres_traitement(worker):
    stop = threading.Event()
    bad = make_headers(sha256="0" * 64)
    consumer = FakeConsumer([FakeMessage(make_headers(), JPEG, 0), FakeMessage(bad, JPEG, 1)], stop)
    run(consumer, worker, "photo.uploaded", stop, Health())
    assert consumer.commits == [0, 1]  # message invalide : journalisé puis ignoré, la partition avance
    assert consumer.seeks == []


def test_boucle_panne_relit_le_message():
    stop = threading.Event()
    w = StorageWorker(FakeStore(fail=True), FakeRepo(), FakeProducer(), "photo.stored", "class-photos", 60)
    consumer = FakeConsumer([FakeMessage(make_headers(), JPEG, 7)], stop)
    stop_after_first_wait = threading.Timer(0.05, stop.set)
    stop_after_first_wait.start()
    run(consumer, w, "photo.uploaded", stop, Health())
    assert consumer.seeks == [7] and consumer.commits == []  # pas de commit : le message sera relu
