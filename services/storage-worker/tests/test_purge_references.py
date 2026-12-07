"""T31 — nettoyage des photos de référence orphelines (faux Swift, aucune infrastructure)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.purge_references import (
    ConfigError,
    EmptyReferences,
    TooManyDeletions,
    find_orphans,
    load_settings,
    parse_last_modified,
    purge,
)

NOW = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
ENV = {"OS_AUTH_URL": "http://keystone/identity", "OS_PASSWORD": "secret", "DATABASE_URL": "host=db"}


def listed(name: str, age_seconds: int) -> dict:
    return {
        "name": name,
        "last_modified": (NOW - timedelta(seconds=age_seconds)).strftime("%Y-%m-%dT%H:%M:%S.%f"),
    }


class FakeSwift:
    def __init__(self, objects, missing=()):
        self.objects = objects
        self.missing = set(missing)
        self.deleted = []

    def get_container(self, container, full_listing=False):
        assert full_listing  # sinon Swift tronque à 10 000 objets
        return {}, list(self.objects)

    def delete_object(self, container, name):
        if name in self.missing:
            exc = Exception("404")
            exc.http_status = 404
            raise exc
        self.deleted.append((container, name))


def settings(**env):
    return load_settings({**ENV, **env})


def test_configuration_par_defaut():
    s = settings()
    assert (s.container, s.grace_seconds, s.max_deletions, s.dry_run, s.os_project_name) == (
        "reference-photos",
        3600,
        25,
        False,
        "admin",
    )
    assert "secret" not in repr(s)


@pytest.mark.parametrize("env", [{"GRACE_SECONDS": "-1"}, {"MAX_DELETIONS": "0"}, {"GRACE_SECONDS": "x"}])
def test_configuration_invalide(env):
    with pytest.raises(ConfigError):
        settings(**env)


def test_variables_manquantes():
    with pytest.raises(ConfigError, match="OS_PASSWORD"):
        load_settings({"OS_AUTH_URL": "x", "DATABASE_URL": "y"})


def test_date_swift_sans_fuseau_lue_en_utc():
    assert parse_last_modified("2026-12-06T23:03:39.123450").tzinfo == UTC


def test_orphelins_seulement_hors_base_et_hors_delai_de_grace():
    objects = [listed("garde", 99999), listed("orphelin", 7200), listed("envoi-en-cours", 60)]
    assert find_orphans(objects, {"garde"}, NOW, 3600) == ["orphelin"]


def test_purge_supprime_les_orphelins():
    swift = FakeSwift([listed("garde", 99999), listed("a", 7200), listed("b", 7200)])
    summary = purge(swift, "reference-photos", {"garde"}, NOW, settings())
    assert swift.deleted == [("reference-photos", "a"), ("reference-photos", "b")]
    assert summary == {"objets": 3, "references": 1, "orphelins": 2, "supprimes": 2}


def test_simulation_ne_supprime_rien():
    swift = FakeSwift([listed("garde", 99999), listed("a", 7200)])
    summary = purge(swift, "reference-photos", {"garde"}, NOW, settings(DRY_RUN="1"))
    assert swift.deleted == [] and summary["orphelins"] == 1 and summary["supprimes"] == 0


def test_plafond_depasse_rien_n_est_supprime():
    swift = FakeSwift([listed("garde", 99999)] + [listed(f"o{i}", 7200) for i in range(4)])
    with pytest.raises(TooManyDeletions):
        purge(swift, "reference-photos", {"garde"}, NOW, settings(MAX_DELETIONS="3"))
    assert swift.deleted == []


def test_objet_deja_supprime_404_tolere():
    swift = FakeSwift([listed("garde", 99999), listed("a", 7200), listed("b", 7200)], missing={"a"})
    summary = purge(swift, "reference-photos", {"garde"}, NOW, settings())
    assert swift.deleted == [("reference-photos", "b")] and summary["supprimes"] == 2


def test_autre_erreur_swift_remontee():
    class Broken(FakeSwift):
        def delete_object(self, container, name):
            raise RuntimeError("Swift indisponible")

    with pytest.raises(RuntimeError):
        purge(
            Broken([listed("garde", 99999), listed("a", 7200)]),
            "reference-photos",
            {"garde"},
            NOW,
            settings(),
        )


def test_base_vide_rien_n_est_supprime():
    swift = FakeSwift([listed("a", 7200), listed("b", 7200)])
    with pytest.raises(EmptyReferences):
        purge(swift, "reference-photos", set(), NOW, settings())
    assert swift.deleted == []


def test_conteneur_vide_et_base_vide_sans_erreur():
    summary = purge(FakeSwift([]), "reference-photos", set(), NOW, settings())
    assert summary == {"objets": 0, "references": 0, "orphelins": 0, "supprimes": 0}
