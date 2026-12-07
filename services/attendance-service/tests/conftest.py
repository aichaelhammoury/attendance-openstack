"""Faux PostgreSQL et faux Kafka en mémoire, et vrais JWT RS256 signés par une clé de test."""

import json
import time
import uuid
from datetime import UTC, datetime

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import main
from app.events import PublishError
from app.guard import JwtGuard, StaticKeySource
from app.repository import PhotoLimitReached, SessionClosed, SessionInfo, SessionNotFound

TEACHER = "kst-teacher-1"
OTHER_TEACHER = "kst-teacher-2"
ADMIN = "kst-admin-1"
SESSION = "11111111-1111-4111-8111-111111111111"
READY_SESSION = "22222222-2222-4222-8222-222222222222"

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_KID = "test-key"


def make_token(sub: str, roles: list[str], ttl: int = 300, key=_KEY, issuer="attendance-auth-service") -> str:
    now = int(time.time())
    claims = {"iss": issuer, "sub": sub, "name": sub, "roles": roles, "iat": now, "exp": now + ttl}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": _KID})


def auth(sub: str = TEACHER, roles: list[str] | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(sub, roles or ['teacher'])}"}


class FakeRepo:
    def __init__(self) -> None:
        self.sessions = {
            SESSION: SessionInfo(SESSION, TEACHER, "OPEN"),
            READY_SESSION: SessionInfo(READY_SESSION, TEACHER, "READY"),
        }
        self.photos: dict[str, dict] = {}
        self.ready = True

    def get_session(self, session_id):
        return self.sessions.get(session_id)

    def list_photos(self, session_id):
        return [p for p in self.photos.values() if p["session_id"] == session_id]

    def create_photo(self, session_id, photo_id, photo, uploaded_by, max_photos, publish):
        if session_id not in self.sessions:
            raise SessionNotFound(session_id)
        if photo_id in self.photos:
            return self.photos[photo_id], False
        if self.sessions[session_id].status != "OPEN":
            raise SessionClosed(self.sessions[session_id].status)
        active = [p for p in self.list_photos(session_id) if p["status"] != "FAILED"]
        if len(active) >= max_photos:
            raise PhotoLimitReached(session_id)
        row = {
            "id": photo_id,
            "session_id": session_id,
            "status": "UPLOADED",
            "swift_container": None,
            "object_name": None,
            "size_bytes": photo.size_bytes,
            "checksum": photo.sha256,
            "delete_at": None,
            "faces_detected": None,
            "uploaded_by": uploaded_by,
            "uploaded_at": datetime.now(UTC).isoformat(),
        }
        publish()  # comme la vraie transaction : si Kafka échoue, rien n'est enregistré
        self.photos[photo_id] = row
        return row, True

    def is_ready(self):
        return self.ready


class FakePublisher:
    def __init__(self) -> None:
        self.messages: list[tuple[str, bytes, dict[str, str]]] = []
        self.events: list[tuple[str, str, dict]] = []
        self.fail = False

    def publish_photo(self, key, value, headers):
        if self.fail:
            raise PublishError("broker indisponible")
        self.messages.append((key, value, headers))

    def publish_event(self, topic, key, event):
        if self.fail:
            raise PublishError("broker indisponible")
        self.events.append((topic, key, event))

    def is_ready(self):
        return not self.fail


@pytest.fixture
def repo():
    return FakeRepo()


@pytest.fixture
def publisher():
    return FakePublisher()


@pytest.fixture
def client(repo, publisher):
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_KEY.public_key()))
    jwk["kid"] = _KID
    guard = JwtGuard(StaticKeySource({"keys": [jwk]}))
    main.app.dependency_overrides = {
        main.get_guard: lambda: guard,
        main.get_repo: lambda: repo,
        main.get_publisher: lambda: publisher,
    }
    yield TestClient(main.app)
    main.app.dependency_overrides = {}


def jpeg(size: int = 1000) -> bytes:
    return b"\xff\xd8\xff\xe0" + b"\x00" * (size - 4)


def png(size: int = 1000) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * (size - 8)


def new_key() -> str:
    return str(uuid.uuid4())
