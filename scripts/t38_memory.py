"""T38 : pic mémoire et temps par photo du traitement de reconnaissance, en PNG d'origine ou en JPEG 2560 px.

Même chemin que le worker T28 (decode_image -> detect_faces -> SFace), sans Kafka ni PostgreSQL.
Lancer une fois par format : le pic mémoire d'un processus ne redescend jamais, donc on ne mélange pas.

    python scripts/t38_memory.py --format jpeg2560
    python scripts/t38_memory.py --format png         # avant T38 : PNG analysé en pleine résolution
    python scripts/t38_memory.py --format png-worker  # après T38 : PNG réduit à 2560 px par le worker
"""

import argparse
import os
import sys
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/face-recognition-service"))
os.environ.setdefault("FACE_MODELS_DIR", str(ROOT / "data/models"))

from app.detect_faces import detect_faces, load_detection_models  # noqa: E402
from app.face_features import decode_image, normalize  # noqa: E402
from app.recognition import limit_size  # noqa: E402
from t33_annotation_sheets import as_uploaded  # noqa: E402


def peak_mib():
    info = psutil.Process().memory_info()
    return getattr(info, "peak_wset", info.rss) / 2**20  # Windows : pic ; ailleurs : RSS courant


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--format", choices=("png", "png-worker", "jpeg2560"), required=True)
    args = parser.parse_args()

    start = peak_mib()
    recognizer = load_detection_models()[1]
    print(f"processus Python seul : {start:.0f} Mio ; modèles chargés : {peak_mib():.0f} Mio")

    durations = []
    for photo in sorted((ROOT / "data/facer-classroom/data/sessions").glob("LN0*/*.png")):
        contents = photo.read_bytes()
        if args.format == "jpeg2560":
            contents = as_uploaded(contents)
        began = time.perf_counter()
        image = decode_image(contents)
        if args.format == "png-worker":  # PNG reçu, réduit par le worker (T38) avant l'analyse
            image = limit_size(image)
        faces = detect_faces(image, 20, 0.6)
        for face in faces:
            normalize(recognizer.feature(face["aligned_face"]))
        durations.append(time.perf_counter() - began)
        print(
            f"{photo.parent.name}/{photo.name}: {len(contents) / 1e6:.1f} Mo, {len(faces)} visages, "
            f"{durations[-1]:.2f} s, pic {peak_mib():.0f} Mio"
        )
    print(
        f"{args.format} : {len(durations)} photos, {min(durations):.2f} à {max(durations):.2f} s "
        f"(moyenne {sum(durations) / len(durations):.2f} s), pic mémoire {peak_mib():.0f} Mio"
    )


if __name__ == "__main__":
    main()
