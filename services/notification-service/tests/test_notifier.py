"""T29 : traitement des messages Kafka et envoi des e-mails."""

import filecmp
import json
import pathlib

import pytest

from app.contracts import SCHEMAS, InvalidMessage
from app.notifier import TransientError
from app.repository import Absences
from tests.conftest import SESSION, event, generated

DOCS = pathlib.Path(__file__).resolve().parents[3] / "docs" / "events"


@pytest.mark.parametrize("name", ["attendance.generated.schema.json", "notification.send.schema.json"])
def test_schemas_identiques_a_docs_events(name):
    assert filecmp.cmp(SCHEMAS / name, DOCS / name, shallow=False), f"recopier docs/events/{name}"


# --- attendance.generated ----------------------------------------------------------------------
def test_liste_prete_envoie_un_email_a_l_enseignant(notifier, repo, mailer):
    assert notifier.handle("attendance.generated", event("attendance.generated", generated())) == "SENT"
    [(to, email)] = mailer.sent
    assert to == "prof.exemple@ensa.ac.ma"
    assert email.subject == "Liste de présence prête — ASC-GI4 — 19/11/2026"
    assert "Présents : 24 · Absents : 3" in email.text
    assert f"https://presence.ensa.local/sessions/{SESSION}" in email.html
    [row] = repo.rows.values()
    assert row["status"] == "SENT" and row["attempts"] == 1
    assert row["recipient_masked"] == "p***@ensa.ac.ma"
    assert row["recipient"] is None and row["params"] is None  # effacés une fois l'e-mail parti


def test_meme_message_deux_fois_un_seul_email(notifier, mailer):
    msg = event("attendance.generated", generated())
    notifier.handle("attendance.generated", msg)
    assert notifier.handle("attendance.generated", msg) == "duplicate"
    assert len(mailer.sent) == 1


def test_rejeu_apres_crash_avant_processed_events_pas_de_second_email(notifier, repo, mailer):
    msg = event("attendance.generated", generated())
    notifier.handle("attendance.generated", msg)
    repo.processed.clear()  # crash simulé : e-mail parti mais message pas encore noté comme traité
    assert notifier.handle("attendance.generated", msg) == "duplicate"
    assert len(mailer.sent) == 1


def test_meme_message_traite_par_un_autre_pod_pas_de_second_email(notifier, repo, mailer):
    """T39 : 2 réplicas, rééquilibrage Kafka, le même message arrive aux deux pods en même temps."""
    msg = event("attendance.generated", generated())
    event_id = json.loads(msg)["event_id"]
    repo.busy_elsewhere.add(event_id)  # l'autre pod a le verrou et envoie l'e-mail
    with pytest.raises(TransientError):  # → offset non commité, message relu plus tard
        notifier.handle("attendance.generated", msg)
    assert mailer.sent == [] and repo.rows == {}
    # L'autre pod a fini : au nouvel essai, le message est déjà traité
    repo.busy_elsewhere.clear()
    repo.processed.add(event_id)
    assert notifier.handle("attendance.generated", msg) == "duplicate"
    assert mailer.sent == []


def test_verrou_libere_meme_en_cas_d_erreur(notifier, repo, monkeypatch):
    msg = event("attendance.generated", generated())

    def panne(*args):
        raise ConnectionError("PostgreSQL perdu pendant le traitement")

    monkeypatch.setattr(repo, "claim", panne)
    with pytest.raises(TransientError):
        notifier.handle("attendance.generated", msg)
    assert repo.locked == set()  # le message pourra être retraité par ce pod ou un autre


def test_html_echappe_les_parametres(notifier, mailer):
    notifier.handle(
        "attendance.generated", event("attendance.generated", generated(module_code="<script>x</script>"))
    )
    html = mailer.sent[0][1].html
    assert "<script>" not in html and "&lt;script&gt;" in html


# --- notification.send ---------------------------------------------------------------------------
def test_notification_send_echec_reconnaissance(notifier, mailer):
    data = {
        "to": "prof.exemple@ensa.ac.ma",
        "template": "RECOGNITION_FAILED",
        "session_id": SESSION,
        "params": {"module_code": "ASC-GI4", "date": "2026-11-19", "reason": "NO_FACE_DETECTED"},
    }
    assert notifier.handle("notification.send", event("notification.send", data)) == "SENT"
    email = mailer.sent[0][1]
    assert email.subject == "Échec de la reconnaissance — ASC-GI4 — 19/11/2026"
    assert "aucun visage n'a été détecté" in email.text


def test_destinataire_admins(notifier, repo, mailer):
    data = {"to": "admins", "template": "BIOMETRICS_ERASED", "params": {}}
    notifier.handle("notification.send", event("notification.send", data))
    assert mailer.sent[0][0] == "admin@ensa.ac.ma"
    assert next(iter(repo.rows.values()))["recipient_masked"] == "admins"


