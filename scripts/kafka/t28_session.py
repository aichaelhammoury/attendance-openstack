"""Séance de test T28 : publier un photo.stored puis lire le faces.recognized produit par le service de C.

Remplace le storage-worker (T21) en amont et le service de présences (T27) en aval, pour tester
le service de reconnaissance seul, avec une photo déjà dans Swift (ex. class-photos/LN03/IMG_9560.png).
Chaque message est validé contre les schémas T09 (docs/events/) avant l'envoi et à la lecture.

    # Tout en une fois : publie, puis attend la réponse (2 min max)
    python scripts/kafka/t28_session.py run --session-id <uuid> --object-name LN03/IMG_9560.png \\
        --candidates candidats.txt --content-type image/png

    # Ou en deux temps (deux terminaux)
    python scripts/kafka/t28_session.py wait --session-id <uuid>
    python scripts/kafka/t28_session.py publish --session-id <uuid> --object-name ... --candidates ...

Adresse de Kafka : variable KAFKA_BOOTSTRAP (localhost:9092 par défaut = docker-compose ;
attendance-kafka-bootstrap.kafka.svc:9092 depuis un pod du cluster).
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
import uuid
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from confluent_kafka import Consumer, Producer, TopicPartition  # noqa: E402

from common import BOOTSTRAP, InvalidMessage, consumer_config, producer_config, validate  # noqa: E402

TOPIC_IN = "photo.stored"        # lu par le service de reconnaissance
TOPIC_OUT = "faces.recognized"   # publié par le service de reconnaissance


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_candidates(value: str) -> list[str]:
    """Liste « uuid1,uuid2 » ou chemin d'un fichier (un UUID par ligne, # = commentaire)."""
    path = pathlib.Path(value)
    raw = path.read_text(encoding="utf-8").splitlines() if path.is_file() else value.split(",")
    ids = [line.split("#")[0].strip() for line in raw]
    return [str(uuid.UUID(i)) for i in ids if i]


def build_photo_stored(args) -> dict:
    doc = {
        "event_id": str(uuid.uuid4()),
        "event_type": TOPIC_IN,
        "version": 1,
        "occurred_at": now_iso(),
        "producer": "storage-worker",  # imposé par le schéma T09 : l'outil joue le rôle du storage-worker
        "data": {
            "session_id": args.session_id,
            "photo_id": args.photo_id or str(uuid.uuid4()),
            "swift_container": "class-photos",
            "object_name": args.object_name,
            "content_type": args.content_type,
            "uploaded_by": args.uploaded_by,
            "timestamp": now_iso(),
            "candidate_student_ids": read_candidates(args.candidates),
        },
    }
    if args.size_bytes:
        doc["data"]["size_bytes"] = args.size_bytes
    try:
        validate(TOPIC_IN, doc)  # refuse d'envoyer un message hors contrat
    except InvalidMessage as exc:
        raise SystemExit(f"ÉCHEC : message non conforme au schéma T09 : {exc}") from None
    return doc


def publish(doc: dict) -> None:
    producer = Producer(producer_config())
    errors: list[str] = []
    producer.produce(
        TOPIC_IN,
        key=doc["data"]["session_id"].encode(),  # clé = session_id (docs/kafka-topics.md)
        value=json.dumps(doc).encode(),
        headers=[("event_type", TOPIC_IN.encode())],
        on_delivery=lambda err, _m: errors.append(str(err)) if err else None,
    )
    if producer.flush(15) > 0 or errors:
        raise SystemExit(f"ÉCHEC : {TOPIC_IN} non confirmé par Kafka ({BOOTSTRAP}) : {errors or 'délai dépassé'}")
    d = doc["data"]
    print(f"publié  {TOPIC_IN}  session={d['session_id']}  photo={d['photo_id']}  objet={d['object_name']}  "
          f"candidats={len(d['candidate_student_ids'])}")


def end_offsets(consumer: Consumer) -> list[TopicPartition]:
    """Position actuelle de la fin de chaque partition : on ne lira que les messages qui arrivent ensuite."""
    meta = consumer.list_topics(TOPIC_OUT, timeout=10).topics[TOPIC_OUT]
    if meta.error:
        raise SystemExit(f"ÉCHEC : topic {TOPIC_OUT} introuvable sur {BOOTSTRAP} ({meta.error})")
    return [
        TopicPartition(TOPIC_OUT, p, consumer.get_watermark_offsets(TopicPartition(TOPIC_OUT, p), timeout=10)[1])
        for p in meta.partitions
    ]


