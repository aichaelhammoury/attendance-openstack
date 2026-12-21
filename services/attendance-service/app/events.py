"""Publication Kafka : photo.uploaded (T24, image + en-têtes) et événements JSON (attendance.generated)."""

import json
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Protocol

from app.photos import CheckedPhoto

TOPIC_PHOTO_UPLOADED = "photo.uploaded"


class PublishError(Exception):
    """Kafka n'a pas confirmé l'écriture du message."""


def photo_uploaded_headers(
    photo: CheckedPhoto, session_id: str, photo_id: str, uploaded_by: str, event_id: str | None = None
) -> dict[str, str]:
    """En-têtes conformes à docs/events/photo.uploaded.schema.json."""
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": TOPIC_PHOTO_UPLOADED,
        "version": "1",
        "session_id": session_id,
        "photo_id": photo_id,
        "content_type": photo.content_type,
        "size_bytes": str(photo.size_bytes),
        "sha256": photo.sha256,
        "uploaded_by": uploaded_by,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


class Publisher(Protocol):
    def publish_photo(self, key: str, value: bytes, headers: dict[str, str]) -> None: ...

    def publish_event(self, topic: str, key: str, event: dict) -> None: ...


class KafkaPublisher:
    """Producteur idempotent, acks=all : le 202 n'est renvoyé qu'une fois le message écrit."""

    def __init__(self, bootstrap: str, timeout_s: float = 10.0) -> None:
        from confluent_kafka import Producer

        self._timeout_s = timeout_s
        self._producer = Producer(
            {
                "bootstrap.servers": bootstrap,
                "client.id": "attendance-service",
                "enable.idempotence": True,
                "acks": "all",
                "message.max.bytes": 10 * 1024 * 1024,  # photo de 8 Mo + en-têtes (docs/kafka-topics.md)
                "compression.type": "none",  # JPEG/PNG sont déjà compressés
                "delivery.timeout.ms": int(timeout_s * 1000),
            }
        )

    def publish_photo(self, key: str, value: bytes, headers: dict[str, str]) -> None:
        self._send(TOPIC_PHOTO_UPLOADED, key, value, [(k, v.encode()) for k, v in headers.items()])

    def publish_event(self, topic: str, key: str, event: dict) -> None:
        """Événement JSON (ex. attendance.generated, T32) ; clé = session_id (ordre par séance, T09)."""
        self._send(topic, key, json.dumps(event, ensure_ascii=False).encode(), None)

    def _send(self, topic: str, key: str, value: bytes, headers) -> None:
        result: dict[str, object] = {}
        done = threading.Event()

        def on_delivery(err, msg) -> None:
            result["error"] = err
            done.set()

        try:
            self._producer.produce(
                topic, key=key.encode(), value=value, headers=headers, on_delivery=on_delivery
            )
        except Exception as exc:  # KafkaException, BufferError (file pleine)…
            raise PublishError(str(exc)) from exc
        # On attend l'accusé de CE message. flush() attendrait aussi ceux des autres envois, et un accusé
        # peut être servi par le poll() d'un autre thread : seul l'événement `done` fait foi.
        deadline = time.monotonic() + self._timeout_s
        while not done.is_set() and time.monotonic() < deadline:
            self._producer.poll(0.05)
        if not done.is_set():
            raise PublishError("Kafka n'a pas confirmé le message à temps.")
        if result["error"] is not None:
            raise PublishError(str(result["error"]))

    def is_ready(self) -> bool:
        try:
            self._producer.list_topics(TOPIC_PHOTO_UPLOADED, timeout=2)
            return True
        except Exception:
            return False
