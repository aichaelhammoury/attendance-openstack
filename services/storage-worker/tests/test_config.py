import pytest

from app.config import ConfigError, load_settings
from app.swift_store import SwiftStore

ENV = {"OS_AUTH_URL": "http://keystone/identity", "OS_PASSWORD": "secret", "DATABASE_URL": "host=db"}


def test_valeurs_par_defaut():
    s = load_settings(ENV)
    assert (s.os_username, s.swift_container, s.default_retention_seconds) == (
        "svc-storage",
        "class-photos",
        2592000,
    )
    assert s.os_project_name == "admin"  # compte Swift des conteneurs T11
    assert "secret" not in repr(s)


def test_variable_manquante():
    with pytest.raises(ConfigError, match="OS_PASSWORD"):
        load_settings({"OS_AUTH_URL": "x", "DATABASE_URL": "y"})


class FakeConnection:
    def __init__(self, headers=None, fail=False):
        self.headers, self.fail = headers or {}, fail

    def head_container(self, _container):
        if self.fail:
            raise PermissionError("403")
        return self.headers


def test_retention_lue_sur_le_conteneur():
    store = SwiftStore(FakeConnection({"x-container-meta-retention-days": "30"}), "class-photos")
    assert store.retention_seconds(60) == 30 * 86400


def test_retention_par_defaut_si_metadonnee_absente():
    assert SwiftStore(FakeConnection(), "class-photos").retention_seconds(60) == 60


def test_retention_erreur_swift_declenche_un_nouvel_essai():
    with pytest.raises(PermissionError):
        SwiftStore(FakeConnection(fail=True), "class-photos").retention_seconds(60)
