#!/usr/bin/env bash
# T37 — Crée le Secret postgres-ha-owner (compte « attendance » de CloudNativePG) à partir de
# postgres-secrets : même mot de passe, donc rien à changer pour Flyway. Rien n'est affiché. Relançable.
set -euo pipefail
NS="${NS:-attendance}"
PW=$(kubectl -n "$NS" get secret postgres-secrets -o jsonpath='{.data.POSTGRES_PASSWORD}')
[ -n "$PW" ] || { echo "POSTGRES_PASSWORD absent de postgres-secrets" >&2; exit 1; }
# Le manifest passe par l'entrée standard : le mot de passe n'apparaît jamais dans la liste des processus
kubectl apply -f - <<YAML
apiVersion: v1
kind: Secret
metadata: {name: postgres-ha-owner, namespace: $NS}
type: kubernetes.io/basic-auth
data:
  username: $(printf attendance | base64)
  password: $PW
YAML
