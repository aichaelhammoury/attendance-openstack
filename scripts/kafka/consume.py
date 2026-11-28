"""Consommateur Kafka de test (T14) : lit un topic, valide chaque message et ignore les doublons.

Comportement attendu des vrais services (docs/kafka-topics.md, section 3) :
- message valide déjà vu (même event_id)  → ignoré
- message valide nouveau                   → traité, event_id enregistré
- message invalide                         → journalisé puis ignoré (ne bloque pas la partition)
- offset commité APRÈS le traitement

Exemples :
    python scripts/kafka/consume.py --topic photo.stored
    python scripts/kafka/consume.py --topic photo.stored --group recognition --state processed.db
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import uuid

from confluent_kafka import Consumer, KafkaError

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import TOPICS, InvalidMessage, ProcessedEvents, consumer_config, validate  # noqa: E402


def decode(topic: str, msg) -> dict:
    """Document à valider : corps JSON, ou en-têtes pour photo.uploaded (dont l'intégrité de l'image)."""
    if topic == "photo.uploaded":
        headers = {k: v.decode() for k, v in (msg.headers() or []) if k != "traceparent"}
        validate(topic, headers)
        image = msg.value() or b""
        if headers.get("sha256") and hashlib.sha256(image).hexdigest() != headers["sha256"]:
            raise InvalidMessage("photo.uploaded : sha256 différent, image corrompue")
        if headers.get("size_bytes") and int(headers["size_bytes"]) != len(image):
            raise InvalidMessage("photo.uploaded : size_bytes ne correspond pas à l'image")
        return headers
    try:
        doc = json.loads(msg.value())
    except (TypeError, ValueError) as e:
        raise InvalidMessage(f"{topic} : JSON illisible ({e})") from e
    validate(topic, doc)
    return doc


class Handler:
    """Traitement d'un message, avec les compteurs utilisés par les tests."""

    def __init__(self, topic: str, processed: ProcessedEvents, verbose: bool = True):
        self.topic, self.processed, self.verbose = topic, processed, verbose
        self.counts = {"traité": 0, "doublon ignoré": 0, "invalide ignoré": 0}

    def __call__(self, msg) -> str:
        try:
            doc = decode(self.topic, msg)
        except InvalidMessage as e:
            outcome, detail = "invalide ignoré", str(e)
        else:
            event_id = doc["event_id"]
            if self.processed.seen(event_id):
                outcome, detail = "doublon ignoré", f"event_id={event_id}"
            else:
                # Ici, le vrai service ferait son travail (Swift, reconnaissance, e-mail…)
                self.processed.mark(event_id, self.topic)
                outcome, detail = "traité", f"event_id={event_id} ({len(msg.value() or b'')} octets)"
        self.counts[outcome] += 1
        if self.verbose:
            print(f"[{msg.partition()}]@{msg.offset():<6} {outcome:<16} {detail}")
        return outcome


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--topic", required=True, choices=TOPICS)
    p.add_argument("--group", help="groupe de consommateurs (par défaut : nouveau groupe, relit depuis le début)")
    p.add_argument("--state", default=":memory:", help="fichier SQLite des event_id traités")
    p.add_argument("--timeout", type=float, default=10, help="secondes sans message avant d'arrêter")
    args = p.parse_args()

    consumer = Consumer(consumer_config(args.group or f"t14-{uuid.uuid4().hex[:8]}"))
    consumer.subscribe([args.topic])
    handle = Handler(args.topic, ProcessedEvents(args.state))
    try:
        while True:
            msg = consumer.poll(args.timeout)
            if msg is None:
                break
            if msg.error():
                if msg.error().code() != KafkaError._PARTITION_EOF:
                    print(f"erreur Kafka : {msg.error()}")
                continue
            handle(msg)
            consumer.commit(message=msg, asynchronous=False)
    finally:
        consumer.close()
    print("Bilan :", ", ".join(f"{k} = {v}" for k, v in handle.counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
