#!/usr/bin/env bash
# T37 — Test de bascule (failover) : on tue le primaire pendant des écritures continues, puis on mesure
# la coupure et on vérifie qu'aucune écriture confirmée n'est perdue.
# N'écrit que dans le schéma t37_bascule, supprimé à la fin. Les données de l'application ne bougent pas.
#   bash infra/db/ha/t37-bascule.sh | tee docs/captures/sprint08/t37-bascule.txt
set -euo pipefail
NS="${NS:-attendance}"; CLUSTER="${CLUSTER:-postgres-ha}"; POD=t37-bascule
k() { kubectl -n "$NS" "$@"; }
primary() { k get cluster "$CLUSTER" -o jsonpath='{.status.currentPrimary}'; }
ready() { k get cluster "$CLUSTER" -o jsonpath='{.status.readyInstances}'; }
psql_pod() { k exec -i "$POD" -- psql -XqAt -v ON_ERROR_STOP=1 "$@"; }

[ "$(ready)" = 2 ] || { echo "il faut 2 instances prêtes avant le test" >&2; exit 1; }
cleanup() {
  k exec "$POD" -- psql -Xq -c 'DROP SCHEMA IF EXISTS t37_bascule CASCADE' >/dev/null 2>&1 || true
  k delete pod "$POD" --wait=false >/dev/null 2>&1 || true
}
trap cleanup EXIT

kubectl apply -f - >/dev/null <<YAML
apiVersion: v1
kind: Pod
metadata: {name: $POD, namespace: $NS}
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: psql
      image: pgvector/pgvector:0.8.7-pg17
      command: ["sleep", "1800"]
      env:
        - {name: PGHOST, value: $CLUSTER-rw}
        - {name: PGDATABASE, value: attendance}
        - {name: PGUSER, value: attendance}
        - {name: PGCONNECT_TIMEOUT, value: "2"}
        - {name: PGPASSWORD, valueFrom: {secretKeyRef: {name: postgres-secrets, key: POSTGRES_PASSWORD}}}
      securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: ["ALL"]}}
      resources: {requests: {cpu: 20m, memory: 32Mi}, limits: {cpu: 500m, memory: 128Mi}}
YAML
k wait --for=condition=Ready "pod/$POD" --timeout=120s >/dev/null
psql_pod -c 'DROP SCHEMA IF EXISTS t37_bascule CASCADE' -c 'CREATE SCHEMA t37_bascule' \
  -c 'CREATE TABLE t37_bascule.ecritures (n int PRIMARY KEY)' 2>/dev/null

# Écrit 1, 2, 3… ; ne note « n heure » qu'APRÈS la confirmation de PostgreSQL. S'arrête avec /tmp/stop.
k exec "$POD" -- bash -c 'n=0; while [ ! -e /tmp/stop ]; do n=$((n+1));
  if timeout 5 psql -Xq -c "INSERT INTO t37_bascule.ecritures VALUES ($n)" 2>/dev/null; then echo "$n $(date +%s%3N)"; fi
  sleep 0.1; done' > /tmp/t37-confirmees.txt &
writer=$!
sleep 10
old=$(primary); echo "$(date -u +%T) primaire : $old ; arrêt brutal pendant les écritures"
k delete pod "$old" --grace-period=0 --force >/dev/null 2>&1
for _ in $(seq 1 120); do new=$(primary); [ "$new" != "$old" ] && break; sleep 1; done
[ "$new" != "$old" ] || { echo "ÉCHEC : pas de bascule après 120 s"; exit 1; }
echo "$(date -u +%T) nouveau primaire : $new"
sleep 15; k exec "$POD" -- touch /tmp/stop; wait "$writer"

psql_pod -c 'SELECT n FROM t37_bascule.ecritures' | sort > /tmp/t37-base.txt
lost=$(cut -d' ' -f1 /tmp/t37-confirmees.txt | sort | comm -23 - /tmp/t37-base.txt | wc -l)
confirmed=$(wc -l < /tmp/t37-confirmees.txt)
gap=$(awk 'NR>1 && $2-p>m {m=$2-p} {p=$2} END {printf "%.1f", m/1000}' /tmp/t37-confirmees.txt)
echo "écritures confirmées : $confirmed ; perdues : $lost ; coupure la plus longue : $gap s"
for _ in $(seq 1 60); do [ "$(ready)" = 2 ] && break; sleep 5; done
echo "$(date -u +%T) instances prêtes : $(ready)/2 (l'ancien primaire revient comme réplica)"
[ "$lost" -eq 0 ] && [ "$(ready)" = 2 ] && echo "RÉUSSI" || { echo "ÉCHEC"; exit 1; }
