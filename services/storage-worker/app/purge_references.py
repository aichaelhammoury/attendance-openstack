"""T31 — Nettoyage des photos de référence orphelines dans Swift (conteneur reference-photos).

Quand un étudiant est supprimé (ON DELETE CASCADE) ou que ses portraits sont retirés, les lignes de
faces.reference_photos disparaissent, mais pas les objets Swift : ces portraits biométriques resteraient
stockés sans aucune référence (RGPD). Ce programme, lancé par le CronJob reference-janitor :

  1. liste les objets du conteneur reference-photos (compte Swift du projet admin, T11) ;
  2. lit les noms d'objets encore référencés (rôle reference_janitor, migration V8) ;
  3. supprime les objets non référencés plus vieux que GRACE_SECONDS.

Garde-fous :
  - délai de grâce (1 h par défaut) : student-service dépose la photo dans Swift AVANT d'écrire la ligne
    en base, un objet très récent sans ligne peut donc être un envoi en cours ;
  - plafond MAX_DELETIONS (25 par défaut) : au-delà, rien n'est supprimé (base vide, mauvaise base…) ;
  - base vide : si aucun objet n'est référencé alors que le conteneur en contient, rien n'est supprimé
    (le plafond seul ne protège pas avec moins de MAX_DELETIONS portraits) ;
  - DRY_RUN=1 : affiche ce qui serait supprimé sans rien supprimer.

    python -m app.purge_references
Les journaux ne contiennent que des noms d'objets (UUID), jamais de données personnelles.
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime

log = logging.getLogger("reference-janitor")


class ConfigError(Exception):
    """Variable d'environnement obligatoire absente ou invalide."""


class TooManyDeletions(Exception):
    """Plus d'orphelins que MAX_DELETIONS : arrêt sans rien supprimer."""


class EmptyReferences(Exception):
    """Aucun objet référencé en base alors que le conteneur en contient : arrêt sans rien supprimer."""


@dataclass(frozen=True)
class JanitorSettings:
    os_auth_url: str
    os_username: str
    os_password: str
    os_project_name: str
    os_user_domain_name: str
    os_project_domain_name: str
    os_region_name: str
    container: str
    database_url: str
    grace_seconds: int
    max_deletions: int
    dry_run: bool

    def __repr__(self) -> str:  # ne jamais afficher les secrets
        return (
            f"JanitorSettings(container={self.container}, grace={self.grace_seconds}s, "
            f"max={self.max_deletions}, dry_run={self.dry_run})"
        )


def _int(env: dict[str, str], name: str, default: int, minimum: int) -> int:
    try:
        value = int(env.get(name, default))
    except ValueError as exc:
        raise ConfigError(f"{name} doit être un entier") from exc
    if value < minimum:
        raise ConfigError(f"{name} doit être >= {minimum}")
    return value


def load_settings(env: dict[str, str] | None = None) -> JanitorSettings:
    env = dict(os.environ if env is None else env)
    missing = [n for n in ("OS_AUTH_URL", "OS_PASSWORD", "DATABASE_URL") if not env.get(n)]
    if missing:
        raise ConfigError(f"variables manquantes : {', '.join(missing)}")
    return JanitorSettings(
        os_auth_url=env["OS_AUTH_URL"],
        os_username=env.get("OS_USERNAME", "svc-storage"),
        os_password=env["OS_PASSWORD"],
        os_project_name=env.get("OS_PROJECT_NAME", "admin"),  # conteneurs T11 dans le compte admin
        os_user_domain_name=env.get("OS_USER_DOMAIN_NAME", "Default"),
        os_project_domain_name=env.get("OS_PROJECT_DOMAIN_NAME", "Default"),
        os_region_name=env.get("OS_REGION_NAME", "RegionOne"),
        container=env.get("REFERENCE_CONTAINER", "reference-photos"),
        database_url=env["DATABASE_URL"],
        grace_seconds=_int(env, "GRACE_SECONDS", 3600, 0),
        max_deletions=_int(env, "MAX_DELETIONS", 25, 1),
        dry_run=env.get("DRY_RUN", "0").strip().lower() in ("1", "true", "yes", "oui"),
    )


def parse_last_modified(value: str) -> datetime:
    """Date d'un listing Swift (« 2026-12-06T23:03:39.123450 », en UTC sans fuseau)."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def find_orphans(objects: list[dict], referenced: set[str], now: datetime, grace_seconds: int) -> list[str]:
    """Objets du listing absents de la base et plus vieux que le délai de grâce."""
    orphans = []
    for obj in objects:
        name = obj["name"]
        if name in referenced:
            continue
        age = (now - parse_last_modified(obj["last_modified"])).total_seconds()
        if age >= grace_seconds:
            orphans.append(name)
        else:
            log.info("ignoré (récent, %.0f s < %s s) : %s", age, grace_seconds, name)
    return orphans


def purge(swift, container: str, referenced: set[str], now: datetime, settings: JanitorSettings) -> dict:
    """Supprime les orphelins. swift : objet avec get_container() et delete_object() (swiftclient)."""
    _, objects = swift.get_container(container, full_listing=True)
    if objects and not referenced:
        raise EmptyReferences(
            f"{len(objects)} objets dans {container} mais aucune référence en base "
            "(base vide ou mauvaise base ?) : rien supprimé, à vérifier"
        )
    orphans = find_orphans(objects, referenced, now, settings.grace_seconds)
    summary = {
        "objets": len(objects),
        "references": len(referenced),
        "orphelins": len(orphans),
        "supprimes": 0,
    }
    if len(orphans) > settings.max_deletions:
        raise TooManyDeletions(
            f"{len(orphans)} orphelins > MAX_DELETIONS={settings.max_deletions} : rien supprimé, à vérifier"
        )
    for name in orphans:
        if settings.dry_run:
            log.info("[simulation] serait supprimé : %s/%s", container, name)
            continue
        try:
            swift.delete_object(container, name)
        except Exception as exc:  # 404 : déjà supprimé entre le listing et la suppression
            if getattr(exc, "http_status", None) != 404:
                raise
        log.info("supprimé : %s/%s", container, name)
        summary["supprimes"] += 1
    return summary


def referenced_objects(database_url: str, container: str) -> set[str]:
    import psycopg

    with psycopg.connect(database_url, connect_timeout=10) as conn:
        rows = conn.execute(
            "SELECT swift_object FROM faces.reference_photos WHERE swift_container = %s", (container,)
        ).fetchall()
    return {row[0] for row in rows}


def swift_connection(s: JanitorSettings):
    from swiftclient.client import Connection

    return Connection(
        authurl=s.os_auth_url,
        user=s.os_username,
        key=s.os_password,
        auth_version="3",
        os_options={
            "project_name": s.os_project_name,
            "user_domain_name": s.os_user_domain_name,
            "project_domain_name": s.os_project_domain_name,
            "region_name": s.os_region_name,
        },
        retries=2,
        timeout=30,
    )


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        settings = load_settings()
        log.info("démarrage %r", settings)
        # Base d'abord : si elle est injoignable, on s'arrête avant de toucher à Swift.
        referenced = referenced_objects(settings.database_url, settings.container)
        summary = purge(
            swift_connection(settings), settings.container, referenced, datetime.now(UTC), settings
        )
    except (ConfigError, TooManyDeletions, EmptyReferences) as exc:
        log.error("%s", exc)
        return 2
    log.info("terminé : %s", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
