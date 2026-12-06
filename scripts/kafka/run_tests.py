"""Tests Kafka de T14, en une commande, contre le Kafka local (docker-compose.dev.yml) ou celui du cluster.

    python scripts/kafka/run_tests.py
    KAFKA_BOOTSTRAP=attendance-kafka-bootstrap.kafka.svc:9092 python scripts/kafka/run_tests.py   (Sprint 04)

Chaque test envoie ses messages, note leur partition et leur offset, puis relit exactement ces
messages : les tests ne dépendent pas de ce qui se trouve déjà dans les topics.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import uuid

from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, ConfigResource

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import (  # noqa: E402
    BOOTSTRAP, MAX_PHOTO_BYTES, TOPICS, InvalidMessage, ProcessedEvents, consumer_config, example,
    message_key, photo_headers, producer_config, validate,
)
from consume import Handler  # noqa: E402

EXPECTED_PARTITIONS = {t: 6 if t == "photo.stored" else 3 for t in TOPICS}
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"{'OK   ' if ok else 'ÉCHEC'} {name}" + (f" — {detail}" if detail else ""))


def send(producer: Producer, topic: str, key: str, value: bytes, headers=None) -> list:
    """Envoie et attend la confirmation du broker ; renvoie [(partition, offset)] ou lève l'erreur."""
    out, errors = [], []
    producer.produce(topic, key=key.encode(), value=value, headers=headers or [],
                     on_delivery=lambda err, msg: errors.append(err) if err else out.append((msg.partition(), msg.offset())))
    producer.flush(30)
    if errors:
        raise KafkaException(errors[0])
    return out


def read_back(topic: str, positions: list, handler: Handler) -> list[str]:
    """Relit les messages aux positions données et les passe au consommateur de test."""
    consumer = Consumer(consumer_config(f"t14-test-{uuid.uuid4().hex[:8]}"))
    outcomes = []
    try:
        for partition, offset in positions:
            consumer.assign([TopicPartition(topic, partition, offset)])
            msg = None
            for _ in range(20):
                msg = consumer.poll(1.0)
                if msg is not None and not msg.error():
                    break
            if msg is None or msg.error():
                outcomes.append("non relu")
                continue
            outcomes.append(handler(msg))
    finally:
        consumer.close()
    return outcomes


def json_headers(doc: dict) -> list:
    return [("event_id", doc["event_id"].encode())]


def photo_message(size: int):
    image = os.urandom(size)
    headers = photo_headers(image)
    validate("photo.uploaded", headers)
    return headers, image, [(k, v.encode()) for k, v in headers.items()]


