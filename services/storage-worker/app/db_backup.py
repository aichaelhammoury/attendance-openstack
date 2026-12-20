"""T37 — Sauvegardes PostgreSQL dans Swift (conteneur db-backups).

    python -m app.db_backup upload /backup/attendance.dump
    python -m app.db_backup list
    python -m app.db_backup download latest /backup/attendance.dump     # ou le nom d'un objet

  - envoi : nom daté (jamais d'écrasement), empreinte SHA-256 en métadonnée, expiration automatique après
    RETENTION_DAYS jours (X-Delete-After), puis contrôle de l'objet reçu par Swift ;
  - téléchargement : l'empreinte est recalculée ; si elle diffère, le fichier est supprimé.

Le compte est svc-storage, comme pour les photos (T11, T31). Les journaux ne contiennent aucune donnée.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("db-backup")
PREFIX = "attendance-"
SHA_HEADER = "x-object-meta-sha256"
CHUNK = 1024 * 1024


class BackupError(Exception):
    """Configuration invalide, ou sauvegarde absente ou abîmée."""


@dataclass(frozen=True)
class BackupSettings:
    os_auth_url: str
    os_password: str = field(repr=False)  # ne jamais afficher le secret
    os_username: str
    os_project_name: str
    os_user_domain_name: str
    os_project_domain_name: str
    os_region_name: str
    container: str
    retention_days: int


def load_settings(env: dict[str, str] | None = None) -> BackupSettings:
    env = dict(os.environ if env is None else env)
    missing = [n for n in ("OS_AUTH_URL", "OS_PASSWORD") if not env.get(n)]
    if missing:
        raise BackupError(f"variables manquantes : {', '.join(missing)}")
    try:
        days = int(env.get("RETENTION_DAYS", "14"))
    except ValueError as exc:
        raise BackupError("RETENTION_DAYS doit être un entier") from exc
    if days < 1:
        raise BackupError("RETENTION_DAYS doit être >= 1")
    return BackupSettings(
        os_auth_url=env["OS_AUTH_URL"],
        os_password=env["OS_PASSWORD"],
        os_username=env.get("OS_USERNAME", "svc-storage"),
        os_project_name=env.get("OS_PROJECT_NAME", "admin"),  # conteneurs T11 dans le compte admin
        os_user_domain_name=env.get("OS_USER_DOMAIN_NAME", "Default"),
        os_project_domain_name=env.get("OS_PROJECT_DOMAIN_NAME", "Default"),
        os_region_name=env.get("OS_REGION_NAME", "RegionOne"),
        container=env.get("BACKUP_CONTAINER", "db-backups"),
        retention_days=days,
    )


def sha256_of(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def upload(swift, container: str, path: Path, now: datetime, retention_days: int) -> str:
    """Envoie la sauvegarde et renvoie le nom de l'objet."""
    size = path.stat().st_size if path.is_file() else 0
    if size == 0:
        raise BackupError(f"sauvegarde absente ou vide : {path}")
    name = f"{PREFIX}{now.astimezone(UTC):%Y%m%dT%H%M%SZ}.dump"
    digest = sha256_of(path)
    with path.open("rb") as f:
        swift.put_object(
            container,
            name,
            contents=f,
            content_length=size,
            content_type="application/octet-stream",
            headers={SHA_HEADER: digest, "X-Delete-After": str(retention_days * 86400)},
        )
    stored = swift.head_object(container, name)
    if int(stored.get("content-length", -1)) != size or stored.get(SHA_HEADER) != digest:
        raise BackupError(f"{container}/{name} : l'objet reçu par Swift ne correspond pas au fichier")
    log.info("envoyé : %s/%s, %s octets, expire dans %s jours", container, name, size, retention_days)
    return name


def backups(swift, container: str) -> list[dict]:
    """Sauvegardes du conteneur, de la plus ancienne à la plus récente (le nom contient la date)."""
    _, objects = swift.get_container(container, prefix=PREFIX, full_listing=True)
    return sorted(objects, key=lambda o: o["name"])


def download(swift, container: str, name: str, path: Path) -> str:
    """Télécharge une sauvegarde (« latest » = la plus récente) et vérifie son empreinte."""
    if name == "latest":
        found = backups(swift, container)
        if not found:
            raise BackupError(f"aucune sauvegarde dans {container}")
        name = found[-1]["name"]
    headers, body = swift.get_object(container, name, resp_chunk_size=CHUNK)
    digest = hashlib.sha256()
    with path.open("wb") as f:
        for chunk in body:
            digest.update(chunk)
            f.write(chunk)
    if digest.hexdigest() != headers.get(SHA_HEADER):
        path.unlink()
        raise BackupError(f"{container}/{name} : empreinte SHA-256 absente ou différente, fichier supprimé")
    log.info("téléchargé et vérifié : %s/%s", container, name)
    return name


def swift_connection(s: BackupSettings):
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
        timeout=120,
    )


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="Sauvegardes PostgreSQL dans Swift (T37)")
    sub = parser.add_subparsers(dest="command", required=True)
    up = sub.add_parser("upload")
    up.add_argument("file", type=Path)
    sub.add_parser("list")
    down = sub.add_parser("download")
    down.add_argument("object")
    down.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    try:
        s = load_settings()
        swift = swift_connection(s)
        if args.command == "upload":
            upload(swift, s.container, args.file, datetime.now(UTC), s.retention_days)
        elif args.command == "download":
            download(swift, s.container, args.object, args.file)
        else:
            for obj in backups(swift, s.container):
                print(obj["name"], obj["bytes"])
    except BackupError as exc:
        log.error("%s", exc)
        return 2
    except Exception as exc:  # Keystone ou Swift injoignable, conteneur absent, accès refusé…
        log.error("Swift : %s (HTTP %s)", type(exc).__name__, getattr(exc, "http_status", "?"))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
