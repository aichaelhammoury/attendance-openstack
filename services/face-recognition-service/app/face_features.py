"""Shared YuNet and SFace preprocessing for portraits and session images."""

import cv2
import numpy as np


def decode_image(contents):
    image = cv2.imdecode(np.frombuffer(contents, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Image illisible")
    return image


def normalize(vector):
    vector = np.asarray(vector, dtype=np.float32).flatten()
    norm = np.linalg.norm(vector)
    if not vector.size or not np.isfinite(norm) or norm <= 0:
        raise ValueError("Vecteur facial vide, nul ou non fini")
    return vector / norm


def load_models(models):
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    detector = cv2.FaceDetectorYN.create(
        str(models / "face_detection_yunet_2023mar.onnx"),
        "",
        (320, 320),
        0.6,
        0.3,
        5000,
        cv2.dnn.DNN_BACKEND_OPENCV,
        cv2.dnn.DNN_TARGET_CPU,
    )
    recognizer = cv2.FaceRecognizerSF.create(
        str(models / "face_recognition_sface_2021dec.onnx"),
        "",
        cv2.dnn.DNN_BACKEND_OPENCV,
        cv2.dnn.DNN_TARGET_CPU,
    )
    return detector, recognizer


def embeddings(image, detector, recognizer):
    height, width = image.shape[:2]
    detector.setInputSize((width, height))
    _, faces = detector.detect(image)
    if faces is None:
        return []
    # Each YuNet row contains the box and all five landmarks expected by alignCrop.
    return [normalize(recognizer.feature(recognizer.alignCrop(image, face))) for face in faces]
