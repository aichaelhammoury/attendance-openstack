"""Scénario complet de T35 contre une fausse API locale (sans cluster) : vérifie l'enchaînement des appels."""

import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import t35_flux_complet as t35

SESSION = "3ad55924-340a-52dd-afe8-b454f399952a"
ROSTER = [("C1", "P"), ("C2", "A")]


def xlsx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", "<worksheet/>")
    return buf.getvalue()


class FakeApi(BaseHTTPRequestHandler):
    calls: list[str] = []
    polls = {"photos": 0, "attendance": 0}

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", ctype="application/json"):
        if isinstance(body, dict | list):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.calls.append("POST " + self.path)
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/api/auth/login":
            return self.reply(200, {"access_token": "jeton", "token_type": "Bearer"})
        assert self.headers["Authorization"] == "Bearer jeton"
        if self.path == "/api/attendance/sessions":
            return self.reply(201, {"id": SESSION})
        if self.path.endswith("/photos"):
            assert self.headers["Content-Type"].startswith("multipart/form-data; boundary=")
            return self.reply(202, {"id": "photo-1", "status": "UPLOADED"})
        if self.path.endswith("/close"):
            return self.reply(200, {"session_id": SESSION, "status": "PROCESSING"})
        self.reply(404)

    def do_GET(self):
        self.calls.append("GET " + self.path)
        base = f"/api/attendance/sessions/{SESSION}"
        if self.path == base + "/photos":
            self.polls["photos"] += 1
            status = "RECOGNIZED" if self.polls["photos"] > 1 else "STORED"
            return self.reply(200, [{"id": "photo-1", "status": status}])
        if self.path == base + "/attendance":
            self.polls["attendance"] += 1
            if self.polls["attendance"] == 1:
                return self.reply(409, {"title": "Reconnaissance pas terminée"})
            records = [{"cne": c, "status": s} for c, s in ROSTER]
            return self.reply(
                200, {"session_id": SESSION, "counts": {"present": 1}, "records": records, "flagged": []}
            )
        if self.path == base + "/export?format=csv":
            rows = "".join(f"{c};N;P;{s}\n" for c, s in ROSTER)
            return self.reply(200, ("cne;nom;prenom;statut\n" + rows).encode(), "text/csv")
        if self.path == base + "/export?format=xlsx":
            return self.reply(200, xlsx(), "application/octet-stream")
        self.reply(404)


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(t35.time, "sleep", lambda _s: None)
    FakeApi.calls, FakeApi.polls = [], {"photos": 0, "attendance": 0}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def args(tmp_path, base, attendu):
    photo = tmp_path / "groupe.png"
    photo.write_bytes(b"\x89PNG fausse image")
    exp = tmp_path / "attendu.csv"
    exp.write_text(attendu, encoding="utf-8")
    return [
        "--base-url",
        base,
        "--username",
        "prof",
        "--module-id",
        "m",
        "--photo",
        str(photo),
        "--attendu",
        str(exp),
        "--timeout",
        "30",
        "--save-dir",
        str(tmp_path / "exports"),
    ]


def test_flux_complet_reussi(server, tmp_path, monkeypatch):
    monkeypatch.setenv("T35_PASSWORD", "secret")
    assert t35.main(args(tmp_path, server, "cne;statut\nC1;P\nC2;A\n")) == 0
    assert FakeApi.calls[:4] == [
        "POST /api/auth/login",
        "POST /api/attendance/sessions",
        f"POST /api/attendance/sessions/{SESSION}/photos",
        f"POST /api/attendance/sessions/{SESSION}/close",
    ]
    assert FakeApi.polls == {"photos": 2, "attendance": 2}  # attente, puis 409 avant la liste
    assert (tmp_path / "exports" / f"t35-{SESSION}.csv").exists()


def test_flux_complet_ecart_detecte(server, tmp_path, monkeypatch):
    monkeypatch.setenv("T35_PASSWORD", "secret")
    assert t35.main(args(tmp_path, server, "cne;statut\nC1;P\nC2;P\n")) == 1  # C2 attendu présent