def test_admins_sans_adresse_configuree_echec_relancable(notifier, repo, mailer):
    notifier.admin_email = ""
    data = {"to": "admins", "template": "BIOMETRICS_ERASED", "params": {}}
    assert notifier.handle("notification.send", event("notification.send", data)) == "FAILED"
    row = next(iter(repo.rows.values()))
    assert row["status"] == "FAILED" and "ADMIN_EMAIL" in row["last_error"]
    assert row["recipient"] == "admins"  # gardé pour la relance


# --- Messages invalides ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "topic, value",
    [
        ("attendance.generated", b"pas du json"),
        ("attendance.generated", event("attendance.generated", generated(teacher_email="pas-une-adresse"))),
        (
            "notification.send",
            event("notification.send", {"to": "x@y.ma", "template": "ATTENDANCE_READY", "params": {}}),
        ),
        ("notification.send", event("notification.send", {"to": "x@y.ma", "template": "BIOMETRICS_ERASED"})),
        ("photo.stored", b"{}"),
    ],
)
def test_message_invalide_ignore_sans_email(notifier, mailer, topic, value):
    with pytest.raises(InvalidMessage):
        notifier.handle(topic, value)
    assert mailer.sent == []


# --- Pannes ----------------------------------------------------------------------------------------
def test_smtp_panne_passagere_puis_reussite(notifier, repo, mailer):
    mailer.fail_transient = 2  # 2 échecs puis succès : les 2 essais rapides suffisent
    assert notifier.handle("attendance.generated", event("attendance.generated", generated())) == "SENT"
    assert len(mailer.sent) == 1


def test_smtp_en_panne_failed_mais_message_traite(notifier, repo, mailer):
    mailer.fail_transient = 99
    msg = event("attendance.generated", generated())
    assert notifier.handle("attendance.generated", msg) == "FAILED"
    row = next(iter(repo.rows.values()))
    assert row["status"] == "FAILED" and row["recipient"] == "prof.exemple@ensa.ac.ma"
    assert len(repo.processed) == 1  # la file Kafka n'est pas bloquée


def test_adresse_refusee_pas_de_nouvel_essai(notifier, repo, mailer):
    mailer.fail_permanent = True
    assert notifier.handle("attendance.generated", event("attendance.generated", generated())) == "FAILED"
    assert "550" in next(iter(repo.rows.values()))["last_error"]


def test_postgresql_en_panne_message_a_relire(notifier, repo, mailer):
    repo.down = True
    with pytest.raises(TransientError):
        notifier.handle("attendance.generated", event("attendance.generated", generated()))
    assert mailer.sent == []


# --- Bonus : absences répétées ----------------------------------------------------------------------
STUDENT = "c2d4e6f8-1a3b-4c5d-8e7f-9a0b1c2d3e4f"
OTHER = "9a1b4c6d-8e2f-4a3b-9c5d-7e1f2a3b4c5d"


def test_alerte_a_la_troisieme_absence(notifier, repo, mailer):
    repo.absent_counts = [
        Absences(STUDENT, "etu1@ensa.ac.ma", "Sara", 3),
        Absences(OTHER, "etu2@ensa.ac.ma", "Ali", 2),
    ]
    out = notifier.handle(
        "attendance.generated", event("attendance.generated", generated(absent_student_ids=[STUDENT, OTHER]))
    )
    assert out == "SENT, absence:SENT"
    to, email = mailer.sent[1]
    assert to == "etu1@ensa.ac.ma"
    assert email.subject == "Absences répétées — ASC-GI4"
    assert "Bonjour Sara," in email.text and "absent à 3 séances" in email.text


def test_pas_d_alerte_entre_deux_seuils(notifier, repo, mailer):
    repo.absent_counts = [Absences(STUDENT, "etu1@ensa.ac.ma", "Sara", 4)]
    notifier.handle(
        "attendance.generated", event("attendance.generated", generated(absent_student_ids=[STUDENT]))
    )
    assert len(mailer.sent) == 1  # seulement l'e-mail à l'enseignant


def test_alerte_absence_sans_doublon_au_rejeu(notifier, repo, mailer):
    repo.absent_counts = [Absences(STUDENT, "etu1@ensa.ac.ma", "Sara", 6)]
    msg = event("attendance.generated", generated(absent_student_ids=[STUDENT]))
    notifier.handle("attendance.generated", msg)
    repo.processed.clear()
    notifier.handle("attendance.generated", msg)
    assert len(mailer.sent) == 2  # enseignant + étudiant, une seule fois chacun
