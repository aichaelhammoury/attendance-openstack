from unittest.mock import Mock
from uuid import uuid4

import numpy as np
import pytest

from app import recognition
from app.worker import Settings

CLUSTER = {  # ConfigMap + Secret de T30
    "KAFKA_BOOTSTRAP": "attendance-kafka-bootstrap.kafka.svc:9092",
    "DATABASE_URL": "postgresql://face_recognition:x@postgres:5432/attendance",
    "OS_AUTH_URL": "http://keystone/identity",
    "OS_USERNAME": "svc-recognition",
    "OS_PASSWORD": "x",
    "KAFKA_GROUP_ID": "face-recognition-service",
    "KAFKA_TOPIC_IN": "photo.stored",
    "KAFKA_TOPIC_OUT": "faces.recognized",
    "FACE_SIMILARITY_THRESHOLD": "0.363",
}


def test_cluster_configmap_names():
    s = Settings.from_env(CLUSTER)
    assert s.bootstrap == CLUSTER["KAFKA_BOOTSTRAP"]
    assert s.database == CLUSTER["DATABASE_URL"]
    assert s.cloud is None  # openstack.connect() lit les variables OS_*
    assert (s.threshold, s.min_size, s.detection_threshold) == (0.363, 20, 0.6)
    assert (s.group_id, s.topic_in, s.topic_out) == (
        "face-recognition-service",
        "photo.stored",
        "faces.recognized",
    )


def test_local_aliases_use_clouds_yaml_profile():
    s = Settings.from_env(
        {
            "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
            "ATTENDANCE_DATABASE_URL": "postgresql://local",
            "FACE_SIMILARITY_THRESHOLD": "0.4",
        }
    )
    assert (s.bootstrap, s.database, s.cloud) == ("localhost:9092", "postgresql://local", "attendance-swift")


def test_threshold_is_required_and_bounded():
    env = dict(CLUSTER)
    del env["FACE_SIMILARITY_THRESHOLD"]
    with pytest.raises(KeyError):
        Settings.from_env(env)
    with pytest.raises(ValueError):
        Settings.from_env(CLUSTER | {"FACE_SIMILARITY_THRESHOLD": "1.5"})


def test_nearest_student_only_searches_consenting_candidates():
    db = Mock()
    candidates = [uuid4()]
    recognition.nearest_student(db, np.ones(128, dtype=np.float32), candidates)
    sql, params = db.execute.call_args.args
    assert "faces.consents" in sql and "revoked_at IS NULL" in sql
    assert params[:2] == (candidates, recognition.MODEL_VERSION)


def test_no_candidate_skips_database():
    db = Mock()
    assert recognition.nearest_student(db, np.ones(128, dtype=np.float32), []) is None
    db.execute.assert_not_called()


def test_large_photo_is_reduced_to_2560_before_detection(monkeypatch):
    seen = []
    monkeypatch.setattr(recognition, "detect_faces", lambda image, *args: seen.append(image.shape) or [])
    recognition.analyze_image(np.zeros((4032, 3024, 3), np.uint8), [], Mock(), 0.363, 20, 0.6)
    recognition.analyze_image(np.zeros((1000, 800, 3), np.uint8), [], Mock(), 0.363, 20, 0.6)
    assert seen == [(2560, 1920, 3), (1000, 800, 3)]  # proportions gardées, petite photo inchangée
