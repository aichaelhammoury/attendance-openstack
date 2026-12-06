"""Producteur Kafka de test (T14) : envoie l'exemple T09 d'un topic, après validation par son schéma.

Exemples :
    python scripts/kafka/produce.py --topic photo.stored
    python scripts/kafka/produce.py --topic photo.stored --count 5
    python scripts/kafka/produce.py --topic photo.uploaded --image ma-photo.jpg
    python scripts/kafka/produce.py --topic photo.uploaded --size-mb 8
    python scripts/kafka/produce.py --topic faces.recognized --duplicate      # même event_id 2 fois
    python scripts/kafka/produce.py --topic photo.stored --invalid            # refusé avant l'envoi
    python scripts/kafka/produce.py --topic photo.stored --invalid --no-validate  # envoyé quand même
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

from confluent_kafka import KafkaException, Producer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import TOPICS, InvalidMessage, example, message_key, photo_headers, producer_config, validate  # noqa: E402


def build(topic: str, args: argparse.Namespace) -> tuple[str, bytes, list[tuple[str, bytes]], dict]:
    """Retourne (clé, valeur, en-têtes Kafka, document validé)."""
    if topic == "photo.uploaded":
        image = pathlib.Path(args.image).read_bytes() if args.image else os.urandom(int(args.size_mb * 1024 * 1024))
        doc = photo_headers(image)
        if args.invalid:
            doc["content_type"] = "image/gif"
        value = image
    else:
        doc = example(topic)
        if args.invalid:
            doc["data"]["photoId"] = doc["data"].pop("photo_id", "x")  # camelCase : refusé par le schéma
            doc["data"].setdefault("photoId", "x")
        value = json.dumps(doc, ensure_ascii=False).encode()
    if not args.no_validate:
        validate(topic, doc)
    headers = [(k, str(v).encode()) for k, v in doc.items()] if topic == "photo.uploaded" else [("event_id", doc["event_id"].encode())]
    headers.append(("traceparent", b"00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"))
    try:
        key = message_key(topic, doc)
    except KeyError:
        key = "invalid"
    return key, value, headers, doc


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--topic", required=True, choices=TOPICS)
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--duplicate", action="store_true", help="renvoie le même message (même event_id)")
    p.add_argument("--invalid", action="store_true", help="fabrique un message invalide")
    p.add_argument("--no-validate", action="store_true", help="n'applique pas le schéma avant l'envoi")
    p.add_argument("--image", help="photo.uploaded : fichier image à envoyer")
    p.add_argument("--size-mb", type=float, default=0.5, help="photo.uploaded : taille de l'image aléatoire")
    args = p.parse_args()

    producer = Producer(producer_config())
    delivered: list[str] = []

    def on_delivery(err, msg):
        if err:
            print(f"ÉCHEC  {msg.topic()} : {err.str()}")
        else:
            delivered.append(f"{msg.topic()}[{msg.partition()}]@{msg.offset()}")

    for _ in range(args.count):
        try:
            key, value, headers, doc = build(args.topic, args)
        except InvalidMessage as e:
            print(f"REFUSÉ avant l'envoi (schéma T09) : {e}")
            return 2
        sends = 2 if args.duplicate else 1
        for _ in range(sends):
            try:
                producer.produce(args.topic, key=key.encode(), value=value, headers=headers, on_delivery=on_delivery)
            except KafkaException as e:
                print(f"ÉCHEC  {args.topic} : {e}")
                return 1
        print(f"envoyé {args.topic} event_id={doc.get('event_id')} clé={key} taille={len(value)} octets" + (" (x2)" if args.duplicate else ""))
    producer.flush(30)
    for d in delivered:
        print(f"  confirmé par le broker : {d}")
    return 0 if delivered else 1


if __name__ == "__main__":
    sys.exit(main())
