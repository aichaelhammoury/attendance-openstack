from uuid import uuid4

from fastapi.testclient import TestClient

from app.guard import Principal
from app.main import app
from app.uploads import teacher

client = TestClient(app)


def test_upload_requires_token():
    result = client.post(f"/sessions/{uuid4()}/photos", files={"file": ("image.jpg", b"fake", "image/jpeg")})
    assert result.status_code == 401


def test_upload_checks_signature_before_publishing():
    app.dependency_overrides[teacher] = lambda: Principal("teacher", None, None, ["teacher"])
    try:
        result = client.post(
            f"/sessions/{uuid4()}/photos", files={"file": ("image.jpg", b"fake", "image/jpeg")}
        )
        assert result.status_code == 415
    finally:
        app.dependency_overrides.pop(teacher)
