"""Vérifie un message Kafka (JSON) contre son schéma de docs/events (T09).

Usage :
    python scripts/validate_events.py                  # valide tous les exemples de docs/events/examples
    python scripts/validate_events.py message.json     # valide un message (le topic est lu dans event_type)

Dépendance : pip install jsonschema
"""
import json
import pathlib
import sys

from jsonschema import Draft202012Validator, FormatChecker

EVENTS = pathlib.Path(__file__).resolve().parent.parent / "docs" / "events"


def validate(path: pathlib.Path) -> bool:
    message = json.loads(path.read_text(encoding="utf-8"))
    topic = message.get("event_type")
    schema_file = EVENTS / f"{topic}.schema.json"
    if not schema_file.exists():
        print(f"{path.name}: event_type inconnu ({topic})")
        return False
    schema = json.loads(schema_file.read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(message))
    for e in errors:
        print(f"{path.name}: {'/'.join(map(str, e.path)) or '(racine)'} → {e.message}")
    if not errors:
        print(f"{path.name}: OK")
    return not errors


if __name__ == "__main__":
    files = [pathlib.Path(p) for p in sys.argv[1:]] or sorted((EVENTS / "examples").glob("*.json"))
    results = [validate(f) for f in files]
    sys.exit(0 if all(results) else 1)
