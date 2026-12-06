"""Boucle Kafka faces.recognized (T27) : même modèle que le storage-worker (T21) et notification (T29).

Offset commité APRÈS l'enregistrement ; message invalide → journalisé puis ignoré ;
PostgreSQL indisponible → le message est relu avec un délai croissant.
"""

import logging
import threading
import time

from app.recognition import TOPIC_FACES_RECOGNIZED, InvalidMessage, RecognitionStore, TransientError, handle

log = logging.getLogger(__name__)
BACKOFF_SECONDS = (1, 2, 5, 10, 30)


class Health:
    """État de la boucle, lu par /health/ready."""

    def __init__(self, stale_after: float = 60.0) -> None:
        self.stale_after = stale_after
        self.last_beat = 0.0
        self.thread: threading.Thread | None = None
        self.error: str | None = None

    def beat(self) -> None:
        self.last_beat = time.monotonic()

    def ready(self) -> bool:
        if self.thread is None:  # consommateur désactivé (tests, CI) : rien à surveiller
            return True
        return self.thread.is_alive() and time.monotonic() - self.last_beat < self.stale_after


def run(consumer, store: RecognitionStore, stop: threading.Event, health: Health) -> None:
    from confluent_kafka import TopicPartition

    consumer.subscribe([TOPIC_FACES_RECOGNIZED])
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
            log.info("%s : %s", where, handle(store, msg.value()))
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
        "client.id": "attendance-service",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
    }


def start(settings, store: RecognitionStore, stop: threading.Event, health: Health) -> None:
    from confluent_kafka import Consumer

    consumer = None
    try:
        consumer = Consumer(consumer_config(settings))
        run(consumer, store, stop, health)
    except Exception as exc:
        health.error = str(exc)
        log.exception("arrêt du consommateur faces.recognized")
        raise
    finally:
        if consumer is not None:
            consumer.close()
