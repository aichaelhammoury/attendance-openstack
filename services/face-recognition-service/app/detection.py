"""YuNet face detection and SFace landmark alignment."""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock

import cv2
import numpy as np

_model_lock = Lock()


@dataclass(frozen=True)
class Face:
    box: tuple[int, int, int, int]
    crop: np.ndarray
    confidence: float
    sharpness: float


@lru_cache(maxsize=4)
def _models(directory: str, confidence: float):
    root = Path(directory)
    return (
        cv2.FaceDetectorYN.create(
            str(root / "face_detection_yunet_2023mar.onnx"), "", (320, 320), confidence, 0.3, 5000
        ),
        cv2.FaceRecognizerSF.create(str(root / "face_recognition_sface_2021dec.onnx"), ""),
    )


def detect_faces(image, *, model_dir=None, confidence=0.55, min_size=16, min_sharpness=0.0):
    """Return boxes (x, y, width, height) and aligned BGR crops."""
    if image is None or image.ndim != 3 or image.shape[2] != 3 or not image.size:
        raise ValueError("Expected a nonempty BGR image")
    if not 0 < confidence <= 1 or min_size < 1 or min_sharpness < 0:
        raise ValueError("Invalid detection thresholds")

    model_dir = str(model_dir or os.getenv("FACE_MODELS_DIR", "data/models"))
    height, width = image.shape[:2]
    scale = min(2.0, 2400 / max(width, height))
    scaled = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    faces = []
    with _model_lock:
        detector, recognizer = _models(model_dir, confidence)
        detector.setInputSize((scaled.shape[1], scaled.shape[0]))
        _, rows = detector.detect(scaled)
        for row in rows if rows is not None else ():
            landmarks = row.copy()
            landmarks[:14] /= scale
            x, y, w, h = landmarks[:4]
            x1, y1 = max(0, round(x)), max(0, round(y))
            x2, y2 = min(width, round(x + w)), min(height, round(y + h))
            if min(x2 - x1, y2 - y1) < min_size:
                continue
            crop = recognizer.alignCrop(image, landmarks)
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            if sharpness >= min_sharpness:
                faces.append(Face((x1, y1, x2 - x1, y2 - y1), crop, float(row[-1]), sharpness))
    return faces


def embedding(face: Face, *, model_dir=None):
    directory = str(model_dir or os.getenv("FACE_MODELS_DIR", "data/models"))
    with _model_lock:
        _, recognizer = _models(directory, 0.55)
        vector = recognizer.feature(face.crop).flatten()
    norm = np.linalg.norm(vector)
    if not np.isfinite(norm) or norm == 0:
        raise ValueError("Invalid embedding")
    return vector / norm
