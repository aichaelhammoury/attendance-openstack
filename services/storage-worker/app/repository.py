"""Accès à PostgreSQL : schéma attendance (T12). Le worker n'écrit que class_photos et processed_events."""

from __future__ import annotations

from datetime import datetime

from app.photo import UploadedPhoto

SQL_PROCESSED = "SELECT 1 FROM attendance.processed_events WHERE event_id = %s"
SQL_SESSION = "SELECT 1 FROM attendance.sessions WHERE id = %s"
SQL_CANDIDATES = (
    "SELECT student_id::text FROM attendance.session_roster "
    "WHERE session_id = %s AND enrolled ORDER BY student_id"
)
# id de la ligne = photo_id de l'événement. Rejouer le même message ne crée pas de doublon,
# et une photo déjà reconnue (RECOGNIZED) n'est pas remise à STORED.
SQL_SAVE = """
INSERT INTO attendance.class_photos
  (id, session_id, status, swift_container, swift_object, content_type, size_bytes,
   checksum, delete_at, uploaded_by, uploaded_at)
VALUES (%s, %s, 'STORED', %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (id) DO UPDATE
  SET status = 'STORED', swift_container = EXCLUDED.swift_container,
      swift_object = EXCLUDED.swift_object, checksum = EXCLUDED.checksum, delete_at = EXCLUDED.delete_at
  WHERE attendance.class_photos.status IN ('UPLOADED', 'STORED', 'FAILED')
"""
SQL_MARK = (
    "INSERT INTO attendance.processed_events (event_id, event_type) "
    "VALUES (%s, 'photo.uploaded') ON CONFLICT DO NOTHING"
)


class Repository:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self._conn = None

    def _connection(self):
        import psycopg

        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.dsn, autocommit=True, connect_timeout=10)
        return self._conn

    def _run(self, sql: str, params: tuple) -> list[tuple]:
        try:
            with self._connection().cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall() if cur.description else []
        except Exception:
            # Connexion peut-être cassée : on la ferme pour que le prochain essai se reconnecte.
            if self._conn is not None:
                self._conn.close()
            self._conn = None
            raise

    def is_processed(self, event_id: str) -> bool:
        return bool(self._run(SQL_PROCESSED, (event_id,)))

    def session_candidates(self, session_id: str) -> list[str] | None:
        """Inscrits de la séance (copiés à sa création) ; None si la séance n'existe pas."""
        if not self._run(SQL_SESSION, (session_id,)):
            return None
        return [row[0] for row in self._run(SQL_CANDIDATES, (session_id,))]

    def save_photo(self, photo: UploadedPhoto, container: str, delete_at: datetime) -> None:
        self._run(
            SQL_SAVE,
            (
                photo.photo_id,
                photo.session_id,
                container,
                photo.object_name,
                photo.content_type,
                photo.size_bytes,
                photo.sha256,
                delete_at,
                photo.uploaded_by,
                photo.timestamp,
            ),
        )

    def mark_processed(self, event_id: str) -> None:
        self._run(SQL_MARK, (event_id,))

    def ping(self) -> None:
        self._run("SELECT 1", ())
