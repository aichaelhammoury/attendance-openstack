"""T37 — sauvegardes PostgreSQL dans Swift (faux Swift, aucune infrastructure)."""

from datetime import UTC, datetime

import pytest

from app import db_backup
from app.db_backup import SHA_HEADER, BackupError, backups, download, load_settings, upload

NOW = datetime(2026, 12, 20, 2, 30, 0, tzinfo=UTC)
ENV = {"OS_AUTH_URL": "http://keystone/identity", "OS_PASSWORD": "tres-secret"}


class FakeSwift:
    def __init__(self):
        self.objects = {}
        self.truncate = False

    def put_object(self, container, name, contents, content_length, content_type, headers):
        data = contents.read()
        self.objects[name] = (data[:-1] if self.truncate else data, headers)

    def head_object(self, container, name):
        data, headers = self.objects[name]
        return {"content-length": str(len(data)), SHA_HEADER: headers[SHA_HEADER]}

    def get_container(self, container, prefix, full_listing=False):
        assert full_listing
        return {}, [
            {"name": n, "bytes": len(d)} for n, (d, _) in self.objects.items() if n.startswith(prefix)
        ]

    def get_object(self, container, name, resp_chunk_size):
        data, headers = self.objects[name]
        chunks = [data[i : i + 4] for i in range(0, len(data), 4)]
        return {SHA_HEADER: headers.get(SHA_HEADER)}, iter(chunks)


@pytest.fixture
def swift():
    return FakeSwift()


@pytest.fixture
def dump(tmp_path):
    path = tmp_path / "attendance.dump"
    path.write_bytes(b"PGDMP contenu de test")
    return path


def test_aller_retour(swift, dump, tmp_path):
    name = upload(swift, "db-backups", dump, NOW, 14)
    assert name == "attendance-20261220T023000Z.dump"
    assert swift.objects[name][1]["X-Delete-After"] == str(14 * 86400)
    copy = tmp_path / "copie.dump"
    assert download(swift, "db-backups", name, copy) == name
    assert copy.read_bytes() == dump.read_bytes()


def test_latest_prend_la_plus_recente(swift, dump, tmp_path):
    recent = upload(swift, "db-backups", dump, NOW, 14)
    upload(swift, "db-backups", dump, NOW.replace(day=19), 14)
    assert download(swift, "db-backups", "latest", tmp_path / "c") == recent
    assert [o["name"] for o in backups(swift, "db-backups")][-1] == recent


def test_latest_sans_sauvegarde(swift, tmp_path):
    with pytest.raises(BackupError, match="aucune sauvegarde"):
        download(swift, "db-backups", "latest", tmp_path / "c")


def test_sauvegarde_vide_ou_absente_refusee(swift, tmp_path):
    (tmp_path / "vide").touch()
    for name in ("vide", "absente"):
        with pytest.raises(BackupError, match="absente ou vide"):
            upload(swift, "db-backups", tmp_path / name, NOW, 14)
    assert swift.objects == {}


def test_envoi_incomplet_detecte(swift, dump):
    swift.truncate = True
    with pytest.raises(BackupError, match="ne correspond pas"):
        upload(swift, "db-backups", dump, NOW, 14)


@pytest.mark.parametrize("headers", [{SHA_HEADER: "0" * 64}, {}])
def test_sauvegarde_abimee_jamais_gardee(swift, tmp_path, headers):
    swift.objects["attendance-x.dump"] = (b"abime", headers)
    target = tmp_path / "c"
    with pytest.raises(BackupError, match="empreinte"):
        download(swift, "db-backups", "attendance-x.dump", target)
    assert not target.exists()


def test_configuration():
    s = load_settings(ENV)
    assert (s.container, s.os_username, s.retention_days) == ("db-backups", "svc-storage", 14)
    assert "tres-secret" not in repr(s)
    for bad in ({"OS_AUTH_URL": "x"}, {**ENV, "RETENTION_DAYS": "0"}, {**ENV, "RETENTION_DAYS": "x"}):
        with pytest.raises(BackupError):
            load_settings(bad)


def test_codes_de_sortie(monkeypatch, swift, dump):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(db_backup, "swift_connection", lambda s: swift)
    assert db_backup.main(["upload", str(dump)]) == 0
    assert db_backup.main(["upload", str(dump) + ".absent"]) == 2

    def refuse(*args, **kwargs):
        raise ConnectionError("Swift injoignable")

    monkeypatch.setattr(swift, "put_object", refuse)
    assert db_backup.main(["upload", str(dump)]) == 1
