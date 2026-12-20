#!/usr/bin/env bash
# T37 — Restaure /backup/attendance.dump dans une base VIDE, puis vérifie qu'elle est complète.
# pg_dump ne contient ni les rôles ni leurs mots de passe : on les recrée d'abord, avec les valeurs du
# Secret postgres-secrets. Sans eux, les GRANT de la sauvegarde échoueraient.
set -euo pipefail
IN="${BACKUP_FILE:-/backup/attendance.dump}"
export PGOPTIONS="-c client_min_messages=warning"
sql() { psql -X -v ON_ERROR_STOP=1 -qAt "$@"; }

existing=$(sql -c "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')")
if [ "$existing" -ne 0 ]; then
  echo "refus : la base $PGDATABASE sur $PGHOST contient déjà $existing tables" >&2; exit 2
fi

role() {  # role <nom> <variable du mot de passe>
  [ -n "${!2:-}" ] || { echo "variable $2 absente" >&2; exit 2; }
  ROLE_NAME="$1" ROLE_PASSWORD="${!2}" sql <<'SQL'
\getenv role ROLE_NAME
\getenv password ROLE_PASSWORD
SELECT format('CREATE ROLE %I LOGIN', :'role')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'role') \gexec
ALTER ROLE :"role" WITH LOGIN PASSWORD :'password';
SQL
}
role attendance_app    APP_PASSWORD
role storage_worker    STORAGE_WORKER_PASSWORD
role face_recognition  FACE_RECOGNITION_PASSWORD
role reference_janitor REFERENCE_JANITOR_PASSWORD
role embedding_sync    EMBEDDING_SYNC_PASSWORD

# Tout ou rien : une erreur annule la restauration entière. --no-comments : le commentaire de
# l'extension vector appartient au superutilisateur.
pg_restore --dbname="$PGDATABASE" --no-comments --single-transaction --exit-on-error "$IN"
sql -c "ANALYZE" 2>/dev/null

expected=$(pg_restore --list "$IN" | grep -c ' TABLE DATA ')
found=$(sql -c "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')")
[ "$expected" -eq "$found" ] || { echo "ÉCHEC : $found tables restaurées sur $expected" >&2; exit 1; }
echo "restauration OK : $found tables"
