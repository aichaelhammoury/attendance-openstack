"""Faux PostgreSQL et faux SMTP en mémoire, vrais JWT RS256 signés par une clé de test."""

import json
import os
import time
import uuid
from datetime import UTC, datetime

os.environ.setdefault("WORKER_ENABLED", "0")  # pas de boucle Kafka pendant les tests

import jwt  # noqa: E402
import pytest  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.guard import JwtGuard, StaticKeySource  # noqa: E402
from app.mailer import PermanentSmtpError, TransientSmtpError  # noqa: E402
from app.notifier import Notifier  # noqa: E402
from app.repository import Absences  # noqa: E402

TEACHER = "kst-teacher-1"
OTHER_TEACHER = "kst-teacher-2"
ADMIN = "kst-admin-1"
SESSION = "3f0c2a8e-6b1d-4c7e-9a52-1d8e4b7c9f10"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def auth(sub: str = ADMIN, roles: list[str] | None = None) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "iss": "attendance-auth-service",
        "sub": sub,
        "roles": roles or ["admin"],
        "iat": now,
        "exp": now + 300,
    }
    return {"Authorization": "Bearer " + jwt.encode(claims, _KEY, algorithm="RS256", headers={"kid": "k"})}


class FakeRepo:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.processed: set[str] = set()
        self.locked: set[str] = set()
        self.busy_elsewhere: set[str] = set()  # messages qu'un autre pod est en train de traiter (T39)
        self.absent_counts: list[Absences] = []
        self.sessions = {SESSION: TEACHER}
        self.down = False

    def _check(self):
        if self.down:
            raise ConnectionError("PostgreSQL indisponible")

    def claim(self, source, template, recipient, masked, subject, params, session_id):
        self._check()
        for r in self.rows.values():
            if r["source_event_id"] == source:
                return r["id"], r["status"]
        nid = str(uuid.uuid4())
        self.rows[nid] = {
            "id": nid,
            "template": template,
            "channel": "EMAIL",
            "recipient_masked": masked,
            "recipient": recipient,
            "params": json.loads(json.dumps(params)),
            "subject": subject,
            "status": "PENDING",
            "attempts": 0,
            "last_error": None,
            "session_id": session_id,
            "source_event_id": source,
            "created_at": datetime.now(UTC).isoformat(),
            "sent_at": None,
        }
        return nid, "PENDING"

    def mark_sent(self, nid):
        r = self.rows[nid]
        r.update(
            status="SENT", sent_at=datetime.now(UTC).isoformat(), last_error=None, recipient=None, params=None
        )
        r["attempts"] += 1

    def mark_failed(self, nid, error):
        self.rows[nid].update(status="FAILED", last_error=error)
        self.rows[nid]["attempts"] += 1

    def try_lock(self, event_id):
        self._check()
        if event_id in self.busy_elsewhere or event_id in self.locked:
            return False
        self.locked.add(event_id)
        return True

    def unlock(self, event_id):
        self.locked.discard(event_id)

    def is_processed(self, event_id):
        self._check()
        return event_id in self.processed

    def mark_processed(self, event_id, event_type):
        self.processed.add(event_id)

    def absences(self, session_id, ids):
        return [a for a in self.absent_counts if a.student_id in ids]

    def purge(self, days):
        return 0

    def _api(self, r):
        return {k: v for k, v in r.items() if k not in ("recipient", "params")}

    def get(self, nid):
        return self._api(self.rows[nid]) if nid in self.rows else None

    def for_retry(self, nid):
        r = self.rows.get(nid)
        return (r["template"], r["recipient"], r["params"], r["status"]) if r else None

    def teacher_of(self, session_id):
        return self.sessions.get(session_id)

    def list(self, template, status, session_id, teacher_id):
        out = [self._api(r) for r in self.rows.values()]
        if template:
            out = [r for r in out if r["template"] == template]
        if status:
            out = [r for r in out if r["status"] == status]
        if session_id:
            out = [r for r in out if r["session_id"] == session_id]
        if teacher_id is not None:
            out = [r for r in out if self.sessions.get(r["session_id"]) == teacher_id]
        return out


class FakeMailer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, object]] = []
        self.fail_transient = 0  # nombre d'échecs passagers avant de réussir
        self.fail_permanent = False

    def send(self, to, email):
        if self.fail_permanent:
            raise PermanentSmtpError("550 adresse inconnue")
        if self.fail_transient > 0:
            self.fail_transient -= 1
            raise TransientSmtpError("serveur SMTP injoignable")
        self.sent.append((to, email))


@pytest.fixture
def repo():
    return FakeRepo()


@pytest.fixture
def mailer():
    return FakeMailer()


@pytest.fixture
def notifier(repo, mailer):
    return Notifier(repo, mailer, "https://presence.ensa.local", "admin@ensa.ac.ma", 3, sleep=lambda _s: None)


@pytest.fixture
def client(repo, notifier):
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_KEY.public_key()))
    jwk["kid"] = "k"
    guard = JwtGuard(StaticKeySource({"keys": [jwk]}))
    main.app.dependency_overrides = {
        main.get_guard: lambda: guard,
        main.get_repo: lambda: repo,
        main.get_notifier: lambda: notifier,
    }
    yield TestClient(main.app)
    main.app.dependency_overrides = {}


def event(topic: str, data: dict, event_id: str | None = None) -> bytes:
    producer = "attendance-service"
    return json.dumps(
        {
            "event_id": event_id or str(uuid.uuid4()),
            "event_type": topic,
            "version": 1,
            "occurred_at": "2026-12-04T10:00:00Z",
            "producer": producer,
            "data": data,
        }
    ).encode()


def generated(**extra) -> dict:
    data = {
        "session_id": SESSION,
        "module_code": "ASC-GI4",
        "module_name": "Architecture et services cloud",
        "date": "2026-11-19",
        "start_time": "08:30",
        "teacher_email": "prof.exemple@ensa.ac.ma",
        "present": 24,
        "absent": 3,
        "flagged": 1,
        "unknown_faces": 2,
    }
    data.update(extra)
    return data
