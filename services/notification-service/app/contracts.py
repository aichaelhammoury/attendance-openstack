"""Validation des messages Kafka reçus contre les schémas T09.

Les deux schémas sont copiés de docs/events/ dans app/schemas/ (l'image Docker ne contient que ce
dossier) ; un test vérifie qu'ils restent identiques aux originaux.
"""

import json
import pathlib
from functools import lru_cache

from jsonschema import Draft202012Validator, FormatChecker

SCHEMAS = pathlib.Path(__file__).resolve().parent / "schemas"
TOPICS = ("attendance.generated", "notification.send")


class InvalidMessage(Exception):
    """Message hors contrat : journalisé puis ignoré (docs/kafka-topics.md)."""


@lru_cache
def _validator(topic: str) -> Draft202012Validator:
    schema = json.loads((SCHEMAS / f"{topic}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def parse(topic: str, value: bytes | None) -> dict:
    if topic not in TOPICS:
        raise InvalidMessage(f"topic inattendu : {topic}")
    try:
        doc = json.loads(value or b"")
    except (TypeError, ValueError) as exc:
        raise InvalidMessage("le message n'est pas du JSON") from exc
    errors = sorted(_validator(topic).iter_errors(doc), key=lambda e: list(e.path))
    if errors:
        where = "/".join(map(str, errors[0].path)) or "(racine)"
        raise InvalidMessage(f"{topic} : {where} → {errors[0].message}")
    return doc
