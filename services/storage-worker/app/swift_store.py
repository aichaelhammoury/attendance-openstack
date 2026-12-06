"""Dépôt des photos dans Swift (conteneur class-photos créé par Terraform en T11)."""

from __future__ import annotations

import hashlib
import logging

log = logging.getLogger(__name__)


class SwiftStore:
    def __init__(self, connection, container: str):
        self.conn = connection
        self.container = container

    @classmethod
    def from_settings(cls, s) -> SwiftStore:
        from swiftclient.client import Connection

        conn = Connection(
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
        return cls(conn, s.swift_container)

    def retention_seconds(self, default: int) -> int:
        """Durée de rétention lue dans la métadonnée retention-days du conteneur (posée par T11).

        Relue avant chaque photo (un changement de politique s'applique sans redémarrer le worker).
        Valeur par défaut si Swift refuse la lecture ou si la valeur est invalide (vide, 0, négative, texte).
        """
        try:
            headers = self.conn.head_container(self.container)
        except Exception as exc:  # pas de droit de lecture des métadonnées : on garde la valeur par défaut
            log.warning(
                "métadonnées de %s illisibles (%s) : rétention par défaut %ss", self.container, exc, default
            )
            return default
        days = str(headers.get("x-container-meta-retention-days", "")).strip()
        if days.isdigit() and int(days) > 0:
            return int(days) * 86400
        log.warning(
            "retention-days invalide sur %s (%r) : rétention par défaut %ss", self.container, days, default
        )
        return default

    def put(self, name: str, data: bytes, content_type: str, sha256: str, delete_after: int) -> None:
        # ETag = MD5 : Swift refuse l'objet (422) si le contenu reçu ne correspond pas.
        etag = hashlib.md5(data, usedforsecurity=False).hexdigest()
        self.conn.put_object(
            self.container,
            name,
            contents=data,
            content_type=content_type,
            etag=etag,
            headers={"X-Delete-After": str(delete_after), "X-Object-Meta-Sha256": sha256},
        )

    def ping(self) -> None:
        self.conn.head_container(self.container)
