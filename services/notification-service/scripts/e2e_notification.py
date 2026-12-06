"""Test de bout en bout de T29 : vrais PostgreSQL et Kafka (docker-compose), serveur SMTP local de test.

Chemin testé : attendance.generated / notification.send dans Kafka → boucle du service → e-mail reçu par
le serveur SMTP → ligne notification.notifications SENT (adresse effacée). Puis : doublon ignoré, message
invalide ignoré, bonus absences répétées, SMTP en panne (FAILED) puis relance réussie.

    docker compose -f docker-compose.dev.yml up -d postgres kafka kafka-init flyway
    DATABASE_URL="host=localhost port=5432 dbname=attendance user=attendance password=<.env>" \\
    KAFKA_BOOTSTRAP=localhost:9092 PYTHONIOENCODING=utf-8 python scripts/e2e_notification.py

Crée un module, 3 séances, 2 étudiants et leurs absences de test, puis les supprime à la fin.
"""

import email
import json
import os
import pathlib
import socket
import sys
import threading
import time
import uuid
from email.policy import default as email_policy

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import psycopg  # noqa: E402
from confluent_kafka import Consumer, Producer  # noqa: E402

from app.mailer import SmtpMailer  # noqa: E402
from app.notifier import Notifier  # noqa: E402
from app.repository import Repository  # noqa: E402
from app.worker import Health, run  # noqa: E402

DSN = os.environ["DATABASE_URL"]
BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
SMTP_PORT = 2525
results: list[tuple[bool, str]] = []


def check(ok: bool, label: str) -> None:
    results.append((ok, label))
    print(("OK    " if ok else "ÉCHEC ") + label)


class SmtpSink:
    """Serveur SMTP minimal (sans TLS) qui garde les messages reçus en mémoire."""

    def __init__(self, port: int) -> None:
        self.port, self.messages = port, []
        self.sock: socket.socket | None = None

    def start(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", self.port))
        self.sock.listen(5)
        threading.Thread(target=self._serve, daemon=True).start()

    def stop(self) -> None:
        if self.sock:
            self.sock.close()
            self.sock = None

    def _serve(self) -> None:
        while self.sock:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._session, args=(conn,), daemon=True).start()

    def _session(self, conn: socket.socket) -> None:
        f = conn.makefile("rwb")

        def say(line: str) -> None:
            f.write((line + "\r\n").encode())
            f.flush()

        say("220 sink ESMTP")
        while True:
            line = f.readline().decode(errors="replace").strip()
            cmd = line.upper()
            if not line or cmd.startswith("QUIT"):
                say("221 bye")
                break
            if cmd.startswith(("EHLO", "HELO")):
                say("250 sink")
            elif cmd.startswith("DATA"):
                say("354 go")
                data = b""
                while (chunk := f.readline()) not in (b".\r\n", b""):
                    data += chunk
                self.messages.append(email.message_from_bytes(data, policy=email_policy))
                say("250 queued")
            else:
                say("250 ok")
        conn.close()


def produce(topic: str, key: str, doc: dict | bytes) -> None:
    p = Producer({"bootstrap.servers": BOOTSTRAP, "acks": "all"})
    p.produce(topic, key=key.encode(), value=doc if isinstance(doc, bytes) else json.dumps(doc).encode())
    p.flush(10)


def envelope(topic: str, data: dict, event_id: str | None = None) -> dict:
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": topic,
        "version": 1,
        "occurred_at": "2026-12-04T10:00:00Z",
        "producer": "attendance-service",
        "data": data,
    }


def wait_for(predicate, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.3)
    return False


def rows(conn, source_ids: list[str]) -> list[tuple]:
    return conn.execute(
        "SELECT template, status, recipient_masked, recipient, params, attempts, last_error "
        "FROM notification.notifications WHERE source_event_id = ANY(%s::uuid[]) ORDER BY created_at",
        (source_ids,),
    ).fetchall()


