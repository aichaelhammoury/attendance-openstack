#!/usr/bin/env bash
# T31 (Sprint 07, A) — Étape 1 : preuve de la rétention Swift (X-Delete-After).
#
#   1. svc-storage dépose un objet de test dans class-photos avec X-Delete-After=120 s ;
#   2. l'objet est lisible et porte X-Delete-At ; son fichier .data existe sur le disque ;
#   3. après 120 s, Swift répond 404 (le proxy refuse un objet expiré) ;
#   4. l'expirer supprime ensuite le fichier .data du disque (≈ 10 min au plus, cf. docs T11).
#
# Lancer dans WSL (utilisateur wassima) : bash infra/swift/t31-retention.sh
# Le mot de passe de svc-storage est demandé (rien n'est affiché ni écrit).
# Sortie gardée dans ~/attendance-preuves/t31-retention.txt
set -euo pipefail

DELAY="${DELAY:-120}"                   # secondes avant expiration
CONTAINER="${CONTAINER:-class-photos}"
KEYSTONE="${KEYSTONE:-http://172.20.208.98/identity}"
SWIFT_HOST="${SWIFT_HOST:-http://172.20.208.98:8080}"
SWIFT_DATA=/opt/stack/data/swift
MAX_WAIT_DISK="${MAX_WAIT_DISK:-900}"   # attente max de l'expirer (s)
OUT=~/attendance-preuves/t31-retention.txt

mkdir -p ~/attendance-preuves
exec > >(tee "$OUT") 2>&1

step() { printf '\n== %s ==\n' "$*"; }
now()  { date -u +%H:%M:%S; }

step "0. Démons Swift nécessaires à la suppression réelle"
for s in swift-object-expirer swift-container-updater; do
  printf '  %-26s %s\n' "$s" "$(systemctl is-active "$s" || true)"
done

if [ -z "${SVC_PASSWORD:-}" ]; then
  read -rsp "Mot de passe de svc-storage : " SVC_PASSWORD </dev/tty; echo
fi

step "1. Jeton Keystone de svc-storage (projet admin)"
read -r TOKEN PROJECT_ID < <(
  OS_AUTH_URL="$KEYSTONE" OS_IDENTITY_API_VERSION=3 \
  OS_USERNAME=svc-storage OS_PASSWORD="$SVC_PASSWORD" OS_PROJECT_NAME=admin \
  OS_USER_DOMAIN_NAME=Default OS_PROJECT_DOMAIN_NAME=Default \
  openstack token issue -f value -c id -c project_id | paste -sd' ')
unset SVC_PASSWORD
echo "  jeton obtenu (non affiché), projet AUTH_${PROJECT_ID}"

OBJ="t31/retention-$(date -u +%Y%m%dT%H%M%SZ).txt"
URL="$SWIFT_HOST/v1/AUTH_${PROJECT_ID}/${CONTAINER}/${OBJ}"
MARK=$(mktemp); sleep 1

step "2. Dépôt de $CONTAINER/$OBJ avec X-Delete-After: $DELAY ($(now) UTC)"
printf 'T31 preuve de retention %s\n' "$(date -u)" | curl -s -o /dev/null -w '  PUT  -> %{http_code}\n' \
  -X PUT -H "X-Auth-Token: $TOKEN" -H "X-Delete-After: $DELAY" -H 'Content-Type: text/plain' \
  --data-binary @- "$URL"

step "3. Objet présent : en-têtes ($(now) UTC)"
curl -s -I -H "X-Auth-Token: $TOKEN" "$URL" | grep -iE '^(HTTP|x-delete-at|content-length|last-modified)' | sed 's/^/  /'
DA=$(curl -s -I -H "X-Auth-Token: $TOKEN" "$URL" | awk -F': ' 'tolower($1)=="x-delete-at"{print $2}' | tr -d '\r')
[ -n "$DA" ] && echo "  X-Delete-At = $DA = $(date -u -d "@$DA" '+%F %T') UTC"

DATAFILE=$(sudo find "$SWIFT_DATA" -name '*.data' -newer "$MARK" | head -1)
echo "  fichier sur le disque : ${DATAFILE:-INTROUVABLE}"
rm -f "$MARK"

step "4. Attente de l'expiration ($DELAY s + 5 s)"
sleep $((DELAY + 5))
curl -s -o /dev/null -w "  GET  -> %{http_code} ($(now) UTC, attendu : 404)\n" -H "X-Auth-Token: $TOKEN" "$URL"

step "5. Suppression réelle du fichier par l'expirer (passage toutes les 5 min)"
if [ -z "$DATAFILE" ]; then
  echo "  pas de fichier .data repéré à l'étape 3 : vérification du disque impossible"
else
  t=0
  while sudo test -e "$DATAFILE" && [ "$t" -lt "$MAX_WAIT_DISK" ]; do sleep 30; t=$((t + 30)); done
  if sudo test -e "$DATAFILE"; then
    echo "  ÉCHEC : le fichier existe encore après ${MAX_WAIT_DISK} s"
  else
    echo "  OK : fichier .data supprimé du disque ($(now) UTC, ~${t} s après le 404)"
  fi
fi
unset TOKEN
step "Fin — preuve gardée dans $OUT"