def wait_result(consumer: Consumer, start: list[TopicPartition], session_id: str, photo_id: str | None,
                timeout: float) -> dict | None:
    consumer.assign(start)
    deadline = time.time() + timeout
    print(f"attente {TOPIC_OUT}  session={session_id}  ({int(timeout)} s max)…")
    while time.time() < deadline:
        msg = consumer.poll(1.0)
        if msg is None or msg.error():
            continue
        try:
            doc = json.loads(msg.value())
        except (TypeError, ValueError):
            print(f"ignoré  message non JSON sur {TOPIC_OUT}")
            continue
        data = doc.get("data", {}) if isinstance(doc, dict) else {}
        if data.get("session_id") != session_id or (photo_id and data.get("photo_id") != photo_id):
            continue  # résultat d'une autre séance
        try:
            validate(TOPIC_OUT, doc)
            print("schéma  faces.recognized conforme à T09")
        except InvalidMessage as exc:
            print(f"ÉCHEC   schéma T09 : {exc}")
        return doc
    return None


def report(doc: dict | None) -> int:
    if doc is None:
        print("ÉCHEC   aucun faces.recognized reçu pour cette séance dans le délai")
        return 1
    d = doc["data"]
    print(f"reçu    status={d.get('status')}  visages={d.get('faces_detected')}  "
          f"reconnus={len(d.get('recognized', []))}  inconnus={d.get('unknown_faces')}  "
          f"seuil={d.get('threshold')}  modèle={d.get('model_version')}")
    for r in sorted(d.get("recognized", []), key=lambda r: -r["score"]):
        print(f"        {r['student_id']}  score={r['score']:.3f}")
    if d.get("status") == "FAILED":
        print(f"        error_code={d.get('error_code')}")
    print(json.dumps(doc, ensure_ascii=False, indent=2))
    return 0 if d.get("status") == "COMPLETED" else 1


def new_consumer() -> Consumer:
    # Groupe jetable et aucun commit : ce test ne déplace jamais l'offset du vrai consommateur (T27)
    cfg = consumer_config(f"t28-test-{uuid.uuid4().hex[:8]}")
    return Consumer(cfg)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("publish", "run"):
        s = sub.add_parser(name)
        s.add_argument("--session-id", required=True, type=lambda v: str(uuid.UUID(v)))
        s.add_argument("--photo-id", type=lambda v: str(uuid.UUID(v)), help="par défaut : nouvel UUID")
        s.add_argument("--object-name", required=True, help="nom de l'objet dans class-photos, ex. LN03/IMG_9560.png")
        s.add_argument("--candidates", required=True, help="UUID séparés par des virgules, ou fichier (un par ligne)")
        s.add_argument("--content-type", default="image/jpeg", choices=["image/jpeg", "image/png"])
        s.add_argument("--size-bytes", type=int)
        s.add_argument("--uploaded-by", default="t28-test")
        if name == "run":
            s.add_argument("--timeout", type=float, default=120)
    w = sub.add_parser("wait")
    w.add_argument("--session-id", required=True, type=lambda v: str(uuid.UUID(v)))
    w.add_argument("--photo-id", type=lambda v: str(uuid.UUID(v)))
    w.add_argument("--timeout", type=float, default=300)
    args = p.parse_args()
    print(f"Kafka : {BOOTSTRAP}")

    if args.cmd == "publish":
        publish(build_photo_stored(args))
        return 0

    consumer = new_consumer()
    try:
        start = end_offsets(consumer)  # AVANT de publier : la réponse ne peut pas arriver avant
        if args.cmd == "run":
            doc = build_photo_stored(args)
            publish(doc)
            result = wait_result(consumer, start, args.session_id, doc["data"]["photo_id"], args.timeout)
        else:
            result = wait_result(consumer, start, args.session_id, args.photo_id, args.timeout)
    finally:
        consumer.close()
    return report(result)


if __name__ == "__main__":
    sys.exit(main())
