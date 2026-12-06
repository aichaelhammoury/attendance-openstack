"""Modèles d'e-mails, masquage d'adresse et classement des erreurs SMTP."""

import smtplib

import pytest

from app import mailer as mailer_module
from app.mailer import PermanentSmtpError, SmtpMailer, TransientSmtpError
from app.templates import TEMPLATES, mask_email, render


@pytest.mark.parametrize(
    "address, masked",
    [("prof.exemple@ensa.ac.ma", "p***@ensa.ac.ma"), ("x@y.ma", "x***@y.ma"), ("sans-arobase", "***")],
)
def test_masquage(address, masked):
    assert mask_email(address) == masked


@pytest.mark.parametrize("template", TEMPLATES)
def test_chaque_modele_a_un_sujet_un_texte_et_du_html(template):
    email = render(template, {"module_code": "ASC-GI4", "date": "2026-11-19"}, "https://x")
    assert email.subject and email.text and email.html.startswith("<!DOCTYPE html>")
    assert len(email.subject) <= 200  # colonne subject varchar(200)


def test_modele_inconnu():
    with pytest.raises(ValueError):
        render("INCONNU", {}, "https://x")


def test_message_multipart_texte_et_html():
    m = SmtpMailer("h", 587, "", "", "Présences <no-reply@presence.ensa.local>", True)
    msg = m.build("prof@ensa.ac.ma", render("BIOMETRICS_ERASED", {}, "https://x"))
    assert msg["To"] == "prof@ensa.ac.ma"
    assert [p.get_content_type() for p in msg.iter_parts()] == ["text/plain", "text/html"]


class _FakeSMTP:
    error: Exception | None = None
    calls: list[str] = []

    def __init__(self, host, port, timeout):
        _FakeSMTP.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append("login")

    def send_message(self, msg):
        if self.error:
            raise self.error
        self.calls.append("send")


@pytest.fixture
def fake_smtp(monkeypatch):
    _FakeSMTP.error = None
    monkeypatch.setattr(mailer_module.smtplib, "SMTP", _FakeSMTP)
    return _FakeSMTP


def _send():
    SmtpMailer("smtp", 587, "user", "pw", "from@x", True).send(
        "to@x.ma", render("BIOMETRICS_ERASED", {}, "u")
    )


def test_envoi_starttls_puis_login(fake_smtp):
    _send()
    assert fake_smtp.calls == ["starttls", "login", "send"]


@pytest.mark.parametrize(
    "error, expected",
    [
        (smtplib.SMTPRecipientsRefused({"to@x.ma": (550, b"inconnu")}), PermanentSmtpError),
        (smtplib.SMTPDataError(554, b"refuse"), PermanentSmtpError),
        (smtplib.SMTPDataError(451, b"plus tard"), TransientSmtpError),
        (smtplib.SMTPServerDisconnected("coupe"), TransientSmtpError),
        (ConnectionRefusedError("refus"), TransientSmtpError),
        (smtplib.SMTPAuthenticationError(535, b"mauvais mot de passe"), TransientSmtpError),
    ],
)
def test_classement_des_erreurs(fake_smtp, error, expected):
    fake_smtp.error = error
    with pytest.raises(expected):
        _send()
