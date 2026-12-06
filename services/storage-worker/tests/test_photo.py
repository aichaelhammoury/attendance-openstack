import pytest

from app.photo import InvalidMessage, parse_uploaded, stored_event_id
from tests.conftest import JPEG, PHOTO, PNG, SESSION, make_headers


def test_message_valide():
    photo = parse_uploaded(make_headers(), JPEG)
    assert photo.object_name == f"{SESSION}/{PHOTO}.jpg"
    assert photo.size_bytes == len(JPEG)
    assert "photo-de-classe" not in repr(photo)  # jamais l'image dans les journaux


def test_png():
    photo = parse_uploaded(make_headers(PNG, content_type="image/png"), PNG)
    assert photo.object_name.endswith(".png")


@pytest.mark.parametrize(
    ("overrides", "data", "message"),
    [
        ({"photo_id": None}, JPEG, "manquants"),
        ({"event_type": "photo.stored"}, JPEG, "inattendus"),
        ({"content_type": "image/gif"}, JPEG, "refusé"),
        ({"sha256": "0" * 64}, JPEG, "SHA-256"),
        ({"size_bytes": "12"}, JPEG, "taille"),
        ({"session_id": "pas-un-uuid"}, JPEG, "UUID"),
        ({"timestamp": "hier"}, JPEG, "timestamp"),
        ({"content_type": "image/png"}, JPEG, "n'est pas un fichier"),
        ({}, b"", "vide"),
    ],
)
def test_messages_refuses(overrides, data, message):
    with pytest.raises(InvalidMessage, match=message):
        parse_uploaded(make_headers(data or JPEG, **overrides), data)


def test_image_trop_grande():
    big = b"\xff\xd8\xff" + b"0" * (8 * 1024 * 1024)
    with pytest.raises(InvalidMessage, match="trop grande"):
        parse_uploaded(make_headers(big, size_bytes=None, sha256=None), big)


def test_event_id_deterministe():
    assert stored_event_id("e1a2b3c4-d5e6-4f70-8192-a3b4c5d6e7f8") == stored_event_id(
        "e1a2b3c4-d5e6-4f70-8192-a3b4c5d6e7f8"
    )
