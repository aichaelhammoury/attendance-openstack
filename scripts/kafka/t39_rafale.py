"""T39 (Sprint 08, D) — Test de rafale : 200 photos d'un coup dans Kafka, aucune perdue, la file se vide.

Le script joue le rôle d'attendance-service au moment de l'upload : il publie d'un coup N messages
photo.uploaded (image + en-têtes T09), répartis sur plusieurs séances. Il suit ensuite la chaîne réelle :

  photo.uploaded ─ storage-worker ─▶ photo.stored ─ face-recognition ─▶ faces.recognized ─ attendance-service

Toutes les --interval secondes, il note le retard (lag) de chaque groupe de consommateurs, c'est-à-dire
le nombre de messages pas encore traités, et compte les photos arrivées à chaque étape (par photo_id).
Il s'arrête quand les N photos sont dans faces.recognized et que les 3 files sont vides, ou au --timeout.

Code de sortie : 0 si aucune photo n'est perdue et que les files se sont vidées, 1 sinon.

    # Sur le cluster, depuis un pod du namespace kafka (voir docs/t39-kafka-resilience.md) :
    KAFKA_BOOTSTRAP=attendance-kafka-bootstrap.kafka.svc:9092 python scripts/kafka/t39_rafale.py run \\
        --sessions seances.txt --photo LN04_IMG_9719.jpg --count 200 --csv t39-rafale.csv

    # Répétition sur le Kafka local (docker compose), avec une fausse chaîne de services :
    python scripts/kafka/t39_rafale.py run --simulate --count 200 --csv t39-local.csv

Utiliser des séances DÉDIÉES au test (module de test) : le storage-worker accepte une photo dès que
la séance existe, même terminée, et le script ne passe pas par les contrôles de l'API. Le message est rangé dans
une partition d'après sa séance : avec une seule séance, une seule partition et un seul pod de
reconnaissance travaillent. Il faut donc au moins 6 séances pour occuper les 6 partitions de photo.stored.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import pathlib
import sys
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition  # noqa: E402

from common import BOOTSTRAP, MAX_PHOTO_BYTES, consumer_config, producer_config, validate  # noqa: E402

UPLOADED, STORED, RECOGNIZED = "photo.uploaded", "photo.stored", "faces.recognized"
# Groupe de chaque service (config.py de chaque service ; docs/t39-kafka-resilience.md)
GROUPS = {
    UPLOADED: "storage-worker",
    STORED: "face-recognition-service",
    RECOGNIZED: "attendance-service",
}
MAGIC = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}


# Répétition locale : la fausse chaîne ne regarde pas l'image, seulement sa taille (charge réelle sur Kafka)
def fake_jpeg(size: int) -> bytes:
    return MAGIC["image/jpeg"] + bytes(size - 3)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def content_type_of(data: bytes) -> str:
    for ctype, magic in MAGIC.items():
        if data.startswith(magic):
            return ctype
    raise ValueError("la photo doit être un JPEG ou un PNG")


def read_sessions(value: str) -> list[str]:
    """« uuid1,uuid2 » ou fichier (un UUID par ligne, # = commentaire)."""
    path = pathlib.Path(value)
    raw = path.read_text(encoding="utf-8").splitlines() if path.is_file() else value.split(",")
    ids = [str(uuid.UUID(line.split("#")[0].strip())) for line in raw if line.split("#")[0].strip()]
    if not ids:
        raise ValueError("aucune séance")
    return ids


def upload_headers(data: bytes, session_id: str, photo_id: str, uploaded_by: str) -> dict[str, str]:
    """En-têtes photo.uploaded, validés contre le schéma T09 (comme events.py d'attendance-service)."""
    headers = {
        "event_id": str(uuid.uuid4()),
        "event_type": UPLOADED,
        "version": "1",
        "session_id": session_id,
        "photo_id": photo_id,
        "content_type": content_type_of(data),
        "size_bytes": str(len(data)),
        "sha256": hashlib.sha256(data).hexdigest(),
        "uploaded_by": uploaded_by,
        "timestamp": now_iso(),
    }
    validate(UPLOADED, headers)
    return headers


def plan(count: int, sessions: list[str]) -> list[tuple[str, str]]:
    """(séance, photo_id) pour chaque photo, réparties à tour de rôle sur les séances."""
    return [(sessions[i % len(sessions)], str(uuid.uuid4())) for i in range(count)]


# --------------------------------------------------------------------------- mesure


def partitions(client: Consumer, topic: str) -> list[int]:
    meta = client.list_topics(topic, timeout=10).topics[topic]
    if meta.error is not None:
        raise KafkaException(meta.error)
    return sorted(meta.partitions)


def group_lag(bootstrap: str, group: str, topic: str) -> int:
    """Messages pas encore traités par le groupe : fin du topic − offset commité, sur chaque partition.

    Lecture seule : le consommateur ne s'abonne pas, il ne rejoint donc pas le groupe du service.
    """
    probe = Consumer({"bootstrap.servers": bootstrap, "group.id": group, "enable.auto.commit": False})
    try:
        tps = [TopicPartition(topic, p) for p in partitions(probe, topic)]
        committed = probe.committed(tps, timeout=10)
        total = 0
        for tp in committed:
            low, high = probe.get_watermark_offsets(TopicPartition(topic, tp.partition), timeout=10)
            done = tp.offset if tp.offset >= 0 else low  # rien de commité : tout reste à lire
            total += max(high - done, 0)
        return total
    finally:
        probe.close()


@dataclass
class Tally:
    """Photos de la rafale vues à chaque étape (photo_id → nombre de fois, pour repérer les doublons)."""

    expected: set[str]
    stored: Counter = field(default_factory=Counter)
    recognized: Counter = field(default_factory=Counter)
    statuses: Counter = field(default_factory=Counter)

    def add(self, topic: str, value: bytes | None) -> None:
        try:
            data = json.loads(value or b"{}").get("data", {})
        except ValueError:
            return
        photo = data.get("photo_id")
        if photo not in self.expected:
            return  # message d'une autre séance ou d'un autre test
        if topic == STORED:
            self.stored[photo] += 1
        elif topic == RECOGNIZED:
            if photo not in self.recognized:
                self.statuses[data.get("status", "?")] += 1
            self.recognized[photo] += 1

    def missing(self) -> list[str]:
        return sorted(self.expected - set(self.recognized))

    def duplicates(self) -> int:
        return sum(n - 1 for n in self.recognized.values())


def start_offsets(bootstrap: str, topics: list[str]) -> list[TopicPartition]:
    """Fin actuelle des topics : on ne lira que les messages produits après ce point."""
    probe = Consumer({"bootstrap.servers": bootstrap, "group.id": "t39-rafale-sonde"})
    try:
        return [
            TopicPartition(t, p, probe.get_watermark_offsets(TopicPartition(t, p), timeout=10)[1])
            for t in topics
            for p in partitions(probe, t)
        ]
    finally:
        probe.close()


# --------------------------------------------------------------------------- publication


def publish_burst(bootstrap: str, data: bytes, jobs: list[tuple[str, str]], uploaded_by: str) -> float:
    """Publie toutes les photos sans pause ; renvoie la durée. Lève une erreur si une seule échoue."""
    producer = Producer(producer_config() | {"bootstrap.servers": bootstrap, "linger.ms": 5})
    failures: list[str] = []

    def report(err, msg):
        if err is not None:
            failures.append(f"{msg.key().decode()}: {err}")

    began = time.monotonic()
    for session_id, photo_id in jobs:
        headers = upload_headers(data, session_id, photo_id, uploaded_by)
        while True:
            try:
                producer.produce(
                    UPLOADED, key=session_id, value=data, headers=list(headers.items()), on_delivery=report
                )
                break
            except BufferError:  # file locale du producteur pleine : on laisse partir des messages
                producer.poll(0.5)
        producer.poll(0)
    remaining = producer.flush(120)
    elapsed = time.monotonic() - began
    if remaining or failures:
        raise RuntimeError(
            f"{remaining} message(s) non confirmé(s), {len(failures)} erreur(s) : {failures[:3]}"
        )
    return elapsed


# --------------------------------------------------------------------------- fausse chaîne (Kafka local)


def simulate_services(bootstrap: str, stop: threading.Event, delay_s: float) -> list[threading.Thread]:
    """Trois faux services sur le Kafka LOCAL, avec les vrais noms de groupes, pour répéter le test.

    Chacun commite après traitement, comme les vrais ; la « reconnaissance » attend delay_s par photo.
    """

    def stage(topic_in: str, topic_out: str | None, work: float) -> None:
        consumer = Consumer(consumer_config(GROUPS[topic_in]) | {"bootstrap.servers": bootstrap})
        producer = Producer(producer_config() | {"bootstrap.servers": bootstrap})
        consumer.subscribe([topic_in])
        try:
            while not stop.is_set():
                msg = consumer.poll(0.5)
                if msg is None or msg.error():
                    continue
                if topic_in == UPLOADED:
                    h = {k: v.decode() for k, v in msg.headers() or []}
                    session, photo, source = h["session_id"], h["photo_id"], h["event_id"]
                else:
                    doc = json.loads(msg.value())
                    session, photo, source = (
                        doc["data"]["session_id"],
                        doc["data"]["photo_id"],
                        doc["event_id"],
                    )
                time.sleep(work)
                if topic_out:
                    out = {
                        "event_id": str(uuid.uuid5(uuid.UUID(source), topic_out)),
                        "event_type": topic_out,
                        "data": {"session_id": session, "photo_id": photo, "status": "COMPLETED"},
                    }
                    producer.produce(topic_out, key=session, value=json.dumps(out).encode())
                    producer.flush(10)
                consumer.commit(message=msg, asynchronous=False)
        finally:
            consumer.close()

    threads = [
        threading.Thread(target=stage, args=(UPLOADED, STORED, 0.01), daemon=True),
        threading.Thread(target=stage, args=(STORED, RECOGNIZED, delay_s), daemon=True),
        threading.Thread(target=stage, args=(RECOGNIZED, None, 0.005), daemon=True),
    ]
    for t in threads:
        t.start()
    return threads


# --------------------------------------------------------------------------- programme


def run(args) -> int:
    bootstrap = args.bootstrap
    if args.simulate:
        if bootstrap.split(":")[0] not in ("localhost", "127.0.0.1", "kafka"):
            print(
                "--simulate est réservé au Kafka local : sur le cluster, les faux services voleraient "
                "les messages des vrais (mêmes groupes).",
                file=sys.stderr,
            )
            return 2
        sessions = [str(uuid.uuid4()) for _ in range(args.fake_sessions)]
        data = pathlib.Path(args.photo).read_bytes() if args.photo else fake_jpeg(args.fake_size)
    else:
        if not args.sessions or not args.photo:
            print("--sessions et --photo sont obligatoires (sauf avec --simulate)", file=sys.stderr)
            return 2
        sessions = read_sessions(args.sessions)
        data = pathlib.Path(args.photo).read_bytes()
    if len(data) > MAX_PHOTO_BYTES:
        print(f"photo trop grande ({len(data)} octets, 8 Mo max)", file=sys.stderr)
        return 2
    content_type_of(data)

    jobs = plan(args.count, sessions)
    tally = Tally({photo for _, photo in jobs})
    reader = Consumer(
        {
            "bootstrap.servers": bootstrap,
            "group.id": f"t39-rafale-{uuid.uuid4()}",  # groupe à part : ne gêne aucun service
            "enable.auto.commit": False,
        }
    )
    reader.assign(start_offsets(bootstrap, [STORED, RECOGNIZED]))

    stop = threading.Event()
    fakes: list[threading.Thread] = []
    if args.simulate:
        fakes = simulate_services(bootstrap, stop, args.fake_delay)
        time.sleep(3)  # laisse les faux services rejoindre leurs groupes

    size = f"{len(data) / 1024 / 1024:.1f} Mo" if len(data) > 1024 * 1024 else f"{len(data) // 1024 + 1} Ko"
    print(f"Rafale : {args.count} photos de {size} sur {len(sessions)} séance(s), Kafka {bootstrap}")
    t0 = time.monotonic()
    sent_in = publish_burst(bootstrap, data, jobs, args.uploaded_by)
    print(f"  {args.count}/{args.count} écrites dans Kafka (acks=all) en {sent_in:.1f} s")

    out = open(args.csv, "w", newline="", encoding="utf-8") if args.csv else None
    writer = csv.writer(out, delimiter=";") if out else None
    if writer:
        writer.writerow(
            [
                "secondes",
                "lag_storage_worker",
                "lag_reconnaissance",
                "lag_attendance",
                "photos_stockees",
                "photos_reconnues",
            ]
        )
    peak = Counter()
    drained = False
    next_sample = 0.0
    try:
        while time.monotonic() - t0 < args.timeout:
            msg = reader.poll(0.5)
            if msg is not None and not msg.error():
                tally.add(msg.topic(), msg.value())
            if time.monotonic() < next_sample:
                continue
            next_sample = time.monotonic() + args.interval
            lags = {topic: group_lag(bootstrap, group, topic) for topic, group in GROUPS.items()}
            for topic, lag in lags.items():
                peak[topic] = max(peak[topic], lag)
            elapsed = time.monotonic() - t0
            print(
                f"  t={elapsed:5.0f} s  file storage={lags[UPLOADED]:4d}  reconnaissance={lags[STORED]:4d}  "
                f"attendance={lags[RECOGNIZED]:4d}  |  stockées {len(tally.stored):3d}  "
                f"reconnues {len(tally.recognized):3d}/{args.count}"
            )
            if writer:
                writer.writerow(
                    [
                        f"{elapsed:.0f}",
                        lags[UPLOADED],
                        lags[STORED],
                        lags[RECOGNIZED],
                        len(tally.stored),
                        len(tally.recognized),
                    ]
                )
                out.flush()
            if not tally.missing() and not any(lags.values()):
                drained = True
                break
    finally:
        stop.set()
        for t in fakes:  # départ propre des faux services : pas d'attente de 45 s au prochain essai
            t.join(timeout=10)
        reader.close()
        if out:
            out.close()

    total = time.monotonic() - t0
    missing = tally.missing()
    print("\nRésultat")
    print(f"  publiées      : {args.count}")
    print(f"  stockées      : {len(tally.stored)} (photo.stored)")
    print(
        f"  reconnues     : {len(tally.recognized)} (faces.recognized : "
        f"{', '.join(f'{k} {v}' for k, v in sorted(tally.statuses.items())) or 'aucune'})"
    )
    if drained or not missing:
        print(f"  perdues       : {len(missing)}" + (f" (ex. {missing[:3]})" if missing else ""))
    else:  # files pas vides : ces photos attendent encore dans Kafka, elles ne sont pas perdues
        print(f"  en attente    : {len(missing)} photo(s) pas encore reconnue(s) au bout de --timeout")
    print(f"  doublons vus  : {tally.duplicates()} (au moins une fois : ignorés par attendance-service)")
    print(
        f"  file max      : storage {peak[UPLOADED]}, reconnaissance {peak[STORED]}, "
        f"attendance {peak[RECOGNIZED]}"
    )
    print(f"  files vides   : {'oui' if drained else 'non'} — durée totale {total:.0f} s")
    ok = drained and not missing
    print("  => " + ("OK : aucune photo perdue, la file s'est vidée" if ok else "ÉCHEC"))
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run", help="publie la rafale puis suit les files jusqu'à ce qu'elles soient vides")
    p.add_argument("--sessions", help="séances existantes : « uuid1,uuid2 » ou fichier (6 ou plus conseillé)")
    p.add_argument("--photo", help="JPEG ou PNG de 8 Mo max (publié --count fois)")
    p.add_argument("--count", type=int, default=200)
    p.add_argument("--uploaded-by", default="t39-rafale", help="ID Keystone inscrit dans les en-têtes")
    p.add_argument("--interval", type=float, default=5.0, help="secondes entre deux mesures des files")
    p.add_argument("--timeout", type=float, default=3600.0, help="abandon après ce délai (secondes)")
    p.add_argument("--csv", help="fichier des mesures, pour les graphiques (T40)")
    p.add_argument("--bootstrap", default=BOOTSTRAP)
    p.add_argument("--simulate", action="store_true", help="Kafka local seulement : faux services")
    p.add_argument("--fake-sessions", type=int, default=10)
    p.add_argument(
        "--fake-size", type=int, default=2 * 1024 * 1024, help="taille de la fausse photo (octets)"
    )
    p.add_argument("--fake-delay", type=float, default=0.05, help="durée d'une fausse reconnaissance (s)")
    args = parser.parse_args()
    try:
        return run(args)
    except (ValueError, OSError) as exc:
        print(f"erreur : {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
