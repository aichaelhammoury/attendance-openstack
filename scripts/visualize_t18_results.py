"""Generate private T18 figures from the existing local reference portraits."""

import argparse
from collections import Counter
from datetime import date
import itertools
from pathlib import Path
import sys

try:
    import cv2
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    import numpy as np
except ImportError as error:
    sys.exit(f"Dépendance indisponible : {error.name}. Utiliser l'environnement T18 avec Matplotlib.")

from face_features import decode_image, load_models
from sync_reference_embeddings import MODELS, MODEL_VERSION, prototype, reference_vector


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "reports/sprint-04/visualizations"
MODEL_FILES = ("face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx")
FILENAMES = (
    "01_yunet_detection.png", "02_sface_alignment.png", "03_embedding_heatmap.png",
    "04_embedding_aggregation.png", "05_cosine_similarity_matrix.png",
    "06_similarity_distributions.png", "07_t18_dashboard.png",
)
HISTORICAL = ("89", "32", "128", "0,6676", "0,0885")
SWIFT_HISTORY = "Réussi sur Swift DevStack et PostgreSQL de test isolé"
WATCH_HISTORY = "Réussi : ajout du 3ᵉ portrait, un seul agrégat mis à jour"
INK, MUTED, BLUE, ORANGE = "#16283c", "#456078", "#146c9b", "#b94b23"


