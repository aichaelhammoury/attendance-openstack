"""Faux Swift, PostgreSQL et Kafka : les tests tournent sans aucune infrastructure (CI)."""

import hashlib
import uuid
from datetime import UTC, datetime

import pytest

from app.worker import StorageWorker

SESSION = "3f0c2a8e-6b1d-4c7e-9a52-1d8e4b7c9f10"
PHOTO = "7b1e9d34-2c5a-4f8b-b6e1-0a9c3d5e7f21"
STUDENTS = ["9a1b4c6d-8e2f-4a3b-9c5d-7e1f2a3b4c5d", "c2d4e6f8-1a3b-4c5d-8e7f-9a0b1c2d3e4f"]
NOW = datetime(2026, 12, 15, 8, 42, 12, tzinfo=UTC)
JPEG = b"\xff\xd8\xff\xe0" + b"photo-de-classe" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"photo-png" * 50


def make_headers(data: bytes = JPEG, **overrides) -> list[tuple[str, bytes]]:
    values = {
        "event_id": str(uuid.uuid4()),
        "event_type": "photo.uploaded",
        "version": "1",
        "session_id": SESSION,
        "photo_id": PHOTO,
        "content_type": "image/jpeg",
        "size_bytes": str(len(data)),
        "sha256": hashlib.sha256(data).hexdigest(),
        "uploaded_by": "5f8e2c1a9b7d4e3f8a6c2b1d0e9f7a6b",
        "timestamp": "2026-12-15T08:42:10Z",
        "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
    }
    values.update(overrides)
    return [(k, v.encode()) for k, v in values.items() if v is not None]


class FakeStore:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.objects: dict[str, dict] = {}

    def retention_seconds(self, default):
        return default

    def put(self, name, data, content_type, sha256, delete_after):
        if self.fail:
            raise ConnectionError("Swift injoignable")
        self.objects[name] = {
            "data": data,
            "content_type": content_type,
            "sha256": sha256,
            "delete_after": delete_after,
        }


class FakeRepo:
    def __init__(self, sessions=None, fail_on: str | None = None):
        self.sessions = {SESSION: list(STUDENTS)} if sessions is None else sessions
        self.fail_on = fail_on
        self.processed: set[str] = set()
        self.photos: dict[str, dict] = {}

    def _maybe_fail(self, step):
        if self.fail_on == step:
            raise ConnectionError("PostgreSQL injoignable")

    def is_processed(self, event_id):
        self._maybe_fail("is_processed")
        return event_id in self.processed

    def session_candidates(self, session_id):
        return self.sessions.get(session_id)

    def save_photo(self, photo, container, delete_at):
        self._maybe_fail("save_photo")
        self.photos[photo.photo_id] = {
            "container": container,
            "object": photo.object_name,
            "delete_at": delete_at,
        }

    def mark_processed(self, event_id):
        self._maybe_fail("mark_processed")
        self.processed.add(event_id)


class FakeProducer:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.sent: list[dict] = []

    def send(self, topic, key, value, headers):
        if self.fail:
            raise ConnectionError("broker injoignable")
        self.sent.append({"topic": topic, "key": key, "value": value, "headers": dict(headers)})


@pytest.fixture
def deps():
    return FakeStore(), FakeRepo(), FakeProducer()


@pytest.fixture
def worker(deps):
    store, repo, producer = deps
    return StorageWorker(store, repo, producer, "photo.stored", "class-photos", 2592000, clock=lambda: NOW)
