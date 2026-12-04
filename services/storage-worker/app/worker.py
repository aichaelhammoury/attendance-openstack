"""Boucle du storage-worker : photo.uploaded → Swift → class_photos → photo.stored (T21).

Ordre choisi pour qu'un crash, à n'importe quel moment, ne perde aucune photo :
  1. Swift (même nom d'objet à chaque essai : réécrire ne crée pas de doublon)
  2. PostgreSQL class_photos (upsert sur l'id = photo_id)
  3. photo.stored (event_id déterministe : un doublon est ignoré par C)
  4. processed_events, puis commit de l'offset Kafka
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from app.config import MAX_MESSAGE_BYTES
from app.photo import InvalidMessage, build_stored, parse_uploaded

log = logging.getLogger(__name__)
BACKOFF_SECONDS = (1, 2, 5, 10, 30)


class TransientError(Exception):
    """Panne passagère (Swift, PostgreSQL, Kafka) : le message sera relu, pas d'offset commité."""


class Health:
    """État partagé avec les sondes /health (T25)."""

    def __init__(self, stale_after: float = 60.0):
        self.stale_after = stale_after
        self.last_beat = 0.0
        self.thread: threading.Thread | None = None
        self.error: str | None = None

    def beat(self) -> None:
        self.last_beat = time.monotonic()

    def alive(self) -> bool:
        return self.thread is None or self.thread.is_alive()

    def ready(self) -> bool:
        return self.last_beat > 0 and time.monotonic() - self.last_beat < self.stale_after


class KafkaProducer:
    """Envoi synchrone : on attend l'accusé du broker avant de continuer (acks=all)."""

    def __init__(self, producer, timeout: float = 15.0):
        self.producer = producer
        self.timeout = timeout

    def send(self, topic: str, key: str, value: bytes, headers: list[tuple[str, bytes]]) -> None:
        errors: list[str] = []
        self.producer.produce(
            topic,
            key=key.encode(),
            value=value,
            headers=headers,
            on_delivery=lambda err, _msg: errors.append(str(err)) if err else None,
        )
        if self.producer.flush(self.timeout) > 0:
            raise TransientError(f"{topic} : pas d'accusé du broker après {self.timeout}s")
        if errors:
            raise TransientError(f"{topic} : {errors[0]}")


class StorageWorker:
    def __init__(
        self,
        store,
        repo,
        producer,
        topic_out: str,
        container: str,
        retention_seconds: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.store = store
        self.repo = repo
        self.producer = producer
        self.topic_out = topic_out
        self.container = container
        self.retention_seconds = retention_seconds
        self.clock = clock

    def handle(self, headers, value: bytes | None) -> str:
        """Traite un message. Renvoie « stored » ou « duplicate » ; lève InvalidMessage ou TransientError."""
        photo = parse_uploaded(headers, value)

        try:
            if self.repo.is_processed(photo.event_id):
                return "duplicate"
            candidates = self.repo.session_candidates(photo.session_id)
        except Exception as exc:
            raise TransientError(f"PostgreSQL : {exc}") from exc
        if candidates is None:
            raise InvalidMessage(f"séance inconnue : {photo.session_id}")

        now = self.clock()
        try:
            retention = self.store.retention_seconds(self.retention_seconds)
            self.store.put(
                photo.object_name, photo.data, photo.content_type, photo.sha256, retention
            )
        except Exception as exc:
            raise TransientError(f"Swift : {exc}") from exc

        try:
            self.repo.save_photo(photo, self.container, now + timedelta(seconds=retention))
        except Exception as exc:
            raise TransientError(f"PostgreSQL : {exc}") from exc

        event = build_stored(photo, self.container, candidates, now)
        headers_out = [("event_type", b"photo.stored")]
        if photo.traceparent:
            headers_out.append(("traceparent", photo.traceparent.encode()))  # suivi de bout en bout (T45)
        try:
            self.producer.send(self.topic_out, photo.session_id, json.dumps(event).encode(), headers_out)
        except Exception as exc:
            raise TransientError(f"Kafka : {exc}") from exc

        try:
            self.repo.mark_processed(photo.event_id)
        except Exception as exc:
            raise TransientError(f"PostgreSQL : {exc}") from exc
        return "stored"


def run(consumer, worker: StorageWorker, topic_in: str, stop: threading.Event, health: Health) -> None:
    """Boucle de consommation. Commit de l'offset APRÈS le traitement, jamais avant."""
    from confluent_kafka import TopicPartition

    consumer.subscribe([topic_in])
    failures = 0
    while not stop.is_set():
        msg = consumer.poll(1.0)
        health.beat()
        if msg is None:
            continue
        if msg.error():
            log.warning("erreur Kafka : %s", msg.error())
            continue
        where = f"{msg.topic()}[{msg.partition()}]@{msg.offset()}"
        try:
            outcome = worker.handle(msg.headers(), msg.value())
            log.info("%s : %s", where, outcome)
        except InvalidMessage as exc:
            log.warning("%s : message ignoré : %s", where, exc)
        except TransientError as exc:
            failures += 1
            delay = BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS)) - 1]
            log.error("%s : %s ; nouvel essai dans %ss", where, exc, delay)
            consumer.seek(TopicPartition(msg.topic(), msg.partition(), msg.offset()))
            stop.wait(delay)
            continue
        failures = 0
        consumer.commit(message=msg, asynchronous=False)


def consumer_config(settings) -> dict:
    return {
        "bootstrap.servers": settings.kafka_bootstrap,
        "group.id": settings.kafka_group,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "max.partition.fetch.bytes": MAX_MESSAGE_BYTES + 64 * 1024,
        "fetch.max.bytes": 2 * MAX_MESSAGE_BYTES,
    }


def producer_config(settings) -> dict:
    return {"bootstrap.servers": settings.kafka_bootstrap, "acks": "all", "enable.idempotence": True}


def start(settings, stop: threading.Event, health: Health) -> None:
    """Point d'entrée du thread : construit les vraies dépendances puis lance la boucle."""
    from confluent_kafka import Consumer, Producer

    from app.repository import Repository
    from app.swift_store import SwiftStore

    consumer = None
    try:
        store = SwiftStore.from_settings(settings)
        retention = settings.default_retention_seconds
        log.info("Configuration du worker : %r", settings)
        worker = StorageWorker(
            store,
            Repository(settings.database_url),
            KafkaProducer(Producer(producer_config(settings))),
            settings.topic_out,
            settings.swift_container,
            retention,
        )
        consumer = Consumer(consumer_config(settings))
        run(consumer, worker, settings.topic_in, stop, health)
    except Exception as exc:
        health.error = str(exc)
        log.exception("arrêt du worker")
        raise
    finally:
        if consumer is not None:
            consumer.close()
