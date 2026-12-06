"""Envoi SMTP (Mailtrap pour les tests). Distingue les pannes passagères des refus définitifs."""

import smtplib
from email.message import EmailMessage
from email.utils import make_msgid

from app.templates import Email


class TransientSmtpError(Exception):
    """Serveur injoignable, délai dépassé, code 4xx : l'envoi peut réussir plus tard."""


class PermanentSmtpError(Exception):
    """Adresse refusée, code 5xx : réessayer ne servira à rien."""


class SmtpMailer:
    def __init__(
        self,
        host: str,
        port: int,
        user: str,
        password: str,
        sender: str,
        starttls: bool,
        timeout: float = 10.0,
    ) -> None:
        self.host, self.port, self.user, self.password = host, port, user, password
        self.sender, self.starttls, self.timeout = sender, starttls, timeout

    def build(self, to: str, email: Email) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = to
        msg["Subject"] = email.subject
        msg["Message-ID"] = make_msgid(domain="presence.ensa.local")
        msg.set_content(email.text)
        msg.add_alternative(email.html, subtype="html")
        return msg

    def send(self, to: str, email: Email) -> None:
        msg = self.build(to, email)
        try:
            if self.port == 465:
                smtp: smtplib.SMTP = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout)
            else:
                smtp = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            with smtp:
                if self.starttls and self.port != 465:
                    smtp.starttls()
                if self.user:
                    smtp.login(self.user, self.password)
                smtp.send_message(msg)
        except smtplib.SMTPRecipientsRefused as exc:
            raise PermanentSmtpError(f"adresse refusée par le serveur : {exc.recipients}") from exc
        except smtplib.SMTPAuthenticationError as exc:
            # Identifiants faux : c'est la configuration qu'il faut corriger, l'e-mail reste relançable
            raise TransientSmtpError(f"authentification SMTP refusée ({exc.smtp_code})") from exc
        except smtplib.SMTPResponseException as exc:
            if 400 <= exc.smtp_code < 500:
                raise TransientSmtpError(f"SMTP {exc.smtp_code} : {exc.smtp_error!r}") from exc
            raise PermanentSmtpError(f"SMTP {exc.smtp_code} : {exc.smtp_error!r}") from exc
        except (TimeoutError, smtplib.SMTPException, OSError) as exc:
            raise TransientSmtpError(f"serveur SMTP injoignable : {exc}") from exc
