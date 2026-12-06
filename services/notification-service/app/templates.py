"""Modèles d'e-mails (T29) : sujet, texte brut et HTML. Les paramètres sont toujours échappés en HTML."""

from dataclasses import dataclass
from datetime import date
from html import escape

TEMPLATES = (
    "ATTENDANCE_READY",
    "RECOGNITION_FAILED",
    "REFERENCE_PHOTO_REJECTED",
    "BIOMETRICS_ERASED",
    "REPEATED_ABSENCE",
)
REASONS = {
    "SWIFT_READ_ERROR": "la photo n'a pas pu être lue dans le stockage",
    "INVALID_IMAGE": "le fichier envoyé n'est pas une image lisible",
    "NO_FACE_DETECTED": "aucun visage n'a été détecté sur la photo",
    "MODEL_ERROR": "erreur du modèle de reconnaissance",
}


@dataclass(frozen=True)
class Email:
    subject: str
    text: str
    html: str


def mask_email(address: str) -> str:
    """prof.exemple@ensa.ac.ma -> p***@ensa.ac.ma (seule forme gardée dans l'historique)."""
    local, _, domain = address.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


def fr_date(value: object) -> str:
    try:
        return date.fromisoformat(str(value)).strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def _get(params: dict, key: str, default: str = "—") -> str:
    value = params.get(key)
    return default if value is None or value == "" else str(value)


def _html(title: str, paragraphs: list[str], link: tuple[str, str] | None = None) -> str:
    """Mise en page minimale ; chaque morceau de texte a déjà été échappé."""
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    if link:
        body += f'<p><a href="{escape(link[1], quote=True)}">{link[0]}</a></p>'
    return (
        '<!DOCTYPE html><html lang="fr"><body style="font-family:Arial,sans-serif;color:#1c2430">'
        f"<h2>{title}</h2>{body}"
        '<p style="color:#5b6676;font-size:12px">Message automatique du système de présences de l\'ENSA. '
        "Merci de ne pas y répondre.</p></body></html>"
    )


def render(template: str, params: dict, app_url: str) -> Email:
    if template == "ATTENDANCE_READY":
        module = _get(params, "module_code")
        when = fr_date(_get(params, "date"))
        link = f"{app_url}/sessions/{_get(params, 'session_id', '')}"
        counts = (
            f"Présents : {_get(params, 'present', '0')} · Absents : {_get(params, 'absent', '0')} · "
            f"À vérifier : {_get(params, 'flagged', '0')} · "
            f"Visages inconnus : {_get(params, 'unknown_faces', '0')}"
        )
        start = f" à {_get(params, 'start_time')}" if params.get("start_time") else ""
        subject = f"Liste de présence prête — {module} — {when}"
        text = (
            f"Bonjour,\n\nLa liste de présence de la séance {module} du {when}{start} est prête.\n"
            f"{counts}\n\nVous pouvez la vérifier, la corriger et l'exporter ici : {link}\n"
        )
        html = _html(
            escape(subject),
            [
                f"La liste de présence de la séance <strong>{escape(module)}</strong> du {escape(when)}"
                f"{escape(start)} est prête.",
                escape(counts),
            ],
            ("Vérifier et exporter la liste", link),
        )
        return Email(subject, text, html)

    if template == "RECOGNITION_FAILED":
        module, when = _get(params, "module_code"), fr_date(_get(params, "date"))
        reason = REASONS.get(str(params.get("reason")), _get(params, "reason", "erreur inconnue"))
        subject = f"Échec de la reconnaissance — {module} — {when}"
        text = (
            f"Bonjour,\n\nLa photo de la séance {module} du {when} n'a pas pu être analysée : {reason}.\n"
            "Vous pouvez envoyer une nouvelle photo ou saisir les présences à la main.\n"
        )
        html = _html(
            escape(subject),
            [
                f"La photo de la séance <strong>{escape(module)}</strong> du {escape(when)} n'a pas pu être "
                f"analysée : {escape(reason)}.",
                "Vous pouvez envoyer une nouvelle photo ou saisir les présences à la main.",
            ],
        )
        return Email(subject, text, html)

    if template == "REFERENCE_PHOTO_REJECTED":
        reason = _get(params, "reason", "la photo ne convient pas")
        subject = "Photo de référence refusée"
        text = (
            f"Bonjour,\n\nLa photo de référence envoyée a été refusée : {reason}.\n"
            "Merci d'en envoyer une autre.\n"
        )
        html = _html(
            subject,
            [
                f"La photo de référence envoyée a été refusée : {escape(reason)}.",
                "Merci d'en envoyer une autre.",
            ],
        )
        return Email(subject, text, html)

    if template == "BIOMETRICS_ERASED":
        subject = "Confirmation : vos données biométriques ont été effacées"
        text = (
            "Bonjour,\n\nComme demandé, vos photos de référence et vos empreintes faciales ont été effacées "
            "du système de présences.\n"
        )
        html = _html(
            escape(subject),
            [
                "Comme demandé, vos photos de référence et vos empreintes faciales ont été effacées "
                "du système."
            ],
        )
        return Email(subject, text, html)

    if template == "REPEATED_ABSENCE":
        module, count = _get(params, "module_code"), _get(params, "absences", "plusieurs")
        name = _get(params, "first_name", "")
        hello = f"Bonjour {name}," if name else "Bonjour,"
        subject = f"Absences répétées — {module}"
        text = (
            f"{hello}\n\nVous avez été noté absent à {count} séances du module {module}.\n"
            "Si c'est une erreur, contactez votre enseignant.\n"
        )
        html = _html(
            escape(subject),
            [
                escape(hello),
                f"Vous avez été noté absent à <strong>{escape(count)}</strong> séances du module "
                f"<strong>{escape(module)}</strong>.",
                "Si c'est une erreur, contactez votre enseignant.",
            ],
        )
        return Email(subject, text, html)

    raise ValueError(f"modèle inconnu : {template}")
