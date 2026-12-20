"""Process one photo.stored event according to the T04 Kafka contract."""

from datetime import UTC, datetime
from time import monotonic
from uuid import UUID, uuid5

import cv2
from keystoneauth1.exceptions import ClientException
from openstack.exceptions import SDKException
from requests.exceptions import RequestException

from .detect_faces import detect_faces, load_detection_models
from .face_features import decode_image, normalize

SERVICE = "face-recognition-service"
MODEL_VERSION = "yunet-2023mar+sface-2021dec"
# T38 : comme la page d'upload (services/web/src/upload/compress.ts), le plus grand côté est ramené à
# 2560 px avant l'analyse. Pic mémoire ~520 Mio au lieu de ~1,1 Gio pour un PNG 3024 × 4032, aucune
# présence perdue sur les 5 séances (T33), et la mémoire du pod reste bornée quelle que soit la photo.
MAX_SIDE = 2560


def limit_size(image, max_side=MAX_SIDE):
    scale = max_side / max(image.shape[:2])
    if scale >= 1:
        return image
    size = (round(image.shape[1] * scale), round(image.shape[0] * scale))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def parse_event(event):
    if event.get("event_type") != "photo.stored" or event.get("version") != 1:
        raise ValueError("Unsupported event type/version")
    data = event["data"]
    candidates = data["candidate_student_ids"]
    if not isinstance(candidates, list):
        raise ValueError("Invalid candidate list")
    if (
        data["swift_container"] != "class-photos"
        or not isinstance(data["object_name"], str)
        or not data["object_name"]
    ):
        raise ValueError("Invalid Swift reference")
    return (
        UUID(event["event_id"]),
        UUID(data["session_id"]),
        UUID(data["photo_id"]),
        data["object_name"],
        [UUID(item) for item in candidates],
    )


def nearest_student(db, vector, candidates):
    if not candidates:
        return None
    literal = "[" + ",".join(map(str, vector.tolist())) + "]"
    return db.execute(
        """
        WITH eligible AS MATERIALIZED (
            -- Only enrolled candidates with an active consent (RGPD, T42); MATERIALIZED keeps
            -- the HNSW index from filtering the nearest rows away after the search.
            SELECT e.student_id, e.vector
            FROM faces.embeddings e
            WHERE e.student_id = ANY(%s::uuid[]) AND e.reference_photo_id IS NULL
              AND e.model_version = %s
              AND EXISTS (SELECT 1 FROM faces.consents c
                          WHERE c.student_id = e.student_id AND c.revoked_at IS NULL)
        )
        SELECT student_id, 1 - (vector <=> %s::vector) AS score
        FROM eligible
        ORDER BY score DESC NULLS LAST, student_id
        LIMIT 1
        """,
        (candidates, MODEL_VERSION, literal),
    ).fetchone()


def analyze_image(image, candidates, db, threshold, min_size, detection_threshold):
    faces = detect_faces(limit_size(image), min_size, detection_threshold)
    if not faces:
        return 0, [], 0
    recognizer = load_detection_models()[1]
    unknown = 0
    best = {}
    for face in faces:
        vector = normalize(recognizer.feature(face["aligned_face"]))
        match = nearest_student(db, vector, candidates)
        if match is None or match[1] is None or not match[1] >= threshold:
            unknown += 1
            continue
        student, confidence = match
        confidence = max(-1.0, min(1.0, float(confidence)))
        best[student] = max(best.get(student, -1.0), confidence)
    return (
        len(faces),
        [{"student_id": str(student), "score": score} for student, score in sorted(best.items())],
        unknown,
    )


def recognition_event(db, swift, parsed, threshold, min_size, detection_threshold):
    event_id, session, photo, name, candidates = parsed
    started = monotonic()
    detected, recognized, unknown = 0, [], 0
    error = None
    for attempt in range(2):
        try:
            contents = swift.download_object(name, container="class-photos")
            break
        except (SDKException, ClientException, RequestException) as failure:
            if attempt == 1 or getattr(failure, "status_code", None) in (401, 403, 404):
                error = "SWIFT_READ_ERROR"
                break
    if error is None:
        try:
            image = decode_image(contents)
        except (ValueError, cv2.error):
            error = "INVALID_IMAGE"
    if error is None:
        try:
            detected, recognized, unknown = analyze_image(
                image, candidates, db, threshold, min_size, detection_threshold
            )
            if not detected:
                error = "NO_FACE_DETECTED"
        except (cv2.error, RuntimeError, ValueError):
            error = "MODEL_ERROR"

    data = {
        "session_id": str(session),
        "photo_id": str(photo),
        "status": "FAILED" if error else "COMPLETED",
        "model_version": MODEL_VERSION,
        "threshold": threshold,
        "faces_detected": detected,
        "recognized": recognized,
        "unknown_faces": unknown,
        "processing_ms": int((monotonic() - started) * 1000),
    }
    if error:
        data["error_code"] = error
    return {
        "event_id": str(uuid5(event_id, "faces.recognized")),
        "event_type": "faces.recognized",
        "version": 1,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": SERVICE,
        "data": data,
    }


def process_event(db, swift, parsed, publish, threshold, min_size, detection_threshold):
    """Acknowledge processing only after Kafka confirms publication."""
    event_id, session, photo, *_ = parsed
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(event_id),))
        if db.execute("SELECT 1 FROM faces.processed_events WHERE event_id = %s", (event_id,)).fetchone():
            return
        output = recognition_event(db, swift, parsed, threshold, min_size, detection_threshold)
        data = output["data"]
        db.execute(
            """
            INSERT INTO faces.recognition_jobs
              (session_id, photo_id, status, error_code, model_version, threshold,
               faces_detected, unknown_faces, processing_ms, finished_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (photo_id) DO UPDATE SET
                status = excluded.status, error_code = excluded.error_code,
                model_version = excluded.model_version, threshold = excluded.threshold,
                faces_detected = excluded.faces_detected, unknown_faces = excluded.unknown_faces,
                processing_ms = excluded.processing_ms, finished_at = excluded.finished_at
            """,
            (
                session,
                photo,
                data["status"],
                data.get("error_code"),
                MODEL_VERSION,
                threshold,
                data["faces_detected"],
                data["unknown_faces"],
                data["processing_ms"],
            ),
        )
        publish(output)
        db.execute(
            "INSERT INTO faces.processed_events (event_id, event_type) VALUES (%s, 'photo.stored')",
            (event_id,),
        )
