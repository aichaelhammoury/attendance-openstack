"""Consume reference photos and save one SFace embedding per valid portrait."""

import json
import logging
import os
import time
from uuid import UUID

import cv2
import numpy as np
import psycopg
from confluent_kafka import Consumer, TopicPartition
from swiftclient.client import Connection

from app.detection import detect_faces, embedding

log = logging.getLogger(__name__)
TOPIC = "reference.photo.uploaded"


def process(payload, swift):
    student_id = UUID(payload["data"]["student_id"])
    photo_ids = [UUID(value) for value in payload["data"]["photo_ids"]]
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
        consent = db.execute(
            """
            SELECT revoked_at FROM faces.consents WHERE student_id = %s AND consented_at <= now()
            ORDER BY consented_at DESC, id DESC LIMIT 1 FOR UPDATE
        """,
            (student_id,),
        ).fetchone()
        if consent is None or consent[0] is not None:
            return
        for photo_id in sorted(set(photo_ids)):
            record = db.execute(
                """
                SELECT swift_container, swift_object FROM faces.reference_photos
                WHERE id = %s AND student_id = %s FOR UPDATE
            """,
                (photo_id, student_id),
            ).fetchone()
            if (
                not record
                or db.execute(
                    """
                SELECT 1 FROM faces.embeddings
                WHERE reference_photo_id = %s AND model_version = 'sface-2021dec'
            """,
                    (photo_id,),
                ).fetchone()
            ):
                continue
            _, content = swift.get_object(*record)
            image = cv2.imdecode(np.frombuffer(content, dtype=np.uint8), cv2.IMREAD_COLOR)
            faces = detect_faces(image) if image is not None else []
            if len(faces) != 1:
                log.warning("Portrait %s ignoré : un seul visage est requis", photo_id)
                continue
            vector = json.dumps(embedding(faces[0]).tolist())
            db.execute(
                """
                INSERT INTO faces.embeddings (student_id, reference_photo_id, vector, model_version)
                VALUES (%s, %s, %s::vector, 'sface-2021dec')
            """,
                (student_id, photo_id, vector),
            )


def main():
    logging.basicConfig(level=logging.INFO)
    swift = Connection(
        authurl=os.environ["OS_AUTH_URL"],
        user=os.getenv("OS_USERNAME", "svc-recognition"),
        key=os.environ["OS_PASSWORD"],
        auth_version="3",
        timeout=15,
        os_options={
            "project_name": os.getenv("OS_PROJECT_NAME", "admin"),
            "user_domain_name": os.getenv("OS_USER_DOMAIN_NAME", "Default"),
            "project_domain_name": os.getenv("OS_PROJECT_DOMAIN_NAME", "Default"),
            "region_name": os.getenv("OS_REGION_NAME", "RegionOne"),
        },
    )
    consumer = Consumer(
        {
            "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP", "localhost:9092"),
            "group.id": "reference-embedding-worker",
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    consumer.subscribe([TOPIC])
    try:
        while True:
            message = consumer.poll(1)
            if message is None or message.error():
                continue
            try:
                payload = json.loads(message.value())
                if payload["event_type"] != TOPIC:
                    raise ValueError("Unexpected event")
                process(payload, swift)
            except (ValueError, KeyError, TypeError):
                log.warning("Événement de référence invalide à l’offset %s", message.offset())
            except Exception:
                log.exception("Calcul d’embedding indisponible, nouvel essai")
                consumer.seek(TopicPartition(message.topic(), message.partition(), message.offset()))
                time.sleep(5)
                continue
            consumer.commit(message=message, asynchronous=False)
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
