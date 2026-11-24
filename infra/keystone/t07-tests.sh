#!/usr/bin/env bash
# T07 – Tests : un jeton par utilisateur + vérification du moindre privilège
# Avant : export SVC_PASSWORD='<mot de passe de svc-storage / svc-recognition (T11)>'
set -uo pipefail

for v in $(compgen -e | grep '^OS_' || true); do unset "$v"; done
AUTH_URL=$(awk '/auth_url/ {print $2; exit}' /etc/openstack/clouds.yaml)
SECRETS="$HOME/attendance-secrets/keystone-passwords.txt"

pw_of () {
  case "$1" in
    svc-storage|svc-recognition) echo "${SVC_PASSWORD}" ;;
    *) grep "^$1:" "$SECRETS" | cut -d: -f2- ;;
  esac
}

as_user () {   # as_user <utilisateur> <commande openstack...>
  local u="$1"; shift
  openstack --os-auth-url "$AUTH_URL" --os-identity-api-version 3 \
    --os-username "$u" --os-password "$(pw_of "$u")" \
    --os-project-name attendance \
    --os-user-domain-name Default --os-project-domain-name Default "$@"
}

check () {     # check <OK|REFUS attendu> <utilisateur> <commande...>
  local expected="$1" u="$2" got; shift 2
  if as_user "$u" "$@" >/dev/null 2>&1; then got=OK; else got=REFUS; fi
  printf "%-16s %-34s attendu=%-5s obtenu=%-5s %s\n" "$u" "$*" "$expected" "$got" \
    "$([ "$expected" = "$got" ] && echo OK || echo 'ECART !')"
}

echo "== 1. Un jeton par utilisateur =="
for u in user-a user-b user-c user-d user-e teacher-demo svc-storage svc-recognition svc-cicd; do
  check OK "$u" token issue
done

echo "== 2. Moindre privilège =="
check OK    user-c          server list                       # reader : peut lire
check REFUS user-c          network create t07-test-reader    # reader : ne peut pas créer
check OK    user-a          network create t07-test-member    # member : peut créer
check REFUS user-a          user list                         # seul admin gère Keystone
check REFUS teacher-demo    server list                       # teacher : aucun droit OpenStack
check REFUS svc-recognition server list                      # service : Swift uniquement

# Nettoyage des réseaux de test
openstack --os-cloud devstack-admin network delete t07-test-member t07-test-reader >/dev/null 2>&1 || true