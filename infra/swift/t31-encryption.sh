#!/usr/bin/env bash
# T31 (Sprint 07, A) — Étape 3 : preuve du chiffrement au repos de Swift (keymaster + encryption, T11).
#
#   1. configuration : le pipeline du proxy contient keymaster et encryption ; la clé racine est
#      protégée (propriétaire stack, droits 600) et n'est jamais affichée ;
#   2. svc-storage dépose une vraie image PNG dans class-photos (X-Delete-After 600 s) ;
#   3. sur le disque, le fichier .data n'est PAS une image : pas de signature PNG, empreinte différente,
#      et les métadonnées système de chiffrement de Swift sont présentes ;
#   4. relue par l'API avec svc-storage, l'image est identique à l'original (déchiffrement transparent).
#
# Lancer dans WSL (utilisateur wassima) : bash infra/swift/t31-encryption.sh [image.png]
# Sortie : ~/attendance-preuves/t31-chiffrement.txt
set -euo pipefail

IMG="${1:-docs/captures/t29-mailtrap.png}"   # image PNG non sensible du dépôt (pas de visage)
CONTAINER="${CONTAINER:-class-photos}"
KEYSTONE="${KEYSTONE:-http://172.20.208.98/identity}"
SWIFT_HOST="${SWIFT_HOST:-http://172.20.208.98:8080}"
SWIFT_DATA=/opt/stack/data/swift
OUT=~/attendance-preuves/t31-chiffrement.txt
mkdir -p ~/attendance-preuves
exec > >(tee "$OUT") 2>&1
step() { printf '\n== %s ==\n' "$*"; }
[ -f "$IMG" ] || { echo "image introuvable : $IMG"; exit 1; }

step "1. Configuration du chiffrement (proxy Swift)"
grep -E '^pipeline' /etc/swift/proxy-server.conf | grep -oE '(keymaster|encryption)' | sort -u | sed 's/^/  dans le pipeline : /'
sudo stat -c '  clé racine : %n  propriétaire %U  droits %a' /etc/swift/keymaster.conf

if [ -z "${SVC_PASSWORD:-}" ]; then
  read -rsp "Mot de passe de svc-storage : " SVC_PASSWORD </dev/tty; echo
fi
read -r TOKEN PID < <(
  OS_AUTH_URL="$KEYSTONE" OS_IDENTITY_API_VERSION=3 OS_USERNAME=svc-storage OS_PASSWORD="$SVC_PASSWORD" \
  OS_PROJECT_NAME=admin OS_USER_DOMAIN_NAME=Default OS_PROJECT_DOMAIN_NAME=Default \
  openstack token issue -f value -c id -c project_id 2>/dev/null | paste -sd' ')
unset SVC_PASSWORD
[ -n "${TOKEN:-}" ] || { echo "jeton svc-storage impossible : mot de passe ?"; exit 1; }
URL="$SWIFT_HOST/v1/AUTH_${PID}/${CONTAINER}/t31/chiffrement-$(date -u +%Y%m%dT%H%M%SZ).png"

step "2. Dépôt de l'image $IMG"
SHA_ORIG=$(sha256sum "$IMG" | cut -d' ' -f1)
echo "  original : $(file -b "$IMG" | cut -d, -f1-2), $(stat -c %s "$IMG") octets, sha256 ${SHA_ORIG:0:16}…"
MARK=$(mktemp); sleep 1
curl -s -o /dev/null -w '  PUT -> %{http_code}\n' -X PUT -H "X-Auth-Token: $TOKEN" -H 'Content-Type: image/png' \
  -H 'X-Delete-After: 600' --data-binary @"$IMG" "$URL"
DATA=$(sudo find "$SWIFT_DATA" -name '*.data' -newer "$MARK" | head -1); rm -f "$MARK"
[ -n "$DATA" ] || { echo "  fichier .data introuvable"; exit 1; }
echo "  fichier sur le disque : $DATA"

step "3. Contenu du fichier sur le disque"
echo "  type détecté : $(sudo file -b "$DATA")"
echo "  8 premiers octets, original : $(head -c 8 "$IMG" | od -An -tx1 | tr -s ' ')   (signature PNG : 89 50 4e 47 …)"
echo "  8 premiers octets, disque   : $(sudo head -c 8 "$DATA" | od -An -tx1 | tr -s ' ')"
SHA_DISK=$(sudo sha256sum "$DATA" | cut -d' ' -f1)
echo "  sha256 disque : ${SHA_DISK:0:16}…  $([ "$SHA_DISK" != "$SHA_ORIG" ] && echo '≠ original : OK, contenu transformé' || echo '= original : NON CHIFFRÉ')"
if sudo grep -qa 'IHDR' "$DATA"; then echo "  en-tête PNG « IHDR » lisible sur le disque : NON CHIFFRÉ"; else echo "  en-tête PNG « IHDR » introuvable sur le disque : OK"; fi
echo "  métadonnées système de Swift (attribut étendu du fichier) :"
sudo python3 - "$DATA" <<'PY'
import pickle, sys, os
path = sys.argv[1]; raw = b""; i = 0
while True:  # Swift découpe ses métadonnées en user.swift.metadata, user.swift.metadata1, ...
    try:
        raw += os.getxattr(path, "user.swift.metadata" + (str(i) if i else ""))
    except OSError:
        break
    i += 1
meta = pickle.loads(raw)  # fichier local écrit par Swift lui-même
keys = sorted(k if isinstance(k, str) else k.decode() for k in meta)
for k in keys:
    if "crypto" in k.lower():
        print("    présent :", k)
if not any("crypto" in k.lower() for k in keys):
    print("    AUCUNE métadonnée de chiffrement : objet NON CHIFFRÉ")
# Limite connue de Swift : le nom de l'objet et le Content-Type restent en clair (seuls le contenu,
# l'ETag et les métadonnées utilisateur sont chiffrés) -> noms d'objets = UUID, jamais de nom d'étudiant.
PY

step "4. Relecture par l'API (svc-storage)"
SHA_API=$(curl -s -H "X-Auth-Token: $TOKEN" "$URL" | sha256sum | cut -d' ' -f1)
echo "  sha256 relu : ${SHA_API:0:16}…  $([ "$SHA_API" = "$SHA_ORIG" ] && echo '= original : OK, déchiffrement transparent' || echo '≠ original : ÉCHEC')"
curl -s -o /dev/null -w '  DELETE (nettoyage) -> %{http_code}\n' -X DELETE -H "X-Auth-Token: $TOKEN" "$URL"
unset TOKEN
step "Fin — preuve gardée dans $OUT"
