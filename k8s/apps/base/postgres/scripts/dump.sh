#!/usr/bin/env bash
# T37 — Sauvegarde logique de la base dans /backup/attendance.dump (format « custom », compressé).
# Connexion par les variables PGHOST, PGUSER, PGPASSWORD et PGDATABASE.
set -euo pipefail
OUT="${BACKUP_FILE:-/backup/attendance.dump}"
pg_dump --format=custom --file="$OUT"
# Une archive illisible ne doit jamais remplacer une bonne sauvegarde : on relit son sommaire
tables=$(pg_restore --list "$OUT" | grep -c ' TABLE DATA ')
[ "$tables" -gt 0 ] || { echo "sauvegarde sans aucune table : abandon" >&2; exit 1; }
echo "sauvegarde OK : $tables tables, $(stat -c %s "$OUT") octets"
