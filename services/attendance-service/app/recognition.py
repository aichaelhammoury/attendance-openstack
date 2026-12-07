"""Résultats de la reconnaissance faciale (T27) : consommation de faces.recognized et lecture par séance.

Un message par photo (contrat T09, docs/events/faces.recognized.schema.json), y compris les échecs.
Chaque message est enregistré dans UNE transaction :
  1. event_id dans attendance.processed_events (un doublon Kafka est ignoré) ;
  2. la photo passe en RECOGNIZED ou FAILED, avec les compteurs de visages ;
  3. une ligne par étudiant reconnu dans attendance.recognized_faces ;
  4. T32 : si c'était la dernière photo de la séance, comparaison P/A et attendance.generated
     (publié AVANT le COMMIT : si Kafka refuse, tout est annulé et le message est relu).
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from jsonschema import Draft202012Validator, FormatChecker

from app.attendance import TOPIC_ATTENDANCE_GENERATED, generate_if_complete

log = logging.getLogger(__name__)
TOPIC_FACES_RECOGNIZED = "faces.recognized"
_SCHEMA = json.loads((Path(__file__).parent / "schemas" / "faces.recognized.schema.json").read_text("utf-8"))
_VALIDATOR = Draft202012Validator(_SCHEMA, format_checker=FormatChecker())


class InvalidMessage(Exception):
    """Message illisible ou non conforme au schéma : journalisé puis ignoré (offset commité)."""


class TransientError(Exception):
    """PostgreSQL indisponible : le message est relu plus tard (offset non commité)."""


def parse_event(raw: bytes | None) -> dict[str, Any]:
    try:
        event = json.loads(raw or b"")
    except (ValueError, UnicodeDecodeError) as exc:
        raise InvalidMessage("JSON invalide") from exc
    errors = sorted(_VALIDATOR.iter_errors(event), key=lambda e: list(e.path))
    if errors:
        where = "/".join(str(p) for p in errors[0].path) or "racine"
        raise InvalidMessage(f"schéma faces.recognized : {where} : {errors[0].message}")
    return event


@dataclass(frozen=True)
class SaveResult:
    status: str  # SAVED, SAVED+ATTENDANCE (liste P/A produite), DUPLICATE ou UNKNOWN_PHOTO

    def __str__(self) -> str:
        return self.status


class RecognitionStore(Protocol):
    def save(self, event: dict[str, Any]) -> SaveResult: ...

    def summary(self, session_id: str) -> dict[str, Any]: ...


SQL_MARK_EVENT = (
    "INSERT INTO attendance.processed_events (event_id, event_type) VALUES (%s, %s) "
    "ON CONFLICT (event_id) DO NOTHING RETURNING event_id"
)
SQL_UPDATE_PHOTO = """
UPDATE attendance.class_photos
SET status = %(status)s, faces_detected = %(faces)s, unknown_faces = %(unknown)s,
    error_code = %(error)s, recognized_at = now()
WHERE id = %(photo_id)s AND session_id = %(session_id)s
RETURNING id
"""
SQL_INSERT_FACE = """
INSERT INTO attendance.recognized_faces (photo_id, session_id, student_id, score)
VALUES (%s, %s, %s, %s)
ON CONFLICT (photo_id, student_id) DO UPDATE SET score = GREATEST(recognized_faces.score, EXCLUDED.score)
"""
SQL_PHOTO_COUNTS = """
SELECT count(*),
       count(*) FILTER (WHERE status IN ('RECOGNIZED', 'FAILED')),
       coalesce(sum(unknown_faces), 0)
FROM attendance.class_photos WHERE session_id = %s
"""
SQL_BEST_SCORES = """
SELECT student_id::text, max(score)::float AS confidence
FROM attendance.recognized_faces WHERE session_id = %s
GROUP BY student_id ORDER BY confidence DESC, student_id
"""


class EventPublisher(Protocol):
    def publish_event(self, topic: str, key: str, event: dict) -> None: ...


class PostgresRecognitionStore:
    def __init__(self, dsn: str, publisher: EventPublisher | None = None) -> None:
        self._dsn = dsn
        self._publisher = publisher  # None : lecture seule (GET /recognized), pas de génération

    def _connect(self):
        import psycopg

        return psycopg.connect(self._dsn, connect_timeout=5)

    def save(self, event: dict[str, Any]) -> SaveResult:
        import psycopg

        data = event["data"]
        failed = data["status"] == "FAILED"
        try:
            with self._connect() as conn, conn.transaction():
                if conn.execute(SQL_MARK_EVENT, (event["event_id"], event["event_type"])).fetchone() is None:
                    return SaveResult("DUPLICATE")
                photo = conn.execute(
                    SQL_UPDATE_PHOTO,
                    {
                        "status": "FAILED" if failed else "RECOGNIZED",
                        "faces": data.get("faces_detected"),
                        "unknown": data["unknown_faces"],
                        "error": data.get("error_code"),
                        "photo_id": data["photo_id"],
                        "session_id": data["session_id"],
                    },
                ).fetchone()
                if photo is None:
                    # Photo inconnue (séance supprimée entre-temps) : le message est noté comme traité.
                    return SaveResult("UNKNOWN_PHOTO")
                if not failed:
                    for face in data["recognized"]:
                        score = round(face["score"], 3)
                        conn.execute(
                            SQL_INSERT_FACE, (data["photo_id"], data["session_id"], face["student_id"], score)
                        )
                if self._publisher is not None:
                    generated = generate_if_complete(conn, data["session_id"])
                    if generated is not None:
                        self._publish(generated)
                        return SaveResult("SAVED+ATTENDANCE")
            return SaveResult("SAVED")
        except psycopg.OperationalError as exc:
            raise TransientError(f"PostgreSQL indisponible : {exc}") from exc

    def _publish(self, event: dict[str, Any]) -> None:
        from app.events import PublishError

        try:
            self._publisher.publish_event(TOPIC_ATTENDANCE_GENERATED, event["data"]["session_id"], event)
        except PublishError as exc:
            raise TransientError(f"Kafka : attendance.generated non publié : {exc}") from exc

    def summary(self, session_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            total, processed, unknown = conn.execute(SQL_PHOTO_COUNTS, (session_id,)).fetchone()
            rows = conn.execute(SQL_BEST_SCORES, (session_id,)).fetchall()
        return {
            "session_id": session_id,
            "photos_total": total,
            "photos_processed": processed,
            "unknown_faces": int(unknown),
            "recognized": [{"student_id": sid, "confidence": round(score, 3)} for sid, score in rows],
        }


def handle(store: RecognitionStore, raw: bytes | None) -> str:
    """Traite un message Kafka ; renvoie un court résumé pour le journal."""
    event = parse_event(raw)
    data = event["data"]
    result = store.save(event)
    return (
        f"{result} photo={data['photo_id']} séance={data['session_id']} "
        f"statut={data['status']} reconnus={len(data['recognized'])}"
    )
