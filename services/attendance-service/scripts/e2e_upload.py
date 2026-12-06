"""Test de bout en bout de T24 contre le vrai PostgreSQL et le vrai Kafka (docker-compose.dev.yml).

Chemin testé : POST /sessions/{id}/photos → ligne class_photos UPLOADED → message photo.uploaded
dans Kafka (image en valeur, en-têtes T09), puis limite de 5 photos et Idempotency-Key sur la vraie base.
Seule la vérification du JWT utilise une clé de test (auth-service T17 n'est pas nécessaire ici).

    docker compose -f docker-compose.dev.yml up -d postgres kafka kafka-init flyway
    DATABASE_URL=postgresql://attendance:<mot de passe>@localhost:5432/attendance \
    KAFKA_BOOTSTRAP=localhost:9092 python scripts/e2e_upload.py

Crée un module et une séance de test, puis les supprime à la fin.
"""

import hashlib
import json
import os
import pathlib
import sys
import time
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import jwt  # noqa: E402
import psycopg  # noqa: E402
from confluent_kafka import Consumer, TopicPartition  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.guard import JwtGuard, StaticKeySource  # noqa: E402

DSN = os.environ["DATABASE_URL"]
BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
TEACHER = "e2e-teacher-" + uuid.uuid4().hex[:8]
results: list[tuple[bool, str]] = []


def check(ok: bool, label: str) -> None:
    results.append((ok, label))
    print(("OK    " if ok else "ÉCHEC ") + label)


def token(key) -> str:
    now = int(time.time())
    claims = {
        "iss": "attendance-auth-service",
        "sub": TEACHER,
        "roles": ["teacher"],
        "iat": now,
        "exp": now + 600,
    }
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "e2e"})


def end_offsets(consumer: Consumer) -> dict[int, int]:
    meta = consumer.list_topics("photo.uploaded", timeout=10).topics["photo.uploaded"]
    return {
        p: consumer.get_watermark_offsets(TopicPartition("photo.uploaded", p), timeout=10)[1]
        for p in meta.partitions
    }


def read_new(consumer: Consumer, before: dict[int, int], wanted: int, timeout_s: float = 15.0) -> list:
    consumer.assign([TopicPartition("photo.uploaded", p, o) for p, o in before.items()])
    messages, deadline = [], time.time() + timeout_s
    while len(messages) < wanted and time.time() < deadline:
        msg = consumer.poll(1.0)
        if msg is not None and not msg.error():
            messages.append(msg)
    return messages


def main_e2e() -> int:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk["kid"] = "e2e"
    main.app.dependency_overrides[main.get_guard] = lambda: JwtGuard(StaticKeySource({"keys": [jwk]}))
    client = TestClient(main.app)
    headers = {"Authorization": f"Bearer {token(key)}"}

    with psycopg.connect(DSN, autocommit=True) as conn:
        module_id = conn.execute(
            "INSERT INTO students.modules (code, title) VALUES (%s, 'Module e2e T24') RETURNING id::text",
            ("E2E-" + uuid.uuid4().hex[:8],),
        ).fetchone()[0]
        session_id = conn.execute(
            "INSERT INTO attendance.sessions (module_id, teacher_id, teacher_email, session_date, "
            "start_time, end_time) VALUES (%s, %s, 'e2e@exemple.test', current_date, '08:30', '10:30') "
            "RETURNING id::text",
            (module_id, TEACHER),
        ).fetchone()[0]
    url = f"/api/attendance/sessions/{session_id}/photos"
    consumer = Consumer(
        {
            "bootstrap.servers": BOOTSTRAP,
            "group.id": "e2e-t24",
            "enable.auto.commit": False,
            "fetch.max.bytes": 11 * 1024 * 1024,
            "max.partition.fetch.bytes": 11 * 1024 * 1024,
        }
    )
    try:
        ready = client.get("/health/ready")
        check(
            ready.status_code == 200,
            f"/health/ready : PostgreSQL et Kafka joignables — {ready.json()['checks']}",
        )

        # 1. Photo de 8 Mo : 202, ligne UPLOADED, message Kafka identique octet pour octet
        image = b"\xff\xd8\xff\xe0" + os.urandom(8 * 1024 * 1024 - 4)
        before = end_offsets(consumer)
        r = client.post(url, files={"file": ("classe.jpg", image, "image/jpeg")}, headers=headers)
        check(r.status_code == 202, f"POST photo de 8 Mo → {r.status_code}")
        photo = r.json()
        with psycopg.connect(DSN) as conn:
            row = conn.execute(
                "SELECT status, size_bytes, checksum, uploaded_by FROM attendance.class_photos WHERE id = %s",
                (photo["id"],),
            ).fetchone()
        sha = hashlib.sha256(image).hexdigest()
        check(
            row == ("UPLOADED", len(image), sha, TEACHER),
            "ligne class_photos UPLOADED (taille, sha256, enseignant)",
        )
        [msg] = read_new(consumer, before, 1) or [None]
        check(msg is not None, "message photo.uploaded reçu dans Kafka")
        if msg is not None:
            h = {k: v.decode() for k, v in msg.headers()}
            check(msg.key().decode() == session_id, "clé du message = session_id")
            check(hashlib.sha256(msg.value()).hexdigest() == sha, "image dans Kafka identique (sha256)")
            check(
                h["photo_id"] == photo["id"] and h["sha256"] == sha, "en-têtes photo_id et sha256 cohérents"
            )

        # 2. Idempotency-Key rejouée : même photo, pas de second message
        idem = {**headers, "Idempotency-Key": str(uuid.uuid4())}
        small = b"\x89PNG\r\n\x1a\n" + os.urandom(2000)
        before = end_offsets(consumer)
        a = client.post(url, files={"file": ("a.png", small, "image/png")}, headers=idem)
        b = client.post(url, files={"file": ("a.png", small, "image/png")}, headers=idem)
        check(
            a.status_code == b.status_code == 202 and a.json()["id"] == b.json()["id"],
            "Idempotency-Key : même id",
        )
        check(len(read_new(consumer, before, 2, timeout_s=6)) == 1, "Idempotency-Key : un seul message Kafka")

        # 3. Limite de 5 photos (2 déjà envoyées) sur la vraie base
        codes = [
            client.post(url, files={"file": ("x.png", small, "image/png")}, headers=headers).status_code
            for _ in range(4)
        ]
        check(codes == [202, 202, 202, 409], f"limite de 5 photos : {codes}")

        listed = client.get(url, headers=headers).json()
        check(len(listed) == 5 and all(p["status"] == "UPLOADED" for p in listed), "GET : 5 photos UPLOADED")
    finally:
        consumer.close()
        with psycopg.connect(DSN, autocommit=True) as conn:
            conn.execute("DELETE FROM attendance.sessions WHERE id = %s", (session_id,))  # photos en cascade
            conn.execute("DELETE FROM students.modules WHERE id = %s", (module_id,))

    failed = sum(1 for ok, _ in results if not ok)
    print(f"\n{len(results) - failed} OK, {failed} ÉCHEC sur {len(results)} vérifications")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main_e2e())
