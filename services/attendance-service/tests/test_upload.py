"""T24 : POST/GET /api/attendance/sessions/{id}/photos."""

import hashlib
import json
import pathlib

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jsonschema import Draft202012Validator, FormatChecker

from app.repository import SessionInfo
from tests.conftest import (
    ADMIN,
    OTHER_TEACHER,
    READY_SESSION,
    SESSION,
    TEACHER,
    auth,
    jpeg,
    make_token,
    new_key,
    png,
)

URL = f"/api/attendance/sessions/{SESSION}/photos"
SCHEMA = pathlib.Path(__file__).resolve().parents[3] / "docs" / "events" / "photo.uploaded.schema.json"


def upload(client, data=None, headers=None, name="classe.jpg", url=URL):
    return client.post(
        url,
        files={"file": (name, data if data is not None else jpeg(), "image/jpeg")},
        headers=headers if headers is not None else auth(),
    )


# --- Cas nominal -----------------------------------------------------------------------------
def test_upload_jpeg_publie_photo_uploaded(client, publisher, repo):
    data = jpeg(5000)
    r = upload(client, data)
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "UPLOADED"
    assert body["session_id"] == SESSION
    assert body["size_bytes"] == 5000
    assert body["checksum"] == hashlib.sha256(data).hexdigest()
    assert body["uploaded_by"] == TEACHER

    [(key, value, headers)] = publisher.messages
    assert key == SESSION  # clé = session_id : toutes les photos d'une séance dans la même partition
    assert value == data  # l'image est la valeur du message
    assert headers["photo_id"] == body["id"]
    assert headers["content_type"] == "image/jpeg"
    assert headers["sha256"] == body["checksum"]


def test_entetes_conformes_au_schema_t09(client, publisher):
    upload(client)
    headers = publisher.messages[0][2]
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(headers))
    assert errors == []


def test_upload_png(client, publisher):
    r = upload(client, png(), name="classe.png")
    assert r.status_code == 202
    assert publisher.messages[0][2]["content_type"] == "image/png"


def test_type_lu_dans_les_octets_pas_dans_le_nom(client, publisher):
    # Un PNG nommé .jpg et annoncé image/jpeg reste un PNG
    r = upload(client, png(), name="faux.jpg")
    assert r.status_code == 202
    assert publisher.messages[0][2]["content_type"] == "image/png"


def test_liste_des_photos(client):
    upload(client)
    upload(client)
    r = client.get(URL, headers=auth())
    assert r.status_code == 200
    assert [p["status"] for p in r.json()] == ["UPLOADED", "UPLOADED"]


# --- Jeton et droits ---------------------------------------------------------------------------
def test_sans_jeton_401(client, publisher):
    r = upload(client, headers={})
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.headers["www-authenticate"] == "Bearer"
    assert publisher.messages == []


def test_jeton_expire_401(client):
    r = upload(client, headers={"Authorization": f"Bearer {make_token(TEACHER, ['teacher'], ttl=-60)}"})
    assert r.status_code == 401
    assert r.json()["title"] == "Jeton expiré."


def test_jeton_signe_par_une_autre_cle_401(client):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    r = upload(client, headers={"Authorization": f"Bearer {make_token(TEACHER, ['teacher'], key=other)}"})
    assert r.status_code == 401


def test_autre_enseignant_403(client, publisher):
    r = upload(client, headers=auth(OTHER_TEACHER))
    assert r.status_code == 403
    assert publisher.messages == []


def test_admin_ne_peut_pas_envoyer_mais_peut_consulter(client):
    assert upload(client, headers=auth(ADMIN, ["admin"])).status_code == 403
    assert client.get(URL, headers=auth(ADMIN, ["admin"])).status_code == 200


def test_etudiant_ne_peut_pas_consulter(client):
    assert client.get(URL, headers=auth(TEACHER, ["student"])).status_code == 403


# --- Séance ------------------------------------------------------------------------------------
def test_seance_inconnue_404(client):
    r = upload(client, url="/api/attendance/sessions/99999999-9999-4999-8999-999999999999/photos")
    assert r.status_code == 404


def test_id_de_seance_mal_forme_400(client):
    r = upload(client, url="/api/attendance/sessions/pas-un-uuid/photos")
    assert r.status_code == 400


def test_seance_terminee_par_l_enseignant_409(client, repo):
    repo.sessions[SESSION] = SessionInfo(SESSION, TEACHER, "PROCESSING")  # POST /close déjà fait
    r = upload(client)
    assert r.status_code == 409
    assert "PROCESSING" in r.json()["detail"]


def test_cloture_entre_la_verification_et_l_insertion_409(client, repo):
    """La route voit OPEN, mais la clôture passe avant l'INSERT : revérifié sous le verrou."""
    real = repo.get_session
    repo.get_session = lambda sid: SessionInfo(sid, TEACHER, "OPEN") if sid == SESSION else real(sid)
    repo.sessions[SESSION] = SessionInfo(SESSION, TEACHER, "PROCESSING")
    assert upload(client).status_code == 409


def test_seance_deja_traitee_409(client):
    r = upload(client, url=f"/api/attendance/sessions/{READY_SESSION}/photos")
    assert r.status_code == 409


# --- Fichier ------------------------------------------------------------------------------------
def test_photo_de_8_mo_acceptee(client):
    assert upload(client, jpeg(8 * 1024 * 1024)).status_code == 202


def test_photo_de_plus_de_8_mo_413(client, publisher):
    r = upload(client, jpeg(8 * 1024 * 1024 + 1))
    assert r.status_code == 413
    assert publisher.messages == []


@pytest.mark.parametrize("data", [b"GIF89a" + b"\x00" * 100, b"%PDF-1.7 ...", b"<svg></svg>"])
def test_type_refuse_415(client, publisher, data):
    r = upload(client, data, name="classe.jpg")
    assert r.status_code == 415
    assert publisher.messages == []


def test_fichier_vide_400(client):
    assert upload(client, b"").status_code == 400


def test_sans_fichier_400(client):
    r = client.post(URL, headers=auth())
    assert r.status_code == 400


# --- Limite, idempotence, Kafka indisponible ----------------------------------------------------
def test_limite_de_5_photos_409(client):
    for _ in range(5):
        assert upload(client).status_code == 202
    r = upload(client)
    assert r.status_code == 409
    assert r.json()["type"].endswith("photo-limit")


def test_meme_idempotency_key_une_seule_photo(client, publisher):
    headers = {**auth(), "Idempotency-Key": new_key()}
    first = upload(client, headers=headers)
    second = upload(client, headers=headers)
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    assert len(publisher.messages) == 1  # pas de second message Kafka


def test_idempotency_keys_differentes_deux_photos(client, publisher):
    upload(client, headers={**auth(), "Idempotency-Key": new_key()})
    upload(client, headers={**auth(), "Idempotency-Key": new_key()})
    assert len(publisher.messages) == 2


def test_kafka_indisponible_503_et_rien_enregistre(client, publisher, repo):
    publisher.fail = True
    r = upload(client)
    assert r.status_code == 503
    assert repo.photos == {}  # pas de ligne UPLOADED orpheline
    publisher.fail = False
    assert upload(client).status_code == 202  # l'enseignant peut réessayer