def main() -> int:
    print(f"Kafka : {BOOTSTRAP}\n")
    admin = AdminClient({"bootstrap.servers": BOOTSTRAP})
    producer = Producer(producer_config())

    # 1. Les 7 topics existent avec les bons réglages (T09)
    try:
        meta = admin.list_topics(timeout=15)
    except KafkaException as e:
        check("connexion au broker", False, str(e))
        return 1
    for topic in TOPICS:
        t = meta.topics.get(topic)
        n = len(t.partitions) if t else 0
        check(f"topic {topic} : {EXPECTED_PARTITIONS[topic]} partitions", n == EXPECTED_PARTITIONS[topic], f"{n} trouvées")
    cfg = admin.describe_configs([ConfigResource("topic", "photo.uploaded")])
    conf = list(cfg.values())[0].result()
    check("photo.uploaded : max.message.bytes = 10 Mo, retention.ms = 1 h",
          conf["max.message.bytes"].value == "10485760" and conf["retention.ms"].value == "3600000",
          f"{conf['max.message.bytes'].value} / {conf['retention.ms'].value}")

    # 2. Aller-retour d'un exemple valide sur chacun des 7 topics
    for topic in TOPICS:
        handler = Handler(topic, ProcessedEvents(), verbose=False)
        if topic == "photo.uploaded":
            headers, value, kheaders = photo_message(200_000)
            key = headers["session_id"]
        else:
            doc = example(topic)
            validate(topic, doc)
            key, value, kheaders = message_key(topic, doc), json.dumps(doc).encode(), json_headers(doc)
        outcomes = read_back(topic, send(producer, topic, key, value, kheaders), handler)
        check(f"aller-retour {topic}", outcomes == ["traité"], ", ".join(outcomes))

    # 3. Même clé → même partition (ordre des messages d'une séance)
    doc = example("photo.stored")
    parts = {send(producer, "photo.stored", message_key("photo.stored", doc), json.dumps(dict(doc, event_id=str(uuid.uuid4()))).encode())[0][0]
             for _ in range(5)}
    check("5 messages de la même séance → une seule partition", len(parts) == 1, f"partitions {sorted(parts)}")

    # 4. Photo de 8 Mo (taille maximale autorisée)
    headers, image, kheaders = photo_message(MAX_PHOTO_BYTES)
    handler = Handler("photo.uploaded", ProcessedEvents(), verbose=False)
    outcomes = read_back("photo.uploaded", send(producer, "photo.uploaded", headers["session_id"], image, kheaders), handler)
    check("photo de 8 Mo envoyée, relue, sha256 vérifié", outcomes == ["traité"], ", ".join(outcomes))

    # 5. Photo de 11 Mo : refusée par le broker (limite du topic à 10 Mo)
    big = os.urandom(11 * 1024 * 1024)
    try:
        send(producer, "photo.uploaded", "s", big)
        check("photo de 11 Mo refusée", False, "acceptée par le broker")
    except (KafkaException, BufferError) as e:
        check("photo de 11 Mo refusée", True, str(e).split(":")[0][:80])

    # 6. Doublon : le même message deux fois → traité une fois, ignoré une fois
    doc = example("faces.recognized")
    value = json.dumps(doc).encode()
    key = message_key("faces.recognized", doc)
    positions = send(producer, "faces.recognized", key, value) + send(producer, "faces.recognized", key, value)
    outcomes = read_back("faces.recognized", positions, Handler("faces.recognized", ProcessedEvents(), verbose=False))
    check("doublon (même event_id) ignoré", outcomes == ["traité", "doublon ignoré"], ", ".join(outcomes))

    # 7. Doublon après redémarrage du consommateur (event_id gardés dans un fichier)
    state = pathlib.Path(os.environ.get("TEMP", "/tmp")) / f"t14-{uuid.uuid4().hex[:8]}.db"
    doc = example("attendance.generated")
    pos = send(producer, "attendance.generated", message_key("attendance.generated", doc), json.dumps(doc).encode())
    first = read_back("attendance.generated", pos, Handler("attendance.generated", ProcessedEvents(state), verbose=False))
    second = read_back("attendance.generated", pos, Handler("attendance.generated", ProcessedEvents(state), verbose=False))
    check("doublon ignoré même après redémarrage du consommateur", first + second == ["traité", "doublon ignoré"], ", ".join(first + second))
    try:
        state.unlink()
    except OSError:
        pass

    # 8. Message invalide : refusé par le producteur…
    doc = example("photo.stored")
    doc["data"]["photoId"] = doc["data"].pop("photo_id")
    try:
        validate("photo.stored", doc)
        check("message invalide refusé par le producteur", False)
    except InvalidMessage as e:
        check("message invalide refusé par le producteur", True, str(e)[:90])

    # 9. …et, s'il arrive quand même, ignoré par le consommateur sans bloquer la partition
    handler = Handler("photo.stored", ProcessedEvents(), verbose=False)
    key = doc["data"]["session_id"]
    good = example("photo.stored")
    positions = send(producer, "photo.stored", key, json.dumps(doc).encode()) + \
        send(producer, "photo.stored", key, b"{pas du json") + \
        send(producer, "photo.stored", key, json.dumps(good).encode())
    outcomes = read_back("photo.stored", positions, handler)
    check("messages invalides ignorés, le suivant est traité", outcomes == ["invalide ignoré", "invalide ignoré", "traité"], ", ".join(outcomes))

    # 10. Image corrompue (sha256 différent) détectée
    headers, image, kheaders = photo_message(100_000)
    corrupted = image[:-1] + bytes([image[-1] ^ 0xFF])
    outcomes = read_back("photo.uploaded", send(producer, "photo.uploaded", headers["session_id"], corrupted, kheaders),
                         Handler("photo.uploaded", ProcessedEvents(), verbose=False))
    check("image corrompue détectée (sha256)", outcomes == ["invalide ignoré"], ", ".join(outcomes))

    ok = sum(r[1] for r in results)
    print(f"\n{ok} OK, {len(results) - ok} ÉCHEC sur {len(results)} tests")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
