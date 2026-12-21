#!/usr/bin/env bash
# T41 (Sprint 09, A) — Chiffrement du trafic entre les nœuds k3s : flannel passe de vxlan à wireguard-native.
# Tout ce qui circule entre les 3 VM (Kafka, PostgreSQL, appels HTTP entre services) est alors chiffré par
# WireGuard, sans modifier aucun service. Le trafic entre deux pods du même nœud ne quitte pas la VM.
#
#   bash infra/k3s/t41-wireguard.sh check      # lecture seule : noyau, module, ports, mode actuel
#   bash infra/k3s/t41-wireguard.sh apply      # COUPURE ~5-10 min : passe en wireguard-native
#   bash infra/k3s/t41-wireguard.sh verify     # mode de chaque nœud, interface flannel-wg, appli joignable
#   bash infra/k3s/t41-wireguard.sh rollback   # retour à vxlan (même coupure)
#
# La doc k3s décrit la migration depuis les anciens modes wireguard/ipsec (config des serveurs, puis
# redémarrage des nœuds, serveur d'abord). Depuis vxlan, on suit la même procédure et on supprime
# l'ancienne interface flannel.1 ; le retour arrière fait l'inverse.
set -euo pipefail
cd "$(dirname "$0")/../.."

STACK="${STACK:-k8s}"
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/attendance-k3s.yaml}"
SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o LogLevel=ERROR)
CONFIG=/etc/rancher/k3s/config.yaml

# La stack Heat et le groupe de sécurité sont dans le projet attendance (comme infra/k3s/install.sh).
export OS_CLOUD="${OS_CLOUD:-attendance-a}"
out() { openstack stack output show "$STACK" "$1" -f json 2>/dev/null; }
FIP=$(out control_plane_floating_ip | python3 -c 'import json,sys; print(json.load(sys.stdin)["output_value"])') \
  || { echo "stack $STACK introuvable (OS_CLOUD=$OS_CLOUD ?)" >&2; exit 1; }
WORKERS=$(out worker_private_ips | python3 -c '
import json,sys
v = json.load(sys.stdin)["output_value"]
v = json.loads(v) if isinstance(v, str) else v
print(" ".join(d["private-net"][0] for d in v))')
cp_ssh()     { ssh "${SSH_OPTS[@]}" "ubuntu@$FIP" "$@"; }
worker_ssh() { local ip=$1; shift
               ssh "${SSH_OPTS[@]}" -o ProxyCommand="ssh ${SSH_OPTS[*]} -W %h:%p ubuntu@$FIP" "ubuntu@$ip" "$@"; }
log()  { printf '\n== %s (%s UTC) ==\n' "$*" "$(date -u +%T)"; }
each() {  # each '<commande>' : lance la commande sur k8s-cp puis sur chaque worker
  echo "-- k8s-cp"; cp_ssh "$1"
  for ip in $WORKERS; do echo "-- worker $ip"; worker_ssh "$ip" "$1"; done
}

backends() {
  kubectl get nodes -o custom-columns='NOEUD:.metadata.name,ETAT:.status.conditions[?(@.type=="Ready")].status,MODE:.metadata.annotations.flannel\.alpha\.coreos\.com/backend-type'
}

app_check() {
  local CA=~/attendance-tls/ca.crt
  for p in /api/auth/me /api/students/modules /api/attendance/sessions /; do
    printf '  %-28s %s\n' "$p" "$(curl -s -o /dev/null -m 5 -w '%{http_code}' --cacert "$CA" \
      --resolve attendance.local:443:172.24.4.202 "https://attendance.local$p")"
  done
}

wait_ready() {
  for _ in $(seq 1 36); do
    n=$(kubectl get nodes --no-headers 2>/dev/null | awk '$2 == "Ready"' | wc -l)
    [ "$n" -ge 3 ] && { echo "  3 nœuds Ready"; return 0; }
    sleep 10
  done
  echo "  ATTENTION : nœuds pas tous Ready après 6 min"; kubectl get nodes; return 1
}

set_backend() {  # set_backend vxlan|wireguard-native
  local mode=$1 old_if new_if
  if [ "$mode" = wireguard-native ]; then old_if=flannel.1; new_if=flannel-wg; else old_if=flannel-wg; new_if=flannel.1; fi
  log "Serveur k8s-cp : flannel-backend: $mode"
  cp_ssh "sudo mkdir -p /etc/rancher/k3s && sudo touch $CONFIG \
    && sudo sed -i '/^flannel-backend:/d' $CONFIG \
    && echo 'flannel-backend: $mode' | sudo tee -a $CONFIG >/dev/null \
    && sudo systemctl stop k3s && (sudo ip link delete $old_if 2>/dev/null || true) && sudo systemctl start k3s"
  sleep 20
  for ip in $WORKERS; do
    log "Agent $ip : redémarrage"
    worker_ssh "$ip" "sudo systemctl stop k3s-agent && (sudo ip link delete $old_if 2>/dev/null || true) \
      && sudo systemctl start k3s-agent"
  done
  log "Attente des nœuds"
  wait_ready || true
  log "Interfaces réseau ($new_if attendue)"
  each "ip -br link show type wireguard 2>/dev/null; ip -br link show $new_if 2>/dev/null || echo '  $new_if ABSENTE'"
}

case "${1:-}" in
  check)
    log "Mode actuel des nœuds"; backends
    log "Noyau et module WireGuard sur chaque nœud"
    each 'printf "  noyau %s ; " "$(uname -r)"; if sudo modprobe wireguard 2>/dev/null; then echo "module wireguard OK"; else echo "module wireguard ABSENT"; fi'
    log "Configuration k3s actuelle"
    each "sudo cat $CONFIG 2>/dev/null || echo '  (pas de $CONFIG)'"
    log "Groupe de sécurité : trafic entre les VM (WireGuard utilise UDP 51820)"
    openstack security group rule list attendance-sg --ingress \
      -c 'IP Protocol' -c 'Port Range' -c 'Remote IP Prefix' -c 'Remote Security Group' 2>/dev/null
    log "Application avant le changement"; app_check
    ;;
  apply)
    log "Avant"; backends; app_check
    set_backend wireguard-native
    log "Après"; backends
    sleep 30; app_check
    ;;
  rollback)
    set_backend vxlan
    log "Après le retour arrière"; backends; sleep 30; app_check
    ;;
  verify)
    log "Mode de chaque nœud (wireguard-native attendu)"; backends
    log "Interfaces WireGuard"
    each 'ip -br link show type wireguard 2>/dev/null || echo "  aucune"'
    log "Pods et application"
    kubectl get pods -A --no-headers | awk '$4 != "Running" && $4 != "Completed" {print "  pas prêt :", $1, $2, $4}'
    app_check
    ;;
  *)
    echo "usage : $0 check|apply|verify|rollback"; exit 1 ;;
esac
