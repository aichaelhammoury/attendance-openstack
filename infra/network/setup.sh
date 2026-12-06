#!/usr/bin/env bash
# T10 (Sprint 02) — Réseau Neutron du projet « attendance » + VM de test.
# Recrée tout en une commande après une réinstallation de DevStack.
# Relançable sans risque : chaque ressource n'est créée que si elle manque.
#
# Prérequis : T07 fait (projet attendance, utilisateur user-e avec le rôle member).
# Utilisation, depuis le DevStack (ou un PC avec python-openstackclient) :
#   source ~/devstack/openrc user-e attendance      # ou export OS_CLOUD=attendance-e
#   bash infra/network/setup.sh                     # réseau + VM de test
#   bash infra/network/setup.sh --no-vm             # réseau seulement
#   bash infra/network/setup.sh --delete-vm         # supprime la VM de test et son IP flottante
#
# Variables modifiables (valeurs par défaut entre parenthèses) :
#   EXT_NET (public)       réseau externe créé par DevStack
#   PRIVATE_CIDR (10.0.0.0/24), DNS_IP (8.8.8.8)
#   SSH_CIDR, HTTPS_CIDR, K8S_CIDR (0.0.0.0/0)  sources autorisées par le security group
#   IMAGE (première image CirrOS trouvée), FLAVOR (m1.tiny)
#   KEY_NAME (attendance-e), PUBKEY (~/.ssh/id_ed25519.pub)
set -euo pipefail

EXT_NET="${EXT_NET:-public}"
NET="private-net"
SUBNET="private-subnet"
ROUTER="attendance-router"
SG="attendance-sg"
PRIVATE_CIDR="${PRIVATE_CIDR:-10.0.0.0/24}"
DNS_IP="${DNS_IP:-8.8.8.8}"
SSH_CIDR="${SSH_CIDR:-0.0.0.0/0}"
HTTPS_CIDR="${HTTPS_CIDR:-0.0.0.0/0}"
K8S_CIDR="${K8S_CIDR:-0.0.0.0/0}"
VM="test-vm"
FLAVOR="${FLAVOR:-m1.tiny}"
KEY_NAME="${KEY_NAME:-attendance-e}"
PUBKEY="${PUBKEY:-$HOME/.ssh/id_ed25519.pub}"

log()  { echo "==> $*"; }
have() { openstack "$1" show "$2" -f value -c id > /dev/null 2>&1; }

# Sans connexion à OpenStack, « have » répondrait « absent » pour tout : on vérifie d'abord.
openstack token issue -f value -c project_id > /dev/null \
  || { echo "Pas authentifié ou DevStack injoignable : faire « source openrc user-e attendance » (ou export OS_CLOUD=...) et vérifier que DevStack tourne" >&2; exit 1; }

# ---------- Suppression de la VM de test (étape 16) ----------
if [ "${1:-}" = "--delete-vm" ]; then
  if have server "$VM"; then
    for ip in $(openstack floating ip list --port "$(openstack port list --server "$VM" -f value -c ID | head -1)" -f value -c ID); do
      log "Libération de l'IP flottante $ip"; openstack floating ip delete "$ip"
    done
    log "Suppression de $VM"; openstack server delete --wait "$VM"
  else
    log "$VM n'existe pas"
  fi
  exit 0
fi
have network "$EXT_NET" || { echo "Réseau externe « $EXT_NET » introuvable (voir avec A)" >&2; exit 1; }

# ---------- 9. Réseau privé (le couloir) ----------
have network "$NET" || { log "Création du réseau $NET"; openstack network create "$NET" > /dev/null; }
have subnet "$SUBNET" || {
  log "Création du sous-réseau $SUBNET ($PRIVATE_CIDR)"
  openstack subnet create "$SUBNET" --network "$NET" \
    --subnet-range "$PRIVATE_CIDR" --dns-nameserver "$DNS_IP" > /dev/null
}

