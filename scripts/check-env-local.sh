#!/usr/bin/env bash
# Vérifie l'environnement local (T10) : PostgreSQL, Kafka, Swift.
# À lancer depuis la racine du dépôt, dans Git Bash :  bash scripts/check-env-local.sh
set -u
# Git Bash (Windows) convertit /opt/... en C:/Program Files/Git/opt/... : on désactive
export MSYS_NO_PATHCONV=1

ok=0; ko=0
pass() { echo "  [OK] $1"; ok=$((ok+1)); }
fail() { echo "  [KO] $1"; ko=$((ko+1)); }

# Valeurs du .env (ou valeurs par défaut)
[ -f .env ] && set -a && . ./.env && set +a
POSTGRES_USER="${POSTGRES_USER:-attendance}"
POSTGRES_DB="${POSTGRES_DB:-attendance}"
SWIFT_PORT="${SWIFT_PORT:-8080}"
SWIFT_USER="${SWIFT_USER:-test:tester}"
SWIFT_KEY="${SWIFT_KEY:-testing}"

echo "1. PostgreSQL"
if docker exec attendance-postgres pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" > /dev/null 2>&1; then
  pass "la base répond"
else
  fail "la base ne répond pas"
fi
ext=$(docker exec attendance-postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
  "SELECT extversion FROM pg_extension WHERE extname='vector'" 2>/dev/null)
[ -n "$ext" ] && pass "pgvector $ext activé" || fail "pgvector absent (init.sql non exécuté ?)"
schemas=$(docker exec attendance-postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
  "SELECT count(*) FROM information_schema.schemata WHERE schema_name IN ('auth','students','faces','attendance','notification')" 2>/dev/null)
[ "$schemas" = "5" ] && pass "5 schémas présents" || fail "schémas trouvés : ${schemas:-0}/5"

echo "2. Kafka"
topics=$(docker exec attendance-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:29092 --list 2>/dev/null)
if [ $? -eq 0 ]; then pass "le broker répond"; else fail "le broker ne répond pas"; fi
for t in photo.uploaded photo.stored faces.recognized attendance.generated notification.send reference.photo.uploaded biometrics.erased; do
  echo "$topics" | grep -qx "$t" && pass "topic $t" || fail "topic $t manquant"
done
parts=$(docker exec attendance-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:29092 \
  --describe --topic photo.stored 2>/dev/null | grep -o 'PartitionCount: *[0-9]*' | grep -o '[0-9]*$')
[ "$parts" = "6" ] && pass "photo.stored a 6 partitions" || fail "photo.stored : ${parts:-?} partitions (6 attendues)"

echo "3. Swift"
headers=$(curl -s -i -H "X-Auth-User: $SWIFT_USER" -H "X-Auth-Key: $SWIFT_KEY" "http://localhost:$SWIFT_PORT/auth/v1.0")
token=$(echo "$headers" | tr -d '\r' | grep -i '^X-Auth-Token:' | awk '{print $2}')
# On garde le chemin de X-Storage-Url (/v1/AUTH_test) mais avec le port du PC
path=$(echo "$headers" | tr -d '\r' | grep -i '^X-Storage-Url:' | awk '{print $2}' | sed -E 's#^https?://[^/]+##')
if [ -n "$token" ] && [ -n "$path" ]; then
  pass "authentification Swift"
  url="http://localhost:$SWIFT_PORT$path"
  curl -s -o /dev/null -X PUT -H "X-Auth-Token: $token" "$url/test-local"
  # Petite image PNG 1x1 générée à la volée (aucune vraie photo dans Git)
  tmp=".check-photo-test.png"   # chemin relatif : marche aussi sous Git Bash
  echo 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==' | base64 -d > "$tmp"
  code=$(curl -s -o /dev/null -w '%{http_code}' -X PUT -H "X-Auth-Token: $token" \
    -H "Content-Type: image/png" -H "X-Delete-After: 300" --data-binary @"$tmp" "$url/test-local/photo-test.png")
  [ "$code" = "201" ] && pass "photo de test envoyée (HTTP 201)" || fail "envoi de la photo : HTTP $code"
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Auth-Token: $token" "$url/test-local/photo-test.png")
  [ "$code" = "200" ] && pass "photo de test relue (HTTP 200)" || fail "lecture de la photo : HTTP $code"
  rm -f "$tmp"
else
  fail "authentification Swift impossible (le conteneur démarre-t-il encore ?)"
fi

echo
echo "Résultat : $ok OK, $ko KO"
[ "$ko" -eq 0 ]
