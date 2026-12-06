"""Kafka consumer with manual acknowledgement and at-least-once delivery."""

import json
import logging
import os
from dataclasses import dataclass
from functools import partial

import openstack
import psycopg
from confluent_kafka import Consumer, KafkaException, Producer

from .detect_faces import load_detection_models
from .recognition import SERVICE, parse_event, process_event

LOGGER = logging.getLogger(__name__)


def _first(env, *names):
    """Return the first non-empty variable; names follow the T30 ConfigMap, then local aliases."""
    for name in names:
        if env.get(name):
            return env[name]
    raise KeyError(" or ".join(names))


@dataclass(frozen=True)
class Settings:
    bootstrap: str
    database: str
    cloud: str | None
    threshold: float
    min_size: int
    detection_threshold: float
    group_id: str = SERVICE
    topic_in: str = "photo.stored"
    topic_out: str = "faces.recognized"

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        # Cluster (T30): OS_AUTH_URL/OS_USERNAME/OS_PASSWORD in the environment, no clouds.yaml.
        # Local: a clouds.yaml profile selected with OS_CLOUD.
        cloud = env.get("OS_CLOUD") or (None if env.get("OS_AUTH_URL") else "attendance-swift")
        settings = cls(
            _first(env, "KAFKA_BOOTSTRAP", "KAFKA_BOOTSTRAP_SERVERS"),
            _first(env, "DATABASE_URL", "ATTENDANCE_DATABASE_URL"),
            cloud,
            float(_first(env, "FACE_SIMILARITY_THRESHOLD")),
            int(env.get("FACE_MIN_SIZE", "20")),
            float(env.get("FACE_DETECTION_THRESHOLD", "0.6")),
            env.get("KAFKA_GROUP_ID", SERVICE),
            env.get("KAFKA_TOPIC_IN", "photo.stored"),
            env.get("KAFKA_TOPIC_OUT", "faces.recognized"),
        )
        if (
            not -1 <= settings.threshold <= 1
            or settings.min_size < 1
            or not 0 <= settings.detection_threshold <= 1
        ):
            raise ValueError("Invalid recognition thresholds")
        return settings


def publish(producer, event, topic="faces.recognized"):
    errors = []
    producer.produce(
        topic,
        key=event["data"]["session_id"],
        value=json.dumps(event, allow_nan=False).encode(),
        on_delivery=lambda error, _: errors.append(error),
    )
    if producer.flush(15) or len(errors) != 1 or errors[0] is not None:
        raise RuntimeError("Kafka did not confirm delivery")


def run(stop, ready):
    try:
        settings = Settings.from_env()
        load_detection_models()
    except (KeyError, ValueError) as exc:
        # Only variable names or a parse error: no secret value is logged.
        LOGGER.error("Invalid recognition configuration: %s %s", type(exc).__name__, exc)
        return
    except Exception as exc:
        LOGGER.error("Cannot initialize recognition worker: %s", type(exc).__name__)
        return

    configuration = {"bootstrap.servers": settings.bootstrap}
    while not stop.is_set():
        consumer = None
        try:
            consumer = Consumer(
                configuration
                | {
                    "group.id": settings.group_id,
                    "enable.auto.commit": False,
                    "auto.offset.reset": "earliest",
                }
            )
            producer = Producer(configuration | {"enable.idempotence": True, "message.timeout.ms": 14000})
            consumer.subscribe([settings.topic_in])
            metadata = consumer.list_topics(timeout=8)
            if any(
                name not in metadata.topics or metadata.topics[name].error
                for name in (settings.topic_in, settings.topic_out)
            ):
                raise RuntimeError("Recognition topics unavailable")
            with (
                openstack.connect(cloud=settings.cloud, api_timeout=45) as cloud,
                psycopg.connect(
                    settings.database,
                    autocommit=True,
                    connect_timeout=8,
                    options="-c statement_timeout=15000",
                ) as db,
            ):
                db.execute("SELECT 1 FROM faces.embeddings LIMIT 0")
                db.execute("SELECT 1 FROM faces.consents LIMIT 0")
                db.execute("SELECT 1 FROM faces.recognition_jobs LIMIT 0")
                db.execute("SELECT 1 FROM faces.processed_events LIMIT 0")
                cloud.object_store.get_container_metadata("class-photos")
                ready.set()
                while not stop.is_set():
                    message = consumer.poll(1)
                    if message is None:
                        continue
                    if message.error():
                        raise KafkaException(message.error())
                    try:
                        event = parse_event(json.loads(message.value()))
                    except (ValueError, TypeError, KeyError, AttributeError):
                        LOGGER.warning("Invalid photo.stored event at offset %s", message.offset())
                        consumer.commit(message=message, asynchronous=False)
                        continue
                    process_event(
                        db,
                        cloud.object_store,
                        event,
                        partial(publish, producer, topic=settings.topic_out),
                        settings.threshold,
                        settings.min_size,
                        settings.detection_threshold,
                    )
                    consumer.commit(message=message, asynchronous=False)
        except Exception as exc:
            LOGGER.error("Recognition worker will reconnect: %s", type(exc).__name__)
        finally:
            ready.clear()
            if consumer is not None:
                consumer.close()
        stop.wait(3)
