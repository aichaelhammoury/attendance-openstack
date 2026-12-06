import uuid

from fastapi.testclient import TestClient

from app.guard import Principal
from app.main import app, current_user

client = TestClient(app)
URL = "/api/attendance/sessions"


def _body(start: str, end: str) -> dict:
    return {"module_id": str(uuid.uuid4()), "date": "2026-12-07", "start_time": start, "end_time": end}


def test_sessions_require_token():
    assert client.get(URL, params={"module_id": str(uuid.uuid4())}).status_code == 401


def test_student_cannot_create_session():
    app.dependency_overrides[current_user] = lambda: Principal("u1", None, "s@x.ma", ["student"])
    try:
        body = {
            "module_id": str(uuid.uuid4()),
            "date": "2026-12-07",
            "start_time": "08:00",
            "end_time": "10:00",
        }
        assert client.post(URL, json=body).status_code == 403
    finally:
        app.dependency_overrides.pop(current_user)


def test_end_before_start_is_rejected():
    app.dependency_overrides[current_user] = lambda: Principal("t1", None, "t@x.ma", ["teacher"])
    try:
        body = {
            "module_id": str(uuid.uuid4()),
            "date": "2026-12-07",
            "start_time": "10:00",
            "end_time": "08:00",
        }
        assert client.post(URL, json=body).status_code == 422
    finally:
        app.dependency_overrides.pop(current_user)
