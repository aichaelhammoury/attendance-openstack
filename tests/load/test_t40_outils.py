"""Tests sans cluster des outils de T40 : lecture des sorties Kafka, Kubernetes et k6."""

import json
import math

from t40_graphs import percentile, read_k6, read_metrics, summary
from t40_metrics import COLONNES, parse_consumer_groups, parse_deployment, parse_hpa_cpu, row

KAFKA = """
GROUP                    TOPIC         PARTITION CURRENT-OFFSET LOG-END-OFFSET LAG CONSUMER-ID HOST CLIENT-ID
face-recognition-service photo.stored  0         10             14             4   c1          /h1  c1
face-recognition-service photo.stored  1         8              8              0   c2          /h2  c2
face-recognition-service photo.stored  2         -              3              -   -           -    -

Consumer group 'storage-worker' has no active members.

GROUP          TOPIC          PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG  CONSUMER-ID  HOST  CLIENT-ID
storage-worker photo.uploaded 0          5               7               2    -            -     -
"""


def test_lag_somme_des_partitions_et_partition_jamais_lue():
    lags = parse_consumer_groups(KAFKA)
    # 4 + 0 + 3 (partition jamais consommée : tout le log est en retard)
    assert lags[("face-recognition-service", "photo.stored")] == 7
    assert lags[("storage-worker", "photo.uploaded")] == 2


def test_lag_sortie_vide():
    assert parse_consumer_groups("") == {}


def test_deployment_et_hpa():
    d = json.dumps({"spec": {"replicas": 3}, "status": {"readyReplicas": 2}})
    assert parse_deployment(d) == (3, 2)
    assert parse_deployment(json.dumps({"spec": {"replicas": 1}, "status": {}})) == (1, 0)
    hpa = {
        "status": {
            "currentMetrics": [
                {"type": "Resource", "resource": {"name": "cpu", "current": {"averageUtilization": 85}}}
            ]
        }
    }
    assert parse_hpa_cpu(json.dumps(hpa)) == 85
    assert parse_hpa_cpu(json.dumps({"status": {}})) is None


def test_ligne_csv_complete_meme_sans_kafka():
    r = row(1_700_000_000, (2, 2), None, None)
    assert list(r) == COLONNES
    assert r["pods_reco"] == 2 and r["cpu_hpa_pct"] == "" and r["lag_photo_stored"] == ""


def test_percentile():
    assert percentile([1, 2, 3, 4, 5], 50) == 3
    assert percentile([10, 20], 95) == 19.5
    assert math.isnan(percentile([], 95))


K6 = """metric_name,timestamp,metric_value,check,error,expected_response,method,scenario,status,url
vus,1000,1,,,,,montee,,
t40_upload_ms,1001,100,,,,,montee,,
t40_upload_ms,1005,300,,,,,montee,,
t40_photos_envoyees,1005,1,,,,,montee,,
vus,1010,4,,,,,montee,,
t40_upload_ms,1012,200,,,,,montee,,
t40_photos_refusees,1013,1,,,,,montee,,
http_req_duration,1013,999,,,,POST,montee,202,https://x
"""

METRIQUES = (
    ",".join(COLONNES)
    + """
10:00:00,1000,1,1,20,0,0,0
10:00:05,1005,3,1,95,4,12,0
10:00:10,1010,3,3,60,0,,0
"""
)


def test_k6_par_tranches():
    k6 = read_k6(K6, bucket=10)
    assert k6["t"] == [1000, 1010]
    assert k6["vus"] == [1, 4]
    assert k6["p95_ms"][0] == 290  # 100 et 300 : interpolation à 95 %
    assert k6["photos"] == [1, 0] and k6["erreurs"] == [0, 1]


def test_resume():
    s = summary(read_k6(K6), read_metrics(METRIQUES))
    assert s["vus_max"] == 4 and s["photos_envoyees"] == 1 and s["photos_refusees"] == 1
    assert s["pods_min"] == 1 and s["pods_max"] == 3
    assert s["lag_photo_stored_max"] == 12 and s["lag_photo_stored_fin"] == 12  # valeur vide ignorée
