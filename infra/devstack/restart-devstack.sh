#!/usr/bin/env bash
# T06 – Remettre DevStack en marche après un redémarrage de WSL ou de Windows.
# Lancer dans WSL (utilisateur wassima) : bash infra/devstack/restart-devstack.sh
# Relançable sans risque : chaque étape vérifie l'état avant d'agir.
# Code de sortie : 0 si tout fonctionne, 1 sinon.
set -uo pipefail

STACKENV=/opt/stack/devstack/.stackenv
SWIFT_IMG=/opt/stack/data/swift/drives/images/swift.img
SWIFT_MNT=/opt/stack/data/swift/drives/sdb1
PUBLIC_BRIDGE="${PUBLIC_BRIDGE:-br-ex}"
PUBLIC_GW="${PUBLIC_GW:-172.24.4.1/24}"     # passerelle du sous-réseau public-subnet
PUBLIC_CIDR="${PUBLIC_CIDR:-172.24.4.0/24}" # sous-réseau public (IP flottantes)
ADMIN_CLOUD="${ADMIN_CLOUD:-devstack-admin}"
K8S_PREFIX="${K8S_PREFIX:-k8s-}"           # VM du cluster k3s (stack Heat T15, T16)
KUBECONFIG_K3S="${KUBECONFIG_K3S:-$HOME/.kube/attendance-k3s.yaml}"
TAILSCALE_IP="${TAILSCALE_IP:-100.121.161.27}" # portproxy Windows vers WSL (T16)

for v in $(compgen -e | grep '^OS_' || true); do unset "$v"; done
ERRORS=0; RESTART_ALL=0; RESTART_SWIFT=0
ok ()  { echo "  OK   $*"; }
fix () { echo "  FIX  $*"; }
bad () { echo "  ERR  $*"; ERRORS=$((ERRORS + 1)); }
osc () { openstack --os-cloud "$ADMIN_CLOUD" "$@" 2>/dev/null; }

sudo -v || exit 1

echo "== 1. systemd (démarre les services devstack@ tout seul) =="
state=$(timeout 180 systemctl is-system-running --wait 2>/dev/null)
case "$state" in
  running|degraded) ok "systemd : $state" ;;
  *) bad "systemd : ${state:-inconnu} (vérifier [boot] systemd=true dans /etc/wsl.conf)"; exit 1 ;;
esac

echo "== 2. Adresse IP enregistrée par DevStack =="
HOST_IP="${HOST_IP:-$(sudo grep -E '^HOST_IP=' "$STACKENV" 2>/dev/null | cut -d= -f2)}"
if [ -z "$HOST_IP" ]; then
  bad "HOST_IP introuvable dans $STACKENV (relancer avec HOST_IP=<ip> bash $0)"; exit 1
fi
if ip -4 addr show | grep -q "inet $HOST_IP/"; then
  ok "$HOST_IP est bien présente"
else
  fix "WSL a changé d'IP (actuelle : $(hostname -I | awk '{print $1}')) : ajout de $HOST_IP en alias"
  sudo ip addr add "$HOST_IP/32" dev lo && RESTART_ALL=1 || bad "impossible d'ajouter $HOST_IP"
fi

echo "== 3. Disque Swift (fichier loop) =="
if mountpoint -q "$SWIFT_MNT"; then
  ok "$SWIFT_MNT monté"
elif sudo mount -t xfs -o loop,noatime,nodiratime,logbufs=8 "$SWIFT_IMG" "$SWIFT_MNT"; then
  fix "$SWIFT_IMG monté sur $SWIFT_MNT"; RESTART_SWIFT=1
else
  bad "montage du disque Swift impossible"
fi

echo "== 4. Pont public $PUBLIC_BRIDGE (IP flottantes) =="
if ! ip link show "$PUBLIC_BRIDGE" >/dev/null 2>&1; then
  bad "$PUBLIC_BRIDGE absent (Open vSwitch démarré ?)"
else
  if ip link show "$PUBLIC_BRIDGE" | head -1 | grep -q '[<,]UP[,>]'; then
    ok "$PUBLIC_BRIDGE activé"
  else
    sudo ip link set "$PUBLIC_BRIDGE" up && fix "$PUBLIC_BRIDGE activé"
  fi
  if ip -4 addr show "$PUBLIC_BRIDGE" | grep -q "inet ${PUBLIC_GW%/*}/"; then
    ok "passerelle ${PUBLIC_GW%/*} présente"
  else
    sudo ip addr add "$PUBLIC_GW" dev "$PUBLIC_BRIDGE" && fix "passerelle $PUBLIC_GW ajoutée"
  fi
fi

echo "== 4 bis. Sortie Internet des VM (NAT, perdu à chaque redémarrage) =="
OUT_IF="${OUT_IF:-$(ip route show default | awk '{print $5; exit}')}"
if [ "$(sysctl -n net.ipv4.ip_forward)" = 1 ]; then ok "ip_forward activé"
else sudo sysctl -qw net.ipv4.ip_forward=1 && fix "ip_forward activé"; fi
if sudo iptables -t nat -C POSTROUTING -s "$PUBLIC_CIDR" ! -d "$PUBLIC_CIDR" -o "$OUT_IF" -j MASQUERADE 2>/dev/null; then
  ok "NAT $PUBLIC_CIDR -> $OUT_IF présent"
