"""Accès à PostgreSQL pour l'upload (T24) : schéma attendance de T12.

attendance-service crée la ligne class_photos en UPLOADED ; le storage-worker (T21) la passe ensuite
en STORED avec le nom d'objet Swift (INSERT … ON CONFLICT (id) DO UPDATE). Jamais d'octets d'image ici.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from app.photos import CheckedPhoto

PHOTO_COLUMNS = (
    "id::text, session_id::text, status, swift_container, swift_object, content_type, size_bytes, "
    "checksum, delete_at, faces_detected, uploaded_by, uploaded_at"
)
SQL_SESSION = "SELECT id::text, teacher_id, status FROM attendance.sessions WHERE id = %s"
SQL_SESSION_LOCK = SQL_SESSION + " FOR UPDATE"  # sérialise les envois d'une même séance (limite de 5)
SQL_PHOTO = f"SELECT {PHOTO_COLUMNS} FROM attendance.class_photos WHERE id = %s"
SQL_PHOTOS = f"SELECT {PHOTO_COLUMNS} FROM attendance.class_photos WHERE session_id = %s ORDER BY uploaded_at"
SQL_COUNT = "SELECT count(*) FROM attendance.class_photos WHERE session_id = %s AND status <> 'FAILED'"
SQL_INSERT = (
    "INSERT INTO attendance.class_photos (id, session_id, status, content_type, size_bytes, checksum, "
    f"uploaded_by) VALUES (%s, %s, 'UPLOADED', %s, %s, %s, %s) RETURNING {PHOTO_COLUMNS}"
)


@dataclass(frozen=True)
class SessionInfo:
    id: str
    teacher_id: str
    status: str


class PhotoLimitReached(Exception):
    pass


class SessionNotFound(Exception):
    pass


class SessionClosed(Exception):
    """La séance n'est plus OPEN (terminée par l'enseignant ou liste produite) : plus de photo."""

    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


def photo_to_api(row: tuple) -> dict[str, Any]:
    """Ligne SQL -> schéma ClassPhoto du contrat T04."""
    (pid, sid, status, container, obj, _ctype, size, checksum, delete_at, faces, by, at) = row
    return {
        "id": pid,
        "session_id": sid,
        "status": status,
        "swift_container": container if obj else None,
        "object_name": obj,
        "size_bytes": size,
        "checksum": checksum,
        "delete_at": delete_at.isoformat() if delete_at else None,
        "faces_detected": faces,
        "uploaded_by": by,
        "uploaded_at": at.isoformat(),
    }


class Repository(Protocol):
    def get_session(self, session_id: str) -> SessionInfo | None: ...

    def list_photos(self, session_id: str) -> list[dict[str, Any]]: ...

    def create_photo(
        self,
        session_id: str,
        photo_id: str,
        photo: CheckedPhoto,
        uploaded_by: str,
        max_photos: int,
        publish: Callable[[], None],
    ) -> tuple[dict[str, Any], bool]: ...

    def is_ready(self) -> bool: ...


class PostgresRepository:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def _connect(self):
        import psycopg

        return psycopg.connect(self._dsn, connect_timeout=5)

    def get_session(self, session_id: str) -> SessionInfo | None:
        with self._connect() as conn:
            row = conn.execute(SQL_SESSION, (session_id,)).fetchone()
        return SessionInfo(*row) if row else None

    def list_photos(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return [photo_to_api(r) for r in conn.execute(SQL_PHOTOS, (session_id,)).fetchall()]

    def create_photo(self, session_id, photo_id, photo, uploaded_by, max_photos, publish):
        """Insère la ligne puis publie dans Kafka, dans la même transaction.

        Si Kafka refuse, la transaction est annulée : pas de ligne UPLOADED orpheline.
        Renvoie (photo, created) ; created=False si cette photo existait déjà (Idempotency-Key rejouée).
        """
        with self._connect() as conn, conn.transaction():
            session = conn.execute(SQL_SESSION_LOCK, (session_id,)).fetchone()
            if session is None:
                raise SessionNotFound(session_id)
            existing = conn.execute(SQL_PHOTO, (photo_id,)).fetchone()
            if existing:
                return photo_to_api(existing), False
            if session[2] != "OPEN":  # revérifié sous le verrou : une clôture a pu passer entre-temps
                raise SessionClosed(session[2])
            (count,) = conn.execute(SQL_COUNT, (session_id,)).fetchone()
            if count >= max_photos:
                raise PhotoLimitReached(session_id)
            row = conn.execute(
                SQL_INSERT,
                (photo_id, session_id, photo.content_type, photo.size_bytes, photo.sha256, uploaded_by),
            ).fetchone()
            publish()  # une exception ici annule l'INSERT
            return photo_to_api(row), True

    def is_ready(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False
