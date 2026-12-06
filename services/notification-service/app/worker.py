"""Boucle Kafka de notification-service : même modèle que le storage-worker (T21), pour l'équipe.

Commit de l'offset APRÈS le traitement ; panne de PostgreSQL → le message est relu avec un délai croissant.
"""

import logging
import threading
import time

from app.contracts import TOPICS, InvalidMessage
from app.notifier import Notifier, TransientError

log = logging.getLogger(__name__)
BACKOFF_SECONDS = (1, 2, 5, 10, 30)
PURGE_EVERY_S = 3600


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


def run(
    consumer, notifier: Notifier, stop: threading.Event, health: Health, purge: callable = lambda: None
) -> None:
    from confluent_kafka import TopicPartition

    consumer.subscribe(list(TOPICS))
    failures, last_purge = 0, 0.0
    while not stop.is_set():
        if time.monotonic() - last_purge > PURGE_EVERY_S:
            try:
                purge()  # historique supprimé après 90 jours (contrat T04)
            except Exception as exc:
                log.warning("purge impossible : %s", exc)
            last_purge = time.monotonic()
        msg = consumer.poll(1.0)
        health.beat()
        if msg is None:
            continue
        if msg.error():
            log.warning("erreur Kafka : %s", msg.error())
            continue
        where = f"{msg.topic()}[{msg.partition()}]@{msg.offset()}"
        try:
            log.info("%s : %s", where, notifier.handle(msg.topic(), msg.value()))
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
    }


def start(settings, notifier: Notifier, repo, stop: threading.Event, health: Health) -> None:
    from confluent_kafka import Consumer

    consumer = None
    try:
        log.info("démarrage : %r", settings)
        consumer = Consumer(consumer_config(settings))
        run(consumer, notifier, stop, health, purge=lambda: repo.purge(settings.retention_days))
    except Exception as exc:
        health.error = str(exc)
        log.exception("arrêt du worker")
        raise
    finally:
        if consumer is not None:
            consumer.close()
