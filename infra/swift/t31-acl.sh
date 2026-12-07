#!/usr/bin/env bash
# T31 (Sprint 07, A) — Étape 2 : preuve des ACL Swift par compte (Terraform, infra/terraform/swift).
#
# Matrice testée sur les conteneurs du compte Swift du projet admin (T11) :
#   svc-storage      : liste, lit, écrit, supprime          (storage-worker, student-service, nettoyage T31)
#   svc-recognition  : liste et lit seulement               (reconnaissance T28, embeddings T18)
#   teacher-demo     : rien (un enseignant ne lit jamais Swift directement : il passe par les API)
#   admin-demo       : rien (administrateur de l'application, pas de Swift)
#   user-c           : lecture (exception de développement : rôle swift-viewer de T11, à retirer avant la soutenance)
#
# Lancer dans WSL (utilisateur wassima) : bash infra/swift/t31-acl.sh
# Mot de passe des comptes de service demandé (rien n'est affiché) ; ceux des comptes humains sont lus
# dans ~/attendance-secrets/keystone-passwords.txt (T07). Sortie : ~/attendance-preuves/t31-acl.txt
set -uo pipefail

KEYSTONE="${KEYSTONE:-http://172.20.208.98/identity}"
SWIFT_HOST="${SWIFT_HOST:-http://172.20.208.98:8080}"
SECRETS="$HOME/attendance-secrets/keystone-passwords.txt"
OUT=~/attendance-preuves/t31-acl.txt
mkdir -p ~/attendance-preuves
exec > >(tee "$OUT") 2>&1
for v in $(compgen -e | grep '^OS_' || true); do unset "$v"; done

if [ -z "${SVC_PASSWORD:-}" ]; then
  read -rsp "Mot de passe des comptes de service : " SVC_PASSWORD </dev/tty; echo
fi

token() {  # token <utilisateur> <projet> <mot de passe> -> "id project_id"
  OS_AUTH_URL="$KEYSTONE" OS_IDENTITY_API_VERSION=3 OS_USERNAME="$1" OS_PASSWORD="$3" \
  OS_PROJECT_NAME="$2" OS_USER_DOMAIN_NAME=Default OS_PROJECT_DOMAIN_NAME=Default \
  openstack token issue -f value -c id -c project_id 2>/dev/null | paste -sd' '
}
human_pw() { grep "^$1:" "$SECRETS" 2>/dev/null | cut -d: -f2-; }

declare -A TOK
read -r 'TOK[svc-storage]' ADMIN_PID < <(token svc-storage admin "$SVC_PASSWORD")
read -r 'TOK[svc-recognition]' _ < <(token svc-recognition admin "$SVC_PASSWORD")
unset SVC_PASSWORD
for u in teacher-demo admin-demo; do
  pw=$(human_pw "$u"); [ -n "$pw" ] && read -r "TOK[$u]" _ < <(token "$u" attendance "$pw")
done
pw=$(human_pw user-c); [ -n "$pw" ] && read -r 'TOK[user-c]' _ < <(token user-c admin "$pw")
unset pw
[ -n "${ADMIN_PID:-}" ] || { echo "Jeton svc-storage impossible : mot de passe ?"; exit 1; }
BASE="$SWIFT_HOST/v1/AUTH_${ADMIN_PID}"
OBJ="t31/acl-$(date -u +%Y%m%dT%H%M%SZ).txt"

code() {  # code <utilisateur> <méthode> <chemin>
  local t="${TOK[$1]:-}"
  [ -z "$t" ] && { echo "sans-jeton"; return; }
  case "$2" in
    PUT) printf 'T31 acl\n' | curl -s -o /dev/null -w '%{http_code}' -X PUT -H "X-Auth-Token: $t" \
           -H "X-Delete-After: 600" --data-binary @- "$BASE/$3" ;;
    *)   curl -s -o /dev/null -w '%{http_code}' -X "$2" -H "X-Auth-Token: $t" "$BASE/$3" ;;
  esac
}

ok=0; ko=0
check() {  # check <utilisateur> <action> <méthode> <chemin> <codes attendus séparés par |>
  local got; got=$(code "$1" "$3" "$4")
  if [[ "|$5|" == *"|$got|"* ]]; then r="OK"; ok=$((ok + 1)); else r="ÉCHEC"; ko=$((ko + 1)); fi
  printf '  %-16s %-34s %-10s attendu %-9s %s\n' "$1" "$2" "$got" "$5" "$r"
}

echo "== Comptes : jetons obtenus pour ${!TOK[*]} =="

for C in class-photos reference-photos; do
  echo; echo "== Conteneur $C ($(date -u +%T) UTC) =="
  check svc-storage     "écrit un objet de test"        PUT    "$C/$OBJ"  "201"
  check svc-storage     "liste le conteneur"            GET    "$C"       "200|204"
  check svc-storage     "lit l'objet"                   GET    "$C/$OBJ"  "200"
  check svc-recognition "liste le conteneur"            GET    "$C"       "200|204"
  check svc-recognition "lit l'objet"                   GET    "$C/$OBJ"  "200"
  check svc-recognition "écrit (interdit)"              PUT    "$C/$OBJ.r" "403"
  check svc-recognition "supprime (interdit)"           DELETE "$C/$OBJ"  "403"
  for u in teacher-demo admin-demo; do
    check $u            "liste le conteneur (interdit)" GET    "$C"       "403|401"
    check $u            "lit l'objet (interdit)"        GET    "$C/$OBJ"  "403|401"
    check $u            "écrit (interdit)"              PUT    "$C/$OBJ.u" "403|401"
  done
  check user-c          "lit (exception dev swift-viewer)" GET "$C/$OBJ"  "200"
  check user-c          "écrit (interdit)"              PUT    "$C/$OBJ.c" "403"
  check svc-storage     "supprime l'objet de test"      DELETE "$C/$OBJ"  "204"
done

unset TOK
echo; echo "== Bilan : $ok OK, $ko ÉCHEC — preuve gardée dans $OUT =="
[ "$ko" -eq 0 ]
