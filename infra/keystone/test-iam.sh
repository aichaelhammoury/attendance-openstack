#!/usr/bin/env bash
# T07 - Tests IAM : token OK (positif) + user list refuse (negatif)
set -uo pipefail

PROJECT="attendance"
CRED_FILE="${HOME}/attendance-iam-credentials.txt"

if [ -z "${OS_AUTH_URL:-}" ] || [ ! -f "$CRED_FILE" ]; then
  echo "Erreur : source openrc + lancer setup-iam.sh d'abord" >&2
  exit 1
fi

# Lance une commande openstack en tant qu'un autre utilisateur
run_as() {
  local user="$1" pass="$2"; shift 2
  env -u OS_TENANT_NAME -u OS_TENANT_ID -u OS_PROJECT_ID -u OS_CLOUD \
    OS_USERNAME="$user" OS_PASSWORD="$pass" OS_PROJECT_NAME="$PROJECT" \
    OS_USER_DOMAIN_NAME=Default OS_PROJECT_DOMAIN_NAME=Default \
    openstack "$@"
}

fail=0
while read -r user pass; do
  [ -z "$user" ] && continue

  if run_as "$user" "$pass" token issue >/dev/null 2>&1; then
    echo "OK     token obtenu            : $user"
  else
    echo "ECHEC  pas de token            : $user"; fail=1
  fi

  if run_as "$user" "$pass" user list >/dev/null 2>&1; then
echo "ECHEC  peut lister les users   : $user (trop de droits)"; fail=1
  else
    echo "OK     user list refuse (403)  : $user"
  fi
done < "$CRED_FILE"

if [ "$fail" -eq 0 ]; then
  echo "Tous les tests IAM passent."
else
  echo "Certains tests echouent."
fi
exit "$fail"
