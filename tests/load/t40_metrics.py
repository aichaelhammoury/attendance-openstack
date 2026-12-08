"""T40 (Sprint 08, E) — Relevé des métriques du cluster pendant un test de charge.

Toutes les INTERVALLE secondes, une ligne CSV avec :
  - le nombre de pods de reconnaissance (demandés et prêts) : effet du HPA de T38 ;
  - l'utilisation CPU mesurée par le HPA (% de la requête), si le HPA existe ;
  - le retard (lag) des groupes de consommateurs Kafka, topic par topic : effet de T39.

À lancer AVANT k6 et à arrêter (Ctrl+C) quelques minutes après sa fin, pour voir la file se vider
et les pods redescendre. Seule dépendance : kubectl configuré sur le cluster (aucun paquet Python).

    python tests/load/t40_metrics.py --sortie resultats/metriques.csv

Le relevé ne modifie rien sur le cluster : uniquement des « get » et kafka-consumer-groups --describe.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import pathlib
import subprocess
import sys
import time

# Topics suivis : (groupe de consommateurs, topic) → colonne du CSV
LAGS = {
    ("storage-worker", "photo.uploaded"): "lag_photo_uploaded",
    ("face-recognition-service", "photo.stored"): "lag_photo_stored",
    ("attendance-service", "faces.recognized"): "lag_faces_recognized",
}
COLONNES = [
    "horodatage",
    "unix",
    "pods_reco",
    "pods_reco_prets",
    "cpu_hpa_pct",
    *LAGS.values(),
]


# --------------------------------------------------------------------------- analyse (testée en CI)


def parse_consumer_groups(text: str) -> dict[tuple[str, str], int]:
    """Sortie de kafka-consumer-groups.sh --describe → {(groupe, topic): lag total}.

    Lignes « GROUP TOPIC PARTITION CURRENT-OFFSET LOG-END-OFFSET LAG ... » ; un lag « - » (partition
    jamais consommée) compte pour LOG-END-OFFSET si celui-ci est un nombre, sinon 0. Les en-têtes,
    lignes vides et messages (« Consumer group ... has no active members ») sont ignorés.
    """
    lags: dict[tuple[str, str], int] = {}
    for line in text.splitlines():
        cols = line.split()
        if len(cols) < 6 or cols[0] == "GROUP" or not cols[2].isdigit():
            continue
        group, topic, _, _, end, lag = cols[:6]
        if lag.isdigit():
            value = int(lag)
        elif end.isdigit():
            value = int(end)
        else:
            value = 0
        lags[(group, topic)] = lags.get((group, topic), 0) + value
    return lags


def parse_deployment(text: str) -> tuple[int, int]:
    """JSON d'un Deployment → (réplicas demandés par le HPA, réplicas prêts)."""
    d = json.loads(text)
    return int(d.get("spec", {}).get("replicas") or 0), int(d.get("status", {}).get("readyReplicas") or 0)


def parse_hpa_cpu(text: str) -> int | None:
    """JSON d'un HorizontalPodAutoscaler (autoscaling/v2) → utilisation CPU moyenne en %, ou None."""
    hpa = json.loads(text)
    for m in hpa.get("status", {}).get("currentMetrics") or []:
        res = m.get("resource") or {}
        if res.get("name") == "cpu":
            value = (res.get("current") or {}).get("averageUtilization")
            return int(value) if value is not None else None
    return None


def row(now: float, deploy: tuple[int, int] | None, cpu: int | None, lags: dict | None) -> dict:
    out = {
        "horodatage": dt.datetime.fromtimestamp(now).strftime("%H:%M:%S"),
        "unix": f"{now:.0f}",
        "pods_reco": deploy[0] if deploy else "",
        "pods_reco_prets": deploy[1] if deploy else "",
        "cpu_hpa_pct": "" if cpu is None else cpu,
    }
    for key, col in LAGS.items():
        out[col] = "" if lags is None else lags.get(key, "")
    return out


# --------------------------------------------------------------------------- relevé sur le cluster


def kubectl(*args: str, timeout: float = 20) -> str | None:
    try:
        res = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"  kubectl {' '.join(args[:3])} : {exc}", file=sys.stderr)
        return None
    if res.returncode != 0:
        print(f"  kubectl {' '.join(args[:3])} : {res.stderr.strip()[:200]}", file=sys.stderr)
        return None
    return res.stdout


def sample(args) -> dict:
    now = time.time()
    out = kubectl("-n", args.namespace, "get", "deploy", args.deployment, "-o", "json")
    deploy = parse_deployment(out) if out else None
    out = kubectl("-n", args.namespace, "get", "hpa", args.hpa, "-o", "json")
    cpu = parse_hpa_cpu(out) if out else None
    # Un seul exec pour tous les groupes : --all-groups (moins de charge sur le broker)
    out = kubectl(
        "-n",
        args.kafka_namespace,
        "exec",
        args.kafka_pod,
        "--",
        "/opt/kafka/bin/kafka-consumer-groups.sh",
        "--bootstrap-server",
        "localhost:9092",
        "--describe",
        "--all-groups",
        timeout=40,
    )
    lags = parse_consumer_groups(out) if out is not None else None
    return row(now, deploy, cpu, lags)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sortie", default="resultats/metriques.csv", help="fichier CSV produit")
    p.add_argument("--intervalle", type=float, default=5, help="secondes entre deux relevés")
    p.add_argument("--duree", type=float, default=0, help="arrêt automatique après N secondes (0 = Ctrl+C)")
    p.add_argument("--namespace", default="attendance")
    p.add_argument("--deployment", default="face-recognition-service")
    p.add_argument("--hpa", default="face-recognition-service", help="nom du HPA de T38")
    p.add_argument("--kafka-namespace", default="kafka")
    p.add_argument("--kafka-pod", default="attendance-dual-role-0", help="un broker Strimzi (T14)")
    args = p.parse_args(argv)

    path = pathlib.Path(args.sortie)
    path.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLONNES)
        writer.writeheader()
        print(f"Relevé toutes les {args.intervalle:.0f} s dans {path} (Ctrl+C pour arrêter)")
        try:
            while not args.duree or time.monotonic() - start < args.duree:
                t0 = time.monotonic()
                r = sample(args)
                writer.writerow(r)
                f.flush()
                print(
                    f"{r['horodatage']}  pods {r['pods_reco_prets']}/{r['pods_reco']}  "
                    f"cpu {r['cpu_hpa_pct']}%  "
                    f"lag uploaded={r['lag_photo_uploaded']} stored={r['lag_photo_stored']} "
                    f"recognized={r['lag_faces_recognized']}",
                    flush=True,
                )
                time.sleep(max(0.0, args.intervalle - (time.monotonic() - t0)))
        except KeyboardInterrupt:
            print("\nArrêt du relevé.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
