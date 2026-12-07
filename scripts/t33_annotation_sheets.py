"""T33 : planches d'aide à l'annotation de la présence par séance (LN01 à LN05).

Pour chaque séance, toutes les photos sont analysées avec YuNet + SFace (seuils bas pour ne rien
manquer). Pour chacun des 27 étudiants, la planche montre son portrait de référence et les 3
visages de la séance qui lui ressemblent le plus, avec le score cosinus. L'annotatrice décide
ensuite elle-même, en regardant les photos, si l'étudiant est présent.

Sorties (dans data/t33/, ignoré par Git car ce sont des visages) :
- faces.npz : détections et vecteurs de toutes les photos, réutilisés par l'évaluation T33 ;
- planche_LNxx.jpg : une planche par séance ;
- verite_terrain.csv : une ligne par séance et étudiant, colonne `present` à remplir (1 ou 0) ;
  jamais réécrit s'il existe déjà.
Avec --jpeg2560, les photos sont d'abord transformées comme par la page d'upload et seul
faces_jpeg2560.npz est écrit.
"""

import argparse
import csv
import time
from pathlib import Path

import cv2
import numpy as np
from face_features import decode_image, load_models, normalize
from sync_reference_embeddings import prototype, reference_vector

ROOT = Path(__file__).resolve().parents[1]
SESSIONS = ROOT / "data/facer-classroom/data/sessions"
REFERENCES = ROOT / "data/t13/reference-photos"
OUT = ROOT / "data/t33"
THRESHOLD = 0.363  # réglage actuel de la ConfigMap, seulement pour la colonne `proposition`
TILE = 140


def references(models):
    vectors, portraits = {}, {}
    for directory in sorted(REFERENCES.iterdir()):
        if not directory.is_dir() or directory.name.startswith("V"):
            continue
        photos = sorted(p for p in directory.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg"})
        found = [v for p in photos if (v := reference_vector(p.read_bytes(), models, p.name)) is not None]
        if found:
            vectors[directory.name] = prototype(found)
            portraits[directory.name] = cv2.imread(str(photos[0]))
    return vectors, portraits


def as_uploaded(contents):
    """Reproduit services/web/src/upload/compress.ts : plus grand côté 2560 px, JPEG qualité 0.85."""
    image = decode_image(contents)
    scale = min(1.0, 2560 / max(image.shape[:2]))
    size = (round(image.shape[1] * scale), round(image.shape[0] * scale))
    resized = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


def detect_all(models, min_size, confidence, jpeg=False):
    detector, recognizer = models
    detector.setScoreThreshold(confidence)
    rows, crops = [], []
    for session in sorted(p for p in SESSIONS.iterdir() if p.is_dir()):
        for photo in sorted(session.glob("*.png")):
            contents = photo.read_bytes()
            if jpeg:
                contents = as_uploaded(contents)
            start = time.perf_counter()
            image = decode_image(contents)
            detector.setInputSize((image.shape[1], image.shape[0]))
            _, faces = detector.detect(image)
            for face in [] if faces is None else faces:
                if min(face[2], face[3]) < min_size:
                    continue
                aligned = recognizer.alignCrop(image, face)
                rows.append(
                    (session.name, photo.stem, *face[:4], face[14], normalize(recognizer.feature(aligned)))
                )
                crops.append(aligned)
            count = sum(r[1] == photo.stem for r in rows)
            print(
                f"{session.name}/{photo.name}: {len(contents) / 1e6:.1f} Mo, "
                f"{image.shape[1]}x{image.shape[0]}, "
                f"{count} visage(s), {time.perf_counter() - start:.1f} s"
            )
    return rows, crops


def label(image, text, color=(255, 255, 255)):
    image = cv2.resize(image, (TILE, TILE))
    cv2.rectangle(image, (0, TILE - 22), (TILE, TILE), (0, 0, 0), -1)
    cv2.putText(image, text, (4, TILE - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-size", type=float, default=16)
    parser.add_argument("--confidence", type=float, default=0.5)
    parser.add_argument(
        "--jpeg2560", action="store_true", help="photos telles que la page d'upload les envoie"
    )
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    models = load_models(ROOT / "data/models")
    vectors, portraits = references(models)
    students = sorted(vectors)
    rows, crops = detect_all(models, args.min_size, args.confidence, args.jpeg2560)
    np.savez_compressed(
        OUT / ("faces_jpeg2560.npz" if args.jpeg2560 else "faces.npz"),
        session=np.array([r[0] for r in rows]),
        photo=np.array([r[1] for r in rows]),
        box=np.array([r[2:6] for r in rows], dtype=np.float32),
        confidence=np.array([r[6] for r in rows], dtype=np.float32),
        vector=np.stack([r[7] for r in rows]),
        students=np.array(students),
        references=np.stack([vectors[s] for s in students]),
    )
    if args.jpeg2560:  # comparaison seulement : planches et vérité terrain restent celles des PNG
        return
    scores = np.stack([r[7] for r in rows]) @ np.stack([vectors[s] for s in students]).T

    table = []
    for session in sorted({r[0] for r in rows}):
        index = [i for i, r in enumerate(rows) if r[0] == session]
        lines = []
        for j, student in sorted(enumerate(students), key=lambda js: -scores[index, js[0]].max()):
            best = sorted(index, key=lambda i: -scores[i, j])[:3]
            top = float(scores[best[0], j])
            proposal = "P" if top >= THRESHOLD else "A"
            table.append(
                {
                    "session": session,
                    "student": student,
                    "meilleur_score": f"{top:.3f}",
                    "photo": rows[best[0]][1],
                    "proposition": proposal,
                    "present": "",
                }
            )
            color = (0, 200, 0) if proposal == "P" else (0, 0, 255)
            tiles = [label(portraits[student].copy(), f"{student} {proposal}", color)]
            tiles += [label(crops[i].copy(), f"{rows[i][1][4:]} {scores[i, j]:.2f}") for i in best]
            lines.append(np.hstack(tiles))
        cv2.imwrite(str(OUT / f"planche_{session}.jpg"), np.vstack(lines), [cv2.IMWRITE_JPEG_QUALITY, 88])
        print(f"planche_{session}.jpg : {len(index)} visages, {len(students)} étudiants")

    truth = OUT / "verite_terrain.csv"
    if truth.exists():  # ne jamais écraser une annotation déjà faite
        print(f"{truth} existe déjà : non modifié")
        return
    with truth.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(table[0]))
        writer.writeheader()
        writer.writerows(table)


if __name__ == "__main__":
    main()
