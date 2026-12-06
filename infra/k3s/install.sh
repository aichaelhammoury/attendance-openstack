#!/usr/bin/env bash
# T16 (Sprint 04) — Cluster k3s sur les 3 VM de la stack Heat T15 (1 server + 2 agents).
# Magnum n'est pas activé dans DevStack : k3s est installé directement sur les VM.
# Traefik (ingress) et local-path (storage class) fournis par k3s sont gardés.
#
# Prérequis : stack « k8s » en CREATE_COMPLETE (infra/heat/deploy.sh create),
#             clé SSH de la stack présente dans ~/.ssh, connexion OpenStack active.
# Utilisation (depuis l'hôte DevStack, export OS_CLOUD=attendance-a) :
#   bash infra/k3s/install.sh check       # SSH + accès Internet des 3 VM
#   bash infra/k3s/install.sh server      # k3s server sur le control-plane
#   bash infra/k3s/install.sh agents      # jonction des 2 workers
#   bash infra/k3s/install.sh kubeconfig  # kubeconfig dans ~/.kube/attendance-k3s.yaml (600, hors Git)
#   bash infra/k3s/install.sh status      # nœuds, pods système, storage class, ingress class
#
# Variables : STACK (k8s), K3S_CHANNEL (stable), K3S_VERSION (v1.37.2+k3s1, figée en T16 ; vide = dernière du canal),
#             KUBECONFIG_OUT (~/.kube/attendance-k3s.yaml)
set -euo pipefail

STACK="${STACK:-k8s}"
K3S_CHANNEL="${K3S_CHANNEL:-stable}"
K3S_VERSION="${K3S_VERSION:-v1.37.2+k3s1}"
KUBECONFIG_OUT="${KUBECONFIG_OUT:-$HOME/.kube/attendance-k3s.yaml}"
SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o LogLevel=ERROR)

log() { echo "==> $*"; }
die() { echo "ERREUR : $*" >&2; exit 1; }

out() { openstack stack output show "$STACK" "$1" -f json 2>/dev/null; }
FIP=$(out control_plane_floating_ip | python3 -c 'import json,sys; print(json.load(sys.stdin)["output_value"])') \
  || die "stack $STACK introuvable (OS_CLOUD ? infra/heat/deploy.sh create ?)"
CP_IP=$(out control_plane_private_ip | python3 -c 'import json,sys; print(json.load(sys.stdin)["output_value"])')
WORKERS=$(out worker_private_ips | python3 -c '
import json,sys
v = json.load(sys.stdin)["output_value"]
v = json.loads(v) if isinstance(v, str) else v
print(" ".join(d["private-net"][0] for d in v))')

cp_ssh()     { ssh "${SSH_OPTS[@]}" "ubuntu@$FIP" "$@"; }
worker_ssh() { local ip=$1; shift
               ssh "${SSH_OPTS[@]}" -o ProxyCommand="ssh ${SSH_OPTS[*]} -W %h:%p ubuntu@$FIP" "ubuntu@$ip" "$@"; }

INSTALL_ENV="INSTALL_K3S_CHANNEL=$K3S_CHANNEL INSTALL_K3S_VERSION=$K3S_VERSION"

check() {
  local ok=1
  log "control-plane $FIP ($CP_IP), workers : $WORKERS"
  cp_ssh 'echo "OK  $(hostname) SSH"; curl -sfI https://get.k3s.io > /dev/null && echo "OK  $(hostname) Internet" || { echo "KO  $(hostname) Internet"; exit 1; }' || ok=0
  for ip in $WORKERS; do
    worker_ssh "$ip" 'echo "OK  $(hostname) SSH"; curl -sfI https://get.k3s.io > /dev/null && echo "OK  $(hostname) Internet" || { echo "KO  $(hostname) Internet"; exit 1; }' || ok=0
  done
  [ "$ok" = 1 ] || die "prérequis manquants"
}

server() {
  if cp_ssh 'systemctl is-active --quiet k3s'; then log "k3s server déjà actif"; else
    log "Installation de k3s server sur le control-plane"
    cp_ssh "curl -sfL https://get.k3s.io | sudo $INSTALL_ENV sh -s - server \
      --node-ip $CP_IP --tls-san $FIP --tls-san $CP_IP --write-kubeconfig-mode 600"
  fi
  cp_ssh 'sudo k3s kubectl wait --for=condition=Ready node --all --timeout=180s'
  cp_ssh 'sudo k3s --version | head -1'
}

agents() {
  local token; token=$(cp_ssh 'sudo cat /var/lib/rancher/k3s/server/node-token')
  for ip in $WORKERS; do
    if worker_ssh "$ip" 'systemctl is-active --quiet k3s-agent'; then log "$ip : agent déjà actif"; continue; fi
    log "Jonction du worker $ip"
    # Le token arrive par stdin dans un fichier 600 : jamais visible dans la ligne de commande.
    printf '%s' "$token" | worker_ssh "$ip" 'sudo sh -c "umask 077; mkdir -p /etc/rancher; cat > /etc/rancher/node-token"'
    worker_ssh "$ip" "curl -sfL https://get.k3s.io | sudo K3S_URL=https://$CP_IP:6443 K3S_TOKEN_FILE=/etc/rancher/node-token \
      $INSTALL_ENV sh -s - agent --node-ip $ip"
  done
  unset token
  log "Attente des 3 nœuds Ready"
  cp_ssh 'sudo k3s kubectl wait --for=condition=Ready node --all --timeout=300s'
}

kubeconfig() {
  mkdir -p "$(dirname "$KUBECONFIG_OUT")"
  ( umask 077
    cp_ssh 'sudo cat /etc/rancher/k3s/k3s.yaml' \
      | sed -e "s#https://127.0.0.1:6443#https://$FIP:6443#" -e 's/: default$/: attendance-k3s/' > "$KUBECONFIG_OUT" )
  chmod 600 "$KUBECONFIG_OUT"
  log "kubeconfig : $KUBECONFIG_OUT (export KUBECONFIG=$KUBECONFIG_OUT)"
}

status() {
  if command -v kubectl > /dev/null && [ -f "$KUBECONFIG_OUT" ]; then k() { KUBECONFIG="$KUBECONFIG_OUT" kubectl "$@"; }
  else k() { cp_ssh "sudo k3s kubectl $*"; }; fi
  k get nodes -o wide
  k get pods -n kube-system
  k get storageclass
  k get ingressclass
}

case "${1:-}" in
  check) check ;;
  server) server ;;
  agents) agents ;;
  kubeconfig) kubeconfig ;;
  status) status ;;
  *) sed -n '2,16p' "$0"; exit 1 ;;
esac
