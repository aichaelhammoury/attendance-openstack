"""Outils communs aux scripts Kafka de T14 : configuration, schémas T09, exemples, idempotence."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import pathlib
import sqlite3
import uuid
from datetime import datetime, timezone

from jsonschema import Draft202012Validator, FormatChecker

ROOT = pathlib.Path(__file__).resolve().parents[2]
EVENTS = ROOT / "docs" / "events"

# Depuis le PC : localhost:9092 (docker-compose.dev.yml). Sur Kubernetes : attendance-kafka-bootstrap.kafka.svc:9092
BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092")
MAX_MESSAGE_BYTES = 10 * 1024 * 1024  # topic photo.uploaded (docs/kafka-topics.md)
MAX_PHOTO_BYTES = 8 * 1024 * 1024     # limite des photos (T04)

TOPICS = [
    "photo.uploaded",
    "photo.stored",
    "faces.recognized",
    "attendance.generated",
    "notification.send",
    "reference.photo.uploaded",
    "biometrics.erased",
]


class InvalidMessage(Exception):
    """Message qui ne respecte pas son schéma T09."""


def producer_config() -> dict:
    return {
        "bootstrap.servers": BOOTSTRAP,
        "acks": "all",                 # le broker confirme l'écriture
        "enable.idempotence": True,    # pas de doublon créé par les tentatives réseau du producteur
        "message.max.bytes": MAX_MESSAGE_BYTES + 64 * 1024,
        "compression.type": "none",    # les JPEG sont déjà compressés
    }


def consumer_config(group: str) -> dict:
    return {
        "bootstrap.servers": BOOTSTRAP,
        "group.id": group,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,   # commit APRÈS traitement : un crash fait relire le message
        "max.partition.fetch.bytes": MAX_MESSAGE_BYTES + 64 * 1024,
        "fetch.max.bytes": 2 * MAX_MESSAGE_BYTES,
    }


def _validator(topic: str) -> Draft202012Validator:
    schema = json.loads((EVENTS / f"{topic}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def validate(topic: str, document: dict) -> None:
    """Lève InvalidMessage si le document (corps JSON, ou en-têtes pour photo.uploaded) est invalide."""
    errors = sorted(_validator(topic).iter_errors(document), key=lambda e: list(e.path))
    if errors:
        e = errors[0]
        where = "/".join(map(str, e.path)) or "(racine)"
        raise InvalidMessage(f"{topic} : {where} → {e.message}")


def example(topic: str) -> dict:
    """Exemple T09 avec un event_id et une date neufs (chaque envoi est un nouvel événement)."""
    doc = copy.deepcopy(json.loads((EVENTS / "examples" / f"{topic}.json").read_text(encoding="utf-8")))
    doc["event_id"] = str(uuid.uuid4())
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc["occurred_at" if topic != "photo.uploaded" else "timestamp"] = now
    return doc


def message_key(topic: str, doc: dict) -> str:
    """Clé de partition (docs/kafka-topics.md) : session_id, student_id ou destinataire."""
    if topic == "photo.uploaded":
        return doc["session_id"]
    data = doc["data"]
    if topic == "notification.send":
        return data["to"]
    return data.get("session_id") or data["student_id"]


def photo_headers(image: bytes, content_type: str = "image/jpeg") -> dict:
    """En-têtes Kafka de photo.uploaded (valeurs en chaînes), conformes au schéma T09."""
    headers = example("photo.uploaded")
    headers.update(content_type=content_type, size_bytes=str(len(image)), sha256=hashlib.sha256(image).hexdigest())
    return headers


class ProcessedEvents:
    """Mémoire des event_id déjà traités (même rôle que la table processed_events de T12).

    Stockée dans un fichier SQLite local pour survivre au redémarrage du consommateur.
    """

    def __init__(self, path: str | os.PathLike = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS processed_events (event_id TEXT PRIMARY KEY, event_type TEXT, processed_at TEXT)")

    def seen(self, event_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM processed_events WHERE event_id = ?", (event_id,)).fetchone() is not None

    def mark(self, event_id: str, event_type: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO processed_events VALUES (?, ?, ?)",
                        (event_id, event_type, datetime.now(timezone.utc).isoformat()))
        self.db.commit()