else
  sudo iptables -t nat -A POSTROUTING -s "$PUBLIC_CIDR" ! -d "$PUBLIC_CIDR" -o "$OUT_IF" -j MASQUERADE \
    && fix "NAT $PUBLIC_CIDR -> $OUT_IF ajouté" || bad "ajout du NAT impossible"
fi
for r in "-i $PUBLIC_BRIDGE -o $OUT_IF -j ACCEPT" \
         "-i $OUT_IF -o $PUBLIC_BRIDGE -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT"; do
  # shellcheck disable=SC2086
  sudo iptables -C FORWARD $r 2>/dev/null || { sudo iptables -I FORWARD $r && fix "FORWARD $r"; }
done

echo "== 4 ter. Identité de la machine dans OVN (system-id d'Open vSwitch) =="
# Constaté le 2026-12-04 : après un redémarrage, OVS s'était donné un nouvel identifiant. OVN ne
# reconnaissait plus la machine : agents Neutron « XXX », IP flottantes sans réponse (no route to host).
SYSID=$(sudo ovs-vsctl get open . external_ids:system-id 2>/dev/null | tr -d '"')
# Machines OVN portant le nom de cet hôte. S'il y en a plusieurs (ancienne + nouvelle), la bonne est celle
# à laquelle sont rattachés les ports des VM et du routeur (Port_Binding).
CHASSIS=""; BEST=-1; TIE=0
while IFS=, read -r uuid name host; do
  [ "$host" = "$(hostname)" ] || continue
  n=$(sudo ovn-sbctl --bare --columns=_uuid find Port_Binding chassis="$uuid" 2>/dev/null | grep -c .)
  if [ "$n" -gt "$BEST" ]; then CHASSIS=$name; BEST=$n; TIE=0
  elif [ "$n" -eq "$BEST" ]; then TIE=1; fi
done < <(sudo ovn-sbctl --format=csv --no-headings --columns=_uuid,name,hostname list Chassis 2>/dev/null | tr -d '"')
if [ -z "$CHASSIS" ]; then
  ok "aucune machine OVN enregistrée pour $(hostname) : rien à comparer"
elif [ "$TIE" = 1 ]; then
  bad "plusieurs machines OVN pour $(hostname) avec $BEST port(s) chacune : choisir à la main (ovn-sbctl list Chassis)"
elif [ "$SYSID" = "$CHASSIS" ]; then
  ok "system-id d'OVS = machine OVN ($CHASSIS, $BEST port(s))"
else
  sudo ovs-vsctl set open . external_ids:system-id="$CHASSIS"
  echo "$CHASSIS" | sudo tee /etc/openvswitch/system-id.conf >/dev/null   # relu au prochain démarrage
  sudo systemctl restart ovn-controller devstack@q-ovn-agent \
    && fix "system-id corrigé ($SYSID -> $CHASSIS, $BEST port(s)), ovn-controller et agent OVN redémarrés" \
    || bad "impossible de redémarrer ovn-controller"
fi

echo "== 5. Redémarrage des services si nécessaire =="
if [ "$RESTART_ALL" = 1 ]; then
  for s in openvswitch-switch ovn-central ovn-host; do
    systemctl cat "$s" >/dev/null 2>&1 && sudo systemctl restart "$s" && fix "$s redémarré"
  done
  sudo systemctl restart 'devstack@*' && fix "services devstack@ redémarrés (nouvelle IP)"
elif [ "$RESTART_SWIFT" = 1 ]; then
  sudo systemctl restart 'devstack@s-*' && fix "services Swift redémarrés"
fi
failed=$(systemctl list-units 'devstack@*' --state=failed --no-legend --plain | awk '{print $1}')
if [ -n "$failed" ]; then
  fix "relance des services en échec : $(echo $failed)"
  sudo systemctl restart $failed
fi
ok "$(systemctl list-units 'devstack@*' --state=active --no-legend | wc -l) services devstack@ actifs"

echo "== 6. Vérifications =="
for _ in $(seq 1 24); do osc token issue >/dev/null && break; sleep 5; done
osc token issue >/dev/null && ok "Keystone répond" || bad "Keystone ne répond pas"
check_list () {  # check_list <nom> <valeur attendue> <commande openstack...>
  local name="$1" want="$2" out; shift 2
  out=$(osc "$@")
  if [ -z "$out" ]; then bad "$name : pas de réponse"
  elif grep -qvx "$want" <<< "$out"; then bad "$name : $(grep -vcx "$want" <<< "$out") élément(s) hors service"
  else ok "$name : tout est $want"; fi
}
check_list "Nova (services)"   up   compute service list -f value -c State
# Un agent tout juste redémarré met jusqu'à une minute à donner signe de vie.
for _ in $(seq 1 12); do
  osc network agent list -f value -c Alive | grep -qvx True || break; sleep 10
