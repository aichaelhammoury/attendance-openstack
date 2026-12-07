"""Tests de la logique de comparaison de T35 (sans réseau : lancés en CI)."""

import io
import zipfile

import pytest

from t35_flux_complet import check_csv_export, check_xlsx_export, compare, read_expected

ATTENDU = "# commentaire\ncne;statut\nC1;P\nC2;P\nC3;A\n\nC4;a\n"


def test_lecture_de_la_liste_attendue():
    assert read_expected(ATTENDU) == {"C1": "P", "C2": "P", "C3": "A", "C4": "A"}


@pytest.mark.parametrize("texte", ["cne;statut\nC1;X\n", "C1;P\nC1;A\n", "cne;statut\n"])
def test_liste_attendue_invalide(texte):
    with pytest.raises(ValueError):
        read_expected(texte)


def test_comparaison_parfaite():
    attendu = read_expected(ATTENDU)
    feuille = [{"cne": c, "status": s} for c, s in attendu.items()]
    r = compare(attendu, feuille)
    assert r.ok
    assert r.metrics() == {
        "vrais_presents": 2,
        "faux_presents": 0,
        "faux_absents": 0,
        "precision": 1.0,
        "rappel": 1.0,
    }


def test_comparaison_avec_erreurs():
    attendu = read_expected(ATTENDU)
    feuille = [
        {"cne": "C1", "status": "P"},
        {"cne": "C2", "status": "A"},  # faux absent
        {"cne": "C3", "status": "P"},  # faux présent
        {"cne": "X9", "status": "A"},  # pas dans l'attendu ; C4 manque
    ]
    r = compare(attendu, feuille)
    assert not r.ok
    assert (r.false_absent, r.false_present, r.missing, r.unexpected) == (["C2"], ["C3"], ["C4"], ["X9"])
    assert r.metrics()["precision"] == 0.5 and r.metrics()["rappel"] == 0.5


def test_export_csv():
    attendu = {"C1": "P", "C2": "A"}
    bon = "﻿cne;nom;prenom;statut\nC1;A;B;P\nC2;C;D;A\n".encode()
    assert check_csv_export(bon, attendu) == []
    assert check_csv_export(b"cne;nom;prenom;statut\nC1;A;B;A\n", attendu) == [
        "CSV : C1 = A, attendu P",
        "CSV : C2 = None, attendu A",
    ]
    assert check_csv_export(b"id,status\n", attendu)[0].startswith("en-tête CSV inattendu")


def test_export_excel():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", "<worksheet/>")
    assert check_xlsx_export(buf.getvalue()) == []
    assert check_xlsx_export(b"pas un zip") == ["Excel : le fichier n'est pas un .xlsx valide"]
