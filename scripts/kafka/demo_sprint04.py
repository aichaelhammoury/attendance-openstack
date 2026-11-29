"""Run the Sprint 04 local pipeline with a synthetic image and fictional students."""

import argparse
import base64
import csv
import json
import os
from pathlib import Path
from time import monotonic
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from confluent_kafka import Consumer, KafkaException, Producer

from common import consumer_config, example, message_key, photo_headers, producer_config, validate

TOPICS = ["photo.uploaded", "photo.stored", "faces.recognized", "attendance.generated"]
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMwyjsBAAI+AWmMwZxpAAAAAElFTkSuQmCC"
)


def swift_round_trip(data, image):
    base = os.environ.get("DEMO_SWIFT_URL", "http://127.0.0.1:8080").rstrip("/")
    auth = Request(f"{base}/auth/v1.0", headers={"X-Auth-User": "test:tester", "X-Auth-Key": "testing"})
    with urlopen(auth, timeout=10) as response:
        account = urlsplit(response.headers["X-Storage-Url"]).path.rstrip("/")
        token = response.headers["X-Auth-Token"]
    container = f"{base}{account}/{data['swift_container']}"
    headers = {"X-Auth-Token": token}
    url = f"{container}/{quote(data['object_name'])}"
    if image is not None:
        with urlopen(Request(container, data=b"", method="PUT", headers=headers), timeout=10):
            pass
        upload_headers = {**headers, "Content-Type": data["content_type"], "X-Delete-After": "300"}
        with urlopen(Request(url, data=image, method="PUT", headers=upload_headers), timeout=10):
            pass
    else:
        with urlopen(Request(url, headers=headers), timeout=10) as response:
            if response.read(len(PNG) + 1) != PNG:
                raise RuntimeError("Swift did not return the uploaded fixture")


def publish(producer, topic, event, image=None):
    validate(topic, event)
    errors = []

    def delivered(error, _message):
        if error:
            errors.append(str(error))

    producer.produce(
        topic,
        key=message_key(topic, event).encode(),
        value=image if image is not None else json.dumps(event).encode(),
        headers=[(key, value.encode()) for key, value in event.items()] if image is not None else None,
        on_delivery=delivered,
    )
    pending = producer.flush(20)
    if pending or errors:
        raise RuntimeError(f"Delivery failed for {topic}: {errors or 'timeout'}")


def run(output):
    session_id = str(uuid4())
    photo_id = str(uuid4())
    stored = example("photo.stored")
    roster = stored["data"]["candidate_student_ids"]
    upload = photo_headers(PNG, "image/png")
    upload.update(session_id=session_id, photo_id=photo_id)
    producer = Producer(producer_config())
    consumer = Consumer(consumer_config(f"sprint04-demo-{session_id}"))
    consumer.subscribe(TOPICS)
    expected = iter(TOPICS)
    next_topic = next(expected)
    deadline = monotonic() + 90
    try:
        publish(producer, "photo.uploaded", upload, PNG)
        while monotonic() < deadline:
            message = consumer.poll(1)
            if message is None:
                continue
            if message.error():
                raise KafkaException(message.error())
            if message.key() != session_id.encode() or message.topic() != next_topic:
                continue
            topic = message.topic()
            if topic == "photo.uploaded":
                event = {key: value.decode() for key, value in message.headers()}
            else:
                event = json.loads(message.value())
            validate(topic, event)
            print(f"Recu de Kafka : {topic}", flush=True)
            if topic == "photo.uploaded":
                stored["data"].update(
                    session_id=session_id, photo_id=photo_id, object_name=f"{session_id}/{photo_id}.png",
                    timestamp=event["timestamp"], uploaded_by=event["uploaded_by"],
                    content_type=event["content_type"], size_bytes=len(message.value()),
                )
                swift_round_trip(stored["data"], message.value())
                publish(producer, "photo.stored", stored)
            elif topic == "photo.stored":
                swift_round_trip(event["data"], None)
                faces = example("faces.recognized")
                faces["data"].update(
                    session_id=session_id, photo_id=photo_id, model_version="demo-stub",
                    faces_detected=1, recognized=[{"student_id": roster[0], "score": 1.0}],
                    unknown_faces=0, processing_ms=0,
                )
                publish(producer, "faces.recognized", faces)
            elif topic == "faces.recognized":
                present = {face["student_id"] for face in event["data"]["recognized"]}
                absent = [student for student in roster if student not in present]
                attendance = example("attendance.generated")
                attendance["data"].update(
                    session_id=session_id, present=len(roster) - len(absent), absent=len(absent),
                    unknown_faces=event["data"]["unknown_faces"], absent_student_ids=absent,
                )
                publish(producer, "attendance.generated", attendance)
            else:
                absent = set(event["data"]["absent_student_ids"])
                output.parent.mkdir(parents=True, exist_ok=True)
                with output.open("w", newline="", encoding="utf-8") as file:
                    writer = csv.writer(file)
                    writer.writerow(["session_id", "student_id", "status"])
                    writer.writerows((session_id, student, "A" if student in absent else "P") for student in roster)
                print(f"CSV : {output}")
                return
            next_topic = next(expected)
        raise TimeoutError(f"Kafka confirmation timed out: {next_topic}")
    finally:
        consumer.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/sprint04-attendance.csv"))
    run(parser.parse_args().output)
