from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.deps import require_staff
from app.guard import Principal
from app.main import app
from app.students import StudentRepository, get_repository, like_pattern

STUDENT = {
    "id": uuid4(),
    "cne": "D134567890",
    "first_name": "Amina",
    "last_name": "Alaoui",
    "email": "amina@ensa.ac.ma",
    "filiere": "GI",
    "niveau": "GI4",
    "has_consent": True,
    "photo_count": 2,
    "created_at": datetime(2026, 12, 4, tzinfo=UTC),
}


class FakeRepo:
    def __init__(self):
        self.calls = []

    def list_students(self, q, filiere, page, size, teacher_id):
        self.calls.append({"q": q, "filiere": filiere, "page": page, "size": size, "teacher_id": teacher_id})
        return [STUDENT], 41


def client_as(roles, repo):
    user = Principal(id="kid-123", name="x", email=None, roles=roles)
    app.dependency_overrides[require_staff] = lambda: user
    app.dependency_overrides[get_repository] = lambda: repo
    return TestClient(app)


def teardown_function():
    app.dependency_overrides.clear()


def test_admin_voit_tous_les_etudiants():
    repo = FakeRepo()
    r = client_as(["admin"], repo).get("/api/students/students?q=ala&filiere=GI&page=2&size=10")
    assert r.status_code == 200
    body = r.json()
    assert (body["page"], body["size"], body["total"]) == (2, 10, 41)
    assert body["items"][0]["cne"] == "D134567890" and body["items"][0]["has_consent"] is True
    assert repo.calls[0] == {"q": "ala", "filiere": "GI", "page": 2, "size": 10, "teacher_id": None}


def test_enseignant_limite_a_ses_modules():
    repo = FakeRepo()
    client_as(["teacher"], repo).get("/api/students/students")
    assert repo.calls[0]["teacher_id"] == "kid-123"
    assert (repo.calls[0]["page"], repo.calls[0]["size"]) == (0, 20)  # valeurs par défaut du contrat


def test_size_hors_limites_400():
    r = client_as(["admin"], FakeRepo()).get("/api/students/students?size=500")
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("application/problem+json")


def test_sans_jeton_401():
    app.dependency_overrides[get_repository] = lambda: FakeRepo()
    r = TestClient(app).get("/api/students/students")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")


def test_jokers_sql_echappes():
    bs = chr(92)  # antislash
    us = chr(95)  # tiret bas
    assert like_pattern("50%" + us + "a") == "%50" + bs + "%" + bs + us + "a%"
    assert like_pattern("") is None


def test_repository_garde_le_dsn():
    assert StudentRepository("host=db").dsn == "host=db"
