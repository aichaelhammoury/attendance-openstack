import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4, uuid5

import numpy as np

from app import recognition


class RecognitionTests(unittest.TestCase):
    def test_parse_event_limits_candidates(self):
        event_id, session, photo, student = (uuid4() for _ in range(4))
        event = {
            "event_id": str(event_id),
            "event_type": "photo.stored",
            "version": 1,
            "data": {
                "session_id": str(session),
                "photo_id": str(photo),
                "swift_container": "class-photos",
                "object_name": "LN03/photo.png",
                "candidate_student_ids": [str(student)],
            },
        }
        assert recognition.parse_event(event) == (event_id, session, photo, "LN03/photo.png", [student])
        event["data"]["swift_container"] = "reference-photos"
        with self.assertRaises(ValueError):
            recognition.parse_event(event)

    def test_matching_deduplicates_and_counts_unknown(self):
        student = uuid4()
        faces = [{"aligned_face": object()} for _ in range(3)]
        model = SimpleNamespace(feature=lambda _: np.ones((1, 128), dtype=np.float32))
        near = Mock(side_effect=[(student, 0.64), (student, 0.9), (student, 0.2)])
        with (
            patch.object(recognition, "detect_faces", return_value=faces),
            patch.object(recognition, "load_detection_models", return_value=(None, model)),
            patch.object(recognition, "nearest_student", near),
        ):
            assert recognition.analyze_image(
                np.zeros((10, 10, 3), np.uint8), [student], None, 0.5, 20, 0.6
            ) == (
                3,
                [{"student_id": str(student), "score": 0.9}],
                1,
            )
        assert all(call.args[2] == [student] for call in near.call_args_list)

    def test_invalid_image_emits_terminal_failure(self):
        event, session, photo = (uuid4() for _ in range(3))
        swift = Mock()
        swift.download_object.return_value = b"invalid"
        result = recognition.recognition_event(
            None, swift, (event, session, photo, "broken.png", []), 0.5, 20, 0.6
        )
        assert result["event_id"] == str(uuid5(event, "faces.recognized"))
        assert result["data"]["status"] == "FAILED"
        assert result["data"]["error_code"] == "INVALID_IMAGE"
        assert result["data"]["recognized"] == []

    def test_publish_failure_leaves_source_event_unmarked(self):
        db = Mock()
        db.transaction.return_value = nullcontext()
        db.execute.return_value.fetchone.return_value = None
        swift = Mock()
        swift.download_object.return_value = b"invalid"
        publish = Mock(side_effect=RuntimeError("Broker unavailable"))
        with self.assertRaisesRegex(RuntimeError, "Broker unavailable"):
            recognition.process_event(
                db, swift, (uuid4(), uuid4(), uuid4(), "broken.png", []), publish, 0.5, 20, 0.6
            )
        assert not any(
            "INSERT INTO faces.processed_events" in call.args[0] for call in db.execute.call_args_list
        )

    def test_processed_event_is_not_published_again(self):
        db = Mock()
        db.transaction.return_value = nullcontext()
        db.execute.return_value.fetchone.return_value = (1,)
        swift, publish = Mock(), Mock()
        recognition.process_event(
            db, swift, (uuid4(), uuid4(), uuid4(), "photo.png", []), publish, 0.5, 20, 0.6
        )
        swift.download_object.assert_not_called()
        publish.assert_not_called()
