from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import catalog
from app.catalog import like_pattern, staff
from app.guard import Principal
from app.main import app

STUDENT = {
    "id": uuid4(),
    "cne": "D134567890",
    "first_name": "Amina",
    "last_name": "Alaoui",
    "email": "amina@ensa.ac.ma",
    "filiere": "GI",
    "has_consent": True,
    "photo_count": 2,
    "created_at": datetime(2026, 12, 4, tzinfo=UTC),
}


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def fake_search(q, filiere, page, size, teacher_id):
        seen.append({"q": q, "filiere": filiere, "page": page, "size": size, "teacher_id": teacher_id})
        return [STUDENT], 41

    monkeypatch.setattr(catalog, "search_students", fake_search)
    yield seen
    app.dependency_overrides.clear()


def client_as(roles):
    user = Principal(id="kid-123", name="x", email=None, roles=roles)
    app.dependency_overrides[staff] = lambda: user
    return TestClient(app)


def test_admin_voit_tous_les_etudiants(calls):
    r = client_as(["admin"]).get("/students?q=ala&filiere=GI&page=2&size=10")
    assert r.status_code == 200
    body = r.json()
    assert (body["page"], body["size"], body["total"]) == (2, 10, 41)
    assert body["items"][0]["cne"] == "D134567890" and body["items"][0]["has_consent"] is True
    assert calls[0] == {"q": "ala", "filiere": "GI", "page": 2, "size": 10, "teacher_id": None}


def test_enseignant_limite_a_ses_modules(calls):
    client_as(["teacher"]).get("/students")
    assert calls[0]["teacher_id"] == "kid-123"
    assert (calls[0]["page"], calls[0]["size"]) == (0, 20)  # valeurs par défaut du contrat


def test_size_hors_limites_400(calls):
    r = client_as(["admin"]).get("/students?size=500")
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("application/problem+json")
    assert calls == []


def test_sans_jeton_401(calls):
    r = TestClient(app).get("/students")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")


def test_erreur_au_format_rfc7807():
    r = TestClient(app).get("/route-inexistante")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["status"] == 404


def test_jokers_sql_echappes():
    assert like_pattern("50%_a") == "%50\\%\\_a%"
    assert like_pattern("") is None