def portraits(data, models):
    if not data.is_dir():
        raise ValueError("Dossier de portraits introuvable. Vérifier --data.")
    groups, samples = {}, []
    shapes = Counter()
    for index, folder in enumerate(sorted(path for path in data.iterdir() if path.is_dir()), 1):
        person = f"P{index:02d}"
        files = sorted(path for path in folder.iterdir()
                       if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg"})
        for number, photo in enumerate(files, 1):
            label = f"{person} · photo {number}"
            try:
                contents = photo.read_bytes()
                image = decode_image(contents)
            except (OSError, ValueError, cv2.error):
                shapes["illisible"] += 1
                samples.append((label, None, 0, False))
                continue
            detector = models[0]
            detector.setInputSize((image.shape[1], image.shape[0]))
            _, faces = detector.detect(image)
            count = 0 if faces is None else len(faces)
            shapes[count] += 1
            vector = reference_vector(contents, models, label) if count == 1 else None
            if vector is not None:
                groups.setdefault(person, []).append(vector)
            samples.append((label, photo, count, vector is not None))
    if not samples:
        raise ValueError("Aucun portrait trouvé dans les sous-dossiers.")
    if len(groups) < 2 or not any(len(vectors) > 1 for vectors in groups.values()):
        raise ValueError("Il faut deux personnes et au moins une paire intra-personne valide.")
    return groups, samples, shapes


def sample_examples(samples, limit, include_failures=False):
    failed = [sample for sample in samples if sample[2] == 0 or not sample[3]]
    selected = failed[:limit - 1] if include_failures else []
    seen = {sample[0].split()[0] for sample in selected}
    for sample in samples:
        person = sample[0].split()[0]
        if len(selected) == limit:
            break
        if sample[3] and person not in seen:
            selected.append(sample)
            seen.add(person)
    return selected


def draw_image(axis, image):
    axis.imshow(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    axis.set_axis_off()


def locate(sample, detector):
    try:
        image = decode_image(sample[1].read_bytes())
    except (OSError, ValueError, cv2.error):
        raise ValueError(f"Lecture impossible pendant le rendu : {sample[0]}") from None
    detector.setInputSize((image.shape[1], image.shape[0]))
    _, faces = detector.detect(image)
    return image, [] if faces is None else faces


def detection(samples, shapes, detector):
    examples = sample_examples(samples, 6, include_failures=True)
    fig, axes = plt.subplots(2, 3, figsize=(12, 8), layout="constrained")
    fig.suptitle(f"01  Détection YuNet · {shapes[0]} photo(s) sans visage sur {len(samples)} portraits",
                 fontweight="bold")
    for axis in axes.flat:
        axis.set_axis_off()
    for axis, sample in zip(axes.flat, examples):
        label, path, count, _ = sample
        axis.set_title(f"{label}  |  {count} visage(s)" if path else f"{label}  |  illisible")
        if path is None:
            continue
        image, faces = locate(sample, detector)
        draw_image(axis, image)
        for face in faces:
            x, y, width, height = face[:4]
            axis.add_patch(Rectangle((x, y), width, height, fill=False, ec="#42efc0", lw=2))
            landmarks = face[4:14].reshape(5, 2)
            axis.scatter(*landmarks.T, c="#ffcb64", edgecolors=INK, linewidths=0.55, s=22)
        if not count:
            axis.text(.5, .07, "Aucun visage", transform=axis.transAxes, ha="center",
                      color="white", bbox={"facecolor": INK, "edgecolor": "none"})
    return fig


def alignment(samples, models):
    examples = sample_examples(samples, 3)
    detector, recognizer = models
    fig, axes = plt.subplots(len(examples), 3, figsize=(11, 2.8 * len(examples) + 1),
                             squeeze=False, layout="constrained")
    fig.suptitle("02  Alignement SFace · le recadrage aligné est l’entrée de feature()",
                 fontweight="bold")
    for row, sample in zip(axes, examples):
        image, faces = locate(sample, detector)
        face = faces[0]
        x, y, width, height = face[:4]
        left, top = max(0, int(x)), max(0, int(y))
        right = min(image.shape[1], int(np.ceil(x + width)))
        bottom = min(image.shape[0], int(np.ceil(y + height)))
        aligned = recognizer.alignCrop(image, face)
        draw_image(row[0], image)
        row[0].add_patch(Rectangle((x, y), width, height, fill=False, ec="#42efc0", lw=2))
        draw_image(row[1], image[top:bottom, left:right])
        draw_image(row[2], aligned)
        row[0].set_title(f"{sample[0]} · original")
        row[1].set_title("Recadrage YuNet")
        row[2].set_title(f"Aligné · {aligned.shape[1]} × {aligned.shape[0]} px")
    return fig


def embedding_heatmap(ids, vectors):
    fig, axis = plt.subplots(figsize=(12, 9), layout="constrained")
    limit = np.abs(vectors).max()
    image = axis.imshow(vectors, cmap="RdBu_r", vmin=-limit, vmax=limit, aspect="auto")
    axis.set(yticks=np.arange(len(ids)), yticklabels=ids, xlabel=f"Dimension SFace (1–{vectors.shape[1]})",
             title=f"03  Embeddings de référence · {len(ids)} personnes, norme L2 ≈ 1")
    axis.set_xticks(np.arange(0, vectors.shape[1], 16), np.arange(1, vectors.shape[1] + 1, 16))
    fig.colorbar(image, ax=axis, label="Valeur normalisée de la composante", shrink=.82)
    return fig


def aggregation(groups, prototypes):
    examples = [(key, vectors) for key, vectors in groups.items() if len(vectors) > 1][:3]
    means = [np.mean(vectors, axis=0) for _, vectors in examples]
    limit = max(np.abs(v).max() for key, vectors in examples for v in [*vectors, prototypes[key]])
    fig, axes = plt.subplots(len(examples), 1, figsize=(12, 2.3 * len(examples) + 1),
                             squeeze=False, layout="constrained")
    fig.suptitle("04  Agrégation · moyenne des portraits puis renormalisation L2", fontweight="bold")
    for axis, (key, vectors), mean in zip(axes.flat, examples, means):
        rows = np.vstack([*vectors, mean, prototypes[key]])
        image = axis.imshow(rows, aspect="auto", cmap="RdBu_r", vmin=-limit, vmax=limit)
        labels = [f"Portrait {i}" for i in range(1, len(vectors) + 1)]
        labels += [f"Moyenne  ‖v‖={np.linalg.norm(mean):.3f}", "Moyenne normalisée  ‖v‖≈1"]
        axis.set(yticks=np.arange(len(rows)), yticklabels=labels, title=key, xlabel="Dimension SFace")
        axis.axhline(len(vectors) - .5, color=INK, linewidth=1)
    fig.colorbar(image, ax=list(axes.flat), label="Valeur de la composante", shrink=.8)
    return fig


def cosine_matrix(ids, vectors):
    fig, axis = plt.subplots(figsize=(10, 9), layout="constrained")
    cosine = np.clip(vectors @ vectors.T, -1, 1)
    image = axis.imshow(cosine, cmap="RdBu_r", vmin=-1, vmax=1, interpolation="nearest")
    ticks = np.arange(len(ids))
    axis.set(yticks=ticks, yticklabels=ids, title="05  Similarité cosinus entre agrégats étudiants")
    axis.set_xticks(ticks, ids, rotation=90)
    axis.tick_params(labelsize=7)
    fig.colorbar(image, ax=axis, label="Cosinus (−1 à +1)", shrink=.78)
    return fig


def pair_scores(groups):
    intra = [float(a @ b) for vectors in groups.values() for a, b in itertools.combinations(vectors, 2)]
    inter = [float(a @ b) for first, second in itertools.combinations(groups.values(), 2)
             for a in first for b in second]
    return np.asarray(intra), np.asarray(inter)


def metrics(values):
    return len(values), np.mean(values), np.median(values), np.min(values), np.max(values), np.std(values)


def number(value):
    return f"{value:.4f}".replace("-", "−").replace(".", ",")


def distributions(intra, inter, overlap):
    fig, axes = plt.subplots(1, 2, sharey=True, figsize=(13, 5.5), layout="constrained")
    fig.suptitle("06  Similarités entre portraits · histogrammes de densité", fontweight="bold")
    edges = np.linspace(-1, 1, 51)
    for axis, values, label, color in zip(axes, (intra, inter), ("Intra-personne", "Inter-personnes"), (BLUE, ORANGE)):
        n, mean, median, low, high, deviation = metrics(values)
        axis.hist(values, bins=edges, density=True, color=color, alpha=.82)
        axis.axvline(mean, color=INK, ls="--", lw=1.5, label=f"Moyenne {number(mean)}")
        if overlap[0] <= overlap[1]:
            axis.axvspan(*overlap, color="#7556a8", alpha=.2, label="Plages observées communes")
        axis.set(xlim=(max(-1, min(intra.min(), inter.min()) - .06),
                       min(1, max(intra.max(), inter.max()) + .06)),
                 title=f"{label} · {n:,} paires".replace(",", " "), xlabel="Similarité cosinus")
        axis.text(.02, .96, f"Médiane {number(median)}\nMin {number(low)}   Max {number(high)}\nÉcart-type {number(deviation)}",
                  transform=axis.transAxes, va="top", fontsize=9,
                  bbox={"facecolor": "white", "alpha": .9, "edgecolor": "none"})
        axis.legend(fontsize=8, loc="upper right")
    axes[0].set_ylabel("Densité")
    return fig


def dashboard(current):
    fig, axis = plt.subplots(figsize=(13, 6))
    axis.set_axis_off()
    fig.text(.055, .88, "T18  |  Embeddings de référence", fontsize=27, fontweight="bold", color=INK)
    fig.text(.057, .815, "YuNet + SFace  ·  Sprint 04", fontsize=13, color=MUTED)
    names = ("Portraits traités", "Personnes", "Dimensions", "Cosinus intra", "Cosinus inter")
    for i, (title, value, historical) in enumerate(zip(names, current, HISTORICAL)):
        x = .055 + i * .18
        fig.add_artist(Rectangle((x, .49), .17, .24, transform=fig.transFigure,
                                 facecolor="#e8f1f7", edgecolor="none"))
        fig.text(x + .012, .674, title, fontsize=11, color=MUTED)
        fig.text(x + .012, .584, value, fontsize=23, fontweight="bold", color=BLUE)
        fig.text(x + .012, .521, f"Historique  {historical}", fontsize=9, color=MUTED)
    fig.text(.057, .405, "Tests d’intégration historiques · non relancés pour les figures",
             color=INK, fontsize=13, fontweight="bold")
    fig.text(.057, .322, f"Swift → pgvector   |   {SWIFT_HISTORY}", color=INK, fontsize=11)
    fig.text(.057, .253, f"Synchronisation --watch   |   {WATCH_HISTORY}", color=INK, fontsize=11)
    fig.text(.057, .115, f"Mesures recalculées sur les portraits locaux · {date.today().isoformat()}",
             color=MUTED, fontsize=10)
    return fig


def write_report(current, intra, inter, overlap, shapes, valid):
    rows = []
    for label, values in (("Intra-personne", intra), ("Inter-personnes", inter)):
        n, *values = metrics(values)
        rows.append(f"| {label} | {n} | " + " | ".join(number(value) for value in values) + " |")
    matches = tuple(current[3:]) == HISTORICAL[3:]
    overlap_text = (f"{number(overlap[0])} à {number(overlap[1])}" if overlap[0] <= overlap[1]
                    else "aucun chevauchement des plages observées")
    figures = "\n".join(f"- [{name}]({name})" for name in FILENAMES)
    (OUTPUT / "visualization_report.md").write_text(f"""# T18 · Analyse des embeddings de référence

Exécution du {date.today().isoformat()}. Les sept figures sont réservées à un usage local. Les figures 01 et 02 contiennent des portraits et les figures 03 à 06 représentent des données dérivées des visages. Les codes P01, P02, etc. sont attribués par ordre des dossiers et ne publient ni leur nom ni leur UUID.

## Audit et données utilisées

- Sources de calcul : portraits locaux de référence T13, soit **{current[0]} fichiers** et **{current[1]} personnes avec un vecteur utilisable**. Les photos de séance ne sont pas utilisées. Aucun portrait, vecteur ou score n'est synthétique.
- Code examiné : `scripts/sync_reference_embeddings.py` pilote T18, avec le prétraitement de `scripts/face_features.py`. Le générateur importe le chargeur, le calcul d'embedding et l'agrégation existants.
- Modèles existants : `{MODEL_FILES[0]}` et `{MODEL_FILES[1]}`. Pipeline `{MODEL_VERSION}`, OpenCV {cv2.__version__}, Matplotlib {matplotlib.__version__}. Les versions et licences sont documentées dans `docs/t18-embeddings.md`.
- Le schéma GitHub T12 (`infra/db/migrations/V1__schema.sql`) relie les références Swift aux étudiants via `faces.reference_photos`. Il stocke l'agrégat dans `faces.embeddings.vector` de type pgvector `vector(128)` avec son UUID étudiant et sa version de modèle. Aucun accès Swift ni aucune connexion PostgreSQL n'est utilisé pour cette génération.

## Méthode

YuNet fournit une boîte et cinq points par visage. Les portraits avec exactement un visage sont alignés avec `alignCrop()`, puis passés à `feature()`. Le vecteur est normalisé en L2. Pour chaque personne, T18 moyenne ses vecteurs, puis normalise la moyenne. La matrice compare ces moyennes. Les histogrammes comparent les vecteurs de photos par produit scalaire, chaque paire distincte étant comptée une seule fois. L'écart-type est descriptif, avec un diviseur égal au nombre de paires.

## Résultats de cette exécution

**{valid}/{current[0]} vecteurs de portrait exploitables**, **{current[1]} agrégats** de **{current[2]} dimensions**. YuNet a observé {shapes[0]} portrait(s) sans visage, {shapes[1]} avec un visage et {sum(count for key, count in shapes.items() if isinstance(key, int) and key > 1)} avec plusieurs visages. Fichiers illisibles : {shapes['illisible']}.

| Comparaisons | Paires | Moyenne | Médiane | Minimum | Maximum | Écart-type |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
{chr(10).join(rows)}

Les moyennes historiques **0,6676** et **0,0885** sont {'reproduites à quatre décimales' if matches else 'différentes à quatre décimales'}. Le recouvrement des plages observées est **{overlap_text}**. Cette plage n'est pas un seuil de décision.

## Limites

Les paires partagent des images et ne sont donc pas des observations indépendantes. Les personnes qui ont plusieurs portraits contribuent davantage au calcul. Les contrôles couvrent les portraits disponibles, sans annotation manuelle des boîtes, ni mesure de précision ou de rappel sur des photos de classe. L'écart moyen entre les distributions montre une séparation sur ce lot, avec des cas qui se chevauchent. Les résultats historiques d'intégration Swift → pgvector et de `--watch` sont repris de la note T18 et ne sont pas de nouveaux tests.

## Fichiers produits

{figures}

Fichiers impossibles à produire : aucun.
""", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data/t13/reference-photos")
    parser.add_argument("--models", type=Path, default=MODELS)
    args = parser.parse_args()
    try:
        for filename in MODEL_FILES:
            if not (args.models / filename).is_file():
                raise ValueError(f"Modèle ONNX manquant : {filename}")
        models = load_models(args.models)
        groups, samples, shapes = portraits(args.data, models)
        ids = list(groups)
        prototypes = {key: prototype(vectors) for key, vectors in groups.items()}
        vectors = np.stack(list(prototypes.values()))
        intra, inter = pair_scores(groups)
        overlap = max(intra.min(), inter.min()), min(intra.max(), inter.max())
        current = (str(len(samples)), str(len(ids)), str(vectors.shape[1]),
                   number(intra.mean()), number(inter.mean()))
        figures = (
            (detection, (samples, shapes, models[0])),
            (alignment, (samples, models)),
            (embedding_heatmap, (ids, vectors)),
            (aggregation, (groups, prototypes)),
            (cosine_matrix, (ids, vectors)),
            (distributions, (intra, inter, overlap)),
            (dashboard, (current,)),
        )
        OUTPUT.mkdir(parents=True, exist_ok=True)
        plt.rcParams.update({"figure.facecolor": "#f6f9fc", "axes.titlecolor": INK,
                             "text.color": INK, "axes.labelcolor": INK, "font.size": 10})
        for filename, (builder, arguments) in zip(FILENAMES, figures):
            figure = builder(*arguments)
            figure.savefig(OUTPUT / filename, dpi=170, metadata={"Title": filename})
            plt.close(figure)
            print((OUTPUT / filename).relative_to(ROOT).as_posix())
        write_report(current, intra, inter, overlap, shapes, sum(map(len, groups.values())))
        print((OUTPUT / "visualization_report.md").relative_to(ROOT).as_posix())
        print(f"{current[0]} portraits, {current[1]} personnes, {current[2]} dimensions ; "
              f"cosinus moyen intra {current[3]}, inter {current[4]}.")
    except cv2.error:
        parser.exit(1, "Erreur T18 : OpenCV n’a pas pu charger les modèles ou traiter un portrait.\n")
    except (ValueError, OSError) as error:
        parser.exit(1, f"Erreur T18 : {error.strerror if isinstance(error, OSError) else error}\n")


if __name__ == "__main__":
    main()
