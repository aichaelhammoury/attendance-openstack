#!/usr/bin/env bash
# T15 (Sprint 03) — Image Ubuntu 22.04 dans Glance + stack Heat des 3 VM Kubernetes.
#
# Prérequis : T10 fait (private-net, private-subnet, attendance-sg, clé attendance-e),
#             python-openstackclient + python-heatclient, connexion OpenStack active.
# Utilisation (export OS_CLOUD=attendance-e, ou source ~/devstack/openrc user-e attendance) :
#   bash infra/heat/deploy.sh check      # vérifie les prérequis (image, flavors, réseau, quotas)
#   bash infra/heat/deploy.sh image      # télécharge Ubuntu 22.04, vérifie son SHA256, l'envoie dans Glance
#   bash infra/heat/deploy.sh create     # crée la stack (1 control-plane + 2 workers)
#   bash infra/heat/deploy.sh status     # état de la stack, des VM et des IP
#   bash infra/heat/deploy.sh delete     # supprime la stack (le réseau de T10 est gardé)
#   bash infra/heat/deploy.sh recreate   # test de reproductibilité : delete puis create
#
# Variables modifiables : STACK (k8s), IMAGE (ubuntu-22.04), FLAVOR_CP / FLAVOR_WORKER (ds4G), KEY_NAME (attendance-e),
#                         CACHE_DIR (~/.cache/attendance, hors Git)
set -euo pipefail

STACK="${STACK:-k8s}"
IMAGE="${IMAGE:-ubuntu-22.04}"
FLAVOR_CP="${FLAVOR_CP:-ds4G}"
FLAVOR_WORKER="${FLAVOR_WORKER:-ds4G}"
KEY_NAME="${KEY_NAME:-attendance-e}"
TEMPLATE="$(cd "$(dirname "$0")" && pwd)/k8s-cluster.yaml"
CACHE_DIR="${CACHE_DIR:-$HOME/.cache/attendance}"
UBUNTU_URL="https://cloud-images.ubuntu.com/jammy/current"
UBUNTU_FILE="jammy-server-cloudimg-amd64.img"

log() { echo "==> $*"; }
die() { echo "ERREUR : $*" >&2; exit 1; }

openstack token issue -f value -c id > /dev/null 2>&1 \
  || die "pas authentifié ou DevStack injoignable (export OS_CLOUD=attendance-e, DevStack allumé ?)"

check() {
  local ok=1
  for net in private-net public; do
    openstack network show "$net" -f value -c id > /dev/null 2>&1 && echo "OK  réseau $net" || { echo "KO  réseau $net (lancer infra/network/setup.sh --no-vm)"; ok=0; }
  done
  openstack subnet show private-subnet -f value -c id > /dev/null 2>&1 && echo "OK  sous-réseau private-subnet" || { echo "KO  sous-réseau private-subnet"; ok=0; }
  openstack security group show attendance-sg -f value -c id > /dev/null 2>&1 && echo "OK  security group attendance-sg" || { echo "KO  attendance-sg"; ok=0; }
  openstack keypair show attendance-e -f value -c name > /dev/null 2>&1 && echo "OK  clé attendance-e" || { echo "KO  clé attendance-e (lancer infra/network/setup.sh une fois)"; ok=0; }
  for f in "$FLAVOR_CP" "$FLAVOR_WORKER"; do
    openstack flavor show "$f" -f value -c ram > /dev/null 2>&1 && echo "OK  flavor $f ($(openstack flavor show "$f" -f value -c ram) Mo)" || { echo "KO  flavor $f absente (choisir avec FLAVOR_CP=... FLAVOR_WORKER=...)"; ok=0; }
  done
  openstack image show "$IMAGE" -f value -c status > /dev/null 2>&1 && echo "OK  image $IMAGE" || echo "--  image $IMAGE absente : lancer « deploy.sh image »"
  openstack stack list > /dev/null 2>&1 && echo "OK  Heat répond, user-e peut lister les stacks" || { echo "KO  Heat refuse (rôle heat_stack_owner manquant ? voir docs/heat-stack.md)"; ok=0; }
  echo "Quotas du projet (cores / RAM Mo / instances) :"
  openstack quota show -f value -c cores -c ram -c instances 2>/dev/null | paste -sd' ' || true
  [ "$ok" = 1 ] || die "prérequis manquants"
}

image() {
  if openstack image show "$IMAGE" > /dev/null 2>&1; then log "Image $IMAGE déjà dans Glance"; return; fi
  mkdir -p "$CACHE_DIR"; cd "$CACHE_DIR"
  [ -f "$UBUNTU_FILE" ] || { log "Téléchargement de $UBUNTU_FILE (~650 Mo)"; curl -fL -o "$UBUNTU_FILE" "$UBUNTU_URL/$UBUNTU_FILE"; }
  log "Vérification SHA256 (fichier officiel SHA256SUMS d'Ubuntu)"
  curl -fsSL "$UBUNTU_URL/SHA256SUMS" | grep " \*\?$UBUNTU_FILE\$" | sed 's/ \*/  /' | sha256sum -c - \
    || die "SHA256 incorrect : supprimer $CACHE_DIR/$UBUNTU_FILE et relancer"
  log "Envoi dans Glance (image privée du projet ; quelques minutes via Tailscale)"
  openstack image create "$IMAGE" --file "$UBUNTU_FILE" --disk-format qcow2 --container-format bare \
    --private --property os_distro=ubuntu --property os_version=22.04 --min-disk 10 -f value -c id
  log "Image $IMAGE prête"
}

create() {
  if openstack stack show "$STACK" > /dev/null 2>&1; then log "La stack $STACK existe déjà"; status; return; fi
  log "Création de la stack $STACK ($FLAVOR_CP + 2 × $FLAVOR_WORKER)"
  local t0=$SECONDS
  # Chemin relatif : sous Windows (Git Bash), un chemin absolu « C:/... » serait lu comme une URL « c: ».
  (cd "$(dirname "$TEMPLATE")" && openstack stack create "$STACK" -t "$(basename "$TEMPLATE")" \
    --parameter image="$IMAGE" \
    --parameter flavor_control_plane="$FLAVOR_CP" \
    --parameter flavor_worker="$FLAVOR_WORKER" \
    --parameter key_name="$KEY_NAME" \
    --wait > /dev/null) || { openstack stack show "$STACK" -f value -c stack_status_reason >&2; die "création échouée"; }
  log "Stack créée en $((SECONDS - t0)) s"
  status
}

status() {
  openstack stack show "$STACK" -f value -c stack_status
  openstack server list --name "^$STACK-" -c Name -c Status -c Networks -c Flavor
  openstack stack output show "$STACK" --all
  local fip; fip=$(openstack stack output show "$STACK" control_plane_floating_ip -f value -c output_value 2>/dev/null || true)
  [ -n "$fip" ] && echo "SSH : ssh ubuntu@$fip  (depuis l'hôte DevStack ; workers : ssh -J ubuntu@$fip ubuntu@<IP privée>)"
}

delete() {
  if ! openstack stack show "$STACK" > /dev/null 2>&1; then log "La stack $STACK n'existe pas"; return; fi
  log "Suppression de la stack $STACK"
  local t0=$SECONDS
  openstack stack delete "$STACK" --yes --wait
  log "Stack supprimée en $((SECONDS - t0)) s (réseau, routeur et attendance-sg de T10 gardés)"
}

case "${1:-}" in
  check) check ;;
  image) image ;;
  create) create ;;
  status) status ;;
  delete) delete ;;
  recreate) delete; create ;;
  *) sed -n '2,15p' "$0"; exit 1 ;;
esac
