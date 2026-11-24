#!/usr/bin/env bash
# T07 – Tests : un jeton par utilisateur + vérification du moindre privilège (Nova, Neutron, Keystone, Swift)
# Avant : export SVC_PASSWORD='<mot de passe de svc-storage / svc-recognition (T11, TF_VAR_svc_password)>'
# Options : SWIFT_PROJECT (projet qui contient les conteneurs, défaut attendance),
#           SWIFT_CONTAINER (défaut class-photos), SKIP_SWIFT=1 pour ignorer la partie Swift.
# Code de sortie : 0 si tout est conforme, 1 s'il y a au moins un ÉCART.
set -uo pipefail

for v in $(compgen -e | grep '^OS_' || true); do unset "$v"; done
ADMIN_CLOUD=devstack-admin
PROJECT=attendance
SWIFT_PROJECT="${SWIFT_PROJECT:-$PROJECT}"
SWIFT_CONTAINER="${SWIFT_CONTAINER:-class-photos}"
SECRETS="$HOME/attendance-secrets/keystone-passwords.txt"

: "${SVC_PASSWORD:?export SVC_PASSWORD='<mot de passe des comptes de service (T11)>' avant de lancer}"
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
  case "$1" in
    svc-storage|svc-recognition) printf '%s\n' "$SVC_PASSWORD" ;;
    *) grep "^$1:" "$SECRETS" | cut -d: -f2- | grep . ;;
  esac
}

# Le mot de passe passe par l'environnement (OS_PASSWORD), jamais par la ligne de commande.
as_user () {   # as_user <utilisateur> <projet> <commande openstack...>
  local u="$1" p="$2" pw; shift 2
  pw=$(pw_of "$u") || return 2
  OS_AUTH_URL="$AUTH_URL" OS_IDENTITY_API_VERSION=3 \
  OS_USERNAME="$u" OS_PASSWORD="$pw" OS_PROJECT_NAME="$p" \
  OS_USER_DOMAIN_NAME=Default OS_PROJECT_DOMAIN_NAME=Default \
    openstack "$@" </dev/null
}

ECARTS=0
check_in () {  # check_in <projet> <OK|REFUS attendu> <utilisateur> <commande...>
  local proj="$1" expected="$2" u="$3" got verdict; shift 3
  if ! pw_of "$u" >/dev/null 2>&1; then
    got="MDP?"                      # mot de passe introuvable : le test ne peut pas être fait
  elif as_user "$u" "$proj" "$@" >/dev/null 2>&1; then
    got=OK
  else
    got=REFUS
  fi
  if [ "$expected" = "$got" ]; then verdict=OK; else verdict='ECART !'; ECARTS=$((ECARTS + 1)); fi
  printf "%-16s %-44s attendu=%-5s obtenu=%-5s %s\n" "$u" "$*" "$expected" "$got" "$verdict"
}
check () { check_in "$PROJECT" "$@"; }

TMP=$(mktemp)
OBJ="t07-test-$$.txt"
cleanup () {
  rm -f "$TMP"
  openstack --os-cloud "$ADMIN_CLOUD" network delete \
    t07-test-member t07-test-member-e t07-test-cicd t07-test-reader-b t07-test-reader-c >/dev/null 2>&1 || true
  if [ "${SKIP_SWIFT:-0}" != 1 ]; then
    as_user svc-storage "$SWIFT_PROJECT" object delete "$SWIFT_CONTAINER" "$OBJ" "$OBJ.r" >/dev/null 2>&1 || true
    as_user svc-storage "$SWIFT_PROJECT" container delete t07-test-container >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

HUMANS="user-a user-b user-c user-d user-e teacher-demo"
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
check REFUS svc-storage     server list                        # service : Swift uniquement
check REFUS svc-recognition server list                        # service : Swift uniquement

if [ "${SKIP_SWIFT:-0}" = 1 ]; then
  echo "== 4. Swift : ignoré (SKIP_SWIFT=1) =="
else
  echo "== 4. Swift (projet $SWIFT_PROJECT, conteneur $SWIFT_CONTAINER) =="
  echo "test T07 $(date -u +%FT%TZ)" > "$TMP"
  check_in "$SWIFT_PROJECT" OK    svc-storage     object create --name "$OBJ" "$SWIFT_CONTAINER" "$TMP"
  check_in "$SWIFT_PROJECT" OK    svc-recognition object show "$SWIFT_CONTAINER" "$OBJ"
  check_in "$SWIFT_PROJECT" REFUS svc-recognition object create --name "$OBJ.r" "$SWIFT_CONTAINER" "$TMP"
  check_in "$SWIFT_PROJECT" REFUS svc-storage     container create t07-test-container
fi

echo
if [ "$ECARTS" -eq 0 ]; then
  echo "Résultat : tous les tests sont conformes."
  exit 0
fi
echo "Résultat : $ECARTS ÉCART(S)."
echo "  - REFUS attendu mais obtenu OK sur Nova/Neutron : vérifier [oslo_policy] enforce_new_defaults = True"
echo "    dans nova.conf et neutron.conf (sinon tout rôle du projet peut lister/créer)."
echo "  - ÉCART sur Swift : vérifier que T11 utilise swift-writer / swift-reader dans les ACL,"
echo "    et que les conteneurs sont dans le projet SWIFT_PROJECT=$SWIFT_PROJECT."
echo "  - MDP? : mot de passe absent de $SECRETS (utilisateur créé ailleurs ?)."
exit 1
