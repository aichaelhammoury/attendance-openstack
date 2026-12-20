#!/usr/bin/env bash
# T36 (Sprint 08, A) — Test de panne : l'application répond-elle pendant une panne ?
#   pod : supprime un pod de chaque service de l'API et de la page web ;
#   vm  : arrête une VM worker dans Nova (par défaut k8s-worker-0), attend, puis la rallume.
# Pendant le test, l'application est sondée toutes les 0,5 s par l'Ingress HTTPS :
#   /api/auth/me, /api/students/modules, /api/attendance/sessions (attendu 401 = service joint, sans jeton)
#   / (attendu 200 = page web).
#
#   bash infra/k3s/t36-panne.sh pod
#   bash infra/k3s/t36-panne.sh vm [k8s-worker-0]       # environ 6 min
# Sortie : ~/attendance-preuves/t36-panne-<mode>.txt (à garder avec l'enregistrement d'écran)
set -uo pipefail
MODE="${1:?usage : t36-panne.sh pod|vm [nom-de-la-VM]}"
NODE="${2:-k8s-worker-0}"
DOWN_SECONDS="${DOWN_SECONDS:-240}"      # durée de la panne de VM
ADMIN_CLOUD="${ADMIN_CLOUD:-devstack-admin}"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/attendance-k3s.yaml}"
CA=~/attendance-tls/ca.crt
URL=https://attendance.local
mkdir -p ~/attendance-preuves
OUT=~/attendance-preuves/t36-panne-$MODE.txt
exec > >(tee "$OUT") 2>&1
LOG=$(mktemp)
osc() { openstack --os-cloud "$ADMIN_CLOUD" "$@" 2>/dev/null; }
step() { printf '\n== %s (%s UTC) ==\n' "$*" "$(date -u +%T)"; }
ready() { kubectl get node "$1" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null; }

placement() {
  kubectl -n attendance get pods \
    -l 'app.kubernetes.io/name in (auth-service,student-service,attendance-service,web,storage-worker)' \
    -o custom-columns=POD:.metadata.name,ETAT:.status.phase,NOEUD:.spec.nodeName --no-headers | sort -k3
  kubectl -n kube-system get pods -l 'app.kubernetes.io/name=traefik' \
    -o custom-columns=POD:.metadata.name,ETAT:.status.phase,NOEUD:.spec.nodeName --no-headers
  kubectl -n kube-system get pods -l 'k8s-app=kube-dns' \
    -o custom-columns=POD:.metadata.name,ETAT:.status.phase,NOEUD:.spec.nodeName --no-headers
}

probe() {
  while :; do
    for p in /api/auth/me /api/students/modules /api/attendance/sessions /; do
      c=$(curl -s -o /dev/null -m 3 -w '%{http_code}' --cacert "$CA" \
            --resolve attendance.local:443:172.24.4.202 "$URL$p")
      echo "$(date +%s) $p $c" >> "$LOG"
    done
    sleep 0.5
  done
}

step "Placement avant le test"
placement
probe &
PROBE=$!
trap 'kill $PROBE 2>/dev/null; rm -f "$LOG"' EXIT
sleep 10

case "$MODE" in
  pod)
    step "Suppression d'un pod de chaque service"
    for d in auth-service student-service attendance-service web; do
      pod=$(kubectl -n attendance get pods -l app.kubernetes.io/name=$d -o name | head -1)
      [ -n "$pod" ] && kubectl -n attendance delete "$pod" --wait=false
    done
    sleep 60
    ;;
  vm)
    id=$(osc server list --all-projects --name "^${NODE}$" -f value -c ID)
    [ -n "$id" ] || { echo "VM $NODE introuvable"; exit 1; }
    step "Arrêt de la VM $NODE dans Nova"
    osc server stop "$id"
    t0=$(date +%s)
    notready=""
    while [ $(( $(date +%s) - t0 )) -lt "$DOWN_SECONDS" ]; do
      if [ -z "$notready" ] && [ "$(ready "$NODE")" != True ]; then
        notready=1
        echo "   nœud $NODE NotReady après $(( $(date +%s) - t0 )) s"
      fi
      sleep 5
    done
    step "Placement pendant la panne (après ${DOWN_SECONDS} s)"
    placement
    step "Redémarrage de la VM $NODE"
    osc server start "$id"
    for _ in $(seq 1 36); do
      [ "$(ready "$NODE")" = True ] && break
      sleep 5
    done
    echo "   nœud $NODE : $(kubectl get node "$NODE" --no-headers | awk '{print $2}')"
    sleep 20
    ;;
  *)
    echo "mode inconnu : $MODE (pod ou vm)"
    exit 1
    ;;
esac

kill $PROBE 2>/dev/null
wait $PROBE 2>/dev/null
step "Bilan des sondes"
awk '
  { ok = ($2 == "/" ? $3 == "200" : $3 == "401"); total[$2]++
    if (ok) good[$2]++
    else { bad[$2]++; if (first[$2] == "") first[$2] = $1; last[$2] = $1 } }
  END {
    printf "  %-26s %7s %7s %8s  %s\n", "chemin", "sondes", "OK", "échecs", "fenêtre des échecs"
    for (p in total) {
      w = (bad[p] ? sprintf("%d s", last[p] - first[p] + 1) : "-")
      printf "  %-26s %7d %7d %8d  %s\n", p, total[p], good[p], bad[p] + 0, w
      T += total[p]; G += good[p]
    }
    printf "  disponibilité globale : %.1f %%\n", 100 * G / T
  }' "$LOG"
step "Placement après le test"
placement
echo
echo "Preuve gardée dans $OUT"
