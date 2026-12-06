import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.catalog import admin, staff
from app.guard import Principal
from app.imports import parse_csv
from app.main import app


def test_csv_bom_and_duplicate_cne():
    valid, errors, total = parse_csv(
        b"\xef\xbb\xbfcne;nom;prenom;email\r\n001;Nom;Prenom;one@example.test\r\n"
        b"001;Nom;Prenom;two@example.test\r\n"
    )
    assert total == 2
    assert [student.cne for student in valid] == ["001"]
    assert errors[0]["line"] == 3


def get_test_admin():
    return Principal("sprint05-admin", "Admin", "admin@example.test", ["admin"])


def get_test_teacher():
    return Principal("teacher", "Teacher", "teacher@example.test", ["teacher"])


@pytest.mark.skipif(
    not os.getenv("STUDENT_TEST_DATABASE_URL"), reason="Requires disposable pgvector database"
)
def test_import_and_reference_consent(monkeypatch):
    dsn = os.environ["STUDENT_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", dsn)
    root = Path(__file__).resolve().parents[3]
    migrations = root / "infra" / "db" / "migrations"
    with psycopg.connect(dsn) as db:
        if not db.execute("SELECT to_regclass('students.official_list_imports')").fetchone()[0]:
            for name in ("V1__schema.sql", "V4__student_catalog.sql"):
                db.execute((migrations / name).read_text(encoding="utf-8"))

    app.dependency_overrides[admin] = get_test_admin
    key = uuid4().hex[:12]
    client = TestClient(app)
    try:
        module = client.post(
            "/modules",
            json={
                "code": key,
                "name": "Sprint 05",
                "teacher_id": "teacher",
                "academic_year": "2026-2027",
            },
        )
        assert module.status_code == 201, module.text
        module_id = module.json()["id"]
        data = f"cne;nom;prenom;email\n{key};Nom;Prenom;{key}@example.test\n".encode()
        upload = {"file": ("list.csv", data, "text/csv")}
        report = client.post(
            "/official-lists/import?dry_run=true", data={"module_id": module_id}, files=upload
        )
        assert report.status_code == 200, report.text
        report = client.post("/official-lists/import", data={"module_id": module_id}, files=upload)
        assert report.status_code == 201, report.text
        assert report.json()["created_students"] == 1
        with psycopg.connect(dsn) as db:
            saved = db.execute(
                "SELECT csv_content FROM students.official_list_imports WHERE module_id = %s", (module_id,)
            ).fetchone()
            assert saved == (data,)
            student_id = db.execute("SELECT id FROM students.students WHERE cne = %s", (key,)).fetchone()[0]
        response = client.post(
            f"/students/{student_id}/photos",
            files={
                "file": ("photo.jpg", b"\xff\xd8\xffpayload", "image/jpeg"),
            },
        )
        assert response.status_code == 403

        app.dependency_overrides[staff] = get_test_admin
        found = client.get("/students", params={"q": key, "size": 5})
        assert found.status_code == 200, found.text
        page = found.json()
        assert page["total"] == 1 and page["size"] == 5
        assert page["items"][0]["cne"] == key
        assert (page["items"][0]["has_consent"], page["items"][0]["photo_count"]) == (False, 0)

        # ABAC : l'enseignant du module ne voit l'étudiant qu'une fois inscrit
        app.dependency_overrides[staff] = get_test_teacher
        assert client.get("/students", params={"q": key}).json()["total"] == 0
        enrolled = client.post(f"/modules/{module_id}/enrollments", json={"student_ids": [str(student_id)]})
        assert enrolled.status_code == 201, enrolled.text
        assert client.get("/students", params={"q": key}).json()["total"] == 1
    finally:
        app.dependency_overrides.pop(admin)
        app.dependency_overrides.pop(staff, None)