done
check_list "Neutron (agents)"  True network agent list -f value -c Alive
osc container list >/dev/null && ok "Swift répond" || bad "Swift ne répond pas"
check_list "Heat (moteurs)"     up   orchestration service list -f value -c Status
code=$(curl -s -o /dev/null -w '%{http_code}' "http://$HOST_IP/dashboard/")
case "$code" in 200|302) ok "Horizon répond ($code)" ;; *) bad "Horizon : code HTTP $code" ;; esac

echo "== 7. Cluster k3s (VM ${K8S_PREFIX}*, T16) =="
if ! VMS_OUT=$(osc server list --all-projects --name "^${K8S_PREFIX}" -f value -c ID -c Status); then
  bad "liste des VM ${K8S_PREFIX}* impossible (Nova ou Keystone ne répond pas)"; K8S_VMS=()
else
  mapfile -t K8S_VMS < <(printf '%s\n' "$VMS_OUT" | grep .)
fi
if [ "${#K8S_VMS[@]}" = 0 ]; then
  ok "aucune VM ${K8S_PREFIX}* : étape ignorée"
else
  for line in "${K8S_VMS[@]}"; do
    id=${line%% *}; status=${line##* }
    if [ "$status" = SHUTOFF ]; then osc server start "$id" && fix "VM $id rallumée"; fi
  done
  if [ ! -f "$KUBECONFIG_K3S" ] || ! command -v kubectl >/dev/null; then
    bad "kubectl ou $KUBECONFIG_K3S absent : état des nœuds k3s non vérifié"
  else
    want=${#K8S_VMS[@]}; ready=0
    for _ in $(seq 1 30); do   # jusqu'à 5 min : démarrage des VM puis de k3s
      ready=$(KUBECONFIG="$KUBECONFIG_K3S" kubectl get nodes --request-timeout=5s --no-headers 2>/dev/null \
        | awk '$2 == "Ready"' | wc -l)
      [ "$ready" -ge "$want" ] && break; sleep 10
    done
    [ "$ready" -ge "$want" ] && ok "$ready nœuds k3s Ready" || bad "nœuds k3s Ready : $ready / $want"
  fi
  if systemctl cat k3s-api-relay >/dev/null 2>&1; then
    systemctl is-active --quiet k3s-api-relay && ok "relais k3s-api-relay actif" \
      || { sudo systemctl restart k3s-api-relay && fix "relais k3s-api-relay redémarré"; }
  fi
  if command -v netsh.exe >/dev/null; then
    # Vraie IP de WSL sur l'interface de sortie (celle que Windows joint), pas HOST_IP : si WSL a changé
    # d'IP, HOST_IP n'est qu'un alias interne que le portproxy de Windows ne peut pas atteindre.
    WSL_IP=$(ip -4 -o addr show "$OUT_IF" | awk '{print $4}' | cut -d/ -f1 | head -1)
    rules=$(netsh.exe interface portproxy show all 2>/dev/null | tr -d '\r')
    listening=$(netstat.exe -ano 2>/dev/null | tr -d '\r' | awk '$1 == "TCP" && $4 == "LISTENING" { print $2 }')
    stale=""
    for port in 80 8080 6443; do   # Horizon (T06), page de démo, API Kubernetes (T16)
      target=$(awk -v ip="$TAILSCALE_IP" -v p="$port" '$1 == ip && $2 == p { print $3 }' <<<"$rules")
      if [ -z "$target" ]; then
        ok "pas de portproxy $port sur $TAILSCALE_IP : étape ignorée"
      elif [ "$target" != "$WSL_IP" ]; then
        bad "portproxy $port vers $target mais WSL a l'IP $WSL_IP"; stale=1
      elif ! grep -qx "$TAILSCALE_IP:$port" <<<"$listening"; then
        # Cas vu le 20 déc. : le service « Assistance IP » démarre avant que Tailscale ait son adresse ;
        # la règle existe mais n'écoute pas, et rien ne répond depuis le réseau Tailscale.
        bad "portproxy $TAILSCALE_IP:$port -> $WSL_IP : règle présente mais N'ÉCOUTE PAS"; stale=1
      else
        ok "portproxy $TAILSCALE_IP:$port -> $WSL_IP (écoute)"
      fi
    done
    if [ -n "$stale" ]; then
      echo "       Réparer dans PowerShell ADMINISTRATEUR (supprimer puis recréer les règles) :"
      echo "       foreach (\$p in 80, 8080, 6443) { netsh interface portproxy delete v4tov4 listenaddress=$TAILSCALE_IP listenport=\$p;"
      echo "         netsh interface portproxy add v4tov4 listenaddress=$TAILSCALE_IP listenport=\$p connectaddress=$WSL_IP connectport=\$p }"
    fi
  fi
fi

echo
if [ "$ERRORS" = 0 ]; then echo "Résultat : DevStack est opérationnel."; exit 0; fi
echo "Résultat : $ERRORS problème(s). Voir docs/devstack-install.md, section Redémarrage."
exit 1
