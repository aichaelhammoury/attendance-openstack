"""Lecture de photo.uploaded et construction de photo.stored (contrats T09 : docs/events/)."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

MAX_PHOTO_BYTES = 8 * 1024 * 1024  # limite des photos (T04)
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png"}
MAGIC = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}
REQUIRED_HEADERS = (
    "event_id",
    "event_type",
    "version",
    "session_id",
    "photo_id",
    "content_type",
    "uploaded_by",
    "timestamp",
)
# Espace de noms fixe : un même photo.uploaded donne toujours le même event_id pour photo.stored.
# Si le worker publie deux fois (crash entre l'envoi et l'enregistrement), C ignore le doublon (T39).
STORED_NAMESPACE = uuid.UUID("6f1d3c52-9b7e-4a41-8e0f-2c5d7a9b1e34")


class InvalidMessage(Exception):
    """Message qui ne respecte pas le contrat : il est journalisé puis ignoré (docs/kafka-topics.md §3)."""


@dataclass(frozen=True, repr=False)
class UploadedPhoto:
    event_id: str
    session_id: str
    photo_id: str
    content_type: str
    uploaded_by: str
    timestamp: str
    data: bytes
    sha256: str
    traceparent: str | None = None

    @property
    def object_name(self) -> str:
        return f"{self.session_id}/{self.photo_id}.{EXTENSIONS[self.content_type]}"

    @property
    def size_bytes(self) -> int:
        return len(self.data)

    def __repr__(self) -> str:  # jamais l'image (donnée biométrique) dans les journaux
        return f"UploadedPhoto(event_id={self.event_id}, photo_id={self.photo_id}, size={self.size_bytes})"


def _uuid(name: str, value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise InvalidMessage(f"{name} n'est pas un UUID : {value!r}") from None


def _decode_headers(headers: Iterable[tuple[str, bytes | str | None]] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in headers or []:
        if value is None:
            continue
        try:
            result[key] = value.decode("utf-8") if isinstance(value, bytes) else str(value)
        except UnicodeDecodeError:
            raise InvalidMessage(f"en-tête {key} illisible (UTF-8 attendu)") from None
    return result


def parse_uploaded(
    headers: Iterable[tuple[str, bytes | str | None]] | None, value: bytes | None
) -> UploadedPhoto:
    """Vérifie un message photo.uploaded (en-têtes + image brute) ; lève InvalidMessage sinon."""
    h = _decode_headers(headers)
    missing = [name for name in REQUIRED_HEADERS if not h.get(name)]
    if missing:
        raise InvalidMessage(f"en-têtes manquants : {', '.join(missing)}")
    if h["event_type"] != "photo.uploaded" or h["version"] != "1":
        raise InvalidMessage(f"type ou version inattendus : {h['event_type']} v{h['version']}")

    content_type = h["content_type"]
    if content_type not in EXTENSIONS:
        raise InvalidMessage(f"type d'image refusé : {content_type}")
    data = value or b""
    if not data:
        raise InvalidMessage("image vide")
    if len(data) > MAX_PHOTO_BYTES:
        raise InvalidMessage(f"image trop grande : {len(data)} octets (max {MAX_PHOTO_BYTES})")
    if not data.startswith(MAGIC[content_type]):
        raise InvalidMessage(f"le contenu n'est pas un fichier {content_type}")
    if "size_bytes" in h and h["size_bytes"] != str(len(data)):
        raise InvalidMessage(f"taille annoncée {h['size_bytes']} ≠ taille reçue {len(data)}")
    digest = hashlib.sha256(data).hexdigest()
    if "sha256" in h and h["sha256"].lower() != digest:
        raise InvalidMessage("SHA-256 différent de celui annoncé : image corrompue ou modifiée")
    try:
        datetime.fromisoformat(h["timestamp"].replace("Z", "+00:00"))
    except ValueError:
        raise InvalidMessage(f"timestamp invalide : {h['timestamp']!r}") from None

    return UploadedPhoto(
        event_id=_uuid("event_id", h["event_id"]),
        session_id=_uuid("session_id", h["session_id"]),
        photo_id=_uuid("photo_id", h["photo_id"]),
        content_type=content_type,
        uploaded_by=h["uploaded_by"],
        timestamp=h["timestamp"],
        data=data,
        sha256=digest,
        traceparent=h.get("traceparent"),
    )


def stored_event_id(upload_event_id: str) -> str:
    return str(uuid.uuid5(STORED_NAMESPACE, upload_event_id))


def build_stored(photo: UploadedPhoto, container: str, candidates: list[str], now: datetime) -> dict:
    """Message photo.stored : seulement la référence Swift, jamais l'image."""
    return {
        "event_id": stored_event_id(photo.event_id),
        "event_type": "photo.stored",
        "version": 1,
        "occurred_at": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "producer": "storage-worker",
        "data": {
            "session_id": photo.session_id,
            "photo_id": photo.photo_id,
            "swift_container": container,
            "object_name": photo.object_name,
            "content_type": photo.content_type,
            "size_bytes": photo.size_bytes,
            "uploaded_by": photo.uploaded_by,
            "timestamp": photo.timestamp,
            "candidate_student_ids": candidates,
        },
    }
