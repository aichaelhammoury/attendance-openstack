"""Contrôle d'une photo envoyée (T24) : type réel, taille, empreinte."""

import hashlib
from dataclasses import dataclass

from fastapi import UploadFile

from app.problems import ProblemError

# Signatures de fichier : le type est lu dans les octets, pas dans le nom ni dans l'en-tête
# Content-Type envoyé par le navigateur (faciles à falsifier).
_SIGNATURES = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
}
_CHUNK = 64 * 1024


@dataclass(frozen=True)
class CheckedPhoto:
    data: bytes
    content_type: str
    sha256: str

    @property
    def size_bytes(self) -> int:
        return len(self.data)


def sniff_content_type(data: bytes) -> str | None:
    for signature, content_type in _SIGNATURES.items():
        if data.startswith(signature):
            return content_type
    return None


async def read_photo(upload: UploadFile, max_bytes: int) -> CheckedPhoto:
    """Lit le fichier par morceaux et s'arrête dès que la limite est dépassée."""
    chunks: list[bytes] = []
    total = 0
    while chunk := await upload.read(_CHUNK):
        total += len(chunk)
        if total > max_bytes:
            raise ProblemError(
                413,
                "Fichier trop volumineux",
                f"La photo dépasse {max_bytes // (1024 * 1024)} Mo.",
                "payload-too-large",
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise ProblemError(400, "Requête invalide", "Le fichier est vide.", "bad-request")
    content_type = sniff_content_type(data)
    if content_type is None:
        raise ProblemError(
            415, "Type de fichier non supporté", "Seuls JPEG et PNG sont acceptés.", "unsupported-media-type"
        )
    return CheckedPhoto(data=data, content_type=content_type, sha256=hashlib.sha256(data).hexdigest())
