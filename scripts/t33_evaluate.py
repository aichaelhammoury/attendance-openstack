"""T33 : précision et rappel de la présence par séance, pour plusieurs réglages du service.

Reprend la logique de recognition.analyze_image : chaque visage détecté (confiance YuNet >= c,
côté >= FACE_MIN_SIZE) est attribué à l'étudiant candidat le plus proche (cosinus SFace) et compte
comme reconnu si le score atteint le seuil ; sinon il est inconnu. Un étudiant est présent dans la
séance s'il est reconnu sur au moins une photo (union des photos, comme T32).

Entrées : data/t33/faces.npz (t33_annotation_sheets.py) et data/t33/verite_terrain.csv (annoté à la
main). Sortie : results/sprint07/t33_grille_<faces>.csv et un résumé à l'écran. Le réglage est choisi sur
LN01–LN03 puis vérifié sur LN04–LN05, qui n'ont pas servi au choix.
"""

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/t33"
OUT = ROOT / "results/sprint07"
TUNING, CHECK = ("LN01", "LN02", "LN03"), ("LN04", "LN05")


def load(name="faces"):
    faces = np.load(DATA / f"{name}.npz")
    truth = defaultdict(set)
    with (DATA / "verite_terrain.csv").open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["present"] == "1":
                truth[row["session"]].add(row["student"])
    return faces, truth


def predict(faces, confidence, threshold, min_size):
    """Retourne {session: {photo: {student: score}}} et le nombre d'inconnus et de doublons par photo."""
    scores = faces["vector"] @ faces["references"].T
    best = scores.argmax(axis=1)
    keep = (faces["confidence"] >= confidence) & (faces["box"][:, 2:].min(axis=1) >= min_size)
    result = defaultdict(lambda: defaultdict(dict))
    unknown, duplicates = defaultdict(int), defaultdict(int)
    for i in np.flatnonzero(keep):
        key = (str(faces["session"][i]), str(faces["photo"][i]))
        score = float(scores[i, best[i]])
        if score < threshold:
            unknown[key] += 1
            continue
        student = str(faces["students"][best[i]])
        found = result[key[0]][key[1]]
        duplicates[key] += student in found
        found[student] = max(found.get(student, -1.0), score)
    return result, unknown, duplicates


def metrics(predicted, truth, sessions):
    tp = fp = fn = 0
    errors = []
    for session in sessions:
        seen = set().union(*predicted.get(session, {}).values()) if predicted.get(session) else set()
        tp += len(seen & truth[session])
        fp += len(seen - truth[session])
        fn += len(truth[session] - seen)
        errors += [f"{session} FP {s}" for s in sorted(seen - truth[session])]
        errors += [f"{session} FN {s}" for s in sorted(truth[session] - seen)]
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    return tp, fp, fn, precision, recall, errors


def photo_recall(predicted, truth, sessions):
    """Rappel moyen avec une seule photo par séance (cas de la démo : un seul envoi)."""
    values = [len(set(found) & truth[s]) / len(truth[s]) for s in sessions for found in predicted[s].values()]
    return float(np.mean(values)) if values else 0.0


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--min-size", type=float, default=20)
    parser.add_argument("--faces", default="faces", help="faces (PNG d'origine) ou faces_jpeg2560")
    args = parser.parse_args()
    faces, truth = load(args.faces)
    OUT.mkdir(parents=True, exist_ok=True)

    grid = []
    for confidence in (0.5, 0.6, 0.7, 0.75, 0.8):
        for threshold in sorted({*np.round(np.arange(0.20, 0.651, 0.01), 2).tolist(), 0.363}):
            predicted, unknown, duplicates = predict(faces, confidence, threshold, args.min_size)
            row = {"confiance": confidence, "seuil": float(threshold)}
            for name, sessions in (("reglage", TUNING), ("controle", CHECK), ("total", TUNING + CHECK)):
                tp, fp, fn, precision, recall, _ = metrics(predicted, truth, sessions)
                row |= {
                    f"{name}_vp": tp,
                    f"{name}_fp": fp,
                    f"{name}_fn": fn,
                    f"{name}_precision": round(precision, 4),
                    f"{name}_rappel": round(recall, 4),
                }
            row["rappel_1_photo"] = round(photo_recall(predicted, truth, TUNING + CHECK), 4)
            row["inconnus"] = sum(unknown.values())
            row["doublons"] = sum(duplicates.values())
            grid.append(row)

    with (OUT / f"t33_grille_{args.faces}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(grid[0]))
        writer.writeheader()
        writer.writerows(grid)

    # Choix sur LN01–LN03, à la confiance actuelle (0.6) : plage de seuils sans aucune erreur, puis
    # le seuil de la grille le plus proche du milieu de cette plage (marge égale des deux côtés).
    perfect = [r["seuil"] for r in grid if r["confiance"] == 0.6 and r["reglage_fp"] == r["reglage_fn"] == 0]
    middle = (min(perfect) + max(perfect)) / 2
    print(f"LN01–LN03, confiance 0.6 : aucune erreur de {min(perfect)} à {max(perfect)}, milieu {middle:.3f}")
    choice = min((r for r in grid if r["confiance"] == 0.6), key=lambda r: abs(r["seuil"] - middle))
    current = next(r for r in grid if r["confiance"] == 0.6 and r["seuil"] == 0.363)
    for label, row in (("actuel (0.6 / 0.363)", current), ("milieu de plage", choice)):
        print(f"{label}: confiance {row['confiance']}, seuil {row['seuil']}")
        for name in ("reglage", "controle", "total"):
            print(
                f"  {name:8} VP={row[f'{name}_vp']:3} FP={row[f'{name}_fp']} FN={row[f'{name}_fn']} "
                f"précision={row[f'{name}_precision']:.3f} rappel={row[f'{name}_rappel']:.3f}"
            )
        print(
            f"  rappel avec 1 photo={row['rappel_1_photo']:.3f} inconnus={row['inconnus']} "
            f"doublons={row['doublons']}"
        )
        predicted, _, _ = predict(faces, row["confiance"], row["seuil"], args.min_size)
        print("  erreurs:", ", ".join(metrics(predicted, truth, TUNING + CHECK)[5]) or "aucune")


if __name__ == "__main__":
    main()
