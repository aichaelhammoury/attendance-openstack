#!/usr/bin/env bash
# T07 – Tests : un jeton par utilisateur + vérification du moindre privilège (Keystone, Nova, Neutron)
# Les mots de passe sont lus dans ~/attendance-secrets/keystone-passwords.txt (créé par t07-keystone.sh).
# Si svc-storage / svc-recognition ont été créés ailleurs (Terraform T11) : export SVC_PASSWORD='<mot de passe>'
# Code de sortie : 0 si tout est conforme, 1 s'il y a au moins un ÉCART.
set -uo pipefail

for v in $(compgen -e | grep '^OS_' || true); do unset "$v"; done
ADMIN_CLOUD=devstack-admin
PROJECT=attendance
SECRETS="$HOME/attendance-secrets/keystone-passwords.txt"

if [ ! -f "$SECRETS" ]; then
  echo "Erreur : $SECRETS introuvable. Lancer d'abord infra/keystone/t07-keystone.sh" >&2
  exit 1
fi
AUTH_URL=$(openstack --os-cloud "$ADMIN_CLOUD" configuration show -f value -c auth.auth_url 2>/dev/null || true)
if [ -z "$AUTH_URL" ]; then
  echo "Erreur : auth_url introuvable pour le cloud '$ADMIN_CLOUD' (clouds.yaml)." >&2
  exit 1
fi

pw_of () {
  local pw
  pw=$(grep "^$1:" "$SECRETS" | cut -d: -f2-)
  if [ -z "$pw" ]; then
    case "$1" in svc-storage|svc-recognition) pw="${SVC_PASSWORD:-}" ;; esac
  fi
  [ -n "$pw" ] && printf '%s\n' "$pw"
}

# Le mot de passe passe par l'environnement (OS_PASSWORD), jamais par la ligne de commande.
as_user () {   # as_user <utilisateur> <commande openstack...>
  local u="$1" pw; shift
  pw=$(pw_of "$u") || return 2
  OS_AUTH_URL="$AUTH_URL" OS_IDENTITY_API_VERSION=3 \
  OS_USERNAME="$u" OS_PASSWORD="$pw" OS_PROJECT_NAME="$PROJECT" \
  OS_USER_DOMAIN_NAME=Default OS_PROJECT_DOMAIN_NAME=Default \
    openstack "$@" </dev/null
}

ECARTS=0
check () {     # check <OK|REFUS attendu> <utilisateur> <commande...>
  local expected="$1" u="$2" got verdict; shift 2
  if ! pw_of "$u" >/dev/null 2>&1; then
    got="MDP?"                      # mot de passe introuvable : le test ne peut pas être fait
  elif as_user "$u" "$@" >/dev/null 2>&1; then
    got=OK
  else
    got=REFUS
  fi
  if [ "$expected" = "$got" ]; then verdict=OK; else verdict='ECART !'; ECARTS=$((ECARTS + 1)); fi
  printf "%-16s %-34s attendu=%-5s obtenu=%-5s %s\n" "$u" "$*" "$expected" "$got" "$verdict"
}

cleanup () {
  openstack --os-cloud "$ADMIN_CLOUD" network delete \
    t07-test-member t07-test-member-e t07-test-cicd t07-test-reader-b t07-test-reader-c >/dev/null 2>&1 || true
  openstack --os-cloud "$ADMIN_CLOUD" project delete t07-test-admin >/dev/null 2>&1 || true
}
trap cleanup EXIT

HUMANS="user-a user-b user-c user-d user-e teacher-demo admin-demo"
SERVICES="svc-storage svc-recognition svc-cicd"

echo "== 1. Un jeton par utilisateur =="
for u in $HUMANS $SERVICES; do
  check OK "$u" token issue
done

echo "== 2. Keystone : seul admin gère les utilisateurs =="
for u in $HUMANS $SERVICES; do
  check REFUS "$u" user list
done

echo "== 3. Moindre privilège (Nova / Neutron) =="
check OK    user-a          network create t07-test-member     # member : peut créer
check OK    user-e          network create t07-test-member-e   # member : peut créer
check OK    svc-cicd        network create t07-test-cicd       # member : déploie
check OK    user-b          server list                        # reader : peut lire
check OK    user-c          server list                        # reader : peut lire
check REFUS user-b          network create t07-test-reader-b   # reader : ne peut pas créer
check REFUS user-c          network create t07-test-reader-c   # reader : ne peut pas créer
check REFUS teacher-demo    server list                        # teacher : aucun droit OpenStack
check REFUS admin-demo      server list                        # attendance-admin : aucun droit OpenStack
# « project list » ne convient pas : refusé, le client affiche à la place les projets de l'utilisateur.
check REFUS admin-demo      project create t07-test-admin      # pas d'administration du cloud
check REFUS svc-storage     server list                        # service : aucun droit Nova
check REFUS svc-recognition server list                        # service : aucun droit Nova

echo
if [ "$ECARTS" -eq 0 ]; then
  echo "Résultat : tous les tests sont conformes."
  exit 0
fi
echo "Résultat : $ECARTS ÉCART(S)."
echo "  - REFUS attendu mais obtenu OK sur Nova/Neutron : vérifier [oslo_policy] enforce_new_defaults = True"
echo "    dans nova.conf et neutron.conf (sinon tout rôle du projet peut lister/créer)."
echo "  - MDP? : mot de passe absent de $SECRETS (compte créé ailleurs : export SVC_PASSWORD=...)."
exit 1
