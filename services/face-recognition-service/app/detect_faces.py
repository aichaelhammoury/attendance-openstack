"""Detect and align faces in group photos with the project's YuNet and SFace models."""

import os
from functools import lru_cache
from pathlib import Path
from threading import Lock

import cv2
import numpy as np

from .face_features import load_models

MODELS = Path(os.environ.get("FACE_MODELS_DIR") or Path(__file__).resolve().parents[3] / "data" / "models")
_MODEL_LOCK = Lock()


@lru_cache(maxsize=1)
def load_detection_models():
    return load_models(MODELS)


def detect_faces(image, min_face_size=20, confidence_threshold=0.6):
    """Return bbox (x, y, width, height), confidence and aligned_face per detection.

    Pass a nonempty uint8 BGR image, as returned by face_features.decode_image.
    Boxes use the original image's pixel coordinates. An image with no
    qualifying detections returns an empty list.
    """
    if (
        not isinstance(image, np.ndarray)
        or image.ndim != 3
        or image.shape[2] != 3
        or not image.size
        or image.dtype != np.uint8
    ):
        raise ValueError("Image attendue : tableau BGR uint8 non vide.")
    if not np.isfinite(min_face_size) or min_face_size <= 0:
        raise ValueError("min_face_size doit être strictement positif et fini.")
    if not 0 <= confidence_threshold <= 1:
        raise ValueError("confidence_threshold doit être compris entre 0 et 1.")

    # The detector's size and threshold are mutable across calls.
    with _MODEL_LOCK:
        try:
            detector, recognizer = load_detection_models()
            detector.setInputSize((image.shape[1], image.shape[0]))
            detector.setScoreThreshold(float(confidence_threshold))
            _, faces = detector.detect(image)
            if faces is None:
                return []

            results = []
            for face in faces:
                if not np.isfinite(face).all() or min(face[2], face[3]) < min_face_size:
                    continue
                results.append(
                    {
                        "bbox": tuple(float(value) for value in face[:4]),
                        "confidence": float(face[14]),
                        "aligned_face": recognizer.alignCrop(image, face),
                    }
                )
            return results
        except cv2.error as error:
            raise RuntimeError("OpenCV n’a pas pu charger les modèles ou traiter l’image.") from error
