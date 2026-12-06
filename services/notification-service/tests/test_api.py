"""T29 : API REST (historique et relance) et sondes."""

import uuid

from app.main import SERVICE
from tests.conftest import OTHER_TEACHER, SESSION, TEACHER, auth, event, generated

URL = "/api/notifications/notifications"


def _one(notifier, repo, **mailer_state):
    notifier.handle("attendance.generated", event("attendance.generated", generated()))
    return next(iter(repo.rows.values()))


def test_health(client):
    assert client.get("/health/live").json() == {"status": "ok", "service": SERVICE}
    assert client.get("/health/ready").status_code == 200


def test_sans_jeton_401(client):
    r = client.get(URL)
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")


def test_admin_voit_tout_sans_adresse_complete(client, notifier, repo):
    _one(notifier, repo)
    r = client.get(URL, headers=auth())
    assert r.status_code == 200
    [n] = r.json()
    assert n["recipient_masked"] == "p***@ensa.ac.ma" and n["status"] == "SENT"
    assert "prof.exemple" not in r.text  # l'adresse complète ne sort jamais par l'API


def test_filtres(client, notifier, repo):
    _one(notifier, repo)
    assert len(client.get(URL, params={"status": "SENT"}, headers=auth()).json()) == 1
    assert client.get(URL, params={"status": "FAILED"}, headers=auth()).json() == []
    assert client.get(URL, params={"template": "REPEATED_ABSENCE"}, headers=auth()).json() == []
    assert client.get(URL, params={"status": "INCONNU"}, headers=auth()).status_code == 400


def test_enseignant_ne_voit_que_ses_seances(client, notifier, repo):
    row = _one(notifier, repo)
    assert len(client.get(URL, headers=auth(TEACHER, ["teacher"])).json()) == 1
    assert client.get(URL, headers=auth(OTHER_TEACHER, ["teacher"])).json() == []
    assert client.get(f"{URL}/{row['id']}", headers=auth(TEACHER, ["teacher"])).status_code == 200
    assert client.get(f"{URL}/{row['id']}", headers=auth(OTHER_TEACHER, ["teacher"])).status_code == 403


def test_etudiant_refuse(client):
    assert client.get(URL, headers=auth("etu", ["student"])).status_code == 403


def test_notification_inconnue_404(client):
    assert client.get(f"{URL}/{uuid.uuid4()}", headers=auth()).status_code == 404


def test_relance_d_un_envoi_echoue(client, notifier, repo, mailer):
    mailer.fail_transient = 99
    row = _one(notifier, repo)
    assert row["status"] == "FAILED"
    mailer.fail_transient = 0  # le serveur SMTP est revenu
    r = client.post(f"{URL}/{row['id']}/retry", headers=auth())
    assert r.status_code == 202
    assert r.json()["status"] == "SENT"
    assert repo.rows[row["id"]]["recipient"] is None  # adresse effacée après l'envoi
    assert mailer.sent[0][0] == "prof.exemple@ensa.ac.ma"


def test_relance_smtp_toujours_en_panne_503(client, notifier, repo, mailer):
    mailer.fail_transient = 99
    row = _one(notifier, repo)
    r = client.post(f"{URL}/{row['id']}/retry", headers=auth())
    assert r.status_code == 503
    assert repo.rows[row["id"]]["status"] == "FAILED"


def test_relance_d_un_envoi_reussi_409(client, notifier, repo):
    row = _one(notifier, repo)
    assert client.post(f"{URL}/{row['id']}/retry", headers=auth()).status_code == 409


def test_relance_reservee_a_l_admin(client, notifier, repo, mailer):
    mailer.fail_transient = 99
    row = _one(notifier, repo)
    assert client.post(f"{URL}/{row['id']}/retry", headers=auth(TEACHER, ["teacher"])).status_code == 403


def test_relance_inconnue_404(client):
    assert client.post(f"{URL}/{uuid.uuid4()}/retry", headers=auth()).status_code == 404


def test_session_id_inconnu_dans_le_filtre(client):
    assert client.get(URL, params={"session_id": SESSION}, headers=auth()).json() == []
