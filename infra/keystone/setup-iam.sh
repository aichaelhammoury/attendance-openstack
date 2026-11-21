#!/usr/bin/env bash
# T07 - IAM Keystone du projet "attendance"
set -euo pipefail

PROJECT="attendance"
DOMAIN="default"

CRED_FILE="${HOME}/attendance-iam-credentials.txt"   # HORS de Git (mots de passe)

# utilisateur:role  (moindre privilege)
ASSIGNMENTS=(
  "user-a:member"
  "user-b:member"
  "user-c:member"
  "user-d:member"
  "user-e:member"
  "prof-test:teacher"
  "svc-storage:member"       # ecrit les photos dans Swift
  "svc-recognition:reader"   # lit seulement
)

if [ -z "${OS_AUTH_URL:-}" ]; then
  echo "Erreur : lance d'abord  source ~/devstack/openrc admin admin" >&2
  exit 1
fi

echo "Connecte a : $OS_AUTH_URL en tant que $OS_USERNAME"

echo "== Projet"
if openstack project show "$PROJECT" >/dev/null 2>&1; then
  echo "  existe deja : $PROJECT"
else
  openstack project create --domain "$DOMAIN" \
    --description "Gestion d'absence par reconnaissance faciale" "$PROJECT" >/dev/null
  echo "  cree : $PROJECT"
fi

echo "== Role teacher"
if openstack role show teacher >/dev/null 2>&1; then
  echo "  existe deja : teacher"
else
  openstack role create teacher >/dev/null
  echo "  cree : teacher"
fi

echo "== Utilisateurs et roles"
umask 077
touch "$CRED_FILE"
for entry in "${ASSIGNMENTS[@]}"; do
  user="${entry%%:*}"
  role="${entry##*:}"
  if ! openstack user show --domain "$DOMAIN" "$user" >/dev/null 2>&1; then
    pass="$(openssl rand -base64 18)"
    openstack user create --domain "$DOMAIN" --project "$PROJECT" \
      --password "$pass" "$user" >/dev/null
    sed -i "/^${user} /d" "$CRED_FILE"
    echo "$user $pass" >> "$CRED_FILE"
    echo "  utilisateur cree : $user"
  fi
  openstack role add --project "$PROJECT" --user "$user" "$role"
  echo "  role $role -> $user"
done

echo "== Verification"
openstack role assignment list --project "$PROJECT" --names
echo "Mots de passe dans : $CRED_FILE (ne jamais le mettre dans Git)"
