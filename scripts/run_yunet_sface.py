"""Benchmark CPU local de la présence par séance."""

import argparse
import csv
import json
import os
import platform
import statistics
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
import psutil


from face_features import decode_image, embeddings, load_models


def read_image(path):
    return decode_image(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("models", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--threshold", type=float, default=0.363)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if args.runs < 1 or not -1 <= args.threshold <= 1:
        parser.error("--runs doit être positif et --threshold dans [-1, 1]")

    with args.manifest.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != ["type", "person", "path", "present"]:
            parser.error("En-tête CSV attendu : type,person,path,present")
        rows = list(reader)
    roster = {}
    sessions = []
    for row in rows:
        if row["type"] == "reference":
            person = row["person"].strip()
            if not person or person in roster:
                parser.error("Une référence par personne, avec un identifiant unique.")
            roster[person] = row["path"]
        elif row["type"] == "session":
            present = {value.strip() for value in row["present"].split(";") if value.strip()}
            sessions.append((row["path"], present))
        else:
            parser.error("Le type doit être reference ou session.")
    if not roster or len(set(roster.values())) != len(roster) or not sessions:
        parser.error("Le manifeste doit contenir des portraits distincts et au moins une séance.")
    if any(not present <= roster.keys() for _, present in sessions):
        parser.error("Un identifiant présent manque dans les références.")
    if set(roster.values()) & {path for path, _ in sessions}:
        parser.error("Les références et les photos de séance doivent être distinctes.")

    detector, recognizer = load_models(args.models)
    people = list(roster)
    references = []
    for path in roster.values():
        vectors = embeddings(read_image(args.dataset / path), detector, recognizer)
        if len(vectors) != 1:
            parser.error(f"La référence {path} doit donner exactement un visage.")
        references.append(vectors[0])
    gallery = np.stack(references)

    times = []
    results = []
    tp = fp = fn = 0
    for path, expected in sessions:
        image = read_image(args.dataset / path)
        embeddings(image, detector, recognizer)
        for _ in range(args.runs):
            start = perf_counter()
            recognized = set()
            vectors = embeddings(image, detector, recognizer)
            for vector in vectors:
                scores = gallery @ vector
                index = int(scores.argmax())
                if scores[index] >= args.threshold:
                    recognized.add(people[index])
            times.append((perf_counter() - start) * 1000)
        tp += len(expected & recognized)
        fp += len(recognized - expected)
        fn += len(expected - recognized)
        results.append({
            "photo": path,
            "visages_detectes": len(vectors),
            "p_attendus": len(expected),
            "p_corrects": len(expected & recognized),
            "faux_presents": len(recognized - expected),
            "faux_absents": len(expected - recognized),
            "comparaison": [
                {
                    "etudiant": person,
                    "attendu": "P" if person in expected else "A",
                    "predit": "P" if person in recognized else "A",
                    "resultat": (
                        "Faux présent" if person in recognized - expected
                        else "Faux absent" if person in expected - recognized
                        else "Correct"
                    ),
                }
                for person in sorted(roster)
            ],
        })

    memory = psutil.Process().memory_info()
    if hasattr(memory, "peak_wset"):
        peak_bytes = memory.peak_wset
    else:
        import resource

        peak_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if platform.system() == "Linux":
            peak_bytes *= 1024
    print(json.dumps({
        "opencv": cv2.__version__,
        "plateforme": platform.platform(),
        "cpu": os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor(),
        "seuil_cosinus": args.threshold,
        "seuil_detection": 0.6,
        "threads_opencv": cv2.getNumThreads(),
        "repetitions_par_photo": args.runs,
        "mediane_ms_par_photo": round(statistics.median(times), 2),
        "pic_ram_processus_mio": round(peak_bytes / 1024**2, 2),
        "precision_presence": tp / (tp + fp) if tp + fp else None,
        "rappel_presence": tp / (tp + fn) if tp + fn else None,
        "seances": results,
    }, indent=2))


if __name__ == "__main__":
    main()