# ---------- 10. Routeur (la porte vers Internet) ----------
have router "$ROUTER" || { log "Création du routeur $ROUTER"; openstack router create "$ROUTER" > /dev/null; }
if [ -z "$(openstack router show "$ROUTER" -f value -c external_gateway_info | grep -v '^None$' || true)" ]; then
  log "Passerelle du routeur vers $EXT_NET"; openstack router set --external-gateway "$EXT_NET" "$ROUTER"
fi
subnet_id=$(openstack subnet show "$SUBNET" -f value -c id)
if ! openstack port list --router "$ROUTER" -f value -c "Fixed IP Addresses" | grep -q "$subnet_id"; then
  log "Raccordement de $SUBNET au routeur"; openstack router add subnet "$ROUTER" "$SUBNET"
fi

# ---------- 11. Security group (le gardien) : 22, 80 (redirection HTTPS), 443, 6443 seulement ----------
have "security group" "$SG" || {
  log "Création du security group $SG"
  openstack security group create "$SG" --description "T10 : SSH, HTTPS, API Kubernetes" > /dev/null
}
add_rule() {  # port, source
  if ! openstack security group rule list "$SG" --ingress --protocol tcp -f value -c "Port Range" | grep -qx "$1:$1"; then
    log "Ouverture du port $1 depuis $2"
    openstack security group rule create "$SG" --ingress --ethertype IPv4 --protocol tcp \
      --dst-port "$1" --remote-ip "$2" > /dev/null
  fi
}
add_rule 22   "$SSH_CIDR"
add_rule 80   "$HTTPS_CIDR"   # T26 : HTTP, redirigé vers HTTPS par Traefik
add_rule 443  "$HTTPS_CIDR"
add_rule 6443 "$K8S_CIDR"
# Les règles de sortie (egress) par défaut restent : la VM peut joindre Internet.
# Aucune règle ICMP entrante : la VM ne répond pas au ping venant de l'extérieur.

if [ "${1:-}" = "--no-vm" ]; then log "Réseau prêt (sans VM)"; exit 0; fi

# ---------- 12. VM de test (l'appartement témoin) ----------
IMAGE="${IMAGE:-$(openstack image list -f value -c Name | grep -i cirros | head -1)}"
[ -n "$IMAGE" ] || { echo "Aucune image CirrOS dans Glance : définir IMAGE=..." >&2; exit 1; }

if ! openstack keypair show "$KEY_NAME" > /dev/null 2>&1; then
  [ -f "$PUBKEY" ] || { echo "Clé publique $PUBKEY absente : ssh-keygen -t ed25519" >&2; exit 1; }
  log "Import de la clé SSH $KEY_NAME"; openstack keypair create --public-key "$PUBKEY" "$KEY_NAME" > /dev/null
fi

if ! have server "$VM"; then
  log "Création de $VM ($IMAGE, $FLAVOR)"
  openstack server create "$VM" --image "$IMAGE" --flavor "$FLAVOR" \
    --network "$NET" --security-group "$SG" --key-name "$KEY_NAME" --wait > /dev/null
fi

port_id=$(openstack port list --server "$VM" -f value -c ID | head -1)
fip=$(openstack floating ip list --port "$port_id" -f value -c "Floating IP Address" | head -1)
if [ -z "$fip" ]; then
  fip=$(openstack floating ip create "$EXT_NET" -f value -c floating_ip_address)
  log "IP flottante $fip attribuée à $VM"
  openstack server add floating ip "$VM" "$fip"
fi

echo
openstack server show "$VM" -c name -c status -c addresses
cat <<EOF

Réseau et VM prêts. Étape 13, vérifier :
  ssh cirros@$fip            (CirrOS : utilisateur cirros, mot de passe gocubsgo si la clé ne passe pas)
  ping -c 3 8.8.8.8          (dans la VM : accès Internet)
Puis supprimer la VM : bash infra/network/setup.sh --delete-vm
EOF