def main() -> int:
    tag = uuid.uuid4().hex[:6]
    sink = SmtpSink(SMTP_PORT)
    sink.start()
    repo = Repository(DSN)
    mailer = SmtpMailer(
        "127.0.0.1", SMTP_PORT, "", "", "Présences ENSA <no-reply@presence.ensa.local>", False
    )
    notifier = Notifier(
        repo, mailer, "https://presence.ensa.local", f"admin-{tag}@ensa.ac.ma", 3, quick_retries=(0.2,)
    )
    stop, health = threading.Event(), Health()
    consumer = Consumer(
        {
            "bootstrap.servers": BOOTSTRAP,
            "group.id": f"e2e-t29-{tag}",
            "auto.offset.reset": "latest",
            "enable.auto.commit": False,
        }
    )

    conn = psycopg.connect(DSN, autocommit=True)
    module_id = conn.execute(
        "INSERT INTO students.modules (code, title) VALUES (%s, 'Module e2e T29') " "RETURNING id::text",
        (f"E2E-{tag}",),
    ).fetchone()[0]
    students = [
        conn.execute(
            "INSERT INTO students.students (cne, first_name, last_name, email) VALUES (%s, %s, 'Test', %s) "
            "RETURNING id::text",
            (f"E2E{tag}{i}", name, f"etu{i}-{tag}@ensa.ac.ma"),
        ).fetchone()[0]
        for i, name in enumerate(("Sara", "Ali"))
    ]
    sessions = [
        conn.execute(
            "INSERT INTO attendance.sessions (module_id, teacher_id, teacher_email, session_date, "
            "start_time, end_time) VALUES (%s, 'e2e-teacher', %s, current_date - %s, '08:30', '10:30') "
            "RETURNING id::text",
            (module_id, f"prof-{tag}@ensa.ac.ma", 10 - i),
        ).fetchone()[0]
        for i in range(3)
    ]
    # Sara absente aux 3 séances (seuil atteint), Ali absent à 2 seulement
    for i, sid in enumerate(sessions):
        conn.execute(
            "INSERT INTO attendance.attendance (session_id, student_id, status) VALUES (%s, %s, 'A')",
            (sid, students[0]),
        )
        conn.execute(
            "INSERT INTO attendance.attendance (session_id, student_id, status) VALUES (%s, %s, %s)",
            (sid, students[1], "A" if i < 2 else "P"),
        )

    worker = threading.Thread(target=run, args=(consumer, notifier, stop, health), daemon=True)
    worker.start()
    try:
        check(wait_for(health.ready, 20), "boucle Kafka démarrée (/health/ready)")
        time.sleep(3)  # laisser le groupe recevoir ses partitions avant d'envoyer

        # 1. Liste prête + bonus absences répétées
        generated = envelope(
            "attendance.generated",
            {
                "session_id": sessions[2],
                "module_code": f"E2E-{tag}",
                "date": "2026-12-04",
                "start_time": "08:30",
                "teacher_email": f"prof-{tag}@ensa.ac.ma",
                "present": 0,
                "absent": 2,
                "absent_student_ids": students,
            },
        )
        produce("attendance.generated", sessions[2], generated)
        check(
            wait_for(lambda: len(sink.messages) >= 2),
            f"2 e-mails reçus par le serveur SMTP ({len(sink.messages)})",
        )
        by_to = {m["To"]: m for m in sink.messages}
        teacher = by_to.get(f"prof-{tag}@ensa.ac.ma")
        check(
            teacher is not None and teacher["Subject"].startswith("Liste de présence prête"),
            "e-mail « liste prête » à l'enseignant",
        )
        check(teacher is not None and teacher.get_body(("html",)) is not None, "e-mail en texte + HTML")
        check(
            f"etu0-{tag}@ensa.ac.ma" in by_to and f"etu1-{tag}@ensa.ac.ma" not in by_to,
            "bonus : alerte à Sara (3 absences), pas à Ali (2)",
        )
        time.sleep(1)
        absence_ids = [
            r[0]
            for r in conn.execute(
                "SELECT source_event_id::text FROM notification.notifications "
                "WHERE template = 'REPEATED_ABSENCE' AND session_id = %s",
                (sessions[2],),
            ).fetchall()
        ]
        stored = rows(conn, [generated["event_id"], *absence_ids])
        check(
            [r[:2] for r in stored] == [("ATTENDANCE_READY", "SENT"), ("REPEATED_ABSENCE", "SENT")],
            "2 lignes SENT dans notification.notifications",
        )
        check(
            all(r[3] is None and r[4] is None for r in stored) and stored[0][2] == "p***@ensa.ac.ma",
            "adresse complète et paramètres effacés, adresse masquée gardée",
        )
        processed = conn.execute(
            "SELECT 1 FROM notification.processed_events WHERE event_id = %s", (generated["event_id"],)
        ).fetchone()
        check(processed is not None, "event_id noté dans processed_events")

        # 2. Doublon et message invalide
        produce("attendance.generated", sessions[2], generated)
        produce("attendance.generated", sessions[2], b"{pas du json")
        time.sleep(4)
        check(len(sink.messages) == 2, "doublon et message invalide ignorés (aucun e-mail de plus)")

        # 3. SMTP en panne → FAILED, puis relance réussie
        sink.stop()
        failing = envelope(
            "notification.send", {"to": "admins", "template": "BIOMETRICS_ERASED", "params": {}}
        )
        produce("notification.send", "admins", failing)
        check(
            wait_for(
                lambda: rows(conn, [failing["event_id"]])
                and rows(conn, [failing["event_id"]])[0][1] == "FAILED"
            ),
            "SMTP en panne : notification FAILED, la file Kafka continue",
        )
        failed = rows(conn, [failing["event_id"]])[0]
        check(
            failed[3] == "admins" and failed[6], f"adresse gardée pour la relance, raison : {failed[6][:50]}"
        )
        sink.start()
        nid = conn.execute(
            "SELECT id::text FROM notification.notifications WHERE source_event_id = %s",
            (failing["event_id"],),
        ).fetchone()[0]
        outcome = Notifier(
            Repository(DSN), mailer, "https://presence.ensa.local", f"admin-{tag}@ensa.ac.ma"
        ).retry(nid)
        after = rows(conn, [failing["event_id"]])[0]
        check(
            outcome == "SENT" and after[1] == "SENT" and after[3] is None,
            "relance (admin) : SENT, adresse effacée",
        )
        check(
            any(m["To"] == f"admin-{tag}@ensa.ac.ma" for m in sink.messages), "e-mail reçu par la boîte admin"
        )
    finally:
        stop.set()
        worker.join(timeout=10)
        consumer.close()
        sink.stop()
        conn.execute(
            "DELETE FROM notification.notifications WHERE session_id = ANY(%s::uuid[]) "
            "OR recipient_masked = 'admins' AND created_at > now() - interval '10 minutes'",
            (sessions,),
        )
        conn.execute("DELETE FROM attendance.sessions WHERE id = ANY(%s::uuid[])", (sessions,))
        conn.execute("DELETE FROM students.students WHERE id = ANY(%s::uuid[])", (students,))
        conn.execute("DELETE FROM students.modules WHERE id = %s", (module_id,))
        conn.close()

    failed_count = sum(1 for ok, _ in results if not ok)
    print(f"\n{len(results) - failed_count} OK, {failed_count} ÉCHEC sur {len(results)} vérifications")
    return 1 if failed_count else 0


if __name__ == "__main__":
    sys.exit(main())
