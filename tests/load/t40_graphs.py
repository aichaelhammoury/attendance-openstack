"""T40 (Sprint 08, E) — Graphiques d'un test de charge pour le rapport et les slides.

Entrées :
  - le CSV de k6 (k6 run --out csv=resultats/k6.csv ...) : utilisateurs virtuels et temps d'upload ;
  - le CSV de t40_metrics.py : pods de reconnaissance, CPU du HPA, lag Kafka.
Sortie : 3 images PNG + 1 image combinée, sur le même axe de temps (secondes depuis le début du test) :
  t40-<nom>-pods.png, t40-<nom>-lag.png, t40-<nom>-temps-reponse.png, t40-<nom>-combine.png

    pip install "matplotlib>=3.10"
    python tests/load/t40_graphs.py --k6 resultats/k6.csv --metriques resultats/metriques.csv \
        --nom montee --dossier docs/captures/t40

Les fichiers CSV bruts restent hors de Git (resultats/ est ignoré) : seuls les PNG vont dans docs/.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import pathlib
import sys
from collections import defaultdict

# --------------------------------------------------------------------------- analyse (testée en CI)


def percentile(values: list[float], p: float) -> float:
    """Percentile par interpolation linéaire (même définition que k6 et numpy par défaut)."""
    if not values:
        return math.nan
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def read_k6(text: str, bucket: int = 10) -> dict[str, list]:
    """CSV de k6 → séries par tranche de `bucket` secondes.

    Renvoie {"t": [...], "vus": [...], "p95_ms": [...], "med_ms": [...], "photos": [...], "erreurs": [...]}
    où t est le début de la tranche (horodatage Unix). Seules les lignes utiles sont lues : vus,
    t40_upload_ms, t40_photos_envoyees, t40_photos_refusees.
    """
    vus: dict[int, list[float]] = defaultdict(list)
    upload: dict[int, list[float]] = defaultdict(list)
    photos: dict[int, float] = defaultdict(float)
    errors: dict[int, float] = defaultdict(float)
    for r in csv.DictReader(io.StringIO(text)):
        name = r.get("metric_name")
        try:
            ts = int(float(r["timestamp"]))
            value = float(r["metric_value"])
        except (KeyError, TypeError, ValueError):
            continue
        b = ts - ts % bucket
        if name == "vus":
            vus[b].append(value)
        elif name == "t40_upload_ms":
            upload[b].append(value)
        elif name == "t40_photos_envoyees":
            photos[b] += value
        elif name == "t40_photos_refusees":
            errors[b] += value
    keys = sorted(set(vus) | set(upload) | set(photos) | set(errors))
    return {
        "t": keys,
        "vus": [max(vus[k]) if vus[k] else 0 for k in keys],
        "p95_ms": [percentile(upload[k], 95) for k in keys],
        "med_ms": [percentile(upload[k], 50) for k in keys],
        "photos": [photos[k] for k in keys],
        "erreurs": [errors[k] for k in keys],
    }


def _num(v: str) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return math.nan


def read_metrics(text: str) -> dict[str, list]:
    """CSV de t40_metrics.py → séries (valeurs manquantes = NaN, le graphe laisse un trou)."""
    rows = list(csv.DictReader(io.StringIO(text)))
    cols = ["pods_reco", "pods_reco_prets", "cpu_hpa_pct", "lag_photo_uploaded", "lag_photo_stored"]
    cols.append("lag_faces_recognized")
    out: dict[str, list] = {"t": [int(_num(r["unix"])) for r in rows]}
    for c in cols:
        out[c] = [_num(r.get(c, "")) for r in rows]
    return out


def summary(k6: dict, metrics: dict) -> dict[str, float]:
    """Chiffres clés pour le tableau du rapport."""
    lag = [v for v in metrics.get("lag_photo_stored", []) if not math.isnan(v)]
    pods = [v for v in metrics.get("pods_reco_prets", []) if not math.isnan(v)]
    p95 = [v for v in k6.get("p95_ms", []) if not math.isnan(v)]
    return {
        "vus_max": max(k6.get("vus") or [0]),
        "photos_envoyees": sum(k6.get("photos") or []),
        "photos_refusees": sum(k6.get("erreurs") or []),
        "p95_upload_ms_max": max(p95) if p95 else math.nan,
        "pods_min": min(pods) if pods else math.nan,
        "pods_max": max(pods) if pods else math.nan,
        "lag_photo_stored_max": max(lag) if lag else math.nan,
        "lag_photo_stored_fin": lag[-1] if lag else math.nan,
    }


# --------------------------------------------------------------------------- graphiques


def plot(k6: dict, metrics: dict, nom: str, dossier: pathlib.Path) -> list[pathlib.Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t0 = min([*k6["t"][:1], *metrics["t"][:1]] or [0])
    tk = [t - t0 for t in k6["t"]]
    tm = [t - t0 for t in metrics["t"]]
    dossier.mkdir(parents=True, exist_ok=True)

    def pods(ax):
        ax.step(tm, metrics["pods_reco"], where="post", label="pods demandés (HPA)", color="#4C72B0")
        ax.step(tm, metrics["pods_reco_prets"], where="post", label="pods prêts", color="#55A868")
        ax.set_ylabel("pods de reconnaissance")
        ax.set_ylim(0, 6)
        ax2 = ax.twinx()
        ax2.plot(tk, k6["vus"], color="#999999", linestyle="--", label="enseignants simulés (k6)")
        ax2.set_ylabel("enseignants simulés")
        lines = ax.get_legend_handles_labels()[0] + ax2.get_legend_handles_labels()[0]
        ax.legend(lines, [h.get_label() for h in lines], loc="upper left", fontsize=8)

    def lag(ax):
        ax.plot(tm, metrics["lag_photo_uploaded"], label="photo.uploaded (storage-worker)", color="#8172B3")
        ax.plot(tm, metrics["lag_photo_stored"], label="photo.stored (reconnaissance)", color="#C44E52")
        ax.plot(tm, metrics["lag_faces_recognized"], label="faces.recognized (attendance)", color="#CCB974")
        ax.set_ylabel("messages en attente (lag)")
        ax.legend(loc="upper left", fontsize=8)

    def latency(ax):
        ax.plot(tk, k6["p95_ms"], label="p95", color="#C44E52")
        ax.plot(tk, k6["med_ms"], label="médiane", color="#4C72B0")
        ax.set_ylabel("temps d'upload (ms)")
        ax.legend(loc="upper left", fontsize=8)

    produced = []
    for suffix, draw, title in (
        ("pods", pods, "Pods de reconnaissance et charge"),
        ("lag", lag, "Retard des consommateurs Kafka"),
        ("temps-reponse", latency, "Temps de réponse de l'upload (POST /photos)"),
    ):
        fig, ax = plt.subplots(figsize=(10, 4))
        draw(ax)
        ax.set_title(f"T40 · {nom} · {title}")
        ax.set_xlabel("secondes depuis le début du test")
        ax.grid(alpha=0.3)
        fig.tight_layout()
        out = dossier / f"t40-{nom}-{suffix}.png"
        fig.savefig(out, dpi=120)
        plt.close(fig)
        produced.append(out)

    fig, axes = plt.subplots(3, 1, figsize=(10, 10), sharex=True)
    for ax, draw in zip(axes, (pods, lag, latency), strict=True):
        draw(ax)
        ax.grid(alpha=0.3)
    axes[0].set_title(f"T40 · {nom}")
    axes[-1].set_xlabel("secondes depuis le début du test")
    fig.tight_layout()
    out = dossier / f"t40-{nom}-combine.png"
    fig.savefig(out, dpi=120)
    plt.close(fig)
    produced.append(out)
    return produced


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--k6", required=True, help="CSV produit par k6 --out csv=...")
    p.add_argument("--metriques", required=True, help="CSV produit par t40_metrics.py")
    p.add_argument("--nom", default="montee", help="nom du scénario (montee, rafale...)")
    p.add_argument("--dossier", default="docs/captures/t40")
    p.add_argument("--tranche", type=int, default=10, help="secondes par point pour les données k6")
    args = p.parse_args(argv)
    k6 = read_k6(pathlib.Path(args.k6).read_text(encoding="utf-8"), args.tranche)
    metrics = read_metrics(pathlib.Path(args.metriques).read_text(encoding="utf-8"))
    for key, value in summary(k6, metrics).items():
        print(f"{key:24} {value:g}")
    for path in plot(k6, metrics, args.nom, pathlib.Path(args.dossier)):
        print(f"→ {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
