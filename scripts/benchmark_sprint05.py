"""Evaluate all group images listed in the existing T08 manifest."""

import argparse
import csv
import sys
from pathlib import Path

from run_yunet_sface import read_image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "face-recognition-service"))
from app.detection import detect_faces  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("models", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--confidence", type=float, default=0.55)
    parser.add_argument("--min-size", type=int, default=16)
    parser.add_argument("--min-sharpness", type=float, default=0)
    args = parser.parse_args()
    with args.manifest.open(encoding="utf-8-sig", newline="") as file:
        photos = [row for row in csv.DictReader(file) if row["type"] == "session"]
    if not photos:
        parser.error("Le manifeste ne contient aucune photo de groupe.")
    writer = csv.writer(sys.stdout)
    writer.writerow(["photo", "attendus", "detectes", "deficit_minimum"])
    total_expected = total_detected = total_deficit = 0
    for row in photos:
        expected = len({person.strip() for person in row["present"].split(";") if person.strip()})
        count = len(detect_faces(
            read_image(args.dataset / row["path"]), model_dir=args.models,
            confidence=args.confidence, min_size=args.min_size, min_sharpness=args.min_sharpness,
        ))
        deficit = max(0, expected - count)
        writer.writerow([row["path"], expected, count, deficit])
        total_expected += expected
        total_detected += count
        total_deficit += deficit
    writer.writerow(["TOTAL", total_expected, total_detected, total_deficit])


if __name__ == "__main__":
    main()
