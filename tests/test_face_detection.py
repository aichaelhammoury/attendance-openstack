"""Run the first T23 smoke test on LN03/IMG_9560.png and save its local preview."""

import argparse
import math
import os
from pathlib import Path
import sys

import cv2


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from detect_faces import detect_faces
from face_features import decode_image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true", help="Ouvrir l’aperçu dans Windows.")
    args = parser.parse_args()
    source = ROOT / "data/facer-classroom/data/sessions/LN03/IMG_9560.png"
    output = ROOT / "results/sprint05/LN03/IMG_9560_annotated.png"
    image = decode_image(source.read_bytes())
    detections = detect_faces(image)
    preview = image.copy()
    if not detections:
        raise RuntimeError("Aucune détection sur la photo de test LN03.")

    scale = max(0.6, image.shape[1] / 2800)
    thickness = max(2, round(scale * 2))
    color = (90, 245, 130)
    for index, result in enumerate(detections, 1):
        x, y, width, height = result["bbox"]
        score = result["confidence"]
        if not (0.6 <= score <= 1 and min(width, height) >= 20
                and result["aligned_face"].shape == (112, 112, 3)):
            raise RuntimeError("Détection ou forme du recadrage inattendue.")
        left, top = max(0, math.floor(x)), max(0, math.floor(y))
        right = min(image.shape[1] - 1, math.ceil(x + width))
        bottom = min(image.shape[0] - 1, math.ceil(y + height))
        cv2.rectangle(preview, (left, top), (right, bottom), color, thickness)
        label = f"#{index:02d}  {score:.2f}"
        (text_width, text_height), baseline = cv2.getTextSize(
            label, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness
        )
        text_x = max(0, min(left, image.shape[1] - text_width - 8))
        text_y = max(text_height + 4, top - baseline - 4)
        cv2.rectangle(preview, (text_x, text_y - text_height - 4),
                      (text_x + text_width + 8, text_y + baseline), (24, 24, 24), -1)
        cv2.putText(preview, label, (text_x + 4, text_y), cv2.FONT_HERSHEY_SIMPLEX,
                    scale, color, thickness, cv2.LINE_AA)

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(cv2.imencode(".png", preview)[1].tobytes())
    print(f"LN03/IMG_9560.png : {len(detections)} detections, avant verification manuelle.")
    print(f"Apercu : {output.relative_to(ROOT).as_posix()}")
    if args.show:
        os.startfile(output)


if __name__ == "__main__":
    main()
